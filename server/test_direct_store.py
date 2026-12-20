import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from direct_store import execute, hashes


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.parent = self.root / "resources" / "[vehicles]"
        self.target = self.parent / "alpha"
        self.target.mkdir(parents=True)
        (self.target / "old.txt").write_text("preserved")
        self.state = self.root / "deploy-state"
        self.request = {"resource": "alpha", "parent": str(self.parent), "state": str(self.state), "operation": "preflight"}

    def tearDown(self):
        self.temporary.cleanup()

    def upload(self):
        execute(self.request)
        archive = self.state / "uploads" / ("a" * 32 + ".zip")
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr("alpha/fxmanifest.lua", "fx_version 'cerulean'")
            output.writestr("alpha/new.txt", "processed")
        return {**self.request, "operation": "publish", "archive": archive.name,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}

    def test_verified_replacement_keeps_complete_previous_directory(self):
        result = execute(self.upload())
        self.assertEqual((self.target / "new.txt").read_text(), "processed")
        self.assertFalse((self.target / "old.txt").exists())
        backup = self.state / "backups" / result["deployment"]
        self.assertEqual((backup / "old.txt").read_text(), "preserved")
        self.assertTrue(result["restartRequired"])

    def test_wrong_hash_and_snapshot_symlink_do_not_change_target(self):
        request = self.upload()
        request["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            execute(request)
        alias = self.root / "current"
        alias.symlink_to(self.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            execute({**self.request, "parent": str(alias)})
        self.assertEqual((self.target / "old.txt").read_text(), "preserved")

    def test_failed_second_rename_restores_old_directory(self):
        request = self.upload()
        original = Path.rename

        def rename(source, destination):
            if source.parent == self.state / "staging" and destination == self.target:
                raise OSError("simulated interrupted swap")
            return original(source, destination)

        with patch.object(Path, "rename", rename), self.assertRaises(OSError):
            execute(request)
        self.assertEqual((self.target / "old.txt").read_text(), "preserved")

    def test_recovers_process_kill_after_old_directory_was_moved(self):
        execute(self.request)
        identifier = "123-" + "a" * 12
        self.target.rename(self.state / "backups" / identifier)
        stage = self.state / "staging" / identifier
        stage.mkdir()
        (stage / "new.txt").write_text("unpublished")
        (self.state / "pending.json").write_text(json.dumps({"target": str(self.target), "resource": "alpha", "deployment": identifier, "files": hashes(stage)}))
        self.assertTrue(execute(self.request)["ready"])
        self.assertEqual((self.target / "old.txt").read_text(), "preserved")

    def test_local_changes_after_deployment_are_not_overwritten(self):
        execute(self.upload())
        (self.target / "new.txt").write_text("local edit")
        with self.assertRaises(ValueError):
            execute(self.request)
        self.assertEqual((self.target / "new.txt").read_text(), "local edit")


if __name__ == "__main__":
    unittest.main()
