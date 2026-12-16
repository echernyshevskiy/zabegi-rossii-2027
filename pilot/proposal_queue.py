"""Открытые заявки участников: ссылки на знакомые площадки идут в автодобавление, остальные ждут разбора.

Решение владельца 16.12.2026. Заявка со ссылкой на RussiaRunning, MyRace или Limetime становится
кандидатом в новые старты (`pilot/new_races.py`) на тех же правилах, что и находки агрегаторов:
полная карточка первоисточника, проверка названия и города, без ИИ. Всё остальное — «ждёт разбора»:
метка на задаче и строка в ежедневной сводке, пока исполнитель не подготовит PR вручную.

Список заявок читается из GitHub отдельным шагом (`python -m pilot.proposal_queue fetch`) и
кладётся в `.pilot/proposals.json`; сборщик дальше работает только с этим файлом.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

PATH = Path('.pilot/proposals.json')
AUTOMATIC_LABEL = 'автодобавление'
MANUAL_LABEL = 'ждёт разбора'
STALE_DAYS = 7


def platform(url):
    """Маршрут сборщика для ссылки участника или None, если площадка не читается автоматически."""
    # Без pilot.new_races и bs4: функцию вызывает и проверка заявок, где библиотеки не ставятся.
    from pilot.platform_routes import route
    providers = json.loads((Path(__file__).with_name('new_race_rules.json')).read_text(encoding='utf-8'))['automatic_providers']
    found = route(url) if isinstance(url, str) else None
    return found if found and found['provider'] in providers else None


def fetch(repo):
    from pilot.proposal_inbox import api, flatten, parse_proposal
    owner = repo.split('/')[0]
    result = []
    for issue in flatten(api(f'repos/{repo}/issues?state=open&per_page=100')):
        try:
            proposal = parse_proposal(issue, owner)
        except (ValueError, TypeError):
            continue  # Изменённая или чужая заявка в автоматику не попадает.
        if not proposal:
            continue
        result.append(dict(issue=issue['number'], created_at=issue['created_at'], request_id=proposal['request_id'],
                           proposal_digest=proposal['digest'], name=proposal['data']['name'],
                           place=proposal['data']['place'], date=proposal['data']['date'],
                           source=proposal['data']['source']))
    return sorted(result, key=lambda p: p['issue'])


def load(path=PATH):
    if not Path(path).exists():
        return []
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    return value if isinstance(value, list) else []


def pending(proposals, now=None, new_races=None):
    """Строки для ежедневной сводки: что ждёт, сколько дней и чем кончилась попытка сборщика."""
    now = now or datetime.now(timezone.utc)
    entries = (new_races or {}).get('entries', {})
    rows = []
    for p in proposals:
        days = max(0, (now - datetime.fromisoformat(p['created_at'].replace('Z', '+00:00'))).days)
        entry = entries.get('proposal:' + p['request_id'], {})
        rows.append(dict(issue=p['issue'], name=p['name'], days=days,
                         automatic=bool(platform(p['source'])), stale=days >= STALE_DAYS,
                         disposition=entry.get('disposition', ''), reason=entry.get('reason', '')))
    return rows


def render(rows, repo):
    def table_cell(text):  # без pilot.review_queue: модуль должен обходиться стандартной библиотекой
        return ' '.join(str(text).replace('|', '/').replace('[', '(').replace(']', ')').split())
    if not rows:
        return []
    lines = ['**Заявки участников**', '']
    for r in rows:
        if r.get('disposition') == 'closed':
            # Дубль или повтор: сборщик нашёл старт в календаре. Заявку закрывает человек.
            state = table_cell(r['reason'] or 'старт уже есть в календаре') + ' — заявку можно закрыть'
        elif r.get('disposition') == 'weekly':
            state = 'ждёт ручного разбора: сборщик не смог добавить (' + table_cell(r['reason']) + ')'
        elif r.get('disposition') == 'automatic':
            state = 'добавляется автоматическим PR'
        elif r['automatic']:
            state = 'ссылка на знакомую площадку — добавится автоматически, если карточка полная'
        else:
            state = 'ждёт ручного разбора'
        mark = '⚠ ' if r['stale'] else ''
        lines.append(f"- {mark}[#{r['issue']}](https://github.com/{repo}/issues/{r['issue']}) "
                     f"{table_cell(r['name'])} — {state}, дней: {r['days']}.")
    return lines + ['']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['fetch'])
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY'))
    args = parser.parse_args()
    PATH.parent.mkdir(exist_ok=True)
    try:
        proposals = fetch(args.repo)
    except Exception as error:  # Сбой чтения заявок не должен останавливать проверку источников.
        print(f'Заявки участников не прочитаны: {error}')
        proposals = []
    PATH.write_text(json.dumps(proposals, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Открытых заявок: {len(proposals)}, со знакомой площадкой: {sum(bool(platform(p["source"])) for p in proposals)}.')


if __name__ == '__main__':
    main()
