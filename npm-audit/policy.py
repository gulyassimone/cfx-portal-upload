"""Full npm audit with a temporary Linux-only exception for ESLint tooling."""
import datetime
import json
from pathlib import Path
import subprocess
import sys

EXPIRES = datetime.date(2027, 2, 1)
WINDOWS_ONLY = {
    'https://github.com/advisories/GHSA-ghv9-86vm-4v8m',
    'https://github.com/advisories/GHSA-m6qr-m48x-3xhh',
    'https://github.com/advisories/GHSA-w3gc-668g-rf8f',
}


def eslint_only(packages):
    spawn = packages['node_modules/cross-spawn']
    if spawn.get('dev') is not True or spawn['version'] != '7.0.6':
        return False
    consumers = {
        path for path, package in packages.items()
        for field in ('dependencies', 'optionalDependencies', 'peerDependencies', 'devDependencies')
        if 'cross-spawn' in package.get(field, {})
    }
    return consumers == {'node_modules/eslint'} and packages['node_modules/eslint'].get('dev') is True


def exception_applies(report, lock, today):
    if sys.platform != 'linux' or today >= EXPIRES:
        return False
    if 'error' in report or report['auditReportVersion'] != 2:
        return False
    counts = report['metadata']['vulnerabilities']
    if counts['high'] + counts['critical'] != 1:
        return False
    findings = report['vulnerabilities']
    blocking = {name for name, item in findings.items() if item['severity'] not in ('info', 'low', 'moderate')}
    if blocking != {'cross-spawn'}:
        return False
    issue = findings['cross-spawn']
    return (
        issue['name'] == 'cross-spawn'
        and issue['severity'] in ('high', 'critical')
        and issue['isDirect'] is False
        and issue['nodes'] == ['node_modules/cross-spawn']
        and bool(issue['via'])
        and all(isinstance(item, dict) and item['url'] in WINDOWS_ONLY for item in issue['via'])
        and eslint_only(lock['packages'])
    )


def main():
    audit = subprocess.run(['npm', 'audit', '--include=dev', '--audit-level=high', '--json'],
                           stdout=subprocess.PIPE)
    # Keep the complete report in the job log, including warnings and moderate findings.
    report = json.loads(audit.stdout)
    print(json.dumps(report), flush=True)
    if 'error' in report or report.get('auditReportVersion') != 2:
        return 1
    counts = report['metadata']['vulnerabilities']
    if audit.returncode == 0:
        return int(bool(counts['high'] or counts['critical']))
    if audit.returncode != 1:
        return 1
    lock = json.loads(Path('package-lock.json').read_text(encoding='utf-8'))
    today = datetime.datetime.now(datetime.timezone.utc).date()
    if not exception_applies(report, lock, today):
        return 1
    print(f'::warning::ESLint cross-spawn 7.0.6 has Windows command execution advisories. '
          f'Linux CI exception expires {EXPIRES} UTC. Review Windows development environments.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
