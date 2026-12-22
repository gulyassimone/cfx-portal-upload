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
