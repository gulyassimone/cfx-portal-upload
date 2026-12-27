"""Transfer a verified processed ZIP and invoke the restricted snapshot publisher."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid


def run(command, *, data=None):
    result = subprocess.run(command, input=data, capture_output=True, timeout=600)
    if result.returncode:
        # Do not echo arbitrary SSH/server output or environment values.
        raise RuntimeError(f"{command[0]} failed (exit {result.returncode})")
    return result.stdout


def retire_resource(send, resource):
    """Prepare immediately before removal; never retry a stale snapshot."""
    preview = send({"operation": "remove-preview", "resource": resource})
    if (preview.get("resource") != resource or preview.get("operation") != "remove-preview"
            or not isinstance(preview.get("release"), str) or not preview["release"].isdigit()
            or type(preview.get("exists")) is not bool):
        raise ValueError("Invalid removal preview")
    if not preview["exists"]:
        return preview
    return send({"operation": "remove", "resource": resource,
                 "expectedRelease": preview["release"], "confirmation": resource})


def main():
    host = os.environ["DEPLOY_HOST"]
    user = os.environ["DEPLOY_USER"]
    port = os.environ.get("DEPLOY_PORT", "22")
    resource = os.environ["DEPLOY_RESOURCE"]
    fingerprint = os.environ["DEPLOY_HOST_FINGERPRINT"]
    operation = os.environ.get("DEPLOY_OPERATION", "preflight")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", user):
        raise ValueError("Invalid SSH target")
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid SSH port")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", resource) or ".." in resource:
        raise ValueError("Invalid resource name")
    request = {"operation": operation, "resource": resource}
    archive = None
    if operation == "publish":
        archive = Path(os.environ["DEPLOY_ZIP"])
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != os.environ["DEPLOY_ZIP_SHA256"]:
            raise ValueError("Processed artifact checksum mismatch")
        request.update(archive=uuid.uuid4().hex + ".zip", sha256=digest)
    elif operation == "rollback":
        request["deployment"] = os.environ["DEPLOY_ROLLBACK_ID"]
    elif operation == "remove":
        expected = os.environ.get("DEPLOY_EXPECTED_RELEASE", "")
        confirmation = os.environ.get("DEPLOY_CONFIRM_RESOURCE", "")
        if not expected.isdigit() or confirmation != resource:
            raise ValueError("Removal requires a preview release and exact resource confirmation")
        request.update(expectedRelease=expected, confirmation=confirmation)
    elif operation not in ("preflight", "remove-preview", "retire"):
        raise ValueError("Invalid snapshot operation")
    with tempfile.TemporaryDirectory(prefix="cfx-ssh-") as temporary:
        directory = Path(temporary)
        private = directory / "identity"
        private.write_text(os.environ["DEPLOY_SSH_KEY"].rstrip() + "\n")
        private.chmod(0o600)
        scanned = run(["ssh-keyscan", "-T", "8", "-p", port, "-t", "ed25519", host]).decode()
        trusted = []
        for line in scanned.splitlines():
            if line.startswith("#"):
                continue
            fields = line.split()
            if len(fields) != 3 or fields[1] != "ssh-ed25519":
                continue
            value = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(fields[2])).digest()).decode().rstrip("=")
            if value == fingerprint:
                trusted.append(line)
        if not trusted:
            raise ValueError("SSH host fingerprint mismatch")
        known = directory / "known_hosts"
        known.write_text("\n".join(trusted) + "\n")
        options = ["-i", str(private), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known}",
                   "-o", "ConnectTimeout=10"]
        target = f"{user}@{host}"
        remote = "/var/lib/cfx-deploy/inbox/" + request.get("archive", "unused")
        sftp = ["sftp", *options, "-P", port, "-b", "-", target]
        uploaded = False
        try:
            if archive:
                source = archive.resolve().as_posix()
                if any(c in source for c in '\n\r"\\'):
                    raise ValueError("Unsafe local archive path")
                run(sftp, data=f'put "{source}" "{remote}"\nchmod 0640 "{remote}"\n'.encode())
                uploaded = True
            def send(payload):
                output = run(["ssh", *options, "-p", port, target,
                              "sudo -n -u fivem-resource-sync /usr/local/bin/cfx-resource-publish"],
                             data=json.dumps(payload).encode())
                return json.loads(output)
            receipt = retire_resource(send, resource) if operation == "retire" else send(request)
            print(json.dumps(receipt))
            if os.environ.get("GITHUB_STEP_SUMMARY") and operation in ("remove-preview", "remove", "retire"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                    summary.write("Resource removal receipt\n\n```json\n" + json.dumps(receipt, indent=2) + "\n```\n")
            if os.environ.get("GITHUB_OUTPUT") and receipt.get("deployment"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as outputs:
                    outputs.write(f"deployment={receipt['deployment']}\n")
        finally:
            if uploaded:
                try:
                    run(sftp, data=f'rm "{remote}"\n'.encode())
                except RuntimeError:
                    print("Upload cleanup needs attention; publication result is unchanged")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Snapshot operation failed: {error}") from None
