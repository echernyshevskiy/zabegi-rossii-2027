"""One actionable daily issue comment, with permanent revision-bound numbers."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re

from pilot.auto_apply import digest, moscow_day
from pilot.review_transport import ISSUE, api, command, comments, post_once, trusted_comment, write

MARKER = re.compile(r'<!-- catalog-digest:([0-9a-f]{64}) -->')


def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Не подтверждено время сводки')
    return dt


def fresh_state(before=None):
    state = deepcopy(before) if before is not None else dict(version=1, next_number=1, numbers={}, days={})
    if state.get('version') != 1 or type(state.get('next_number')) is not int or state['next_number'] < 1:
        raise ValueError('Неизвестный журнал номеров сводки')
    if not isinstance(state.get('numbers'), dict) or not isinstance(state.get('days'), dict):
        raise ValueError('Повреждён журнал номеров сводки')
    numbers = list(state['numbers'].values())
    if (any(type(n) is not int or n <= 0 for n in numbers) or len(numbers) != len(set(numbers))
            or state['next_number'] <= max(numbers, default=0)):
        raise ValueError('Номера сводки должны быть уникальными и никогда не повторяться')
    return state


def value(value):
    from pilot.review_queue import table_cell
    labels = {'open': 'открыта', 'closed': 'закрыта', 'planned': 'ожидается',
              'soldout': 'лимит исчерпан', 'unknown': 'не подтверждено'}
    if isinstance(value, dict) and 'name' in value and 'date' in value:
        value = f"{value['name']} · {value['date']}"
    text = table_cell(labels.get(value, value) if isinstance(value, str) else value).replace('@', '@\u200b')
    return text if len(text) <= 600 else text[:600] + '…'


def recommendation(row, *, day=None, failures=()):
    if row['field'] not in {'price_rub', 'price_until', 'registration', 'date_range', 'slot_start',
                            'time_limit_min', 'km', 'distances_km'} or row.get('category') != 'change':
        return 'оставить как есть — требуется ручное сопоставление сведений'
    obs = [e for e in row['observations'] if e.get('decision') != 'ignored']
    if day:
        try:
            stale = any(moscow_day(e['checked_at']).isoformat() != day or e['url'] in failures for e in obs)
        except (KeyError, ValueError, TypeError):
            stale = True
        if stale:
            return 'оставить как есть — источник не удалось подтвердить свежими данными'
    if row['field'] in {'slot_start', 'time_limit_min', 'km'} and max((e['rank'] for e in obs), default=0) < 3:
        return 'оставить как есть — нужно подтверждение положения'
    if row['field'] == 'date_range' and max((e['rank'] for e in obs), default=0) < 2:
        return 'оставить как есть — нужно подтверждение организатора или положения'
    if (row.get('proposed') is not None and obs
            and all(e['value'] == row['proposed'] and e.get('decision') != 'review' for e in obs)):
        return 'принять — источники однозначно подтверждают предложенное значение'
    return 'оставить как есть — сведения расходятся или требуют дополнительной проверки'


def subject(row):
    label = row.get('subject') or 'event'
    if row['field'] in {'course_changes', 'regulation_changes', 'schedule_review', 'registration',
                         'lineup', 'distances_km'} or label.startswith(('inventory:', 'regulation:', 'course-')):
        label = 'event'
    return row['race'] + ((' · '+label) if label != 'event' else '')


def prepare(queue, before, day, *, applied=(), attention=(), failures=(), last_scheduled=None):
    from pilot.review_queue import FIELD_NAMES, safe_link, table_cell as raw_cell, review_bucket
    def table_cell(text):
        return raw_cell(text).replace('@', '@\u200b')
    state = fresh_state(before)
    if day in state['days']:
        return state, state['days'][day]
    pending = sorted((r for r in queue['entries'].values() if r['status'] == 'pending'),
                     key=lambda r: (r.get('start') or '9999', r['race'], r['id']))
    documents = [r for r in pending if review_bucket(r) == 'document'
                 or r['field'] in {'regulation_link', 'regulation_revision', 'schedule_review'}]
    questions = [r for r in pending if r not in documents]
    # Health changes alone are news once; pending questions remain actionable daily.
    previous_faults = next((s.get('failures', []) for _, s in sorted(state['days'].items(), reverse=True)
                            if s.get('body')), [])
    news = bool(questions or applied or attention or sorted(failures) != sorted(previous_faults))
    snapshot = dict(day=day, items={}, applied=list(applied), failures=sorted(failures), body='')
    if news:
        lines = [f'Календарь: сводка за {day}', '', '**Применено автоматически за сутки**', '']
        if not applied:
            lines += ['Подтверждённых применённых изменений нет.', '']
        for change in applied:
            url = safe_link(change['url'])
            lines += [f"- {table_cell(change['race'])} · {table_cell(FIELD_NAMES.get(change['field'], change['field']))}: "
                      f"{value(change['old'])} → {value(change['new'])}. [PR]({url})"]
        lines += ['', '**Ждёт вашего решения**', '']
        if questions:
            lines += ['«Стало» — предлагаемое значение, пока ещё не применённое к календарю. '
                      'Если источники расходятся, их значения показаны отдельно.', '',
                      '| № | Забег / дистанция | Что меняется | Было | Стало (предлагается) | Источники | Рекомендация |',
                      '| --- | --- | --- | --- | --- | --- | --- |']
        for row in questions:
            identity = digest([row['id'], row['revision']])
            if identity not in state['numbers']:
                state['numbers'][identity] = state['next_number']
                state['next_number'] += 1
            number = state['numbers'][identity]
            proof = []
            for evidence in row['observations']:
                url = safe_link(evidence.get('url', ''))
                if url and evidence['value'] == row.get('proposed'):
                    text = f'[источник]({url})'
                else:
                    text = f"{value(evidence['value'])} ([источник]({url}))" if url else value(evidence['value'])
                if text not in proof:
                    proof.append(text)
            label = subject(row)
            # Table cells keep literal permanent numbers, including gaps.
            proposed = value(row['proposed']) if row.get('proposed') is not None else 'Нет однозначного значения'
            block = [f"| **{number}** | {table_cell(label)} | "
                     f"{table_cell(FIELD_NAMES.get(row['field'], row['field']))} | "
                     f"{value(row['current'])} | {proposed} | {'; '.join(proof) or '—'} | "
                     f"{recommendation(row, day=day, failures=failures)} |"]
            if sum(map(len, lines + block)) > 48000:
                lines += ['', 'Остальные вопросы остаются в полной очереди; они не получили номеров этой сводки.', '']
                break
            lines += block
            snapshot['items'][str(number)] = dict(id=row['id'], revision=row['revision'])
        lines += ['']
        if not questions:
            lines += ['Новых вопросов к вам нет.', '']
        for pr in attention:
            lines += [f"Требует внимания: [PR календаря]({safe_link(pr['url'])}) — обязательные проверки не завершились успешно.", '']
        last = 'нет подтверждённых сведений' if not last_scheduled else (
            timestamp(last_scheduled).astimezone(timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК'))
        lines += ['**Не требует решения:** '
                  f'документов для еженедельной проверки исполнителем — {len(documents)}; '
                  f'сбоев источников — {len(failures)}; последний плановый запуск — {last}.', '',
                  'Ответьте отдельным комментарием: `принять 1, 3` или `отклонить 2`, '
                  'подставив номера из этой сводки. Номера закреплены за вопросом и его редакцией и не выдаются другим вопросам.', '']
        snapshot['snapshot_id'] = digest({k: snapshot[k] for k in ('day', 'items', 'applied', 'failures')})
        snapshot['body'] = f"<!-- catalog-digest:{snapshot['snapshot_id']} -->\n\n" + '\n'.join(lines)
    state['days'][day] = snapshot
    for old in sorted(state['days'])[:-90]:
        del state['days'][old]
    return state, snapshot


def resolve_numbers(queue, comment, state, posted, created_at):
    match = re.fullmatch(r'(принять|отклонить)\s+(\d+(?:\s*,\s*\d+)*)', comment.strip(), re.I)
    if not match:
        return None
    day = moscow_day(created_at).isoformat()
    snapshot = state.get('days', {}).get(day)
    if not snapshot or not snapshot.get('body'):
        raise ValueError('Для этого дня нет опубликованной сводки. Используйте полный ID из очереди.')
    published = [p for p in posted if trusted_comment(p)
                 and p['body'].replace('\r\n', '\n').strip() == snapshot['body'].replace('\r\n', '\n').strip()
                 and timestamp(p['created_at']) <= timestamp(created_at)]
    if not published:
        raise ValueError('Сводка ещё не опубликована или была изменена; короткие номера не применены.')
    numbers = list(dict.fromkeys(re.findall(r'\d+', match.group(2))))
    rows = []
    for number in numbers:
        selected = snapshot['items'].get(number)
        if not selected:
            raise ValueError('Такого номера нет в сводке этого дня; вчерашний номер не применяется к другому вопросу.')
        row = queue['entries'].get(selected['id'])
        if not row or row['revision'] != selected['revision'] or row['status'] != 'pending':
            raise ValueError('Вопрос обновился или уже решён. Старое решение не применено; он появится в следующей сводке.')
        rows.append(row)
    return match.group(1).lower(), rows


def recent_changes(repo, auto_state, owner_state, now):
    """Read actual merges, not just prepared plans; include red pending auto PRs."""
    applied, attention = [], []
    since = now - timedelta(days=1)
    for kind, state in [('auto', auto_state), ('owner', owner_state)]:
        for key, plan in state.get('proposals', {}).items():
            if plan.get('outcome') == 'closed':
                continue
            if plan.get('outcome') == 'merged':
                if timestamp(plan['merged_at']) < since:
                    continue
                if plan.get('merged_automatically') is True:
                    applied.extend(dict(c, url=plan['url']) for c in plan.get('changes', []))
                    continue
                if plan.get('merged_automatically') is False:
                    continue
            branch = ('pilot/auto-' + key) if kind == 'auto' else plan['branch']
            prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', branch,
                                     '--state', 'all', '--json', 'url,state,mergedAt,mergedBy,author,statusCheckRollup'))
            for pr in prs:
                author, merger = pr.get('author') or {}, pr.get('mergedBy') or {}
                def login(actor):
                    return actor.get('login', '').removeprefix('app/').removesuffix('[bot]')
                automatic = bool(author.get('is_bot') and merger.get('is_bot') and login(author) == login(merger))
                if pr.get('mergedAt'):
                    plan.update(outcome='merged', merged_at=pr['mergedAt'], url=pr['url'], merged_automatically=automatic)
                elif pr['state'] == 'CLOSED':
                    plan['outcome'] = 'closed'
                if pr.get('mergedAt') and timestamp(pr['mergedAt']) >= since and automatic:
                    for change in plan.get('changes', []):
                        applied.append(dict(change, url=pr['url']))
                elif pr['state'] == 'OPEN' and any((s.get('conclusion') in {'FAILURE', 'CANCELLED', 'TIMED_OUT'}
                                                   or s.get('state') in {'FAILURE', 'ERROR'}) for s in pr.get('statusCheckRollup') or []):
                    attention.append(pr)
    return applied, attention


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'publish', 'reply'])
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY'))
    parser.add_argument('--comment-id', type=int)
    parser.add_argument('--out-dir', type=Path, default=Path('.pilot'))
    args = parser.parse_args()
    folder = args.out_dir
    def read(name, default):
        path = folder / name
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    if args.mode == 'prepare':
        report = read('report.json', {})
        now = datetime.now(timezone.utc)
        owner_state = read('previous-owner-state.json', dict(version=1, proposals={}, latest={}))
        applied, attention = recent_changes(args.repo, read('auto-state.json', {}), owner_state, now)
        (folder / 'owner-state.json').write_text(json.dumps(owner_state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        health = read('schedule-health.json', {})
        runs = [health.get('current_run'), health.get('previous_scheduled_run')]
        times = [r.get('run_started_at') or r['created_at'] for r in runs if r]
        state, snapshot = prepare(read('review-state.json', {}), read('previous-digests.json', None),
            report['day'], applied=applied, attention=attention,
            failures=sorted(r['url'] for r in report['sources'] if 'error' in r),
            last_scheduled=max(times, key=timestamp) if times else None)
        (folder / 'daily-digests.json').write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        (folder / 'daily-digest.md').write_text(snapshot['body'], encoding='utf-8')
    elif args.mode == 'publish':
        state = read('daily-digests.json', {})
        snapshot = state.get('days', {}).get(moscow_day(datetime.now(timezone.utc).isoformat()).isoformat(), {})
        if not snapshot.get('body'):
            print('Нет новостей; комментарий не публикуется.')
            return
        # A repeated morning/manual run cannot send a second daily comment.
        day = snapshot['day']
        for row in comments(args.repo):
            if trusted_comment(row) and MARKER.search(row['body']) and moscow_day(row['created_at']).isoformat() == day:
                print('Сводка за сегодня уже опубликована.')
                return
        issue = api(f'repos/{args.repo}/issues/{ISSUE}')
        if issue['state'] != 'open' or '<!-- catalog-review -->' not in (issue.get('body') or ''):
            raise ValueError('Не подтверждена постоянная задача сводки')
        text = ('<!-- catalog-review -->\n\nЕжедневная сводка и решения по календарю. '
                'После сводки отвечайте `принять 1, 3` или `отклонить 2` с её номерами. '
                'Бот перепроверит источники и предложит решение вместе с изменениями одним PR. '
                'Полные ID из очереди также работают.\n\n'
                f'[Полная очередь](https://github.com/{args.repo}/blob/pilot/review-state/README.md). '
                'Свои PR исполнитель не сливает; задача остаётся открытой.')
        write('PATCH', f'repos/{args.repo}/issues/{ISSUE}', dict(title='Календарь: сводка и решения', body=text))
        print(post_once(args.repo, f"<!-- catalog-digest:{snapshot['snapshot_id']} -->", snapshot['body']))
    else:
        if not args.comment_id:
            raise ValueError('Нужен номер комментария')
        path = folder / 'owner-feedback.md'
        if path.exists() and path.read_text(encoding='utf-8').strip():
            print(post_once(args.repo, f'<!-- catalog-owner-reply:{args.comment_id} -->', path.read_text(encoding='utf-8')))


if __name__ == '__main__':
    main()
