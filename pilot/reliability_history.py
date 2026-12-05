"""Summarize scheduled collector runs by Moscow calendar day."""

import argparse
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile


MOSCOW = timezone(timedelta(hours=3))
MEASUREMENT_START = date(2026, 12, 4)
DAYS = 14
COMPARE_STEP = 'Compare against the published snapshot'
PARTIAL_STEP = 'Record partial source coverage'
SKIPPED_STEP = 'Record skipped backup'


def github(endpoint, **query):
    parameters = [value for key, item in query.items() for value in ('-f', f'{key}={item}')]
    result = subprocess.run(
        ['gh', 'api', '--method', 'GET', endpoint, *parameters], capture_output=True, timeout=20, check=False,
    )
    if result.returncode:
        raise ValueError(f'GitHub API request failed for {endpoint}')
    return result.stdout


def attempt_status(jobs):
    job = next((job for job in jobs if job['name'] == 'compare'), None)
    if not job or job['conclusion'] == 'skipped':
        return None
    steps = {step['name']: step.get('conclusion') for step in job.get('steps', [])}
    if steps.get(SKIPPED_STEP) == 'success':
        return None
    if steps.get(PARTIAL_STEP) == 'success':
        return 'partial'
    step = steps.get(COMPARE_STEP)
    if step in ('success', 'failure'):
        return step
    if job['conclusion'] in ('failure', 'cancelled', 'timed_out'):
        return 'failure'
    return 'pending'


def load_attempt(repo, run):
    run_id = run['id']
    root = f'repos/{repo}/actions/runs/{run_id}'
    try:
        status = attempt_status(json.loads(github(f'{root}/jobs', per_page=100))['jobs'])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        status = 'unknown'
    return {'id': run_id, 'status': status, 'url': run['html_url'], 'created_at': run['created_at']}


def load_report(repo, run_id):
    try:
        artifacts = json.loads(github(f"repos/{repo}/actions/runs/{run_id}/artifacts",
                                      name='source-pilot-report'))['artifacts']
        artifact = next((item for item in artifacts if item['name'] == 'source-pilot-report' and not item['expired']), None)
        if artifact is None:
            return None
        response = github(f"repos/{repo}/actions/artifacts/{artifact['id']}/zip")
        with ZipFile(BytesIO(response)) as archive:
            if archive.getinfo('report.json').file_size > 10_000_000:
                return None
            report = json.loads(archive.read('report.json'))
        return report if isinstance(report, dict) and report.get('input') == 'live' else None
    except (OSError, ValueError, KeyError, BadZipFile, subprocess.TimeoutExpired):
        return None


def load_counts(repo, attempt):
    try:
        report = load_report(repo, attempt['id'])
        if report is None:
            return None
        coverage = report.get('coverage', {})
        return {
            'source_status': coverage.get('source_status') or dict(Counter(
                item.get('status', 'error' if 'error' in item else 'observed') for item in report['sources']
            )),
            'check_status': coverage.get('check_status'),
            'has_source_metrics': 'source_status' in coverage,
        }
    except (TypeError, KeyError):
        return None


def morning_report(repo, branch, today):
    endpoint = f'repos/{repo}/actions/workflows/source-pilot.yml/runs'
    since = datetime.combine(today, time.min, MOSCOW).astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    try:
        response = json.loads(github(endpoint, branch=branch, status='completed', created=f'>={since}', per_page=20))
        for run in response['workflow_runs']:
            # Unrelated manual jobs are never a substitute for a morning run.
            if run['event'] not in ('schedule', 'workflow_dispatch'):
                continue
            if datetime.fromisoformat(run['created_at']).astimezone(MOSCOW).date() != today:
                continue
            report = load_report(repo, run['id'])
            if report and report.get('trigger') == 'morning' and report.get('day') == today.isoformat():
                return report
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        pass
    return None


def daily_attempts(attempts, first, today):
    grouped = {(first + timedelta(days=offset)).isoformat(): [] for offset in range((today - first).days + 1)}
    for attempt in sorted(attempts, key=lambda row: row['created_at']):
        day = datetime.fromisoformat(attempt['created_at']).astimezone(MOSCOW).date().isoformat()
        if day in grouped and attempt['status'] is not None:
            grouped[day].append(attempt)
    rows = []
    for day, entries in grouped.items():
        statuses = Counter(entry['status'] for entry in entries)
        finished = [entry for entry in entries if entry['status'] in ('success', 'partial', 'failure')]
        successful = [entry for entry in finished if entry['status'] == 'success']
        partial = [entry for entry in finished if entry['status'] == 'partial']
        rows.append({
            'date': day, 'current': day == today.isoformat(), 'attempts': dict(statuses),
            'representative': (successful or partial or finished or entries or [None])[-1],
        })
    return rows


def history(repo, branch, today):
    first = max(MEASUREMENT_START, today - timedelta(days=DAYS))
    start = datetime.combine(first, time.min, MOSCOW).astimezone(timezone.utc)
    since = start.isoformat(timespec='seconds').replace('+00:00', 'Z')
    response = json.loads(github(f'repos/{repo}/actions/workflows/source-pilot.yml/runs',
                                 branch=branch, event='schedule', created=f'>={since}', per_page=100))
    if response['total_count'] > len(response['workflow_runs']):
        raise ValueError('The scheduled run list is incomplete')
    with ThreadPoolExecutor(max_workers=4) as executor:
        attempts = list(executor.map(lambda run: load_attempt(repo, run), response['workflow_runs']))
        days = daily_attempts(attempts, first, today)
        counts = executor.map(
            lambda day: load_counts(repo, day['representative'])
            if day['representative'] and day['representative']['status'] in ('success', 'partial', 'failure') else None, days,
        )
        for day, metrics in zip(days, counts):
            day['metrics'] = metrics
    return days


def render_history(days):
    finished = [day for day in days if not day['current']]
    successful_days = sum(bool(day['attempts'].get('success')) for day in finished)
    attempts = Counter()
    for day in finished:
        attempts.update(day['attempts'])
    successful = attempts['success']
    total = successful + attempts['partial'] + attempts['failure']
    network_gaps = attempts['unknown']
    lines = ['## Надёжность проверок по расписанию', '']
    if finished:
        lines.append(f'**{successful_days} из {len(finished)}** завершённых дней по Москве '
                     'с хотя бы одной успешной сверкой.')
    else:
        lines.append('Первый день измерения ещё не завершился по Москве.')
    if total:
        lines.append(f'Успешных сверок среди завершённых попыток — **{successful} из {total}** ({successful / total:.0%}).')
    if attempts['partial']:
        lines.append(f"Частичных сверок — **{attempts['partial']}**.")
    missed = [day['date'] for day in finished if not any(day['attempts'].get(key) for key in
                                                       ('success', 'partial', 'failure', 'pending', 'unknown'))]
    if missed:
        lines.append('**Дни без прогона по расписанию** — ' + ', '.join(missed) + '.')
    if network_gaps:
        lines.append(f'Исход ещё {network_gaps} попыток не удалось прочитать через GitHub API.')
    lines.extend([
        'Ручные запуски и пропущенная резервная проверка не входят в эти показатели. '
        'Сегодняшние данные предварительные. Для сводки за день выбирается последний успешный, '
        'затем последний частичный или последний завершившийся ошибкой прогон.',
        '',
        'Сигналы регистрации вынесены из числа полей с данными в новых отчётах. '
        'В отчётах прежнего формата они могли входить в это число.',
        '',
        '| День (мск) | Сверки | Источники: полные / частичные / ошибки | Поля с данными | Прогон |',
        '|---|---|---:|---:|---|',
    ])
    for day in reversed(days):
        stamp = day['date'] + (' (сегодня)' if day['current'] else '')
        day_counts = Counter(day['attempts'])
        completed = day_counts['success'] + day_counts['partial'] + day_counts['failure']
        status = f"{day_counts['success']} из {completed}" if completed else 'Нет завершённых'
        if day_counts['partial']:
            status += f" · частичных {day_counts['partial']}"
        if day_counts['pending'] or day_counts['unknown']:
            status += ' · есть незавершённые или непроверенные'
        metrics = day['metrics']
        sources = fields = '—'
        if metrics:
            counts = metrics['source_status']
            if metrics['has_source_metrics']:
                sources = ' / '.join(str(counts.get(key, 0)) for key in ('observed', 'partial', 'error'))
            else:
                sources = f"{counts.get('observed', 0)} прочитано, {counts.get('error', 0)} ошибок"
            if checks := metrics['check_status']:
                fields = f"{checks.get('observed', 0)} из {sum(checks.values())}"
                if checks.get('signal'):
                    fields += f" · сигналов {checks['signal']}"
        attempt = day['representative']
        link = f"[Прогон]({attempt['url']})" if attempt else '—'
        lines.append(f'| {stamp} | {status} | {sources} | {fields} | {link} |')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--branch', default='main')
    parser.add_argument('--today', default=datetime.now(MOSCOW).date(), type=date.fromisoformat)
    parser.add_argument('--output', type=Path, default=Path('.pilot/reliability-history.json'))
    parser.add_argument('--morning-output', type=Path, help='Save a same-day morning report for an evening retry')
    args = parser.parse_args()
    if args.morning_output is not None:
        args.morning_output.unlink(missing_ok=True)
        report = morning_report(args.repo, args.branch, args.today)
        if report is not None:
            args.morning_output.parent.mkdir(parents=True, exist_ok=True)
            args.morning_output.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        return 0
    try:
        days = history(args.repo, args.branch, args.today)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        print('## Надёжность проверок по расписанию\n\nИстория GitHub Actions временно недоступна.')
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(days, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(render_history(days))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
