"""Keep compact collector quality measurements independently of expiring artifacts."""

from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import json

from pilot.auto_apply import moscow_day


def update_history(previous, report, queue, previous_queue, run_url=''):
    if previous and (previous.get('version') != 1 or not isinstance(previous.get('runs'), list)):
        raise ValueError('Unsupported quality history')
    runs = list(previous.get('runs', []))
    if report.get('input') != 'live' or not report.get('day'):
        return {'version': 1, 'runs': runs}
    day = date.fromisoformat(report['day'])
    checked = max((item.get('checked_at', '') for item in report['sources']), default='')
    identity = run_url or sha256(json.dumps([report['day'], report.get('snapshot'), checked]).encode()).hexdigest()
    sources = {item['source']: item.get('status', 'error' if 'error' in item else 'observed')
               for item in report['sources']}
    entries = queue.get('entries', {})
    old = previous_queue.get('entries', {})
    pending = {key for key, item in entries.items() if item['status'] == 'pending'}
    old_pending = {key for key, item in old.items() if item['status'] == 'pending'}
    ages = [(day - moscow_day(entries[key]['first_seen'])).days for key in pending]
    row = {'id': identity, 'day': report['day'], 'checked_at': checked, 'url': run_url,
           'trigger': report.get('trigger', 'manual'), 'status': report.get('status', 'unknown'),
           'workflow_event': report.get('workflow_event', 'unknown'),
           'coverage': report.get('coverage', {}), 'sources': sources, 'queue_known': 'entries' in queue,
           'pending': len(pending), 'new_pending': len(pending - old_pending),
           'resolved': sum(item['status'] == 'resolved' and key in old_pending for key, item in entries.items()),
           'dismissed': sum(item['status'] == 'dismissed' for item in entries.values()),
           'pending_by_field': dict(Counter(entries[key]['field'] for key in pending)),
           'oldest_pending_days': max(ages, default=0)}
    runs = [item for item in runs if item['id'] != identity] + [row]
    last_day = max(date.fromisoformat(item['day']) for item in runs)
    runs = [item for item in runs if date.fromisoformat(item['day']) >= last_day - timedelta(days=90)]
    return {'version': 1, 'runs': sorted(runs, key=lambda item: (item['day'], item['checked_at'], item['id']))}


def render_history(state):
    runs = state.get('runs', [])
    lines = ['# Качество сборщика', '',
             'История хранится 90 дней в ветке очереди независимо от срока хранения артефактов. '
             'Учитываются живые сверки. Ручные запуски и резервные повторы указаны отдельно.',
             'Число прочитанных проверок и охват нужно сравнивать вместе с их знаменателями. '
             'Отклонённые редактором записи требуют разбора причины и сами по себе не измеряют число ошибок парсера.',
             '', '| День | Режим | Результат | Охват стартов | Ошибки источников | Очередь | Новых | Закрыто | Отклонено | Возраст старейшего, дни |',
             '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for row in reversed(runs[-40:]):
        coverage = row['coverage']
        counts = Counter(row['sources'].values())
        stamp = f"[{row['day']}]({row['url']})" if row['url'] else row['day']
        values = [stamp, row['trigger'] + ' / ' + row.get('workflow_event', 'unknown'), row['status'],
                  f"{coverage.get('monitored_races', '—')} / {coverage.get('catalog_races', '—')}",
                  f"{counts['error']} / {len(row['sources'])}"]
        values += [str(row[key]) if row['queue_known'] else '—'
                   for key in ('pending', 'new_pending', 'resolved', 'dismissed', 'oldest_pending_days')]
        lines.append('| ' + ' | '.join(values) + ' |')
    if runs and runs[-1]['queue_known']:
        lines.extend(['', '## Текущая очередь по полям', '', '| Поле | Вопросов |', '|---|---:|'])
        for field, count in sorted(runs[-1]['pending_by_field'].items()):
            lines.append(f'| {field} | {count} |')
    errors = Counter(source for row in runs for source, status in row['sources'].items() if status == 'error')
    if errors:
        lines.extend(['', '## Повторяющиеся ошибки источников', '',
                      '| Источник | Прогонов с ошибкой | Проверок |', '|---|---:|---:|'])
        for source, failures in errors.most_common():
            total = sum(source in row['sources'] for row in runs)
            lines.append(f'| {source} | {failures} | {total} |')
    return '\n'.join(lines) + '\n'
