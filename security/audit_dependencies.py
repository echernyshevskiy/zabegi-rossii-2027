"""Check the auditor against an old vulnerable version, then audit all requirements."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    command = [sys.executable, '-m', 'pip_audit']
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        requirement = temporary / 'negative.txt'
        requirement.write_text('requests==2.19.1\n', encoding='utf-8')
        report = temporary / 'control.json'
        result = subprocess.run([*command, '--disable-pip', '--no-deps', '-r', str(requirement),
                                 '--format=json', '--output', str(report)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode != 1 or not report.exists() or not any(
                row.get('vulns') for row in json.loads(report.read_text())['dependencies']):
            raise RuntimeError('Dependency audit did not detect its vulnerable control')
        print('Vulnerable dependency control detected; package was not installed')
    output = Path(os.environ.get('SECURITY_OUTPUT', '.pilot/security-ci')).resolve()
    output.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([*command, '-r', 'requirements-pilot.txt', '-r', 'requirements-fonts.txt',
                             '-r', 'requirements-security.txt', '--format=json',
                             '--output', str(output / 'dependency-audit.json')])
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
