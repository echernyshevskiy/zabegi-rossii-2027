"""Notify about a scheduled collector gap, keeping only one open issue."""

import argparse
from datetime import datetime, timezone
import json
import os
import re
import subprocess

from pilot.reliability_history import github
from pilot.schedule_health import MOSCOW, assess, timestamp


MARKER = '<!-- source-schedule-gap -->'
TITLE = 'Проверка источников не запускалась больше 30 часов'


def notify(repo, health, *, runner=None):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('Invalid repository')
    if health['hours_since_previous_start'] is None:
        return 'История плановых запусков не найдена; превышение 30 часов не подтверждено.'
    if not health['gap_over_30_hours']:
        return 'Перерыв не превышает 30 часов; задача не требуется.'
    runner = runner or subprocess.run
    result = runner(['gh', 'api', '--method', 'GET', '--paginate', '--slurp',
                     f'repos/{repo}/issues?state=open&per_page=100'],
                    capture_output=True, text=True, check=True, timeout=30)
    for page in json.loads(result.stdout):
        for issue in page:
            if ('pull_request' not in issue and issue.get('state') == 'open'
                    and (MARKER in (issue.get('body') or '') or issue.get('title') == TITLE)):
                return f"Уведомление уже открыто: {issue['html_url']}"
    last = health['previous_scheduled_run']
    started = timestamp(last.get('run_started_at') or last['created_at']).astimezone(MOSCOW)
    checked = timestamp(health['observed_at']).astimezone(MOSCOW)
    body = (f'{MARKER}\n\nПлановый сборщик не запускался больше 30 часов.\n\n'
            f'- Последний плановый старт: {started:%d.%m.%Y %H:%M:%S} МСК.\n'
            f'- Прошло: {health["hours_since_previous_start"]:.1f} ч.\n'
            f'- Проверено: {checked:%d.%m.%Y %H:%M:%S} МСК.\n'
            f'- Последний запуск: {last["html_url"]}\n\n'
            'Проверьте историю Check pilot sources и расписание GitHub Actions. '
            'Ручные запуски не заменяют плановые в этой оценке. '
            'Пока эта задача открыта, повторное уведомление не создаётся. '
            'После восстановления плановых запусков задачу можно закрыть вручную.\n')
    result = runner(['gh', 'api', '--method', 'POST', f'repos/{repo}/issues', '--input', '-'],
                    input=json.dumps({'title': TITLE, 'body': body}, ensure_ascii=False),
                    capture_output=True, text=True, check=True, timeout=30)
    return 'Создано уведомление: ' + json.loads(result.stdout)['html_url']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    args = parser.parse_args()
    runs = json.loads(github(f'repos/{args.repo}/actions/workflows/source-pilot.yml/runs',
                             branch='main', event='schedule', per_page=100))['workflow_runs']
    # Re-read the latest starts here: a collector resuming just before this job
    # must suppress an obsolete alert. This watchdog run never counts as a scan.
    health = assess(runs, datetime.now(timezone.utc))
    message = notify(args.repo, health)
    print(message)
    if path := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(path, 'a', encoding='utf-8') as summary:
            summary.write('## Давность плановых запусков\n\n' + message + '\n')


if __name__ == '__main__':
    main()
