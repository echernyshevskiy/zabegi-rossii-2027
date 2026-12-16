"""Track outages and recovery across consecutive full scans."""

import argparse
import json
import os
import re
import subprocess
from itertools import chain
from pathlib import Path

from pilot.reliability_history import github, load_report


MARKER = re.compile(r'\A<!-- source-unavailable:([a-z0-9-]+):(\d+) -->\r?(?:\n|$)')


def full_scan(report):
    return (report is not None and report.get('trigger') == 'scheduled'
            and report.get('input') == 'live' and report.get('recovery') != 'selective'
            and report.get('status') != 'skipped')


def source_identity(row):
    return row['source'], row['url'], row.get('race')


def failed_sources(report):
    return {source_identity(row): row
            for row in report.get('sources', [])
            if row.get('status') == 'error' or 'error' in row}


def failure_streaks(current, previous):
    """Return (count, first run ID, source result) for every current failure.

    Previous reports are ordered newest first. Missing reports or a different
    source identity stop the streak; they cannot prove consecutive failures.
    """
    current_id = int(current['run_id'])
    active = {key: (1, current_id, row) for key, row in failed_sources(current).items()}
    open_keys = set(active)
    for run_id, report in previous:
        if not open_keys:
            break
        if not full_scan(report):
            break
        errors = failed_sources(report)
        for key in list(open_keys):
            if key not in errors:
                open_keys.remove(key)
            else:
                count, _, row = active[key]
                active[key] = (count + 1, run_id, row)
    return active


def recent_reports(repo, current_id):
    response = json.loads(github(f'repos/{repo}/actions/workflows/source-pilot.yml/runs',
                                 branch='main', event='schedule', per_page=100))
    runs = response['workflow_runs']
    current = next((run for run in runs if run['id'] == current_id), None)
    if current is None:
        return
    # Never count a queued or newer run when an older attempt is rerun.
    for run in sorted(runs, key=lambda row: row['run_number'], reverse=True):
        if run['run_number'] >= current['run_number']:
            continue
        if run['status'] != 'completed':
            yield run['id'], None
            break
        yield run['id'], load_report(repo, run['id'])


def existing_issues(repo):
    result = subprocess.run(['gh', 'issue', 'list', '--repo', repo, '--state', 'all',
                             '--limit', '1000', '--json', 'body,number,state'],
                            capture_output=True, encoding='utf-8', check=True, timeout=30)
    return [issue for issue in json.loads(result.stdout) if MARKER.match(issue.get('body') or '')]


def read_sources(report):
    if not full_scan(report):
        return set()
    attempted = report.get('attempted_sources')
    return {source_identity(row) for row in report.get('sources', [])
            if (attempted is None or row['source'] in attempted)
            and not any(row.get(key) for key in ('primary_error', 'evening_error', 'reused', 'deferred'))
            and 'error' not in row and row.get('regulation_current') is not False
            and (row.get('status') == 'observed'
                 or row.get('status') == 'partial'
                 and any(item in ('observed', 'signal') for item in row.get('checks', {}).values()))}


def close_issues(repo, current, previous, issues, *, runner=None):
    if previous is None:
        return []
    previous_id, previous_report = previous
    if previous_id == current['run_id']:
        return []
    recovered = read_sources(current) & read_sources(previous_report)
    runner = runner or subprocess.run
    closed = []
    for issue in issues:
        body = issue.get('body') or ''
        marker = MARKER.match(body)
        if issue.get('state') != 'OPEN' or not marker or int(marker[2]) >= previous_id:
            continue
        lines = set(body.splitlines())
        if not any(source == marker[1] and f'- URL: {url}' in lines
                   and f'- Забег: {race or "общий источник"}' in lines
                   for source, url, race in recovered):
            continue
        comment = ('Источник прочитан в двух полных плановых проверках подряд. '
                   f'[Первая](https://github.com/{repo}/actions/runs/{previous_id}), '
                   f'[вторая](https://github.com/{repo}/actions/runs/{current["run_id"]}).')
        number = issue['number']
        runner(['gh', 'issue', 'close', str(number), '--repo', repo, '--reason', 'completed',
                '--comment', comment], check=True, timeout=30)
        closed.append(number)
    return closed


def create_issues(repo, current, previous, existing, *, runner=None):
    runner = runner or subprocess.run
    created = []
    for (source, url, race), (count, first_id, _) in failure_streaks(current, previous).items():
        if count < 2:
            continue
        marker = f'<!-- source-unavailable:{source}:{first_id} -->'
        if marker in existing:
            continue
        title = f'Источник недоступен: {source}'
        body = (f'{marker}\n\n'
                f'Источник {source} не удалось прочитать в {count} полных проверках подряд.\n\n'
                f'- Забег: {race or "общий источник"}\n'
                f'- URL: {url}\n'
                f'- Первый сбой серии: https://github.com/{repo}/actions/runs/{first_id}\n'
                f'- Последний сбой: https://github.com/{repo}/actions/runs/{current["run_id"]}\n\n'
                'Проверьте доступность источника. Изменения календаря не публикуются автоматически.\n')
        runner(['gh', 'issue', 'create', '--repo', repo, '--title', title, '--body', body],
               check=True, timeout=30)
        created.append(source)
    return created


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    current = json.loads(args.report.read_text(encoding='utf-8'))
    if not full_scan(current):
        return
    current['run_id'] = int(os.environ['GITHUB_RUN_ID'])
    issues = existing_issues(args.repo)
    previous = recent_reports(args.repo, current['run_id'])
    preceding = next(previous, None)
    close_issues(args.repo, current, preceding, issues)
    history = chain((preceding,), previous) if preceding else ()
    create_issues(args.repo, current, history, '\n'.join(issue['body'] for issue in issues))


if __name__ == '__main__':
    main()
