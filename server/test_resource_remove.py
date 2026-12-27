import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

import snapshot_store as store
import test_snapshot_store


class RemovalTests(unittest.TestCase):
    setUp = test_snapshot_store.SnapshotTests.setUp
    tearDown = test_snapshot_store.SnapshotTests.tearDown
    request = test_snapshot_store.SnapshotTests.request

    def remove(self, resource='alpha', **overrides):
        options = dict(expected_release=(self.store / 'current').resolve().name, confirmation=resource)
        options.update(overrides)
        return store.remove_resource(self.config, resource, **options)

    def test_preview_has_no_side_effects(self):
        published = store.publish(self.config, self.request())
        before = sorted(str(p.relative_to(self.store)) for p in self.store.rglob('*'))
        plan = store.plan_removal(self.config, 'alpha')
        self.assertEqual(plan['release'], published['deployment'])
        self.assertEqual(plan['path'], '[modules]/[systems]/alpha')
        self.assertTrue(plan['exists'])
        self.assertEqual(before, sorted(str(p.relative_to(self.store)) for p in self.store.rglob('*')))

    def test_removal_keeps_previous_snapshot_and_unrelated_resource(self):
        first = store.publish(self.config, self.request())
        store.publish(self.config, self.request('beta', 'other'))
        result = self.remove()
        current = (self.store / 'current').resolve()
        self.assertFalse((current / '[modules]/[systems]/alpha').exists())
        self.assertEqual((current / '[infra]/beta/data.txt').read_text(), 'other')
        self.assertEqual((self.store / 'releases' / first['deployment'] / '[modules]/[systems]/alpha/data.txt').read_text(), 'new')
        self.assertEqual(result['operation'], 'remove')
        self.assertTrue(result['restartRequired'])
        receipt = json.loads((self.store / 'overlays' / result['deployment'] / 'receipt.json').read_text())
        self.assertTrue(receipt['previousExisted'])

    def test_sync_does_not_restore_deleted_base_resource(self):
        source = self.old / '[modules]/[systems]/alpha'
        source.mkdir(parents=True)
        (source / 'fxmanifest.lua').write_text("fx_version 'cerulean'")
        self.remove()
        current = (self.store / 'current').resolve()
        stage = self.store / 'fresh-base'
        shutil.copytree(self.old, stage)
        store.apply_overlays(stage, self.store, current)
        self.assertFalse((stage / '[modules]/[systems]/alpha').exists())
        self.assertTrue(json.loads((stage / store.STATE).read_text())['alpha']['deleted'])

    def test_rollback_removal_restores_resource_after_later_other_deploy(self):
        store.publish(self.config, self.request())
        removed = self.remove()
        store.publish(self.config, self.request('beta', 'other'))
        store.publish(self.config, {'operation': 'rollback', 'resource': 'alpha', 'deployment': removed['deployment']})
        current = (self.store / 'current').resolve()
        self.assertEqual((current / '[modules]/[systems]/alpha/data.txt').read_text(), 'new')
        self.assertEqual((current / '[infra]/beta/data.txt').read_text(), 'other')
        with self.assertRaises(ValueError):
            store.publish(self.config, {'operation': 'rollback', 'resource': 'alpha', 'deployment': removed['deployment']})

    def test_republish_then_rollback_restores_deletion_marker(self):
        store.publish(self.config, self.request())
        self.remove()
        latest = store.publish(self.config, self.request(text='replacement'))
        store.publish(self.config, {'operation': 'rollback', 'resource': 'alpha', 'deployment': latest['deployment']})
        current = (self.store / 'current').resolve()
        self.assertFalse((current / '[modules]/[systems]/alpha').exists())
        stage = self.store / 'fresh-base'
        (stage / '[modules]/[systems]/alpha').mkdir(parents=True)
        store.apply_overlays(stage, self.store, current)
        self.assertFalse((stage / '[modules]/[systems]/alpha').exists())

    def test_rejects_stale_preview_wrong_confirmation_unknown_and_missing(self):
        with self.assertRaises(ValueError):
            self.remove()
        with self.assertRaises(ValueError):
            self.remove('not-allowed')
        with self.assertRaises(ValueError):
            store.plan_removal(self.config, '../alpha')
        store.publish(self.config, self.request())
        current = (self.store / 'current').resolve()
        for options in ({'confirmation': 'beta'}, {'expected_release': '1'}, {'expected_release': ''}):
            with self.assertRaises(ValueError):
                self.remove(**options)
        self.assertEqual((self.store / 'current').resolve(), current)

    def test_ci_publisher_does_not_gain_remove_permission(self):
        store.publish(self.config, self.request())
        with self.assertRaises(ValueError):
            store.publish(self.config, {'operation': 'remove', 'resource': 'alpha', 'expectedRelease': (self.store / 'current').resolve().name, 'confirmation': 'alpha'})

    def test_remote_removal_requires_explicit_server_allowlist(self):
        store.publish(self.config, self.request())
        request = {'operation': 'remove-preview', 'resource': 'alpha'}
        with self.assertRaises(ValueError):
            store.publish(self.config, request)
        self.config['removableResources'] = ['beta']
        with self.assertRaises(ValueError):
            store.publish(self.config, request)
        self.config['removableResources'] = ['alpha']
        preview = store.publish(self.config, request)
        request.update(operation='remove', expectedRelease=preview['release'], confirmation='beta')
        with self.assertRaises(ValueError):
            store.publish(self.config, request)
        request['confirmation'] = 'alpha'
        receipt = store.publish(self.config, request)
        self.assertEqual(receipt['operation'], 'remove')
        self.assertFalse((self.store / 'current' / '[modules]/[systems]/alpha').exists())

    def test_failure_before_switch_keeps_active_release(self):
        store.publish(self.config, self.request())
        current = (self.store / 'current').resolve()
        overlays = set((self.store / 'overlays').iterdir())
        with patch.object(store, 'switch', side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):
                self.remove()
        self.assertEqual((self.store / 'current').resolve(), current)
        self.assertEqual(set((self.store / 'overlays').iterdir()), overlays)
        self.assertTrue((current / '[modules]/[systems]/alpha/data.txt').is_file())

    def test_symlink_resource_is_rejected(self):
        parent = self.old / '[modules]/[systems]'
        parent.mkdir(parents=True)
        (parent / 'alpha').symlink_to(self.old / '[core]', target_is_directory=True)
        with self.assertRaises(ValueError):
            store.plan_removal(self.config, 'alpha')
        with self.assertRaises(ValueError):
            self.remove()


if __name__ == '__main__':
    unittest.main()
