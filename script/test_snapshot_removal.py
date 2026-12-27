import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('deploy_snapshot', Path(__file__).with_name('deploy-snapshot.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class RetirementTests(unittest.TestCase):
    def test_preview_precedes_removal_and_fences_release(self):
        requests = []
        def send(request):
            requests.append(request)
            if request['operation'] == 'remove-preview':
                return dict(resource='anims', release='123', exists=True, operation='remove-preview')
            return dict(resource='anims', deployment='124', operation='remove')
        result = tool.retire_resource(send, 'anims')
        self.assertEqual(requests, [dict(operation='remove-preview', resource='anims'),
            dict(operation='remove', resource='anims', expectedRelease='123', confirmation='anims')])
        self.assertEqual(result['deployment'], '124')

    def test_missing_resource_is_idempotent(self):
        requests = []
        def send(request):
            requests.append(request)
            return dict(resource='anims', release='123', exists=False, operation='remove-preview')
        self.assertFalse(tool.retire_resource(send, 'anims')['exists'])
        self.assertEqual(len(requests), 1)

    def test_invalid_preview_never_removes(self):
        valid = dict(resource='anims', release='123', exists=True, operation='remove-preview')
        for field, value in [('resource', 'other'), ('release', '../123'), ('release', 123),
                             ('exists', 'false'), ('operation', 'publish')]:
            requests = []
            def send(request):
                requests.append(request)
                return dict(valid, **{field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                tool.retire_resource(send, 'anims')
            self.assertEqual(len(requests), 1)

    def test_server_rejection_is_not_retried(self):
        count = 0
        def send(request):
            nonlocal count
            count += 1
            if count == 1:
                return dict(resource='anims', release='123', exists=True, operation='remove-preview')
            raise RuntimeError('stale preview')
        with self.assertRaises(RuntimeError):
            tool.retire_resource(send, 'anims')
        self.assertEqual(count, 2)
