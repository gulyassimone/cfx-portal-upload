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


def main():
    for key in ("DEPLOY_HOST", "DEPLOY_USER", "DEPLOY_SSH_KEY", "DEPLOY_HOST_FINGERPRINT", "DEPLOY_RESOURCE"):
        if not os.environ.get(key, "").strip():
            raise ValueError(f"Missing required configuration: {key}")
    host = os.environ["DEPLOY_HOST"]
    user = os.environ["DEPLOY_USER"]
    port = os.environ.get("DEPLOY_PORT", "22")
    resource = os.environ["DEPLOY_RESOURCE"]
    fingerprint = os.environ["DEPLOY_HOST_FINGERPRINT"]
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint):
        raise ValueError("Invalid SHA256 host fingerprint")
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
    elif operation != "preflight":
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
            if operation == "preflight":
                # Exercise the upload account's real SFTP write/delete permissions.
                probe = directory / "probe"
                probe.write_bytes(b"")
                remote_probe = "/var/lib/cfx-deploy/inbox/" + uuid.uuid4().hex + ".probe"
                try:
                    run(sftp, data=f'put "{probe.as_posix()}" "{remote_probe}"\n'.encode())
                finally:
                    run(sftp, data=f'rm "{remote_probe}"\n'.encode())
            if archive:
                source = archive.resolve().as_posix()
                if any(c in source for c in '\n\r"\\'):
                    raise ValueError("Unsafe local archive path")
                run(sftp, data=f'put "{source}" "{remote}"\nchmod 0640 "{remote}"\n'.encode())
                uploaded = True
            output = run(["ssh", *options, "-p", port, target,
                          "sudo -n -u fivem-resource-sync /usr/local/bin/cfx-resource-publish"],
                         data=json.dumps(request).encode())
            receipt = json.loads(output)
            if receipt.get("resource") != resource:
                raise ValueError("Publisher response resource mismatch")
            if operation == "preflight" and receipt.get("ready") is not True:
                raise ValueError("Publisher did not confirm readiness")
            if operation != "preflight" and (receipt.get("operation") != operation or not re.fullmatch(r"[0-9]+", str(receipt.get("deployment", "")))):
                raise ValueError("Invalid publication receipt")
            print(json.dumps(receipt))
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
