"""Read-only CodeQL scan, exact extraction proof, and an isolated flow control."""
import csv
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'security/codeql'


def run(*args, **kwargs):
    subprocess.run(['codeql', *map(str, args)], check=True, **kwargs)


def findings(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if any(note.get('level') == 'error' for result in data['runs']
           for invocation in result.get('invocations', [])
           for note in invocation.get('toolExecutionNotifications', [])):
        raise RuntimeError('CodeQL execution/extraction errors must not be treated as a clean scan')
    return [row for result in data['runs'] for row in result.get('results', [])
            if row.get('kind', 'fail') == 'fail']


def main():
    output = Path(os.environ.get('SECURITY_OUTPUT', '.pilot/security-ci')).resolve()
    output.mkdir(parents=True, exist_ok=True)
    expected = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'team/apps_script').rglob('*.gs'))
    if not expected:
        raise RuntimeError('No Apps Script files found')
    environment = dict(os.environ, LGTM_INDEX_FILETYPES='.gs:JS')
    run('pack', 'install', PACK)
    shutil.copyfile(PACK / 'codeql-pack.lock.yml', output / 'codeql-pack.lock.yml')
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        probe = temporary / 'probe'
        probe.mkdir()
        (probe / 'canary.gs').write_text(
            'function doGet(e) { return HtmlService.createHtmlOutput(e.parameter.message); }\n'
            'function doPost(e) { return HtmlService.createHtmlOutput("<p>Static text</p>"); }\n', encoding='utf-8')
        control_db = temporary / 'control-db'
        run('database', 'create', control_db, '--language=javascript', f'--source-root={probe}', env=environment)
        control_report = temporary / 'control.sarif'
        run('database', 'analyze', control_db, PACK / 'AppsScriptXss.ql', '--format=sarif-latest',
            f'--output={control_report}', '--threads=2', '--ram=4096')
        controls = findings(control_report)
        if len(controls) != 1 or not any(r['ruleId'] == 'js/apps-script-html-injection' and
                   r['locations'][0]['physicalLocation']['artifactLocation']['uri'].endswith('canary.gs')
                   for r in controls):
            raise RuntimeError('Apps Script flow control was not detected at its original .gs path')
        database = temporary / 'database'
        run('database', 'create', database, '--language=javascript', f'--source-root={ROOT}', env=environment)
        # src.zip alone is insufficient: require an AST in the database for every .gs too.
        run('query', 'run', PACK / 'Coverage.ql', f'--database={database}', f'--output={temporary / "coverage.bqrs"}')
        coverage_csv = temporary / 'coverage.csv'
        run('bqrs', 'decode', temporary / 'coverage.bqrs', '--format=csv', f'--output={coverage_csv}')
        with coverage_csv.open(encoding='utf-8', newline='') as stream:
            rows = list(csv.reader(stream))[1:]
        extracted = sorted(path for path, count in rows if int(count) > 0)
        if extracted != expected:
            raise RuntimeError(f'Apps Script AST coverage mismatch: expected {expected}, got {extracted}')
        with zipfile.ZipFile(database / 'src.zip') as archive:
            for relative in expected:
                entries = [n for n in archive.namelist() if n.endswith('/' + relative)]
                if len(entries) != 1 or archive.read(entries[0]) != (ROOT / relative).read_bytes():
                    raise RuntimeError(f'Extracted source does not match original: {relative}')
        (output / 'apps-script-coverage.json').write_text(json.dumps({
            'files': expected, 'extracted_ast': extracted, 'flow_control_detected': True,
            'sha256': {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in expected},
            'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
            'pull_request_head': os.environ.get('PR_HEAD_SHA', ''),
        }, indent=2), encoding='utf-8')
        report = output / 'apps-script.sarif'
        run('database', 'analyze', database, 'codeql/javascript-queries:codeql-suites/javascript-code-scanning.qls',
            PACK / 'AppsScriptXss.ql', '--format=sarif-latest', f'--output={report}', '--threads=2', '--ram=4096')
        detected = findings(report)
        print(f'Apps Script coverage: {len(extracted)}/{len(expected)}; CodeQL findings: {len(detected)}')
        if detected:
            # The SARIF artifact has original paths/lines. Keep request data out of logs.
            raise SystemExit('CodeQL findings require review; see apps-script.sarif artifact')


if __name__ == '__main__':
    main()
