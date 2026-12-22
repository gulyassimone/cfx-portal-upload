import datetime
import unittest
from unittest.mock import patch

import policy


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.issue = {
            'name': 'cross-spawn', 'severity': 'critical', 'isDirect': False,
            'nodes': ['node_modules/cross-spawn'],
            'via': [{'url': 'https://github.com/advisories/GHSA-ghv9-86vm-4v8m'}],
        }
        self.report = {
            'auditReportVersion': 2,
            'vulnerabilities': {'cross-spawn': self.issue},
            'metadata': {'vulnerabilities': {'high': 0, 'critical': 1}},
        }
        self.lock = {'packages': {
            'node_modules/cross-spawn': {'dev': True, 'version': '7.0.6'},
            'node_modules/eslint': {'dev': True, 'dependencies': {'cross-spawn': '^7.0.6'}},
        }}

    def allowed(self, day=datetime.date(2026, 12, 22)):
        return policy.exception_applies(self.report, self.lock, day)

    @patch('sys.platform', 'linux')
    def test_reviewed_linux_tool(self):
        self.assertTrue(self.allowed())
        self.assertFalse(self.allowed(datetime.date(2027, 2, 1)))

    @patch('sys.platform', 'win32')
    def test_windows(self):
        self.assertFalse(self.allowed())

    def test_unreviewed_advisory(self):
        self.issue['via'].append({'url': 'https://github.com/advisories/GHSA-unknown'})
        self.assertFalse(self.allowed())

    def test_other_high_finding(self):
        self.report['vulnerabilities']['other'] = {'severity': 'high'}
        self.assertFalse(self.allowed())

    def test_changed_dependency(self):
        for change in [{'dev': False}, {'version': '7.0.5', 'dev': True}]:
            self.lock['packages']['node_modules/cross-spawn'].update(change)
            self.assertFalse(self.allowed())

    def test_other_consumer(self):
        self.lock['packages']['other'] = {'dependencies': {'cross-spawn': '*'}}
        self.assertFalse(self.allowed())

    def test_api_error(self):
        self.report['error'] = {'code': 'E500'}
        self.assertFalse(self.allowed())
