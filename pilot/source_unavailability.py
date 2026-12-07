"""Open an issue only after the same source fails in consecutive full scans."""

import argparse
import json
import os
import subprocess
from pathlib import Path

from pilot.reliability_history import github, load_report


def failed_sources(report):
    return {(row['source'], row['url'], row.get('race')): row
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
        if report is None or report.get('trigger') != 'scheduled':
            break
        errors = failed_sources(report)
        identities = {(row['source'], row['url'], row.get('race')) for row in report.get('sources', [])}
        for key in list(open_keys):
            if key not in identities or key not in errors:
                open_keys.remove(key)
            else:
                count, _, row = active[key]
                active[key] = (count + 1, run_id, row)
    return active


def recent_reports(repo, current_id):
    response = json.loads(github(f'repos/{repo}/actions/workflows/source-pilot.yml/runs',
                                 branch='main', event='schedule', per_page=100))
    for run in response['workflow_runs']:
        if run['id'] == current_id or run['status'] != 'completed':
            continue
        yield run['id'], load_report(repo, run['id'])


def existing_markers(repo):
    result = subprocess.run(['gh', 'issue', 'list', '--repo', repo, '--state', 'all',
                             '--limit', '200', '--json', 'body'],
                            capture_output=True, text=True, check=True, timeout=30)
    return '\n'.join((issue.get('body') or '') for issue in json.loads(result.stdout))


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
    if current.get('trigger') != 'scheduled' or current.get('input') != 'live':
        return
    current['run_id'] = int(os.environ['GITHUB_RUN_ID'])
    create_issues(args.repo, current, list(recent_reports(args.repo, current['run_id'])),
                  existing_markers(args.repo))


if __name__ == '__main__':
    main()
