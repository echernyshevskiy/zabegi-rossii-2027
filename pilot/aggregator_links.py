"""Ссылки «Регистрация» и «Сайт» с карточки забега у get.run (01.01.2027).

В списке get.run таких ссылок нет, и находка без них навсегда оставалась «без площадки регистрации».
Ссылка только подсказывает, где читать карточку: город и дата сверяются на самой площадке.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

EVENT = re.compile(r'https://get\.run/races/europe/russia/(?:[a-z0-9_-]+/){2,3}')
# Прогон идёт 6–7 минут при пределе 18, поэтому чтение ограничено числом страниц и временем.
LIMIT = 60
SECONDS = 90
RECHECK_DAYS = 14
RETRY_DAYS = 1


def parse(raw):
    """Адреса регистрации и сайта забега без рекламных меток."""
    found = []
    for anchor in BeautifulSoup(raw, 'html.parser').select('a.event_register_link[href], a.site_link[href]'):
        parts = urlsplit(anchor['href'].strip())
        if parts.scheme != 'https' or not parts.hostname or parts.hostname == 'get.run' or parts.username:
            continue
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                           if not k.lower().startswith('utm_')])
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ''))
        if url not in found:
            found.append(url)
    return found[:6]


def page(row):
    return next((m['url'] for m in row.get('discovery_members', []) if EVENT.fullmatch(m.get('url') or '')), None)


def with_links(row, entry):
    """Строка очереди, где у записи get.run есть прочитанные ранее ссылки."""
    links = entry.get('links') or {}
    if not links.get('urls'):
        return row
    row = deepcopy(row)
    for member in row.get('discovery_members', []):
        if member.get('url') == links['page']:
            member['primary_urls'] = sorted({*member.get('primary_urls', []), *links['urls']})
    return row


def _due(entry, url, today):
    links = entry.get('links') or {}
    if links.get('page') != url:
        return True
    from pilot.platform_routes import route
    if any(route(u) for u in links.get('urls', [])):
        return False
    age = (today - date.fromisoformat(links['on'])).days
    return age >= (RETRY_DAYS if links.get('failed') else RECHECK_DAYS)


def collect(entries, rows, fetch, day):
    """Дочитывает карточки ближайших находок без площадки. Пишет ссылки в ``entry['links']``."""
    from pilot.discovery_primary import target
    today = date.fromisoformat(day)
    wanted = []
    for row in rows:
        url = page(row)
        if url and (row.get('start') or '') >= day and _due(entries[row['id']], url, today) and not target(row):
            wanted.append((row.get('start'), row['id'], url))
    stop = time.monotonic() + SECONDS

    def read(item):
        _, key, url = item
        if time.monotonic() > stop:
            return None
        try:
            return key, dict(page=url, on=day, urls=parse(fetch(url)))
        except Exception:
            return key, dict(page=url, on=day, urls=[], failed=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(read, sorted(wanted)[:LIMIT]):
            if result:
                entries[result[0]]['links'] = result[1]
