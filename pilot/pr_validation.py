"""Trusted PR metadata and one delayed retry for unavailable live sources."""

import json
import os
from pathlib import Path
import re
import subprocess
import time


DATA_PATHS = frozenset({
    'work/races.txt', 'work/race_details.json',
    'work/distance_ids.json', 'work/map_locations.json',
})
RECHECK = ('Откройте Actions → Validate draft prices → неудачный запуск → '
           'Re-run jobs → Re-run failed jobs, чтобы перепроверить. '
           'Если данные не совпали с источником, исправьте PR перед слиянием.')


def git(*args):
    return subprocess.check_output(['git', *args])


def revision():
    number = os.environ['PR_NUMBER']
    if not re.fullmatch(r'[1-9][0-9]*', number):
        raise ValueError('Некорректный номер PR')
    if os.environ['GITHUB_EVENT_NAME'] == 'pull_request_target':
        pr = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['pull_request']
    else:
        pr = json.loads(subprocess.check_output([
            'gh', 'api', f"repos/{os.environ['GITHUB_REPOSITORY']}/pulls/{number}"]))
    if pr['base']['ref'] != 'main' or pr['base']['repo']['full_name'] != os.environ['GITHUB_REPOSITORY']:
        raise ValueError('Проверяются только PR в main этого репозитория')
    head, base = pr['head']['sha'], pr['base']['sha']
    if not all(re.fullmatch(r'[0-9a-f]{40}', sha) for sha in (head, base)):
        raise ValueError('Некорректная ревизия PR')
    # Keep the exact head available to the failure reporter even if Git fails.
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        output.write(f'sha={head}\n')
    # Download objects only. Never check out files or execute code from the PR.
    subprocess.run(['git', 'fetch', '--no-tags', 'origin', base, head], check=True)
    common = git('merge-base', base, head).decode().strip()
    paths = set(git('diff', '--name-only', '--no-renames', '-z', common, head).decode().split('\0')) - {''}
    changed = bool(paths & DATA_PATHS)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        output.write(f"data_changed={'true' if changed else 'false'}\n")
    print(f'Сравнение {common}…{head}: файлов данных — {len(paths & DATA_PATHS)}.')


def unavailable(report):
    from pilot.autopilot import source_rank
    from pilot.check_sources import SOURCE_REGISTRY
    rows = [row for row in report.get('sources', []) if source_rank(row.get('source',''),row.get('url',''),SOURCE_REGISTRY)!=3]
    successful={row.get('race') for row in rows if row.get('race') and 'error' not in row and source_rank(row.get('source',''),row.get('url',''),SOURCE_REGISTRY)==1 and any(f.get('decision') in ('candidate','unchanged','observed_only') for f in row.get('fields',[]))}
    rows=[row for row in rows if row.get('race') not in successful or 'error' not in row]
    return [row for row in rows if 'error' in row and (
        row.get('error_phase') == 'download' or row.get('validation') == 'error')]


def collect_with_retry(collect, *, sleep=None):
    """Retry a failed download once; mismatched values never trigger a retry."""
    report = collect()
    failed = unavailable(report)
    if not failed:
        return report
    print('Источник не ответил: ' + '; '.join(str(row.get('url', row.get('source'))) for row in failed), flush=True)
    print('Одна автоматическая повторная попытка через 3 минуты.', flush=True)
    (sleep or time.sleep)(180)
    report = collect()
    failed = unavailable(report)
    if failed:
        sources = '; '.join(f"{row.get('race') or row.get('source', 'Документ')} — {row.get('url', '')}" for row in failed)
        raise ValueError(f'Источник не ответил после повторной попытки: {sources}. {RECHECK}')
    return report


if __name__ == '__main__':
    revision()
