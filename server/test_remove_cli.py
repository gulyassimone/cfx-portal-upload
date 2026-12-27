import contextlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader('remove_cli', str(Path(__file__).with_name('cfx-resource-remove')))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)


class RemoveCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.config = Path(self.temporary.name) / 'config.json'
        self.config.write_text('{"resources": {"alpha": "[modules]"}}')
        self.patch = patch.object(cli, 'CONFIG', self.config)
        self.patch.start()
        self.addCleanup(self.temporary.cleanup)
        self.addCleanup(self.patch.stop)

    def test_default_is_read_only_preview(self):
        with patch.object(cli, 'plan_removal', return_value={'release': '42'}) as preview, patch.object(cli, 'remove_resource') as remove:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.main(['--resource', 'alpha'])
            preview.assert_called_once()
            remove.assert_not_called()
            self.assertEqual(json.loads(output.getvalue()), {'release': '42'})

    def test_apply_requires_exact_confirmation_and_fresh_release(self):
        with patch.object(cli, 'remove_resource') as remove, contextlib.redirect_stderr(io.StringIO()):
            for options in ([], ['--confirm', 'beta', '--expected-release', '42'], ['--confirm', 'alpha']):
                with self.assertRaises(SystemExit):
                    cli.main(['--resource', 'alpha', '--apply', *options])
            remove.assert_not_called()

    def test_apply_returns_receipt(self):
        with patch.object(cli, 'remove_resource', return_value={'deployment': '43'}) as remove:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.main(['--resource', 'alpha', '--apply', '--confirm', 'alpha', '--expected-release', '42'])
            remove.assert_called_once_with({'resources': {'alpha': '[modules]'}}, 'alpha', expected_release='42', confirmation='alpha')
            self.assertEqual(json.loads(output.getvalue()), {'deployment': '43'})

    def test_no_arbitrary_config_path_or_implicit_apply(self):
        with patch.object(cli, 'remove_resource') as remove, contextlib.redirect_stderr(io.StringIO()):
            for options in (['--config', '/tmp/other'], ['--confirm', 'alpha'], ['--expected-release', '42']):
                with self.assertRaises(SystemExit):
                    cli.main(['--resource', 'alpha', *options])
            remove.assert_not_called()


if __name__ == '__main__':
    unittest.main()
