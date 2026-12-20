"""Pinned-host SSH transport for the unprivileged direct publisher."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import uuid


def run(command, data=None):
    result = subprocess.run(command, input=data, capture_output=True, timeout=600)
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed (exit {result.returncode}); credentials were not printed")
    return result.stdout


def main():
    required = ("HOST", "USER", "SSH_KEY", "HOST_FINGERPRINT", "RESOURCE", "PARENT", "STATE")
    for key in required:
        if not os.environ.get("DEPLOY_" + key, "").strip():
            raise ValueError("Missing required configuration: DEPLOY_" + key)
    host, user = os.environ["DEPLOY_HOST"], os.environ["DEPLOY_USER"]
    port = os.environ.get("DEPLOY_PORT", "22")
    fingerprint = os.environ["DEPLOY_HOST_FINGERPRINT"]
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", user) or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid SSH target")
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint):
        raise ValueError("Invalid host fingerprint")
    request = {"operation": os.environ.get("DEPLOY_OPERATION", "preflight"),
               "resource": os.environ["DEPLOY_RESOURCE"], "parent": os.environ["DEPLOY_PARENT"],
               "state": os.environ["DEPLOY_STATE"], "backup_reader_uid": os.environ.get("DEPLOY_BACKUP_READER_UID", ""),
               "backup_reader_image": os.environ.get("DEPLOY_BACKUP_READER_IMAGE", "")}
    root = Path(__file__).resolve().parents[1]
    helper = (root / "server/snapshot_store.py").read_text()
    publisher = (root / "server/direct_store.py").read_text()
    program = "import types,sys\nm=types.ModuleType('snapshot_store')\nexec(" + repr(helper) + ",m.__dict__)\nsys.modules['snapshot_store']=m\n" + publisher
    archive = None
    if request["operation"] == "publish":
        archive = Path(os.environ["DEPLOY_ZIP"])
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != os.environ["DEPLOY_ZIP_SHA256"]:
            raise ValueError("Processed artifact checksum mismatch")
        request.update(archive=uuid.uuid4().hex + ".zip", sha256=digest)
    elif request["operation"] != "preflight":
        raise ValueError("Invalid direct operation")
    with tempfile.TemporaryDirectory(prefix="cfx-direct-ssh-") as temporary:
        directory = Path(temporary)
        key = directory / "identity"
        key.write_text(os.environ["DEPLOY_SSH_KEY"].rstrip() + "\n")
        key.chmod(0o600)
        scanned = run(["ssh-keyscan", "-T", "8", "-p", port, "-t", "ed25519", host]).decode()
        trusted = []
        for line in scanned.splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[1] == "ssh-ed25519":
                actual = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(fields[2])).digest()).decode().rstrip("=")
                if actual == fingerprint:
                    trusted.append(line)
        if not trusted:
            raise ValueError("SSH host fingerprint mismatch")
        known = directory / "known_hosts"
        known.write_text("\n".join(trusted) + "\n")
        options = ["-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(known), "-o", "ConnectTimeout=10"]
        ssh = ["ssh", *options, "-p", port, f"{user}@{host}", "python3 -c " + shlex.quote(program)]

        def invoke(payload):
            result = json.loads(run(ssh, json.dumps(payload).encode()))
            if result.get("error"):
                raise ValueError(result["error"])
            if result.get("resource") != request["resource"]:
                raise ValueError("Publisher response resource mismatch")
            return result

        preflight = invoke({**request, "operation": "preflight"})
        if preflight.get("ready") is not True:
            raise ValueError("Publisher did not confirm readiness")
        sftp = ["sftp", *options, "-P", port, "-b", "-", f"{user}@{host}"]
        probe = directory / "probe"
        probe.write_bytes(b"")
        remote_probe = request["state"].rstrip("/") + "/uploads/" + uuid.uuid4().hex + ".probe"
        try:
            run(sftp, f'put "{probe.as_posix()}" "{remote_probe}"\n'.encode())
        finally:
            try:
                run(sftp, f'rm "{remote_probe}"\n'.encode())
            except RuntimeError:
                pass
        if archive:
            remote = request["state"].rstrip("/") + "/uploads/" + request["archive"]
            local = archive.resolve().as_posix()
            if any(c in local + remote for c in '\\"\r\n\0'):
                raise ValueError("Unsafe transfer path")
            try:
                run(sftp, f'put "{local}" "{remote}"\n'.encode())
                receipt = invoke(request)
                if receipt.get("sha256") != request["sha256"] or not re.fullmatch(r"[0-9]+-[a-f0-9]{12}", receipt.get("deployment", "")):
                    raise ValueError("Invalid deployment receipt")
            finally:
                try:
                    run(sftp, f'rm "{remote}"\n'.encode())
                except RuntimeError:
                    print("Upload cleanup needs attention; check the publication receipt")
        else:
            receipt = preflight
        print(json.dumps(receipt))
        if os.environ.get("GITHUB_OUTPUT") and receipt.get("deployment"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                output.write("deployment=" + receipt["deployment"] + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit("Direct operation failed: " + str(error)) from None
