"""Read-only GitHub audit driven by a local deployment inventory.

No secret values are fetched or written. No workflow is changed or dispatched.
GitHub CLI authentication is required. Only the Python standard library is used.
"""

import argparse
import base64
import concurrent.futures
import json
import pathlib
import re
import subprocess
from datetime import datetime, timezone


def load_inventory(filename):
    config = json.loads(pathlib.Path(filename).read_text(encoding="utf-8-sig"))
    owner = config["owner"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", owner):
        raise ValueError("Invalid GitHub owner")
    server = config["server"]
    root = server["resourceRoot"].rstrip("/")
    if not root.startswith("/") or ".." in root.split("/"):
        raise ValueError("resourceRoot must be an absolute path without traversal")
    rows = []
    for group, names in config["groups"].items():
        if not group or any(part in ("", ".", "..") for part in group.split("/")) or "\\" in group:
            raise ValueError("Invalid resource group")
        rows.extend({"repository": f"{owner}/{name}", "resource": name,
                     "group": group,
                     "configuredParentPath": f"{root}/{group}"} for name in names)
    rows.extend({"repository": f"{owner}/{name}", "resource": None,
                 "configuredParentPath": None}
                for name in config.get("repositoriesWithoutConfirmedGroup", []))
    seen = set()
    for row in rows:
        override = config.get("repositoryOverrides", {}).get(row["repository"].split("/", 1)[1], {})
        if override.get("resource"):
            row["resource"] = override["resource"]
        if override.get("group"):
            group = override["group"]
            if any(part in ("", ".", "..") for part in group.split("/")) or "\\" in group:
                raise ValueError("Invalid override group")
            row["group"] = group
            row["configuredParentPath"] = f"{root}/{group}"
        repo = row["repository"]
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Invalid repository name")
        if repo.lower() in seen:
            raise ValueError(f"Duplicate repository: {repo}")
        seen.add(repo.lower())
        if row.get("resource") and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", row["resource"]) or ".." in row["resource"]):
            raise ValueError("Invalid resource name")
    return config, rows


def github(endpoint):
    result = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True, timeout=90)
    if result.returncode:
        # Do not echo arbitrary CLI output, which could contain credentials.
        raise RuntimeError(f"GitHub read failed for {endpoint}")
    return json.loads(result.stdout)


def audit(row):
    result = dict(row)
    repo = row["repository"]
    result["errors"] = []
    try:
        secrets = github(f"repos/{repo}/actions/secrets?per_page=100")
        result["secrets"] = {s["name"]: s["updated_at"] for s in secrets["secrets"]}
        result["missingRepositorySecrets"] = sorted(
            {"FORUM_COOKIE", "SERVER_HOST", "SERVER_USER", "DEPLOY_PATH", "SSH_KEY"}
            - result["secrets"].keys())
    except Exception as error:
        result["errors"].append(str(error))
    try:
        entries = github(f"repos/{repo}/contents/.github/workflows")
        result["releaseWorkflows"] = []
        for entry in entries:
            if entry["type"] != "file" or not re.search(r"(release|deploy).*\.ya?ml$", entry["name"], re.I):
                continue
            data = github(f"repos/{repo}/contents/{entry['path']}")
            content = base64.b64decode(data["content"]).decode("utf-8")
            if "cfx-portal-upload/" not in content:
                continue
            # Report textual evidence, not a YAML evaluation. Expressions and
            # job-level scope need human review before deployment is enabled.
            evidence = [line.strip() for line in content.splitlines()
                        if re.match(r"\s*(uses|deploy|deploy-enabled|deploy-branch|runners|resource-name|ssh-port):", line)]
            result["releaseWorkflows"].append({
                "path": entry["path"], "blobSha": data["sha"],
                "evidence": evidence,
                "referencesDeploySecrets": {name: f"secrets.{name}" in content
                    for name in ["FORUM_COOKIE", "SERVER_HOST", "SERVER_USER", "DEPLOY_PATH", "SSH_KEY"]},
                "hasSecretsInherit": bool(re.search(r"(?m)^\s*secrets:\s*inherit\s*$", content)),
            })
        runs = github(f"repos/{repo}/actions/runs?per_page=30")["workflow_runs"]
        matching = [run for run in runs if run["path"] in
                    {w["path"] for w in result["releaseWorkflows"]}]
        result["latestRelease"] = ({key: matching[0].get(key) for key in
                                  ["id", "path", "status", "conclusion", "created_at", "head_sha", "html_url"]}
                                  if matching else None)
    except Exception as error:
        result["errors"].append(str(error))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--output", default=".local/deployment-audit.json")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    _, rows = load_inventory(args.config)
    print(f"Inventory valid: {len(rows)} repositories; {sum(r['configuredParentPath'] is not None for r in rows)} mapped paths.")
    if args.validate_only:
        return
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for result in pool.map(audit, rows):
            results.append(result)
            print(f"{result['repository']}: {'read error' if result['errors'] else 'checked'}", flush=True)
    report = {"checkedAt": datetime.now(timezone.utc).isoformat(),
              "secretValuesVerified": False, "repositories": results}
    output = pathlib.Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Report: {output}")
    if any(row["errors"] for row in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
