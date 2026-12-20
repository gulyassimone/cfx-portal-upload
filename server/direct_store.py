"""Verified directory replacement for writable, non-snapshot resource trees."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

from snapshot_store import name, unpack


def absolute(value):
    path = Path(value)
    if not value or not path.is_absolute() or any(p in (".", "..") for p in value.split("/")[1:]) or any(c in value for c in '\\"\r\n\0'):
        raise ValueError("An absolute, normalized directory is required")
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError("Symlink/snapshot destinations are not supported by direct deployment")
    return path


def hashes(root):
    result = {}
    for item in root.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("Links and special files are not allowed in a deployed tree")
        if item.is_file():
            result[item.relative_to(root).as_posix()] = hashlib.sha256(item.read_bytes()).hexdigest()
    return result


def save(path, data):
    pending = path.with_suffix(".pending")
    with pending.open("w") as output:
        json.dump(data, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    os.replace(pending, path)


def access(path, uid, *, runtime=False, gid=None):
    if runtime:
        for item in (path, *path.rglob("*")):
            os.chown(item, -1, gid)
            item.chmod(0o2770 if item.is_dir() else 0o660)
            if uid:
                subprocess.run(["setfacl", "-m", f"u:{uid}:r-x" if item.is_dir() else f"u:{uid}:r--", str(item)], check=True, capture_output=True)
                if item.is_dir():
                    subprocess.run(["setfacl", "-m", f"d:u::rwx,d:u:{uid}:r-x,d:g::rwx,d:m::rwx,d:o::---", str(item)], check=True, capture_output=True)
    elif uid:
        subprocess.run(["setfacl", "-m", f"u:{uid}:r-x", str(path)], check=True, capture_output=True)


def recover(target, state, resource):
    pending = state / "pending.json"
    if pending.is_symlink():
        raise ValueError("Unsafe deployment journal")
    if not pending.exists():
        return
    entry = json.loads(pending.read_text())
    if entry["target"] != str(target) or entry["resource"] != resource or not re.fullmatch(r"[0-9]+-[a-f0-9]{12}", entry["deployment"]):
        raise ValueError("Interrupted deployment belongs to another resource; recover it first")
    stage = state / "staging" / entry["deployment"]
    backup = state / "backups" / entry["deployment"]
    if target.is_symlink() or stage.is_symlink() or backup.is_symlink():
        raise ValueError("Unsafe interrupted deployment")
    if not target.exists():
        if backup.exists():
            backup.rename(target)
        if stage.exists():
            shutil.rmtree(stage)
    elif stage.exists() and not backup.exists():
        shutil.rmtree(stage)
    elif not stage.exists() and hashes(target) == entry["files"]:
        save(state / "receipts" / (entry["deployment"] + ".json"), entry)
        save(state / "active" / (resource + ".json"), entry)
    else:
        raise ValueError("Interrupted deployment requires operator review; files were preserved")
    pending.unlink()


def execute(request):
    resource = name(request["resource"])
    parent = absolute(request["parent"])
    state = absolute(request["state"])
    target = parent / resource
    uid = request.get("backup_reader_uid", "")
    if uid and (not str(uid).isdigit() or int(uid) < 1):
        raise ValueError("Invalid backup reader UID")
    if request["operation"] not in ("preflight", "publish"):
        raise ValueError("Unsupported operation")
    if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        raise ValueError("Resource parent is not writable")
    if state == parent or state in parent.parents or parent in state.parents or "resources" in state.parts:
        raise ValueError("Staging/backups must be outside the resource tree")
    if not state.parent.is_dir() or state.is_symlink() or target.is_symlink() or target.exists() and not target.is_dir():
        raise ValueError("Invalid state or resource directory")
    state.mkdir(mode=0o700, exist_ok=True)
    if state.stat().st_dev != parent.stat().st_dev:
        raise ValueError("State and resource directory must be on the same filesystem")
    access(state, uid)
    for directory in ("uploads", "staging", "backups", "receipts", "active"):
        path = state / directory
        if path.is_symlink():
            raise ValueError("Unsafe state directory")
        path.mkdir(mode=0o700, exist_ok=True)
        access(path, uid)
    lock = state / ".lock"
    if lock.is_symlink():
        raise ValueError("Unsafe deployment lock")
    with lock.open("a") as descriptor:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        recover(target, state, resource)
        active = state / "active" / (resource + ".json")
        if active.is_symlink():
            raise ValueError("Unsafe deployment receipt")
        if active.exists() and (not target.is_dir() or hashes(target) != json.loads(active.read_text())["files"]):
            raise ValueError("Deployed resource has local changes; preserve/review them before replacement")
        if (target / ".git").exists():
            result = subprocess.run(["git", "-c", "safe.directory=" + str(target), "-C", str(target), "status", "--porcelain"], capture_output=True, check=True)
            if result.stdout.strip():
                raise ValueError("Resource checkout has local changes; deployment stopped")
        if request["operation"] == "preflight":
            # Verify actual create/remove permissions, not just mode bits.
            probe = parent / (".cfx-write-probe-" + uuid.uuid4().hex)
            probe.mkdir()
            probe.rmdir()
            return {"ready": True, "resource": resource}
        filename = request["archive"]
        if not re.fullmatch(r"[a-f0-9]{32}\.zip", filename) or not re.fullmatch(r"[a-f0-9]{64}", request["sha256"]):
            raise ValueError("Invalid archive identity")
        archive = state / "uploads" / filename
        if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > 256 * 1024 * 1024:
            raise ValueError("Invalid upload")
        data = archive.read_bytes()
        if hashlib.sha256(data).hexdigest() != request["sha256"]:
            raise ValueError("Processed archive checksum mismatch")
        identifier = str(time.time_ns()) + "-" + uuid.uuid4().hex[:12]
        container = state / "staging" / ("unpack-" + identifier)
        container.mkdir(mode=0o700)
        stage = state / "staging" / identifier
        backup = state / "backups" / identifier
        try:
            unpack(data, resource, container).rename(stage)
            access(stage, uid, runtime=True, gid=parent.stat().st_gid)
            expected = hashes(stage)
            image = request.get("backup_reader_image", "")
            if uid and image:
                if not re.fullmatch(r"[A-Za-z0-9_./:@-]+", image):
                    raise ValueError("Invalid backup reader image")
                check = "import json,sys; from pathlib import Path; [Path('/source',p).open('rb').read(1) for p in json.load(sys.stdin)]"
                subprocess.run(["docker", "run", "--rm", "--interactive", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", str(uid), "--mount", f"type=bind,src={stage},dst=/source,readonly", "--entrypoint", "python3", image, "-c", check], input=json.dumps(list(expected)).encode(), check=True, capture_output=True)
            entry = {"resource": resource, "target": str(target), "deployment": identifier,
                     "sha256": request["sha256"], "files": expected, "previous_existed": target.exists()}
            save(state / "pending.json", entry)
            try:
                if target.exists():
                    target.rename(backup)
                stage.rename(target)
                if hashes(target) != expected:
                    raise ValueError("Installed files failed verification")
            except BaseException:
                if target.exists() and (backup.exists() or not entry["previous_existed"]):
                    target.rename(state / "staging" / ("failed-" + identifier))
                if not target.exists() and backup.exists():
                    backup.rename(target)
                (state / "pending.json").unlink(missing_ok=True)
                raise
            save(state / "receipts" / (identifier + ".json"), entry)
            save(active, entry)
            (state / "pending.json").unlink()
            return {"resource": resource, "deployment": identifier, "sha256": request["sha256"],
                    "operation": "publish", "restartRequired": True, "status": "files_deployed_pending_restart"}
        finally:
            shutil.rmtree(container)
            if stage.exists() and not (state / "pending.json").exists():
                shutil.rmtree(stage)


if __name__ == "__main__":
    try:
        print(json.dumps(execute(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({"error": str(error)}))
