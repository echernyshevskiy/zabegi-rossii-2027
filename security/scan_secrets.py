"""Scan the tracked snapshot AND every commit of a PR, without printing secrets."""
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile


def scan(kind, target, report, *extra):
    config = Path(__file__).resolve().parents[1] / '.gitleaks.toml'
    result = subprocess.run(['gitleaks', kind, str(target), f'--config={config}', '--no-banner', '--redact=100',
                             '--report-format=json', f'--report-path={report}', *extra],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode not in (0, 1):
        raise RuntimeError('Gitleaks failed; scan is not considered successful')
    findings = json.loads(report.read_text(encoding='utf-8'))
    # Publish counts only. Neither matched lines nor secret values reach logs/artifacts.
    print(f'{kind}: {len(findings)} secret findings')
    return result.returncode, findings


def main():
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        probe = temporary / 'probe'
        (probe / 'pilot/tests').mkdir(parents=True)
        fake_token = 'ghp_' + hashlib.sha256(b'nonfunctional-security-negative-control').hexdigest()[:36]
        (probe / 'pilot/tests/test_course_identity.py').write_text('token = "' + fake_token + '"', encoding='utf-8')
        result, findings = scan('dir', probe, temporary / 'probe.json')
        if result != 1 or not findings:
            raise RuntimeError('Secret scanner negative control was not detected')
        subprocess.run(['git', 'init', '-q', str(probe)], check=True)
        def commit(message):
            subprocess.run(['git', '-C', str(probe), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(probe), '-c', 'user.name=Security control',
                            '-c', 'user.email=security-control@example.invalid', 'commit', '-q', '-m', message], check=True)
        commit('Add synthetic control')
        (probe / 'pilot/tests/test_course_identity.py').write_text('# removed\n', encoding='utf-8')
        commit('Remove synthetic control')
        result, findings = scan('git', probe, temporary / 'history.json', '--log-opts=--all')
        if result != 1 or not findings:
            raise RuntimeError('Added-then-removed secret was not detected in history')
        snapshot = temporary / 'snapshot'
        snapshot.mkdir()
        archive = temporary / 'snapshot.tar'
        subprocess.run(['git', 'archive', '--format=tar', f'--output={archive}', 'HEAD'], check=True)
        with tarfile.open(archive) as source:
            source.extractall(snapshot, filter='data')
        failed, _ = scan('dir', snapshot, temporary / 'snapshot.json')
        base, head = os.environ.get('PR_BASE_SHA', ''), os.environ.get('PR_HEAD_SHA', '')
        if base or head:
            if not all(re.fullmatch('[a-f0-9]{40}', value) for value in (base, head)):
                raise ValueError('Invalid PR commit range')
            result, _ = scan('git', '.', temporary / 'commits.json', f'--log-opts={base}..{head}')
            failed = failed or result
        if failed:
            raise SystemExit('Secret scan failed. Review findings locally with redaction enabled.')


if __name__ == '__main__':
    main()
