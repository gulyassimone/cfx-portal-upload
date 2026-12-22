"""Guard display-only CI naming changes, including reusable workflow callers."""
import unittest
import yaml
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from workflow_names import rename_jobs

SOURCE = '''name: Resource CI
'on': {workflow_dispatch: {}}
jobs:
  tests:
    # Keep the test command and permission boundary intact.
    name: Resource regression tests
    runs-on: ubuntu-latest
    if: github.event_name != 'pull_request'
    steps:
      - run: lua5.4 tests/run.lua
  checks:
    uses: owner/repo/.github/workflows/ci.yml@0123456789012345678901234567890123456789
  publish:
    needs: [tests, checks]
    if: needs.tests.result == 'success'
    runs-on: ubuntu-latest
    steps:
      - run: echo publish
'''
NAMES = {'tests': 'Test / Lua / Suite', 'checks': 'Checks', 'publish': 'Release / Publish'}

class WorkflowNameTests(unittest.TestCase):
    def test_existing_and_implicit_names_are_normalized(self):
        after = yaml.safe_load(rename_jobs(SOURCE, NAMES))
        self.assertEqual({key: value.get('name') for key, value in after['jobs'].items()}, NAMES)

    def test_commands_dependencies_permissions_and_triggers_are_unchanged(self):
        before, after = yaml.safe_load(SOURCE), yaml.safe_load(rename_jobs(SOURCE, NAMES))
        for document in (before, after):
            for job in document['jobs'].values(): job.pop('name', None)
        self.assertEqual(after, before)

    def test_comments_are_preserved_and_update_is_idempotent(self):
        after = rename_jobs(SOURCE, NAMES)
        self.assertIn('# Keep the test command and permission boundary intact.', after)
        self.assertEqual(rename_jobs(after, NAMES), after)

    def test_unknown_job_id_is_rejected(self):
        with self.assertRaises(ValueError): rename_jobs(SOURCE, {'missing': 'Test / Lua / Suite'})

    def test_multiline_name_is_replaced_without_changing_steps(self):
        source = 'jobs:\n  tests:\n    name: >-\n      Old long\n      name\n    steps:\n      - run: echo ok\n'
        after = yaml.safe_load(rename_jobs(source, {'tests': 'Test / Lua / Suite'}))
        self.assertEqual(after['jobs']['tests']['name'], 'Test / Lua / Suite')
        self.assertEqual(after['jobs']['tests']['steps'], [{'run': 'echo ok'}])

if __name__ == '__main__': unittest.main()
