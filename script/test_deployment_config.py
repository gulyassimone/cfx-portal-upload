import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).with_name("configure-deployment.py")
spec = importlib.util.spec_from_file_location("configure_deployment", path)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.config = {"owner": "owner", "server": {"host": "10.0.0.10", "user": "deploy"}}
        self.rows = [{"repository": "owner/a", "resource": "a", "configuredParentPath": "/store/[infra]"},
                     {"repository": "owner/b", "resource": None, "configuredParentPath": None}]

    def test_explicit_target_and_private_redaction(self):
        plan = tool.build_plan(self.config, self.rows, ["a"], ["SERVER_HOST", "SSH_KEY"])
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["operations"][0]["value"], "10.0.0.10")
        self.assertEqual(plan[0]["operations"][1]["value"], "<supplied privately at apply time>")

    def test_unknown_repository_and_unconfirmed_path_are_rejected(self):
        for repo, names in [("outside", ["SERVER_HOST"]), ("b", ["DEPLOY_PATH"])]:
            with self.assertRaises(ValueError):
                tool.build_plan(self.config, self.rows, [repo], names)


if __name__ == "__main__":
    unittest.main()
