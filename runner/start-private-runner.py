"""Run one ephemeral, repository-scoped GitHub runner in an isolated container.

Uses gh only to obtain a short-lived JIT registration configuration. The
personal gh token is never copied into the container. No host files or Docker
socket are mounted. The container is removed when its one job completes.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid

IMAGE = "ghcr.io/actions/actions-runner@sha256:c42d2486c3e48af611257202bf1616cceaa916d5b56d5a1c84a5a138d206e84f"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--jobs", type=int, default=1, help="Sequential one-job containers (preflight + publish needs 2)")
    parser.add_argument("--timeout", type=int, default=1800, help="Maximum wait and execution seconds per container")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 20 or not 60 <= args.timeout <= 7200:
        parser.error("jobs must be 1..20 and timeout 60..7200")
    if args.jobs > 1:
        for _ in range(args.jobs):
            subprocess.run([sys.executable, __file__, "--repo", args.repo, "--config", args.config,
                            "--timeout", str(args.timeout), *(["--run"] if args.run else [])], check=True)
        return
    spec = importlib.util.spec_from_file_location(
        "audit_deployment", Path(__file__).parents[1] / "script/audit-deployment.py"
    )
    inventory = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inventory)
    try:
        config, rows = inventory.load_inventory(args.config)
    except ValueError as error:
        parser.error(str(error))
    repo = args.repo if "/" in args.repo else config["owner"] + "/" + args.repo
    allowed = {row["repository"] for row in rows if row.get("group") and row.get("resource")}
    if repo not in allowed or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        parser.error("Repository must have a confirmed inventory mapping")
    registration = {"name": "cfx-private-" + uuid.uuid4().hex[:12], "runner_group_id": 1,
                    "labels": ["self-hosted", "linux", "x64", "cfx-private"], "work_folder": "_work"}
    print(json.dumps({"repository": repo, "image": IMAGE, "runner": registration["name"],
                      "ephemeral": True, "hostMounts": [], "mode": "run" if args.run else "preview"}), flush=True)
    if not args.run:
        return
    metadata = subprocess.run(["gh", "api", "repos/" + repo], capture_output=True, check=True)
    if not json.loads(metadata.stdout)["private"]:
        parser.error("This private-network runner is restricted to private repositories")
    result = subprocess.run(["gh", "api", "--method", "POST", f"repos/{repo}/actions/runners/generate-jitconfig", "--input", "-"],
                            input=json.dumps(registration).encode(), capture_output=True)
    if result.returncode:
        raise SystemExit("Runner registration failed; no credentials were printed")
    registered = json.loads(result.stdout)
    container_name = registration["name"]
    process = None
    try:
        command = ["docker", "run", "--rm", "--interactive", "--name", container_name,
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "--pids-limit", "512", "--memory", "2g", "--cpus", "2",
                   IMAGE, "bash", "-c", 'read -r jit; exec ./run.sh --jitconfig "$jit"']
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(f"Runner registered: {repo}; waiting for one job", flush=True)
        try:
            output, _ = process.communicate(registered["encoded_jit_config"].encode() + b"\n", timeout=args.timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "--force", container_name], capture_output=True)
            process.communicate(timeout=30)
            raise SystemExit("Runner timed out; container and registration removed") from None
        # Emit fixed lifecycle summaries, never raw runner/worker diagnostics.
        seen = set()
        outcome = None
        for line in output.splitlines():
            message = line.decode(errors="replace").strip()
            summary = None
            finished = re.search(r"Job .+ completed with result: (Succeeded|Failed|Canceled)$", message)
            if finished:
                outcome = finished[1]
                summary = "Job completed: " + outcome
            elif "Running job:" in message:
                summary = "Job started"
            elif "Listening for Jobs" in message:
                summary = "Listening for Jobs"
            elif "Connected to GitHub" in message:
                summary = "Connected to GitHub"
            if summary and summary not in seen:
                print(summary, flush=True)
                seen.add(summary)
        if process.returncode:
            raise SystemExit("Ephemeral runner exited with an error")
        if outcome != "Succeeded":
            raise SystemExit("Private workflow job did not succeed; inspect its GitHub result")
    finally:
        subprocess.run(["docker", "rm", "--force", container_name], capture_output=True)
        subprocess.run(["gh", "api", "--method", "DELETE", f"repos/{repo}/actions/runners/{registered['runner']['id']}"], capture_output=True)


if __name__ == "__main__":
    main()
