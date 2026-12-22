import unittest
from pathlib import Path
import yaml


class PlainRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        flow = Path(__file__).resolve().parents[1] / ".github/workflows/resource-release.yml"
        cls.workflow = yaml.load(flow.read_text(), Loader=yaml.BaseLoader)
        cls.jobs = cls.workflow["jobs"]

    def test_existing_callers_still_use_portal(self):
        inputs = self.workflow["on"]["workflow_call"]["inputs"]
        self.assertIn("plain-snapshot", inputs)
        self.assertEqual(inputs["plain-snapshot"]["default"], "false")
        self.assertIn("!inputs['plain-snapshot']", self.jobs["cfx"]["if"])

    def test_plain_upload_requires_explicit_deploy_and_preflight(self):
        self.assertIn("plain-publish", self.jobs)
        job = self.jobs["plain-publish"]
        self.assertEqual(job["needs"], ["package", "snapshot-preflight"])
        for gate in ("inputs['plain-snapshot']", "inputs.deploy", "inputs['snapshot-deploy']",
                     "!inputs['deploy-enabled']", "github.ref_type == 'branch'",
                     "github.ref_name == inputs['deploy-branch']", "github.event_name == 'workflow_dispatch'"):
            self.assertIn(gate, job["if"])
        self.assertIn("inputs['plain-snapshot']", self.jobs["snapshot-preflight"]["if"])
        self.assertNotIn("FORUM_COOKIE", str(job))

    def test_exact_package_verified_before_publish(self):
        self.assertIn("plain-publish", self.jobs)
        fetch, inspect, publish = self.jobs["plain-publish"]["steps"]
        self.assertEqual(fetch["with"]["name"], "${{ needs.package.outputs.artifact-name }}")
        self.assertEqual(inspect["with"]["operation"], "inspect")
        self.assertEqual(publish["uses"], "$/snapshot")
        self.assertEqual(publish["with"]["operation"], "publish")
        self.assertEqual(publish["with"]["zip-path"], inspect["with"]["zip-path"])
        for value in (publish["with"]["sha256"], inspect["with"]["expected-sha256"]):
            self.assertEqual(value, "${{ needs.package.outputs.sha256 }}")

    def test_normalize_only_legacy_versions_in_packaging_checkout(self):
        import subprocess
        import tempfile
        steps = self.jobs['package']['steps']
        normalize = next((s for s in steps if s.get('name') == 'Normalize legacy manifest version for packaging'), None)
        self.assertIsNotNone(normalize)
        self.assertEqual(normalize['if'], "inputs['legacy-version']")
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp, 'fxmanifest.lua')
            manifest.write_text("version '1.1'\nlegacyversion '1.0'\n")
            subprocess.run(['bash','-ec',normalize['run']], cwd=tmp,check=True)
            self.assertEqual(manifest.read_text(), "version '1.1.0'\nlegacyversion '1.0'\n")

    def test_snapshot_uses_configured_relay_without_upload_ssh_access(self):
        for job in ("snapshot-preflight", "snapshot-publish", "plain-publish"):
            self.assertIn("vars.CFX_SSH_PORT", self.jobs[job]["steps"][-1]["with"]["port"])
        for step in self.jobs["cfx"]["steps"]:
            for key, value in step.get("with", {}).items():
                if key in ("ssh_host", "ssh_user", "ssh_key", "deploy_path"):
                    self.assertIn("inputs.deploy && !inputs.snapshot-deploy &&", value)
            if "SSH_KEY" in step.get("env", {}):
                self.assertIn("!inputs.snapshot-deploy", step["if"])

    def test_snapshot_cannot_skip_preflight_or_fall_back_to_plain(self):
        self.assertIn("!inputs.deploy && needs.snapshot-preflight.result == 'skipped'", self.jobs["cfx"]["if"])
        self.assertIn("DEPLOY", self.jobs["package"]["steps"][2]["env"])

    def test_only_snapshot_jobs_can_publish(self):
        job = self.jobs["cfx"]
        self.assertNotIn("secrets.SSH_KEY", str(job))
        upload = next(step for step in job["steps"] if step.get("id") == "upload")
        self.assertEqual(upload["with"]["deploy"], "false")
        self.assertNotIn("deploy_path", upload["with"])

    def test_reject_unapproved_publish_requests(self):
        import subprocess
        step = next(s for s in self.jobs["package"]["steps"] if s.get("id") == "packaging-inputs")
        for override in ({"APPROVED": "false"}, {"PORTAL": "false"}, {"SNAPSHOT": "false"},
                         {"EVENT": "push"}, {"REF": "refs/tags/main"}, {"PORT": ""}):
            env = dict(DEPLOY="true", APPROVED="true", PLAIN="false", PORTAL="true", SNAPSHOT="true",
                       EVENT="workflow_dispatch", REF="refs/heads/main", BRANCH="main", PORT="2222",
                       PACKAGE_MODE="runtime", GITHUB_OUTPUT="/dev/null")
            def run():
                return subprocess.run(["bash", "-ec", step["run"]], env=env, capture_output=True).returncode
            self.assertEqual(run(), 0)
            env.update(override)
            self.assertNotEqual(run(), 0, override)

    def test_release_uses_only_complete_cached_node(self):
        import subprocess
        import tempfile
        steps = self.jobs["package"]["steps"]
        node = next(s for s in steps if s.get("id") == "cached-node")
        self.assertFalse(any("actions/setup-node" in s.get("uses", "") for s in steps))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "node/22.15.0")
            binary = root / "x64/bin/node"
            binary.parent.mkdir(parents=True)
            binary.touch(mode=0o755)
            env = dict(RUNNER_TOOL_CACHE=tmp, NODE_VERSION="22", NODE_FILE="", GITHUB_PATH=tmp+"/path")
            def run():
                return subprocess.run(["bash", "-eo", "pipefail", "-c", node["run"]], env=env, capture_output=True)
            self.assertNotEqual(run().returncode, 0)
            (root / "x64.complete").touch()
            self.assertEqual(run().returncode, 0)
            self.assertEqual(Path(env["GITHUB_PATH"]).read_text().strip(), str(binary.parent))

    def test_upload_requires_explicit_opt_in_and_release_branch(self):
        inputs = self.workflow["on"]["workflow_call"]["inputs"]
        self.assertEqual(inputs["deploy-enabled"]["default"], "false")
        self.assertIn("github.event_name == 'workflow_dispatch'", self.jobs["cfx"]["if"])
        self.assertIn("github.ref_type == 'branch'", self.jobs["cfx"]["if"])
