import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import unittest
import zipfile

from snapshot_store import STATE, apply_overlays, preflight, publish


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = Path(self.temporary.name)
        self.old = self.store / "releases" / "1"
        self.old.mkdir(parents=True)
        (self.old / ".complete").touch()
        (self.old / "[core]").mkdir()
        (self.old / "[core]" / "keep.txt").write_text("base")
        (self.store / "current").symlink_to("releases/1")
        self.inbox = self.store / "inbox"
        self.inbox.mkdir()
        self.config = {"store": str(self.store), "inbox": str(self.inbox),
                       "resources": {"alpha": "[modules]/[systems]", "beta": "[infra]"}}

    def tearDown(self):
        self.temporary.cleanup()

    def test_preflight_requires_permissions_inventory_and_safe_destination(self):
        with self.assertRaises(ValueError):
            preflight(self.config, "alpha")
        (self.store / "overlays").mkdir()
        (self.store / ".sync-lock").touch()
        self.assertTrue(preflight(self.config, "alpha")["ready"])
        with self.assertRaises(ValueError):
            preflight(self.config, "unknown")
        (self.old / "[modules]").symlink_to(self.old / "[core]")
        with self.assertRaises(ValueError):
            preflight(self.config, "alpha")

    def request(self, resource="alpha", text="new", entries=None):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            for path, value in (entries or {f"{resource}/fxmanifest.lua": "fx_version 'cerulean'", f"{resource}/data.txt": text}).items():
                archive.writestr(path, value)
        data = content.getvalue()
        filename = "a" * 32 + ".zip"
        (self.inbox / filename).write_bytes(data)
        return {"operation": "publish", "resource": resource, "archive": filename,
                "sha256": hashlib.sha256(data).hexdigest()}

    def test_publishes_new_snapshot_without_mutating_previous(self):
        first = publish(self.config, self.request())
        current = (self.store / "current").resolve()
        self.assertEqual(current.name, first["deployment"])
        self.assertFalse((self.old / "[modules]").exists())
        self.assertEqual((self.old / "[core]/keep.txt").read_text(), "base")
        self.assertEqual((current / "[modules]/[systems]/alpha/data.txt").read_text(), "new")
        self.assertTrue((current / ".complete").is_file())

    def test_resource_rollback_preserves_later_unrelated_deployment(self):
        original = self.old / "[modules]/[systems]/alpha"
        original.mkdir(parents=True)
        (original / "data.txt").write_text("old")
        first = publish(self.config, self.request())
        publish(self.config, self.request("beta", "unrelated"))
        publish(self.config, {"operation": "rollback", "resource": "alpha", "deployment": first["deployment"]})
        current = (self.store / "current").resolve()
        self.assertEqual((current / "[modules]/[systems]/alpha/data.txt").read_text(), "old")
        self.assertEqual((current / "[infra]/beta/data.txt").read_text(), "unrelated")

    def test_new_resource_rollback_removes_it_and_refuses_stale_rollback(self):
        first = publish(self.config, self.request())
        publish(self.config, {"operation": "rollback", "resource": "alpha", "deployment": first["deployment"]})
        current = (self.store / "current").resolve()
        self.assertFalse((current / "[modules]/[systems]/alpha").exists())
        with self.assertRaises(ValueError):
            publish(self.config, {"operation": "rollback", "resource": "alpha", "deployment": first["deployment"]})

    def test_base_sync_reapplies_overlay_to_new_snapshot(self):
        publish(self.config, self.request())
        old = (self.store / "current").resolve()
        stage = self.store / "fresh-base"
        stage.mkdir()
        (stage / "base-update").write_text("updated")
        apply_overlays(stage, self.store, old)
        self.assertEqual((stage / "[modules]/[systems]/alpha/data.txt").read_text(), "new")
        self.assertEqual(json.loads((stage / STATE).read_text()), json.loads((old / STATE).read_text()))

    def test_rejects_bad_hash_unsafe_zip_and_unlisted_resource_without_switch(self):
        request = self.request()
        request["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            publish(self.config, request)
        for entries in [{"alpha/../escape": "bad"}, {"other/fxmanifest.lua": "bad"}, {"alpha/file": "missing manifest"}]:
            with self.assertRaises(ValueError):
                publish(self.config, self.request(entries=entries))
        with self.assertRaises(ValueError):
            publish(self.config, self.request("not-allowed"))
        self.assertEqual((self.store / "current").resolve(), self.old)
        self.assertFalse((self.store / "escape").exists())

    def test_rejects_zip_symlink_and_inbox_symlink(self):
        request = self.request()
        archive = self.inbox / request["archive"]
        with zipfile.ZipFile(archive, "w") as output:
            item = zipfile.ZipInfo("alpha/unsafe")
            item.external_attr = (stat.S_IFLNK | 0o777) << 16
            output.writestr(item, "../../outside")
        request["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            publish(self.config, request)
        archive.unlink()
        archive.symlink_to(self.old / "[core]/keep.txt")
        with self.assertRaises(OSError):
            publish(self.config, request)


if __name__ == "__main__":
    unittest.main()
