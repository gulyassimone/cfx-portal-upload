"""Prepare a root-admin install bundle from an explicit pilot inventory selection.

Does not modify the server. Refuses an implicit bulk allowlist.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

spec = importlib.util.spec_from_file_location("audit_deployment", Path(__file__).parents[1] / "script/audit-deployment.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--repo", action="append", required=True)
    parser.add_argument("--existing-sync", required=True, type=Path)
    parser.add_argument("--output", default=".local/server-install", type=Path)
    args = parser.parse_args()
    config, rows = audit.load_inventory(args.config)
    selected = {name if "/" in name else config["owner"] + "/" + name for name in args.repo}
    matched = [row for row in rows if row["repository"] in selected]
    if len(matched) != len(selected) or any(not row.get("group") for row in matched):
        raise ValueError("Every selected repository must have a confirmed group")
    original = args.existing_sync.read_text(encoding="utf-8")
    anchor = "            (stage / '.complete').touch()"
    if original.count(anchor) != 1 or "cfx-deploy" in original:
        raise ValueError("Existing synchronizer differs; inspect it before applying this integration")
    replacement = "            if old:\n                apply_overlays(stage, store, old)\n" + anchor
    updated = original.replace("import argparse\n", "import argparse\nimport sys\nsys.path.insert(0, '/usr/local/lib/cfx-deploy')\nfrom snapshot_store import apply_overlays\n", 1).replace(anchor, replacement)
    resources = {row["resource"]: row["group"] for row in matched}
    if len(resources) != len(matched):
        raise ValueError("Ambiguous resource name")
    args.output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).parent
    for filename in ["snapshot_store.py", "cfx-resource-publish", "install.sh"]:
        shutil.copyfile(root / filename, args.output / filename)
    (args.output / "fivem-resource-sync").write_text(updated, encoding="utf-8", newline="\n")
    (args.output / "expected-sync.sha256").write_text(hashlib.sha256(args.existing_sync.read_bytes()).hexdigest() + "\n", encoding="utf-8", newline="\n")
    (args.output / "config.json").write_text(json.dumps({
        "store": str(Path(config["server"]["resourceRoot"]).parent).replace("\\", "/"),
        "inbox": "/var/lib/cfx-deploy/inbox", "resources": resources}, indent=2) + "\n", encoding="utf-8", newline="\n")
    (args.output / "uploader.txt").write_text(config["server"]["user"] + "\n", encoding="utf-8", newline="\n")
    print(f"Prepared {len(matched)} resource(s): {args.output}. No server changes applied.")


if __name__ == "__main__":
    main()
