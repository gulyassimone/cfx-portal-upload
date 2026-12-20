"""Preview or apply selected GitHub secret settings from the deployment inventory.

Default: no writes. Applying always requires explicit --repo selections.
Secret values are passed to gh on stdin and are never included in the plan.
"""

import argparse
import getpass
import importlib.util
import json
import pathlib
import subprocess

spec = importlib.util.spec_from_file_location("audit_deployment", pathlib.Path(__file__).with_name("audit-deployment.py"))
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)


def build_plan(config, rows, selected, names):
    known = {row["repository"]: row for row in rows}
    wanted = {name if "/" in name else config["owner"] + "/" + name for name in selected}
    unknown = wanted - known.keys()
    if unknown:
        raise ValueError("Repository not in inventory: " + ", ".join(sorted(unknown)))
    plan = []
    server = config["server"]
    for repo in sorted(wanted or known.keys()):
        row = known[repo]
        public = {"SERVER_HOST": server["host"], "SERVER_USER": server["user"]}
        if server.get("hostFingerprint"):
            public["SSH_HOST_FINGERPRINT"] = server["hostFingerprint"]
        if row["configuredParentPath"]:
            public["DEPLOY_PATH"] = row["configuredParentPath"]
        operations = []
        for name in names:
            if name == "DEPLOY_PATH" and name not in public:
                raise ValueError(f"Unconfirmed group for {repo}; select other secrets explicitly")
            if name == "SSH_HOST_FINGERPRINT" and name not in public:
                raise ValueError("Verified server.hostFingerprint is required")
            operations.append({"name": name, "value": public.get(name, "<supplied privately at apply time>")})
        plan.append({"repository": repo, "resource": row.get("resource"), "operations": operations})
    return plan


def apply_plan(plan, private_values):
    for row in plan:
        for operation in row["operations"]:
            name = operation["name"]
            value = private_values.get(name, operation["value"])
            result = subprocess.run(["gh", "secret", "set", name, "--repo", row["repository"]],
                                    input=value, text=True, capture_output=True, timeout=90)
            if result.returncode:
                raise RuntimeError(f"Secret update failed: {row['repository']}/{name}; completed operations were not reverted")
            print(f"Updated {row['repository']}/{name}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--repo", action="append", default=[])
    parser.add_argument("--secrets", nargs="+", default=["SERVER_HOST", "SERVER_USER"],
                        choices=["SERVER_HOST", "SERVER_USER", "DEPLOY_PATH", "SSH_KEY", "FORUM_COOKIE", "SSH_HOST_FINGERPRINT"])
    parser.add_argument("--ssh-key-file", type=pathlib.Path)
    parser.add_argument("--cookie-file", type=pathlib.Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config, rows = inventory.load_inventory(args.config)
    if args.apply and not args.repo:
        parser.error("--apply requires at least one explicit --repo; no implicit bulk updates")
    plan = build_plan(config, rows, args.repo, args.secrets)
    print(json.dumps({"mode": "apply" if args.apply else "preview", "repositories": plan}, indent=2))
    if not args.apply:
        return
    private = {}
    if "SSH_KEY" in args.secrets:
        if not args.ssh_key_file:
            parser.error("--ssh-key-file is required when applying SSH_KEY")
        private["SSH_KEY"] = args.ssh_key_file.read_text()
        if "PRIVATE KEY-----" not in private["SSH_KEY"]:
            parser.error("SSH key file is not a private key")
    if "FORUM_COOKIE" in args.secrets:
        private["FORUM_COOKIE"] = (args.cookie_file.read_text().strip() if args.cookie_file
                                   else getpass.getpass("CFX forum cookie: "))
        if not private["FORUM_COOKIE"]:
            parser.error("Cookie must not be empty")
    apply_plan(plan, private)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
