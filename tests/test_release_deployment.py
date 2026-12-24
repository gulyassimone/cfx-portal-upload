"""Exercise the deployment event and branch gates from the reusable workflow."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class ReleaseDeploymentTests(unittest.TestCase):
    def test_only_approved_release_branch_pushes_and_dispatches_can_deploy(self):
        flow = yaml.safe_load((ROOT / '.github/workflows/resource-release.yml').read_text())
        script = next(s['run'] for s in flow['jobs']['package']['steps']
                      if s.get('name') == 'Validate packaging inputs')
        cases = [('push', 'refs/heads/main', 'true', True),
                 ('workflow_dispatch', 'refs/heads/main', 'true', True),
                 ('pull_request', 'refs/heads/main', 'true', False),
                 ('pull_request_target', 'refs/heads/main', 'true', False),
                 ('workflow_run', 'refs/heads/main', 'true', False),
                 ('push', 'refs/heads/feature', 'true', False),
                 ('push', 'refs/tags/main', 'true', False),
                 ('push', 'refs/heads/main', 'false', False)]
        for plain in ('true', 'false'):
            for event, ref, approval, success in cases:
                with self.subTest(plain=plain, event=event, ref=ref, approval=approval), tempfile.TemporaryDirectory() as work:
                    env = dict(os.environ, DEPLOY='true', APPROVED=approval,
                               EVENT=event, REF=ref, BRANCH='main', PORT='2222',
                               PLAIN=plain, PORTAL='false' if plain == 'true' else 'true',
                               SNAPSHOT='true', PACKAGE_MODE='runtime', PACKAGE_COMMAND='',
                               PACKAGE_ZIP='', WEB_ARTIFACT='', WEB_PATH='',
                               GITHUB_OUTPUT=str(Path(work) / 'output'))
                    result = subprocess.run(['bash', '-eu', '-o', 'pipefail', '-c', script],
                                            env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_processing_and_publication_accept_the_same_trusted_events(self):
        flow = yaml.safe_load((ROOT / '.github/workflows/resource-release.yml').read_text())
        for job in ('cfx', 'plain-publish'):
            condition = flow['jobs'][job]['if']
            self.assertIn("github.event_name == 'push'", condition)
            self.assertIn("github.event_name == 'workflow_dispatch'", condition)
            self.assertIn("github.ref_name == inputs['deploy-branch']", condition)


if __name__ == '__main__':
    unittest.main()
