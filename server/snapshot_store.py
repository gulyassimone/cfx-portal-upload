"""Atomic resource overlays for the existing versioned FiveM snapshot store.

Published files are never modified. The existing sync and this publisher share
.sync-lock. Sync must call apply_overlays after validating its source transfer.
"""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import time
import zipfile
from contextlib import contextmanager

STATE = ".cfx-overlays.json"


def relative(value):
    if not isinstance(value, str) or not value or value.startswith("/") or "\\" in value:
        raise ValueError("Invalid relative path")
    if any(p in ("", ".", "..") for p in value.split("/")) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Invalid relative path")
    return value


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value) or ".." in value:
        raise ValueError("Invalid resource name")
    return value


@contextmanager
def locked(store):
    with (store / ".sync-lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def current_release(store):
    current = store / "current"
    if not current.is_symlink():
        raise ValueError("The existing current release symlink is required")
    release = current.resolve(strict=True)
    if release.parent != (store / "releases").resolve() or not release.name.isdigit() or not (release / ".complete").is_file():
        raise ValueError("Invalid complete release pointer")
    return release


def preflight(config, resource):
    resource = name(resource)
    if resource not in config["resources"]:
        raise ValueError("Resource is not allowed")
    group = relative(config["resources"][resource])
    store = Path(config["store"]).resolve(strict=True)
    release = current_release(store)
    for path in (store, store / "releases", store / "overlays"):
        if path.is_symlink() or not path.is_dir() or not os.access(path, os.W_OK | os.X_OK, effective_ids=True):
            raise ValueError("Publisher directory permissions are not ready")
    lock = store / ".sync-lock"
    if lock.is_symlink() or not lock.is_file() or not os.access(lock, os.W_OK, effective_ids=True):
        raise ValueError("Shared synchronizer lock is not writable")
    inbox = Path(config["inbox"])
    if inbox.is_symlink() or not inbox.is_dir() or not os.access(inbox, os.R_OK | os.X_OK, effective_ids=True):
        raise ValueError("Publisher cannot read the upload inbox")
    destination = release / group / resource
    for parent in (destination, *destination.parents):
        if parent == release:
            break
        if parent.is_symlink() or parent.exists() and not parent.is_dir():
            raise ValueError("Unsafe configured destination")
    return {"ready": True, "resource": resource, "group": group}

def checked_tree(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Overlay root must be a regular directory")
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Overlay trees must contain only regular files and directories")


def state(release):
    path = release / STATE
    if not path.exists():
        return {}
    if path.is_symlink():
        raise ValueError("Overlay state must not be a symlink")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Invalid overlay state")
    return value


def write_state(stage, value):
    path = stage / STATE
    path.unlink(missing_ok=True)  # stage may hardlink the previous metadata
    path.write_text(json.dumps(value, sort_keys=True) + "\n")
    path.chmod(0o644)


def replace_tree(stage, destination, source):
    relative(destination)
    target = stage / destination
    for parent in [target, *target.parents]:
        if parent == stage:
            break
        if parent.is_symlink():
            raise ValueError("Symlink in resource destination")
    if target.exists():
        if not target.is_dir():
            raise ValueError("Resource destination is not a directory")
        shutil.rmtree(target)
    if source is not None:
        checked_tree(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target, copy_function=os.link)


def apply_overlays(stage, store, old):
    """Called by the base snapshot synchronizer before publication, under its lock."""
    overlays = state(old)
    for resource, entry in overlays.items():
        name(resource)
        group = relative(entry["group"])
        identifier = entry["id"]
        if not isinstance(identifier, str) or not identifier.isdigit():
            raise ValueError("Invalid overlay identifier")
        source = store / "overlays" / identifier / "resource"
        if "deleted" in entry and type(entry["deleted"]) is not bool:
            raise ValueError("Invalid deletion marker")
        if entry.get("deleted", False):
            if source.exists() or source.is_symlink():
                raise ValueError("Deleted overlay unexpectedly contains a resource")
            replace_tree(stage, f"{group}/{resource}", None)
            continue
        if source.is_symlink() or not source.is_dir():
            raise ValueError("Missing immutable overlay")
        replace_tree(stage, f"{group}/{resource}", source)
    write_state(stage, overlays)


def unpack(data, resource, dest, max_bytes=1024 * 1024 * 1024):
    seen = set()
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 50000:
            raise ValueError("Too many archive entries")
        for item in entries:
            value = item.filename.rstrip("/")
            relative(value)
            parts = PurePosixPath(value).parts
            if parts[0] != resource:
                raise ValueError("Archive root does not match the configured resource")
            canonical = value.casefold()
            if canonical in seen:
                raise ValueError("Duplicate archive entry")
            seen.add(canonical)
            mode = item.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or (kind == stat.S_IFDIR) != item.is_dir() and kind:
                raise ValueError("Archive links and special files are rejected")
            total += item.file_size
            if total > max_bytes or item.flag_bits & 1:
                raise ValueError("Oversized or password-encrypted ZIP")
            path = dest.joinpath(*parts)
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, path.open("xb") as output:
                    shutil.copyfileobj(source, output)
                path.chmod(0o644)
    root = dest / resource
    if not (root / "fxmanifest.lua").is_file():
        raise ValueError("Archive requires a resource-root fxmanifest.lua")
    return root


def live_copy(source, target, *, seed=False):
    """Materialize internal file links (npm .bin), never traverse directory links."""
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Invalid live group")
    def copy(src, dst):
        path = Path(src)
        if path.is_symlink():
            path = path.resolve(strict=True)
            if not path.is_relative_to(source):
                raise ValueError("Link outside resource")
        if not path.is_file():
            raise ValueError("Expected regular resource file")
        (shutil.copy2 if seed else os.link)(path, dst)

    def validate(folder, entries):
        for item in entries:
            path = Path(folder) / item
            if path.is_symlink() and path.is_dir():
                raise ValueError("Directory links are not allowed")
        return []

    shutil.copytree(source, target, copy_function=copy, ignore=validate)


def initialize_live(store, seed):
    with locked(store), tempfile.TemporaryDirectory(dir=store) as tmp:
        live = store / "live"
        if live.exists() or live.is_symlink():
            raise ValueError("Never replace the mounted root")
        stage = Path(tmp) / "tree"
        stage.mkdir(mode=0o755)
        release = current_release(store)
        for group in release.iterdir():
            if group.name.startswith("["):
                live_copy(group, stage / group.name)
        for group in seed.iterdir():
            if group.name.startswith("[") and not (stage / group.name).exists():
                live_copy(group, stage / group.name, seed=True)
        (stage / "ElectronAC").mkdir()
        os.link(release / ".complete", stage / ".complete")
        stage.rename(live)


def exchange(a, b):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    # Linux renameat2(AT_FDCWD, ..., AT_FDCWD, ..., RENAME_EXCHANGE)
    if libc.renameat2(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def live_path(store, key):
    path = store / "live"
    if key != ".complete" and not relative(key).startswith("["):
        raise ValueError("Unexpected live destination")
    for part in key.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError("Link in live path")
    return path


def swap_slot(target, slot):
    if target.exists() and slot.exists():
        exchange(target, slot)
    elif slot.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        slot.rename(target)
    elif target.exists():
        target.rename(slot)


def recover_live(store):
    """Under both locks, undo interrupted swaps unless current already committed."""
    journal = store / ".live-swap"
    if journal.is_symlink():
        raise ValueError("Invalid live journal")
    if not journal.exists():
        return
    plan = json.loads((journal / "plan").read_text())
    if current_release(store).name != plan["release"]:
        for index, (key, before) in reversed(list(enumerate(plan["paths"]))):
            target = live_path(store, key)
            if (target.stat().st_ino if target.exists() else None) != before:
                swap_slot(target, journal / str(index))
    garbage = store / (".live-retired-" + str(time.time_ns()))
    journal.rename(garbage)
    shutil.rmtree(garbage, ignore_errors=True)


def activate(store, release, paths):
    """The synchronizer and publisher hold .sync-lock and the directory lock."""
    live = store / "live"
    pending = store / ".cfx-next"
    pending.unlink(missing_ok=True)
    pending.symlink_to(release.relative_to(store))
    if live.is_symlink():
        raise ValueError("Cannot publish to a linked root")
    if not live.exists():
        os.replace(pending, store / "current")
        return
    recover_live(store)
    if not (live / ".complete").samefile(current_release(store) / ".complete"):
        raise ValueError("Live volume is out of sync")
    journal = store / ".live-swap"
    entries = []
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        stage = Path(tmp) / "swap"
        stage.mkdir()
        for key in [*paths, ".complete"]:
            target = live_path(store, key)
            slot = stage / str(len(entries))
            source = release / key
            if key == ".complete":
                os.link(source, slot)
            elif source.exists():
                live_copy(source, slot)
            entries.append((key, target.stat().st_ino if target.exists() else None))
        (stage / "plan").write_text(json.dumps(dict(release=release.name, paths=entries)))
        stage.rename(journal)
    try:
        for index, (key, _) in enumerate(entries):
            swap_slot(live_path(store, key), journal / str(index))
        os.replace(pending, store / "current")
    except BaseException:
        recover_live(store)
        raise
    # A committed release must never lose its overlay because cleanup failed.
    try:
        recover_live(store)
    except OSError:
        pass


def switch(store, stage, identifier, key):
    (stage / ".complete").unlink(missing_ok=True)
    (stage / ".complete").touch(mode=0o644)
    release = store / "releases" / identifier
    stage.rename(release)
    descriptor = os.open(store, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        activate(store, release, [key])
    finally:
        os.close(descriptor)


def removal_target(config, resource, release):
    """Resolve one allowlisted target without following resource-path symlinks."""
    name(resource)
    if resource not in config["resources"]:
        raise ValueError("Resource is not allowed by the server configuration")
    group = relative(config["resources"][resource])
    target = release / group / resource
    for parent in [target, *target.parents]:
        if parent == release:
            break
        if parent.is_symlink():
            raise ValueError("Symlink in resource destination")
    if target.exists():
        checked_tree(target)
    return group, target


def plan_removal(config, resource):
    """Read the current removal target; never create a lock, backup, or snapshot."""
    store = Path(config["store"]).resolve(strict=True)
    release = current_release(store)
    group, target = removal_target(config, resource, release)
    return {"resource": resource, "path": f"{group}/{resource}",
            "release": release.name, "exists": target.exists(), "operation": "remove-preview"}


def remove_resource(config, resource, *, expected_release, confirmation):
    """Operator-only removal with exact confirmation and a locked snapshot precondition."""
    if confirmation != resource:
        raise ValueError("Confirm the exact resource name")
    if not isinstance(expected_release, str) or not expected_release.isdigit():
        raise ValueError("Expected the release identifier from a fresh preview")
    return _change(config, {"operation": "remove", "resource": resource,
                            "expectedRelease": expected_release})


def check_imports(tree, release, resources):
    manifest = (tree / "fxmanifest.lua").read_text(encoding="utf-8-sig")
    # Only literal imports of managed resources have a known deployment path.
    for line in manifest.splitlines():
        if line.lstrip().startswith("--"):
            continue
        for provider, file in re.findall(r"""['"]@([\w.-]+)/([^'"]+\.lua)['"]""", line):
            if provider not in resources or "*" in file:
                continue
            root = release / relative(resources[provider]) / name(provider)
            target = root / relative(file)
            if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"Missing resource import @{provider}/{file}")


def publish(config, request):
    """Restricted entry point; remote deletion needs a separate server allowlist."""
    if request.get("operation") in ("remove-preview", "remove"):
        resource = name(request.get("resource"))
        allowed = config.get("removableResources", [])
        if not isinstance(allowed, list) or resource not in allowed:
            raise ValueError("Remote resource removal is not enabled")
        if request["operation"] == "remove-preview":
            return plan_removal(config, resource)
        return remove_resource(config, resource, expected_release=request.get("expectedRelease"),
                               confirmation=request.get("confirmation"))
    if request.get("operation") not in ("publish", "rollback"):
        raise ValueError("Unsupported operation")
    return _change(config, request)


def _change(config, request):
    """Publish, restore, or remove one resource without changing unrelated resources."""
    resource = name(request["resource"])
    if resource not in config["resources"]:
        raise ValueError("Resource is not allowed by the server configuration")
    group = relative(config["resources"][resource])
    store = Path(config["store"]).resolve(strict=True)
    operation = request.get("operation")
    if operation not in ("publish", "rollback", "remove"):
        raise ValueError("Unsupported operation")
    data = None
    if operation == "publish":
        archive = request["archive"]
        if not re.fullmatch(r"[a-f0-9]{32}\.zip", archive):
            raise ValueError("Invalid upload filename")
        digest = request["sha256"]
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid archive digest")
        directory = os.open(config["inbox"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > config.get("maxArchiveBytes", 256 * 1024 * 1024):
                    raise ValueError("Invalid upload file")
                data = source.read(config.get("maxArchiveBytes", 256 * 1024 * 1024) + 1)
        finally:
            os.close(directory)
        if len(data) > config.get("maxArchiveBytes", 256 * 1024 * 1024) or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Upload integrity check failed")
    with locked(store):
        old = current_release(store)
        if operation == "remove":
            if request["expectedRelease"] != old.name:
                raise ValueError("Active release changed; preview the removal again")
            _, target = removal_target(config, resource, old)
            if not target.exists():
                raise ValueError("Resource is already absent; nothing was removed")
        overlays = state(old)
        identifier = str(time.time_ns())
        overlay = store / "overlays" / identifier
        overlay.mkdir(parents=True)
        try:
            previous = old / group / resource
            if previous.exists():
                checked_tree(previous)
                shutil.copytree(previous, overlay / "previous", copy_function=os.link)
            prior_entry = overlays.get(resource)
            receipt = {"resource": resource, "group": group, "previousEntry": prior_entry,
                       "previousExisted": previous.exists(), "previousRelease": old.name,
                       "operation": operation, "sha256": request.get("sha256")}
            if operation == "publish":
                with tempfile.TemporaryDirectory(dir=overlay) as temporary:
                    tree = unpack(data, resource, Path(temporary), config.get("maxExpandedBytes", 1024 * 1024 * 1024))
                    check_imports(tree, old, config["resources"])
                    tree.rename(overlay / "resource")
            elif operation == "rollback":
                expected = request.get("deployment")
                if not prior_entry or expected != prior_entry["id"] or not isinstance(expected, str) or not expected.isdigit():
                    raise ValueError("Rollback target is no longer the active resource deployment")
                backup = store / "overlays" / expected
                prior = json.loads((backup / "receipt.json").read_text())
                if prior["resource"] != resource or prior["group"] != group:
                    raise ValueError("Rollback identity mismatch")
                if prior["previousExisted"]:
                    checked_tree(backup / "previous")
                    shutil.copytree(backup / "previous", overlay / "resource", copy_function=os.link)
            (overlay / "receipt.json").write_text(json.dumps(receipt) + "\n")
            entry = {"id": identifier, "group": group}
            if (overlay / "resource").exists():
                overlays[resource] = entry
            elif operation == "remove" or (
                    operation == "rollback" and (prior.get("previousEntry") or {}).get("deleted") is True):
                overlays[resource] = {**entry, "deleted": True}
            else:
                overlays.pop(resource, None)
            with tempfile.TemporaryDirectory(dir=store, prefix=".cfx-stage-") as temporary:
                stage = Path(temporary) / "release"
                shutil.copytree(old, stage, copy_function=os.link, symlinks=True)
                replace_tree(stage, f"{group}/{resource}", overlay / "resource" if (overlay / "resource").exists() else None)
                write_state(stage, overlays)
                switch(store, stage, identifier, f"{group}/{resource}")
            return {"deployment": identifier, "previousRelease": old.name, "resource": resource,
                    "operation": operation, "restartRequired": True}
        except Exception:
            shutil.rmtree(overlay)
            raise
