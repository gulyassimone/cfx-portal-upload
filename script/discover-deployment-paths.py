"""Import confirmed paths from a FiveM monorepo's .gitmodules into the local inventory."""
import argparse
import base64
import configparser
import importlib.util
import json
import pathlib
import re

spec = importlib.util.spec_from_file_location("audit_deployment", pathlib.Path(__file__).with_name("audit-deployment.py"))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--source-repo", required=True)
    parser.add_argument("--apply", action="store_true", help="Update the local config only")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", args.source_repo):
        parser.error("Invalid source repository")
    config, rows = audit.load_inventory(args.config)
    source = audit.github(f"repos/{args.source_repo}/contents/.gitmodules")
    modules = configparser.RawConfigParser()
    modules.read_string(base64.b64decode(source["content"]).decode())
    found = {}
    for section in modules.sections():
        url = modules.get(section, "url", fallback="")
        match = re.fullmatch(r"(?:https://github.com/|git@github.com:)([^/]+)/([^/]+?)(?:\.git)?", url)
        if not match or match[1] != config["owner"]:
            continue
        path = modules.get(section, "path", fallback="")
        parts = path.split("/")
        if len(parts) < 2 or any(p in ("", ".", "..") for p in parts) or "\\" in path:
            raise ValueError("Invalid submodule resource path")
        repo = config["owner"] + "/" + match[2]
        if repo in found:
            raise ValueError("Ambiguous submodule mapping: " + repo)
        found[repo] = ("/".join(parts[:-1]), parts[-1])
    plan = []
    for row in rows:
        if row["repository"] not in found:
            continue
        group, resource = found[row["repository"]]
        if row.get("group") and (row["group"], row["resource"]) != (group, resource):
            raise ValueError("Mapping conflicts with existing config: " + row["repository"])
        if row.get("group"):
            continue
        name = row["repository"].split("/", 1)[1]
        plan.append({"repository": row["repository"], "group": group, "resource": resource})
        config["groups"].setdefault(group, []).append(name)
        config["repositoriesWithoutConfirmedGroup"].remove(name)
        if name != resource:
            config.setdefault("repositoryOverrides", {})[name] = {"resource": resource}
    config["pathEvidence"] = {"repository": args.source_repo, "path": ".gitmodules", "blobSha": source["sha"]}
    print(json.dumps({"newMappings": plan, "unconfirmed": config["repositoriesWithoutConfirmedGroup"]}, indent=2))
    if args.apply:
        path = pathlib.Path(args.config)
        pending = path.with_suffix(path.suffix + ".pending")
        pending.write_text(json.dumps(config, indent=2) + "\n")
        audit.load_inventory(pending)
        pending.replace(path)


if __name__ == "__main__":
    main()
