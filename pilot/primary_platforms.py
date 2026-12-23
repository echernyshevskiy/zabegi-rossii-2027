"""Reviewable public registration-platform schemas for new-candidate core facts."""
from datetime import datetime
import json
import re
from urllib.parse import parse_qs, quote, urlsplit

from bs4 import BeautifulSoup

from pilot.platform_routes import route  # noqa: F401 — прежний адрес функции


def reviewed_url(url):
    p = urlsplit(url)
    if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443) or p.fragment:
        return False
    if url in ('https://volgogradmarathon.ru/', 'https://reg.o-time.ru/race/27050'):
        return True
    if p.hostname=='myrace.info':return not p.query and bool(re.fullmatch(r'/events/[1-9][0-9]*',p.path))
    if p.hostname=='probeg.org':return not p.query and bool(re.fullmatch(r'/event/[1-9][0-9]*/',p.path))
    if p.hostname == 'reg.place':
        return not p.query and bool(re.fullmatch(r'/events/[A-Za-z0-9_-]{1,160}', p.path))
    if p.hostname == 'grom.place':
        return not p.query and bool(re.fullmatch(r'/competitions/[A-Za-z0-9_-]{1,160}', p.path))
    if p.hostname == 'racetime.online':
        return not p.query and bool(re.fullmatch(r'/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', p.path))
    if p.hostname == 'reg.russiarunning.com' and p.path == '/api/events/detailedEvent':
        query = parse_qs(p.query, keep_blank_values=True)
        return (set(query) == {'Language', 'EventCode'} and query['Language'] == ['ru']
                and len(query['EventCode']) == 1 and bool(re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', query['EventCode'][0])))
    return False


def normalized_name(value):
    from pilot.check_sources import race_name_key
    value = re.sub(r'\b\d{1,2}[./]\d{1,2}[./]20\d{2}\b', '', value)
    value = race_name_key(value)
    # Reviewed bilingual spelling of the same organiser brand; not a general
    # transliteration rule for unrelated event names.
    value = re.sub(r'\b[oо] (?:trail|трейл)\b', 'otrail', value)
    return re.sub(r'^(?:(?:зимний|летний|весенний|осенний)\s+)?(?:трейл|забег|пробег)\s+', '', value)


def place_region(place):
    """Код региона по месту: полное название, известный город или короткое «Город · Челябинская»."""
    from pilot.new_race_cleanup import UNKNOWN_REGION, _fold, _place_rules, region_code
    place = re.sub(r'\bобл\b\.?', 'область', place or '')
    code = region_code(place)
    if code != UNKNOWN_REGION or ' · ' not in place:
        return code
    tail = _fold(place.rsplit(' · ', 1)[1])
    found = {c for c, names in _place_rules()['regions'].items() if any(_fold(n).startswith(tail) or tail.startswith(_fold(n)) for n in names)}
    return found.pop() if len(found) == 1 else UNKNOWN_REGION


def without_locality(place):
    """На площадке нет своего населённого пункта: пусто, только регион, район или парк."""
    from pilot.new_race_cleanup import place_name
    shown = place_name(re.sub(r'\bобл\b\.?', 'область', place or '')) if (place or '').strip() else ''
    return all(re.search(r'район|\bр-н\b|\bпарк|\bсквер|\bстадион|республик|\bРСО\b', part, re.I)
               for part in shown.split(',') if part.strip())


def identity(name, place, expected):
    """Проверяет, что карточка площадки — тот же старт; возвращает место для карточки."""
    from pilot.calendar_discovery import edition, FOREIGN, NON_RUNNING
    from pilot.check_sources import location_key, race_name_key
    from pilot.discovery_groups import place_key
    from pilot.new_race_cleanup import UNKNOWN_REGION, _place_rules, place_name
    city = place_key(expected['place'])[0]
    strict, resolved = False, place
    if not city or FOREIGN.search(place or ''):
        raise ValueError('Primary city does not match candidate')
    if f' {city} ' not in f' {location_key(place)} ':
        # 18.12.2026: прямая ссылка с карточки агрегатора, а город записан иначе. Допустимо, только если
        # регион тот же (или у площадки нет своего города) — и тогда название сверяется строго.
        region, own = place_region(expected['place']), place_region(place)
        empty = without_locality(place)
        if not expected.get('direct') or region == UNKNOWN_REGION or not (own == region or empty and own == UNKNOWN_REGION):
            raise ValueError('Primary city does not match candidate')
        strict = True
        if empty:  # место — из карточки агрегатора: населённый пункт и полное название региона
            resolved = place_name(expected['place'].split(' · ', 1)[0]) + ', ' + _place_rules()['regions'][region][0]
    if NON_RUNNING.search(name):
        raise ValueError('Primary event is not a reviewed outdoor running format')
    if re.search(r'отмен[её]н|перенес[её]н|cancelled|canceled|postponed', name, re.I):
        raise ValueError('Primary event cancellation/postponement requires review')
    actual, candidate = normalized_name(name), normalized_name(expected['name'])
    a_season, b_season = edition(race_name_key(name)), edition(race_name_key(expected['name']))
    if a_season and b_season and a_season != b_season:
        raise ValueError('Primary event edition differs from candidate')
    if re.search(r'\b20(?!27)\d{2}\b', name):
        raise ValueError('Primary event title names a different season')
    if expected.get('direct') and not strict:
        # Прямая ссылка с карточки агрегатора: та же страница старта, название сверять не нужно.
        # Город, выпуск, сезон и отмена проверены выше; дату сверяет автодобавление (new_races).
        return resolved
    generic = {'забег','пробег','марафон','полумарафон','трейл','бег','race','trail','run','а','и','по','на','в'}
    geography = set(location_key(place).split()) | set(location_key(expected['place']).split())
    a = set(actual.split()) - generic - geography
    b = set(candidate.split()) - generic - geography
    if not a or not b or not (a <= b or b <= a) or not any(len(word) >= 4 for word in a & b):
        raise ValueError('Primary event name does not match candidate')
    return resolved


def russiarunning(data, expected):
    from pilot.document_links import rr_link
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get('code') != expected['code']:
        raise ValueError('RussiaRunning event code differs from selected URL')
    if payload.get('disciplineCode') not in ('run', 'trail', 'trail_running', 'trailrun'):
        raise ValueError('RussiaRunning event is not explicitly running')
    name, place = payload.get('title'), payload.get('place')
    if not isinstance(name, str) or not isinstance(place, str):
        raise ValueError('RussiaRunning title/place missing')
    place = identity(name, place, expected)
    days = [datetime.fromisoformat(payload[key]).date() for key in ('beginDate', 'endDate')]
    if any(day.year != 2027 for day in days) or days[0] > days[1]:
        raise ValueError('RussiaRunning dates are outside the explicit 2027 season')
    return dict(name=name, dates=[day.isoformat() for day in days], place=place,
                organizer=payload.get('organizerName') or '', distances_km=[],
                regulation_links=[row['url'] for row in rr_link(payload)])


def racetime(data, expected):
    from pilot.check_sources import event_url_key, race_name_key, location_key, displayed
    from pilot.calendar_discovery import dated
    if not re.search(br'</html\s*>\s*$', data.strip(), re.I):
        raise ValueError('Incomplete Limetime HTML')
    page = BeautifulSoup(data, 'html.parser')
    events = []
    for script in page.select('script[type="application/ld+json"]'):
        value = json.loads(script.get_text())
        if isinstance(value, dict) and value.get('@type') == 'SportsEvent':
            events.append(value)
    headings = page.select('h1')
    if len(events) != 1 or len(headings) != 1:
        raise ValueError('Limetime event identity missing or ambiguous')
    event = events[0]
    name = event.get('name', '')
    if race_name_key(headings[0].get_text(' ', strip=True)) != race_name_key(name):
        raise ValueError('Limetime heading and event name disagree')
    if event_url_key(event.get('url', '')) != event_url_key(expected['url']):
        raise ValueError('Limetime structured URL differs from selected event')
    if event.get('eventStatus') != 'https://schema.org/EventScheduled' or event.get('eventAttendanceMode') != 'https://schema.org/OfflineEventAttendanceMode':
        raise ValueError('Limetime event is not explicitly scheduled and in person')
    location = event.get('location', {})
    address = location.get('address', {})
    if not isinstance(address, dict) or address.get('addressCountry') != 'RU':
        raise ValueError('Limetime Russian location is not explicit')
    place = address.get('addressLocality', '')
    shown = identity(name, place, expected)
    begin = datetime.fromisoformat(event['startDate'])
    end = datetime.fromisoformat(event.get('endDate', event['startDate']))
    if begin.year != 2027 or end.year != 2027 or begin.date() > end.date():
        raise ValueError('Limetime dates are outside the explicit 2027 season')
    # Cross-check the visible event summary, not an unrelated footer date.
    summaries = [p.get_text(' ', strip=True) for p in headings[0].parent.find_all('p', recursive=False) if displayed(p)]
    day = begin.date().isoformat()
    if not any(dated(text.split(',', 1)[0]) == day and
               f' {location_key(place)} ' in f' {location_key(text)} ' for text in summaries):
        raise ValueError('Limetime visible date does not confirm the structured date')
    organizer = event.get('organizer', {})
    return dict(name=name, dates=[day, end.date().isoformat()], place=shown,
                organizer=organizer.get('name', '') if isinstance(organizer, dict) else '',
                distances_km=[], regulation_links=[])


REGIONS = re.compile(r'\b(?:обл|область|край|респ|республика|ао|автономный округ)\b\.?', re.I)


def regplace_place(address):
    """«Руза, Московская обл, г Руза, поселок Брикет, …» → «Руза, Московская область».

    Адрес reg.place: город, регион, затем район, улица и дом. Берём город и регион,
    чтобы регион определился по месту; остальное сайт не показывает."""
    parts = [p.strip() for p in address.split(',') if p.strip()]
    if not parts:
        return ''
    region = parts[1] if len(parts) > 1 and REGIONS.search(parts[1]) else ''
    region = re.sub(r'\bобл\b\.?', 'область', region)
    region = re.sub(r'^Респ\b\.?\s*', 'Республика ', region)
    return ', '.join(p for p in (parts[0], region) if p)


def regplace(data, expected):
    """Основные факты карточки reg.place: название, дата, место. Организатора не берём:
    площадка часто называет ИП с полным ФИО, а частных лиц на сайт не выводим."""
    from pilot.regplace import text
    page = BeautifulSoup(data, 'html.parser')
    identity_url = page.select_one('meta[property="og:url"]')
    intro = page.select_one('.event-page__intro')
    if intro is None or identity_url is None or identity_url.get('content', '').rstrip('/') != expected['url']:
        raise ValueError('reg.place event identity missing or differs from selected event')
    headings = intro.select('h1.event-page__title')
    if len(headings) != 1:
        raise ValueError('reg.place event title missing or ambiguous')
    name = text(headings[0])
    address = text(intro.select_one('.event-page__location'))
    identity(name, address, expected)
    days = [f'{y}-{m}-{d}' for d, m, y in re.findall(r'(\d{2})\.(\d{2})\.(\d{4})', text(intro.select_one('.event-page__date')))]
    if len(days) not in (1, 2) or days[0] > days[-1] or any(not day.startswith('2027-') for day in days):
        raise ValueError('reg.place dates are outside the explicit 2027 season')
    return dict(name=name, dates=[days[0], days[-1]], place=regplace_place(address),
                organizer='', distances_km=[], regulation_links=[])


def grom(data, expected):
    """Основные факты карточки grom.place: название, дата, место. Организатор на карточке не указан."""
    from pilot.grom import read
    facts = read(data, expected['url'], with_courses=False)
    identity(facts['title'], facts['place'], expected)
    return dict(name=facts['title'], dates=facts['dates'], place=facts['place'],
                organizer='', distances_km=[], regulation_links=[])
