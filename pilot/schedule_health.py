"""Read-only evidence of scheduled collector starts and long gaps."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess


MOSCOW = timezone(timedelta(hours=3))
CRONS = {'17 1 * * *': (1, 17), '41 9 * * *': (9, 41), '13 17 * * *': (17, 13)}


def timestamp(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Run timestamp must include its timezone')
    return result.astimezone(timezone.utc)


def expected_slot(cron, started):
    """Closest preceding daily slot; inference cannot resolve delays over 24h."""
    if cron not in CRONS:
        return None
    hour, minute = CRONS[cron]
    slot = started.astimezone(timezone.utc).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot - timedelta(days=1) if slot > started else slot


def assess(runs, now, *, current_id=None, cron=''):
    scheduled = [r for r in runs if r.get('event') == 'schedule' and r.get('head_branch') == 'main']
    previous = [r for r in scheduled if str(r['id']) != str(current_id)
                and timestamp(r.get('run_started_at') or r['created_at']) <= now]
    last = max(previous, key=lambda r: timestamp(r.get('run_started_at') or r['created_at']), default=None)
    current = next((r for r in scheduled if str(r['id']) == str(current_id)), None)
    age = (now - timestamp(last.get('run_started_at') or last['created_at'])).total_seconds() / 3600 if last else None
    started = timestamp(current.get('run_started_at') or current['created_at']) if current else now
    slot = expected_slot(cron, started) if current else None
    return {'observed_at': now.isoformat(), 'previous_scheduled_run': last,
            'hours_since_previous_start': age, 'gap_over_30_hours': age is not None and age > 30,
            'current_run': current, 'schedule_cron': cron or None,
            'inferred_scheduled_for': slot.isoformat() if slot else None,
            'inference_limit': 'Closest preceding slot only; delays over 24h are ambiguous.'}


def render(health):
    lines = ['## Плановые запуски сборщика', '']
    last = health['previous_scheduled_run']
    if last:
        start = timestamp(last.get('run_started_at') or last['created_at']).astimezone(MOSCOW)
        lines.append(f"Предыдущий плановый старт: [{start:%d.%m.%Y %H:%M:%S} МСК]({last['html_url']}).")
        lines.append(f"С него прошло {health['hours_since_previous_start']:.1f} ч. Ручные запуски не засчитываются.")
        if health['gap_over_30_hours']:
            lines += ['', '**Внимание: перерыв между плановыми запусками превысил 30 часов.**']
    else:
        lines.append('Плановые запуски в доступной истории не найдены; давность подтвердить нельзя.')
    if health['current_run']:
        lines += ['', f"Событие текущего планового запуска (UTC): `{health['schedule_cron']}`."]
        if health['inferred_scheduled_for']:
            slot = timestamp(health['inferred_scheduled_for']).astimezone(MOSCOW)
            lines.append(f'Ближайшее предыдущее время этого расписания: {slot:%d.%m.%Y %H:%M} МСК.')
            lines.append('Привязка к дню расчётная; задержки более суток требуют отдельного разбора.')
    lines += ['', 'Если запуски совсем прекратятся, смотрите дату «Актуальность» на сайте; '
              'сводка Actions появится только при очередном запуске.']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--output', type=Path, default=Path('.pilot/schedule-health.json'))
    args = parser.parse_args()
    response = subprocess.check_output([
        'gh', 'api', '--method', 'GET', f'repos/{args.repo}/actions/workflows/source-pilot.yml/runs',
        '-f', 'branch=main', '-f', 'event=schedule', '-f', 'per_page=100'], timeout=30)
    health = assess(json.loads(response)['workflow_runs'], datetime.now(timezone.utc),
                    current_id=os.environ.get('GITHUB_RUN_ID'), cron=os.environ.get('SCHEDULE_CRON', ''))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(health, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(render(health), end='')


if __name__ == '__main__':
    main()
