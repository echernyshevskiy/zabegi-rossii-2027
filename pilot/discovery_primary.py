"""Bounded deterministic verification of reviewed primary-source layouts.

Does not approve candidates, write catalogue data, or treat an aggregator as an
independent confirmation. Failed attempts retain the previous successful facts.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import gzip
import hashlib
import http.client
from io import BytesIO
import json
from pathlib import Path
import re
import socket
import ssl
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from pilot import aggregator_links
from pilot.calendar_discovery import dated
from pilot.check_sources import SOURCE_REGISTRY, event_url_key, location_key, race_name_key
from pilot.proposal_inbox import public_target
from pilot.zabeg_series import formats_url
from pilot.primary_platforms import route as platform_route, reviewed_url, russiarunning, racetime, regplace, grom


HERO_URL = 'https://xn--80acghh.xn--p1ai/cities.json'
MAX_BYTES = 2_000_000
# Карточки grom.place несут картинки прямо в странице (до 4,6 МБ, 23.12.2026).
HOST_LIMITS = {'grom.place': 8_000_000}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def target(row):
    reviewed = {}
    for member in row.get('discovery_members', []):
        rule = SOURCE_REGISTRY.get('discovery_primary_links', {}).get(member['url'])
        if (rule and member.get('source') == rule['source'] and row['start'] == rule['date']
                and all(member.get(k) == rule[k] for k in ('name', 'place', 'date'))):
            found = platform_route(rule['primary_url'])
            if found:
                reviewed[found['url']] = dict(found, name=rule['primary_name'], place=rule['place'])
    if reviewed and any(m.get('source') in ('zabeg-index', 'ironstar-index')
                        for m in row.get('discovery_members', [])):
        return dict(provider='ambiguous_links', url='')
    for member in row.get('discovery_members', []):
        if member['source'] == 'zabeg-index':
            return dict(provider='zabeg', url=HERO_URL, name=member['name'], place=member['place'])
        if member['source'] == 'ironstar-index':
            p = urlsplit(member['url'])
            if p.scheme == 'https' and p.netloc == 'iron-star.com' and not p.query and not p.fragment:
                if re.fullmatch(r'/event/starkids-[a-z0-9-]+-2027', p.path):
                    return dict(provider='children', url=member['url'])
                if re.fullmatch(r'/event/(?:manstar|ironlady)-[a-z0-9-]+-2027', p.path):
                    return dict(provider='ironstar', url=member['url'], name=member['name'], place=member['place'])
    platforms = {}
    for member in row.get('discovery_members', []):
        for url in [member['url'], *member.get('primary_urls', [])]:
            found = platform_route(url)
            if found:
                platforms[found['url']] = dict(found, name=member['name'], place=member['place'])
                if url != member['url'] and url in member.get('primary_urls', []):
                    # Ссылка «Регистрация»/«Сайт» с карточки этого же старта у агрегатора (18.12.2026):
                    # название на площадке может быть записано иначе, сверяются город и дата.
                    platforms[found['url']].update(direct=True, date=member['date'])
    # Exact reviewed links supplement discovery, never override another event's
    # primary URL. A conflict still takes the ordinary ambiguous-links path.
    platforms.update(reviewed)
    if len(platforms) == 1:
        return next(iter(platforms.values()))
    if platforms:
        return dict(provider='ambiguous_links', url='')
    return None


def request(url):
    """Reviewed routes only; validate/pin public IP, no redirects, bounded gzip."""
    hero_formats = formats_url(url)
    if (url != HERO_URL and not hero_formats and not re.fullmatch(r'https://iron-star\.com/event/(?:manstar|ironlady)-[a-z0-9-]+-2027', url)
            and not aggregator_links.EVENT.fullmatch(url) and not reviewed_url(url)):
        raise ValueError('Primary-source route is not reviewed')
    parsed, address = public_target(url)
    connection = http.client.HTTPSConnection(parsed.hostname, timeout=25)
    try:
        context = ssl.create_default_context()
        minimum_version = context.minimum_version
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if minimum_version > ssl.TLSVersion.TLSv1_2:
            context.minimum_version = minimum_version
        connection.sock = context.wrap_socket(
            socket.create_connection((address, 443), timeout=15), server_hostname=parsed.hostname)
        connection.sock.settimeout(25)
        json_resource = url == HERO_URL or hero_formats or parsed.path == '/api/events/detailedEvent'
        connection.request('GET', parsed.path + ('?' + parsed.query if parsed.query else ''), headers={'User-Agent': 'RunningCalendarPrimaryCheck/1.0',
                           'Accept': 'application/json' if json_resource else 'text/html',
                           'Accept-Encoding': 'gzip', 'Accept-Language': 'ru-RU,ru;q=0.9'})
        response = connection.getresponse()
        expected = 'application/json' if json_resource else 'text/html'
        if response.status != 200 or expected not in response.getheader('Content-Type', '').lower():
            raise ValueError('Primary source did not return the reviewed content type with HTTP 200')
        limit = HOST_LIMITS.get(parsed.hostname, MAX_BYTES)
        raw = response.read(limit + 1)
        length = response.getheader('Content-Length', '')
        if length.isdecimal() and len(raw) < int(length):
            raise ValueError('Truncated primary-source response')
        if response.getheader('Content-Encoding', '').lower() == 'gzip':
            with gzip.GzipFile(fileobj=BytesIO(raw)) as reader:
                raw = reader.read(limit + 1)
        if not raw.strip() or len(raw) > limit:
            raise ValueError('Empty or oversized primary source')
        return raw
    finally:
        connection.close()


def ironstar(data, expected):
    if not re.search(br'</html\s*>\s*$', data.strip(), re.I):
        raise ValueError('Incomplete primary HTML')
    page = BeautifulSoup(data, 'html.parser')
    events, organizations = [], []
    for script in page.select('script[type="application/ld+json"]'):
        block = json.loads(script.get_text())
        if isinstance(block, dict) and block.get('@type') == 'Event':
            events.append(block)
        if isinstance(block, dict) and block.get('@type') == 'Organization':
            organizations.append(block.get('name'))
    headings = page.select('h1')
    cards = page.select('.content-block-aside .event-short-card')
    if len(events) != 1 or len(headings) != 1 or len(cards) != 1 or 'IRONSTAR' not in organizations:
        raise ValueError('Primary event scope is missing or ambiguous')
    event, card = events[0], cards[0]
    if event.get('eventStatus') not in (None, 'https://schema.org/EventScheduled', 'http://schema.org/EventScheduled'):
        raise ValueError('Primary event has a cancellation, postponement or unreviewed status')
    name = event.get('name', '')
    if race_name_key(name) != race_name_key(expected['name']) or race_name_key(text(headings[0])) != race_name_key(name):
        raise ValueError('Primary event name does not match the candidate and heading')
    if event_url_key(urljoin(expected['url'], event.get('url', ''))) != event_url_key(expected['url']):
        raise ValueError('Primary event URL does not identify the selected event')
    start = datetime.fromisoformat(event['startDate'])
    if start.year != 2027 or start.tzinfo is None:
        raise ValueError('Primary event year/timezone is not explicit')
    day = start.date().isoformat()
    dates = card.select('.date')
    places = card.select('.place')
    location = event.get('location', {})
    if not isinstance(location, dict) or len(dates) != 1 or len(places) != 1:
        raise ValueError('Primary date/place scope changed')
    place = location.get('name', '')
    if dated(text(dates[0])) != day:
        raise ValueError('Structured and visible dates disagree')
    if location_key(place) != location_key(text(places[0])) or location_key(place) != location_key(expected['place']):
        raise ValueError('Primary place does not match candidate and visible card')
    article = page.select_one('.event-page__main article.article-content')
    if re.search(r'(?:забег|соревнование|старт|гонка)\s+(?:отмен[её]н|перенес[её]н)', text(article), re.I):
        raise ValueError('Primary event cancellation/postponement text requires review')
    values = set(re.findall(r'ДИСТАНЦИЯ\s*[—–:-]?\s*(\d+(?:[.,]\d+)?)\s*км', text(article), re.I))
    distances = [float(km.replace(',', '.')) for km in sorted(values)]
    if distances != [5.0]:
        raise ValueError('Reviewed standalone running distance is not explicit')
    # The same JSON-LD time occurs on multiple events. It is not a programme.
    # Blank registration href, countdown or displayed price is not availability.
    links = [urljoin(expected['url'], a['href']) for a in page.select('.event-page__main a[href]')
             if re.search(r'положение|регламент', text(a), re.I)]
    return dict(name=' '.join(name.split()), dates=[day, day], place=place, organizer='IRONSTAR',
                distances_km=distances, regulation_links=links)


def zabeg(data, expected):
    payload = json.loads(data)
    if not isinstance(payload, dict) or not isinstance(payload.get('values'), list):
        raise ValueError('Public city list missing')
    matches = [e for e in payload['values'] if isinstance(e, dict) and e.get('public') is True
               and e.get('event_public_id') == 'zabeg2027' and isinstance(e.get('city'), dict)
               and location_key(e['city'].get('name_ru', '')) == location_key(expected['place'])]
    if len(matches) != 1:
        raise ValueError('Published city identity is missing or ambiguous')
    entry = matches[0]
    if not entry['city'].get('okato') or not re.fullmatch(r'zabeg2027_\d+(?:_\d+)?', entry.get('public_id', '')):
        raise ValueError('Published Russian city identity changed')
    name = 'ЗаБег.РФ · ' + entry['city']['name_ru']
    if race_name_key(name) != race_name_key(expected['name']):
        raise ValueError('Published city name differs from candidate')
    day = dated(entry.get('start_time', '').split('T')[0])
    if not day or not day.startswith('2027-'):
        raise ValueError('City event has no explicit date in 2027')
    legal = entry.get('info', {}).get('legals')
    links = [urljoin(HERO_URL, legal)] if isinstance(legal, str) and re.fullmatch(r'/uploads/[a-f0-9]+\.(?:docx|pdf|doc)', legal) else []
    return dict(name=name, dates=[day, day], place=entry['city']['name_ru'], organizer='Лига Героев',
                distances_km=[], regulation_links=links)


def update(queue, previous=None, *, load=request, now=None, max_requests=10):
    previous = previous or {}
    if previous and (previous.get('version') != 1 or not isinstance(previous.get('entries'), dict)):
        raise ValueError('Unsupported primary verification state')
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    extractor = hashlib.sha256(Path(__file__).read_bytes() + Path(__file__).with_name('primary_platforms.py').read_bytes()).hexdigest()
    entries = dict(previous.get('entries', {}))
    selected, routes = {}, {}
    def priority(pair):
        key, row = pair
        old = entries.get(key, {})
        latest = old.get('latest', {})
        last = old.get('last_attempt_at') or (latest.get('checked_at', '') if latest.get('url') else '')
        return last, row['start'], key
    rows = sorted(((k, r) for k, r in queue['entries'].items() if r['status'] == 'pending' and r['category'] == 'new'),
                  key=priority)
    active = []
    for key, row in rows:
        active.append(key)
        route = target(row)
        signature = fingerprint([row['start'], row.get('discovery_members', []), route, extractor])
        old = entries.get(key, {})
        item = dict(old, candidate_signature=signature)
        entries[key] = item
        if route is None or route['provider'] in ('children', 'ambiguous_links'):
            status = 'children_only' if route and route['provider'] == 'children' else 'needs_adapter'
            reason = ('Самостоятельный детский старт; нужен отдельный редакторский отбор' if status == 'children_only' else
                      'Несколько разных первичных ссылок требуют сопоставления' if route else 'Нет проверенного адаптера первоисточника')
            item['latest'] = dict(status=status, checked_at=stamp, reason=reason)
            continue
        success = old.get('last_success', {})
        if (old.get('candidate_signature') == signature and success.get('candidate_signature') == signature
                and now - timedelta(hours=6) <= datetime.fromisoformat(success['checked_at']) <= now):
            item['latest'] = dict(success, status='cached')
            continue
        if route['url'] not in routes and len(routes) >= max_requests:
            item['latest'] = dict(status='deferred', checked_at=stamp, reason='Достигнут лимит запросов за прогон')
            continue
        routes.setdefault(route['url'], None)
        selected[key] = (row, route)
    def attempt(url):
        try:
            return load(url), None
        except Exception as error:
            # No request headers, raw response or user-supplied exception text in logs.
            reason = type(error).__name__
            if isinstance(error, OSError) and type(error.errno) is int:
                reason += f' errno={error.errno}'
            return None, reason
    with ThreadPoolExecutor(max_workers=3) as pool:
        for url, result in zip(routes, pool.map(attempt, routes)):
            routes[url] = result
    for key, (row, route) in selected.items():
        data, error = routes[route['url']]
        item = entries[key]
        item['last_attempt_at'] = stamp
        if error:
            item['latest'] = dict(status='unavailable', checked_at=stamp, url=route['url'], reason=error)
            continue
        try:
            facts = {'ironstar': ironstar, 'zabeg': zabeg, 'russiarunning': russiarunning, 'racetime': racetime, 'regplace': regplace, 'grom': grom}[route['provider']](data, route)
            status = 'confirmed_core' if facts['dates'][0] == row['start'] else 'date_conflict'
            result = dict(status=status, checked_at=stamp, url=route['url'], facts=facts,
                          sha256=hashlib.sha256(data).hexdigest(), facts_sha256=fingerprint(facts),
                          candidate_signature=item['candidate_signature'], candidate_date=row['start'])
            item['latest'] = result
            if status == 'confirmed_core':
                item['last_success'] = result
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            item['latest'] = dict(status='needs_review', checked_at=stamp, url=route['url'], reason=str(error)[:180])
    return dict(version=1, checked_at=stamp, active=active, requests=len(routes), entries=entries)


def render(state):
    from collections import Counter
    from pilot.review_queue import safe_link, table_cell
    counts = Counter(state['entries'][key]['latest']['status'] for key in state['active'])
    lines = ['# Первичная проверка новых кандидатов', '',
             'Подтверждение основных фактов не означает добавление в каталог или подтверждение регистрации, цены и времени.', '',
             f"Запросов: {state['requests']}. Статусы: " + ', '.join(f'{k}: {v}' for k, v in sorted(counts.items())), '',
             '| Кандидат / ID | Результат | Первоисточник |', '|---|---|---|']
    for key in state['active']:
        latest = state['entries'][key]['latest']
        if latest['status'] in ('needs_adapter', 'children_only', 'deferred'):
            continue
        facts = latest.get('facts', {})
        label = ' · '.join(filter(None, (facts.get('name'), ', '.join(facts.get('dates', [])), facts.get('place')))) or key
        url = safe_link(latest.get('url', ''))
        detail = latest.get('reason', '')
        if latest['status'] == 'date_conflict':
            detail = 'В календаре-источнике: ' + latest['candidate_date']
        lines.append(f"| {table_cell(label)} | {table_cell(latest['status'] + (' · ' + detail if detail else ''))} | [Источник]({url}) |")
    documents = sorted({url for key in state['active'] for url in
                        state['entries'][key]['latest'].get('facts', {}).get('regulation_links', []) if safe_link(url)})
    if documents:
        lines += ['', 'Найдены ссылки на положения. Содержание и сезон документов этим этапом не подтверждены:', '']
        lines.extend(f'- [Документ {i}]({safe_link(url)})' for i, url in enumerate(documents, 1))
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, default=Path('.pilot/review-state.json'))
    parser.add_argument('--previous', type=Path, default=Path('.pilot/previous-discovery-primary.json'))
    parser.add_argument('--output', type=Path, default=Path('.pilot/discovery-primary.json'))
    args = parser.parse_args()
    queue = json.loads(args.queue.read_text(encoding='utf-8'))
    before = json.loads(args.previous.read_text(encoding='utf-8')) if args.previous.exists() else {}
    state = update(queue, before)
    args.output.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    args.output.with_suffix('.md').write_text(render(state), encoding='utf-8')
    problems = sum(state['entries'][key]['latest']['status'] in ('unavailable','needs_review','date_conflict')
                   for key in state['active'])
    if problems:
        print(f'::warning::Primary checks requiring attention: {problems}; last successful facts retained')


if __name__ == '__main__':
    main()
