"""Справочная строка в сводке: у ближайшего старта заменили файл положения.

Узкое исключение из решения 14.12.2026 (см. pilot/scope_policy.py), согласовано владельцем
25.12.2026. Это не вопрос: очередь, счётчики, задачи и данные календаря не меняются.

Замена — когда официальная страница, где был наш файл, показывает вместо него другой.
Файл организатора и файл площадки, которые лежат рядом на разных сайтах, заменой не считаются.
"""
from datetime import date
import re
from urllib.parse import unquote, urlsplit

from pilot.review_queue import safe_link, table_cell

WINDOW_DAYS = 30
# Сколько опубликованных сводок повторяет одну строку, если файл так и не сверили.
SHOWS = 3
LIMIT = 10
AGGREGATORS = {'toplist.run', 'probeg.org'}
# Облачные хранилища — не издатель: чужой файл в том же облаке ничего не говорит о замене.
STORAGE = {'google', 'yadisk'}
YANDEX = {'disk.yandex.ru', 'disk.360.yandex.ru', 'disk.yandex.com', 'disk.360.yandex.com', 'yadi.sk'}
REGULATION = re.compile(r'положени|регламент|regulation|polozhen|reglament', re.I)
OTHER = re.compile(r'согласи|оферт|справк|расписк|персональн|конфиденц|страхов|доверенност|consent|waiver|soglasie|oferta|spravka', re.I)


def key_of(url):
    from pilot.document_monitor import document_key
    try:
        return document_key(url)
    except (ValueError, TypeError, AttributeError):
        return None


def host(url):
    return (urlsplit(url).hostname or '').removeprefix('www.')


def family(key):
    if key.startswith(('rr:', 'google:')):
        return 'rr' if key.startswith('rr:') else 'google'
    name = host(key)
    return 'yadisk' if name in YANDEX else name


def known_keys(race, reviewed):
    """Что записано у нас: ссылка календаря и сверенная запись реестра."""
    urls = (race.get('regulation_url'), reviewed.get(str(race['id']), {}).get('url'))
    return {key_of(url) for url in urls if url} - {None}


def official_origins(batch, definitions):
    for source, links in batch['origins'].items():
        definition = definitions.get(source)
        if definition and not source.startswith('toplist') and host(definition.url) not in AGGREGATORS:
            yield source, {key: url for key, url in links.items() if host(url) not in AGGREGATORS}


def carriers(batches, state, reviewed):
    """Какие страницы показывали наш файл: чтобы заметить переезд на другой сайт или в другое облако."""
    result = {}
    for rid, batch in batches.items():
        known = known_keys(batch['race'], reviewed)
        saved = {source: key for source, key in state.get('notice_carriers', {}).get(rid, {}).items() if key in known}
        before = state.get('races', {}).get(rid, {}).get('origins', {})
        for origins in (before, batch['origins']):
            for source, links in origins.items():
                if match := sorted(known & set(links)):
                    saved[source] = match[0]
        if saved:
            result[rid] = saved
    return result


def find(batches, carried, latest, definitions, reviewed, day):
    """Не больше одной строки на старт; latest — прочитанные документы по номеру старта и ключу."""
    if not day:
        return []
    today = date.fromisoformat(day)
    rows = []
    for rid, batch in batches.items():
        race = batch['race']
        known = known_keys(race, reviewed)
        if not known or not 0 <= (date.fromisoformat(race['dates'][0]) - today).days <= WINDOW_DAYS:
            continue
        documents = latest.get(rid, {})
        same = {reviewed.get(rid, {}).get('sha256')}
        same.update(documents.get(key, {}).get('sha256') for key in known)
        same.discard(None)
        found = {}
        for source, links in official_origins(batch, definitions):
            if known & set(links):
                continue
            for key, url in links.items():
                moved = source in carried.get(rid, {})
                beside = family(key) not in STORAGE and family(key) in {family(k) for k in known}
                if not (moved or beside):
                    continue
                info = documents.get(key, {})
                name = unquote(url)
                if (info.get('sha256') in same or info.get('diagnostic_only') or info.get('validation') == 'out_of_scope'
                        or not REGULATION.search(name)
                        and (OTHER.search(name) or info.get('validation') == 'regulation_unconfirmed')):
                    continue
                found[key] = url
        if found:
            key = min(found, key=lambda k: (documents.get(k, {}).get('validation') != 'valid', k))
            rows.append(dict(race_id=int(rid), race=race['name'], date=race['dates'][0], key=key, url=found[key]))
    return sorted(rows, key=lambda r: (r['date'], r['race_id']))


def due(rows, shown, day):
    """Строки для сегодняшней сводки; shown — прежние опубликованные сводки."""
    counts = {}
    for snapshot in shown:
        for row in snapshot.get('regulation_notices', []):
            counts[row['race_id'], row['key']] = counts.get((row['race_id'], row['key']), 0) + 1
    return [row for row in rows
            if row['date'] >= day and counts.get((row['race_id'], row['key']), 0) < SHOWS][:LIMIT]


def render(rows):
    if not rows:
        return []
    lines = ['**Справка: у ближайших стартов новый файл положения** (отвечать не нужно)', '']
    for row in rows:
        name = table_cell(row['race']).replace('@', '@\u200b')[:240]
        when = date.fromisoformat(row['date']).strftime('%d.%m.%Y')
        lines.append(f"- {name}, {when}: файл заменён, содержимое не сверено. [Новый файл]({safe_link(row['url'])})")
    return lines + ['']
