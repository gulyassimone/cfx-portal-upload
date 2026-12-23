import re
import subprocess
import unittest
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]

class ReleaseActivation(unittest.TestCase):
    def setUp(self):
        self.flow = yaml.safe_load((ROOT / '.github/workflows/resource-release.yml').read_text())

    def test_self_actions_are_valid_pinned_cross_repository_references(self):
        for job in self.flow['jobs'].values():
            for step in job.get('steps', []):
                action = step.get('uses', '')
                self.assertFalse(action.startswith('$/'), action)
                if 'cfx-portal-upload' in action:
                    self.assertRegex(action, r'^gulyassimone/cfx-portal-upload(?:/[\w/-]+)?@[a-f0-9]{40}$')

    def test_plain_and_processed_publish_both_preserve_preflight(self):
        jobs = self.flow['jobs']
        self.assertIn('plain-publish', jobs)
        self.assertEqual(jobs['plain-publish']['needs'], ['package', 'snapshot-preflight'])
        self.assertEqual(jobs['snapshot-publish']['needs'], 'cfx')
        self.assertIn('needs.snapshot-preflight.result', jobs['cfx']['if'])
        self.assertIn("github.event_name == 'workflow_dispatch'", jobs['cfx']['if'])
        self.assertNotIn('secrets.SSH_KEY', str(jobs['cfx']))

    def test_publication_requires_approval_branch_and_explicit_deploy(self):
        steps = self.flow['jobs']['package']['steps']
        step = next(s for s in steps if s.get('id') == 'packaging-inputs')
        env = dict(DEPLOY='true', APPROVED='true', SNAPSHOT='true', EVENT='workflow_dispatch',
                   REF='refs/heads/main', BRANCH='main', PORT='2222', PLAIN='true', PORTAL='false',
                   PACKAGE_MODE='runtime', GITHUB_OUTPUT='/dev/null')
        def run(values):
            return subprocess.run(['bash','-ec',step['run']],env=values,capture_output=True).returncode
        self.assertEqual(run(env), 0)
        for change in [{'APPROVED':'false'}, {'EVENT':'pull_request'}, {'REF':'refs/heads/other'},
                       {'SNAPSHOT':'false'}, {'PORTAL':'true'}]:
            self.assertNotEqual(run(dict(env, **change)), 0, change)
