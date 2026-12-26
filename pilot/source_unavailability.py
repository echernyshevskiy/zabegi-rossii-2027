"""Track outages and recovery across consecutive full scans.

One open issue per unavailable host.  Its body keeps the affected sources in a
hidden state line; it is rewritten only when that set or its meaning changes.
"""

import argparse
import json
import os
import re
import subprocess
from datetime import datetime
from itertools import chain
from pathlib import Path
from urllib.parse import urlsplit

from pilot.reliability_history import github, load_report


# One issue per source and failure series; still recognised and folded into host issues.
MARKER = re.compile(r'\A<!-- source-unavailable:([a-z0-9-]+):(\d+) -->\r?(?:\n|$)')
SITE_MARKER = re.compile(r'\A<!-- source-unavailable-site:(\S+) -->\r?(?:\n|$)')
STATE = re.compile(r'^<!-- source-unavailable-state:(.*) -->\r?$', re.M)
# Only the workflow writes signals: anybody can open an issue in a public repository.
AUTHOR = 'app/github-actions'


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
    """Return (count, first run ID, source result, first check time) for every current failure.

    Previous reports are ordered newest first. Missing reports or a different
    source identity stop the streak; they cannot prove consecutive failures.
    """
    current_id = int(current['run_id'])
    active = {key: (1, current_id, row, row.get('checked_at')) for key, row in failed_sources(current).items()}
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
                count, _, row, _ = active[key]
                active[key] = (count + 1, run_id, row, errors[key].get('checked_at'))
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
    result = subprocess.run(['gh', 'issue', 'list', '--repo', repo, '--state', 'all', '--limit', '1000',
                             '--json', 'author,body,closedAt,number,state,title'],
                            capture_output=True, encoding='utf-8', check=True, timeout=30)
    return [issue for issue in json.loads(result.stdout)
            if (issue.get('author') or {}).get('login') == AUTHOR
            and (MARKER.match(issue.get('body') or '') or SITE_MARKER.match(issue.get('body') or ''))]


def confirmed_without_offers(row):
    """A recognised page confirmed a known fact; the organizer has not published offers yet."""
    fields = [item for item in row.get('fields', ()) if item.get('field') != 'regulation_links']
    return (any(item.get('not_published') for item in fields)
            and any(item.get('decision') == 'unchanged' for item in fields))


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
                 and (any(item in ('observed', 'signal') for item in row.get('checks', {}).values())
                      or confirmed_without_offers(row)))}


def host_of(url):
    return (urlsplit(url).hostname or '').removeprefix('www.')


def reason_of(row):
    """Return (kind, text); the kind ignores wording that differs between runs."""
    error = str(row.get('error') or 'ошибка без описания')
    if 'host cooldown' in error.casefold():
        return 'cooldown', 'не запрашивалась: пауза после сбоя соседней страницы'
    code = re.search(r'HTTP Error (\d{3})', error)
    if code:
        return f'http-{code[1]}', f'ошибка HTTP {code[1]}'
    if 'timed out' in error.casefold():
        return 'timeout', 'сайт не отвечает (истекло время ожидания)'
    return 'other', 'ошибка: ' + re.sub(r'[`<>\s]+', ' ', error)[:160].strip()


def member_identity(member):
    return member['source'], member['url'], member['race']


def issue_members(issue):
    """Sources listed in a signal of either format, or None if it cannot be read."""
    body = issue.get('body') or ''
    legacy = MARKER.match(body)
    if legacy:
        lines = body.splitlines()
        url = next((line[len('- URL: '):].strip() for line in lines if line.startswith('- URL: ')), None)
        race = next((line[len('- Забег: '):].strip() for line in lines if line.startswith('- Забег: ')), None)
        if not url or race is None or not host_of(url):
            return None
        first = int(legacy[2])
        return [dict(source=legacy[1], url=url, race=None if race == 'общий источник' else race,
                     first=first, since=first, last=first, kind=None, reason=None, recovered=False)]
    state = STATE.search(body)
    try:
        members = json.loads(state[1])
        for member in members:
            member_identity(member), member['first'], member['since'], member['last'], member['recovered']
        return members or None
    except (TypeError, KeyError, ValueError):
        return None


def merge_member(members, member):
    known = members.get(member_identity(member))
    if known is None:
        members[member_identity(member)] = member
        return
    known.update(first=min(known['first'], member['first']), since=max(known['since'], member['since']),
                 last=max(known['last'], member['last']), recovered=known['recovered'] and member['recovered'])


def run_url(repo, run_id):
    return f'https://github.com/{repo}/actions/runs/{run_id}'


def render(repo, host, members, current):
    """Return the title and body of the signal for one host."""
    failing = [member for member in members if not member['recovered']] or members
    broken = {row['url'] for row in failed_sources(current).values()} | {member['url'] for member in failing}
    readable = {row['url'] for row in current.get('sources', [])
                if host_of(row['url']) == host and row['url'] not in broken}
    urls = sorted({member['url'] for member in failing})
    if not readable:
        subject, scope = f'сайт {host}', f'Не читается ни одна проверяемая страница сайта {host}.'
    elif len(urls) == 1:
        subject = f'страница {urls[0]}'
        scope = f'Не читается одна страница: {urls[0]}. Другие страницы сайта читаются, сайт работает.'
    else:
        subject = f'часть страниц {host}'
        scope = f'Не читается часть страниц сайта {host}; остальные его страницы читаются.'
    state = json.dumps(members, ensure_ascii=False, separators=(',', ':'))
    state = state.replace('<', '\\u003c').replace('>', '\\u003e')

    def line(member):
        return (f'- {member["race"] or "общий источник"} (`{member["source"]}`): {member["url"]}'
                + (f' — {member["reason"]}' if member['reason'] and not member['recovered'] else ''))

    parts = [f'<!-- source-unavailable-site:{host} -->', f'<!-- source-unavailable-state:{state} -->', '', scope, '',
             f'- Первый сбой: {run_url(repo, min(member["first"] for member in members))}',
             f'- Последний сбой на момент обновления текста: {run_url(repo, max(member["last"] for member in members))}',
             '', '## Затронутые источники', '']
    parts += [line(member) for member in members if not member['recovered']]
    recovered = [line(member) for member in members if member['recovered']]
    if recovered:
        parts += ['', '## Уже читаются в двух проверках подряд', ''] + recovered
    parts += ['', 'Сигнал один на сайт: новые сбои обновляют этот текст. Он закроется, когда все перечисленные '
              'источники прочитаются в двух полных плановых проверках подряд. '
              'Изменения календаря не публикуются автоматически.', '']
    return f'Источник недоступен: {subject}'[:250], '\n'.join(parts)


def plan_signals(repo, current, preceding, history, issues):
    """Decide which issues to create, rewrite and close. Nothing is written here."""
    current_id = int(current['run_id'])
    previous_id, previous_report = preceding or (None, None)
    read = set()
    if previous_id is not None and previous_id != current_id:
        read = read_sources(current) & read_sources(previous_report)
    present = {source_identity(row) for report in (current, previous_report) if report
               for row in report.get('sources', [])}
    keys = {identity[0] for identity in present}
    streaks = failure_streaks(current, history)
    confirmed = {key: value for key, value in streaks.items() if value[0] >= 2}

    def gone(member):
        # Removed from the registry altogether; a changed address is not "gone".
        return previous_report is not None and member['source'] not in keys

    def recovered(member):
        return member_identity(member) in read and member['first'] < previous_id

    def resolved(members):
        return (any(recovered(member) for member in members)
                and all(recovered(member) or gone(member) for member in members))

    def closing(number):
        return dict(action='close', number=number, reason='completed', comment=(
            'Источник прочитан в двух полных плановых проверках подряд. '
            f'[Первая]({run_url(repo, previous_id)}), [вторая]({run_url(repo, current_id)}).'))

    actions, hosts = [], {}
    for issue in sorted(issues, key=lambda row: row['number']):
        if issue.get('state') != 'OPEN':
            continue
        body = issue.get('body') or ''
        members = issue_members(issue)
        site = SITE_MARKER.match(body)
        host = site[1] if site else members and host_of(members[0]['url'])
        if not host:
            continue
        if members is not None and resolved(members):
            actions.append(closing(issue['number']))
            continue
        hosts.setdefault(host, []).append((issue, members, bool(site)))

    # A signal closed by hand stays closed while the same failure series continues.
    for key, (_, _, _, since) in list(confirmed.items()):
        for issue in issues:
            if (issue.get('state') == 'CLOSED' and since and issue.get('closedAt')
                    and datetime.fromisoformat(since) < datetime.fromisoformat(issue['closedAt'])
                    and key in {member_identity(member) for member in issue_members(issue) or ()}
                    and not any(key == member_identity(member)
                                for entries in hosts.values() for _, members, _ in entries
                                for member in members or ())):
                del confirmed[key]
                break

    failing_hosts = {host_of(key[1]) for key in confirmed}
    for host in sorted(set(hosts) | failing_hosts - {''}):
        entries = sorted(hosts.get(host, ()), key=lambda entry: (not entry[2], entry[0]['number']))
        if any(members is None for _, members, _ in entries):
            continue  # An unreadable signal still counts as the open one; leave it to a person.
        canonical = entries[0] if entries else None
        members = {}
        for _, listed, _ in entries:
            for member in listed:
                merge_member(members, dict(member))
        before = {key: (member['recovered'], member['since'], member['kind'])
                  for key, member in ((member_identity(item), item) for item in (canonical[1] if canonical else ()))}
        failed_now = []
        for key, member in members.items():
            if recovered(member):
                member['recovered'] = True
        for key, (_, first_id, row, _) in confirmed.items():
            if host_of(key[1]) != host:
                continue
            member = members.get(key)
            if member is None:
                member = members[key] = dict(source=key[0], url=key[1], race=key[2], first=first_id,
                                             since=first_id, last=current_id, kind=None, reason=None,
                                             recovered=False)
            elif member['recovered'] or first_id > member['last']:
                member.update(recovered=False, since=first_id)
            kind, text = reason_of(row)
            if member['kind'] is None or kind != 'cooldown':
                member.update(kind=kind, reason=text)
            failed_now.append(member)
        listed = sorted(members.values(), key=lambda member: (member['url'], member['source']))
        if not listed:
            continue
        after = {member_identity(member): (member['recovered'], member['since'], member['kind'])
                 for member in listed}
        title, body = render(repo, host, listed, current)
        changed = (canonical is None or not canonical[2] or after != before
                   or title != canonical[0].get('title'))
        if changed:
            # The link to the latest failure moves only together with a meaningful change.
            for member in failed_now:
                member['last'] = current_id
            title, body = render(repo, host, listed, current)
        if canonical is None:
            actions.append(dict(action='create', host=host, title=title, body=body))
            continue
        number = canonical[0]['number']
        if changed:
            actions.append(dict(action='edit', number=number, title=title, body=body))
        # Duplicates are closed only after the signal that lists their sources is saved.
        actions += [dict(action='close', number=issue['number'], reason='not planned', comment=(
            f'Повтор: по сайту {host} остаётся один сигнал, #{number}, этот источник перечислен там. '
            'Сбой при этом не считается устранённым.')) for issue, _, _ in entries[1:]]
    return actions


def apply_actions(repo, actions, *, runner=None):
    runner = runner or subprocess.run
    for item in actions:
        if item['action'] == 'create':
            command = ['create', '--repo', repo, '--title', item['title'], '--body', item['body']]
        elif item['action'] == 'edit':
            command = ['edit', str(item['number']), '--repo', repo, '--title', item['title'], '--body', item['body']]
        else:
            command = ['close', str(item['number']), '--repo', repo, '--reason', item['reason'],
                       '--comment', item['comment']]
        runner(['gh', 'issue', *command], check=True, timeout=30)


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
    history = chain((preceding,), previous) if preceding else ()
    apply_actions(args.repo, plan_signals(args.repo, current, preceding, history, issues))


if __name__ == '__main__':
    main()
