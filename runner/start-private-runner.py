"""Run one ephemeral, repository-scoped GitHub runner in an isolated container.

Uses gh only to obtain a short-lived JIT registration configuration. The
personal gh token is never copied into the container. No host files or Docker
socket are mounted. The container is removed when its one job completes.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import uuid

IMAGE = "ghcr.io/actions/actions-runner@sha256:c42d2486c3e48af611257202bf1616cceaa916d5b56d5a1c84a5a138d206e84f"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--config", default="config/deployment.local.json")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    repo = args.repo if "/" in args.repo else config["owner"] + "/" + args.repo
    allowed = {config["owner"] + "/" + name for names in config["groups"].values() for name in names}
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
        process.stdin.write(registered["encoded_jit_config"].encode() + b"\n")
        process.stdin.close()
        print(f"Runner registered: {repo}; waiting for one job", flush=True)
        # Forward known lifecycle messages only; never dump diagnostic logs.
        for line in process.stdout:
            text = line.decode(errors="replace").strip()
            if any(marker in text for marker in ["Listening for Jobs", "Running job:", "Job ", "Connected to GitHub"]):
                print(text.encode("ascii", errors="replace").decode(), flush=True)
        if process.wait():
            raise SystemExit("Ephemeral runner exited with an error")
    finally:
        subprocess.run(["docker", "rm", "--force", container_name], capture_output=True)
        subprocess.run(["gh", "api", "--method", "DELETE", f"repos/{repo}/actions/runners/{registered['runner']['id']}"], capture_output=True)


if __name__ == "__main__":
    main()
