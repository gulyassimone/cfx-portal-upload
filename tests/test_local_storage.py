import unittest,yaml
from pathlib import Path

class StoreTests(unittest.TestCase):
    def test_packaging_and_both_publishers_read_local_outputs(self):
        flow=yaml.safe_load((Path(__file__).parents[1]/'.github/workflows/resource-release.yml').read_text())
        self.assertEqual(flow['permissions']['id-token'],'write')
        for job,expected in [('package',['download','upload']),('cfx',['download','upload']),('plain-publish',['download']),('snapshot-publish',['download'])]:
            steps=[s for s in flow['jobs'][job]['steps'] if 'artifact@' in s.get('uses','')]
            self.assertEqual([s['with']['operation'] for s in steps],expected)
            for step in steps:
                self.assertRegex(step['uses'],r'^gulyassimone/fivem-resource-ci/artifact@[a-f0-9]{40}$')
