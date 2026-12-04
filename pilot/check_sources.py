"""Compare first-party race sources and discover leads for editorial review."""

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import partial
from http.client import HTTPException, IncompleteRead
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PdfReadError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from work.course_data import catalog_distances

MAX_BYTES = 5_000_000
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ENGLISH_MONTHS = 'january february march april may june july august september october november december'.split()
DATE_PATTERN = rf'(?<!\d)(\d{{1,2}})(?:\s*[-–—]\s*\d{{1,2}})*\s+({"|".join(MONTHS)})\s+(\d{{4}})\b'
KM_PATTERN = re.compile(r'(\d+(?:[.,]\d+)?) (?:км|km)', re.I)
VIRTUAL_RUN = re.compile(r'\b(?:online|онлайн|виртуальн\w*)\b', re.I)
ROAD_LENGTHS = {21.0975: 21.1, 42.195: 42.2}


class SourceError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        raise SourceError(f'HTTP {code}: redirect; source location needs review')


def normalize(value):
    return ' '.join(value.split())


def visible_text(node):
    if node is None:
        return ''
    return normalize(node.get_text(' ', strip=True))


def extract_date(text, *, expected_year):
    matches = list(re.finditer(DATE_PATTERN, text.casefold()))
    if len(matches) != 1:
        raise SourceError('expected one date in the event header')
    match = matches[0]
    first, month, year = match.groups()
    if int(year) != expected_year:
        raise SourceError('the page is for a different season')
    days = re.findall(r'\d{1,2}', match[0].split(month)[0])
    first_date = date(int(year), MONTHS.index(month) + 1, int(first))
    last_date = date(int(year), MONTHS.index(month) + 1, int(days[-1]))
    if first_date > last_date:
        raise SourceError('invalid event date range')
    return [first_date.isoformat(), last_date.isoformat()]


def require_title(title, identity):
    clean = re.sub(r'[\W_]+', ' ', title.casefold()).strip()
    key = re.sub(r'[\W_]+', ' ', identity.casefold()).strip()
    if key not in clean:
        raise SourceError('event identity was not found')


def price_value(text):
    match = re.fullmatch(r'([0-9][0-9 ]*)\s*(?:₽|руб\.?)', normalize(text))
    if not match:
        raise SourceError('price is missing or has an unexpected currency/format')
    return int(match[1].replace(' ', ''))


def make_field(field, observed, baseline, proof, subject='event', *, review=False):
    if review:
        decision = 'review'
    elif baseline is None:
        decision = 'observed_only'
    else:
        decision = 'unchanged' if observed == baseline else 'candidate'
    return {'field': field, 'subject': subject, 'observed': observed,
            'baseline': baseline, 'decision': decision, 'evidence': normalize(proof)[:180]}


def price_change_needs_review(current, value):
    return current is not None and value != current and not (current <= value * 2 and value <= current * 2)


def check_price(text, baseline, km, subject):
    value = price_value(text)
    current = baseline['prices'].get(km)
    suspicious = price_change_needs_review(current, value)
    proof = f'{text} — изменение более чем вдвое или смена бесплатного взноса' if suspicious else text
    field = make_field('price_rub', value, current, proof, subject, review=suspicious)
    field['slot_km'] = km
    return field


def show_date(text, baseline):
    dates = extract_date(text, expected_year=2027)
    return make_field('date_range', dates, baseline['dates'], text)


def unavailable_field(field, error):
    return make_field(field, 'Данные не подтверждены', None, str(error), review=True)


def parse_myrace(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    header = page.select_one('.event-header')
    if not header:
        raise SourceError('MyRace event header is missing')
    require_title(visible_text(header.select_one('.heading-huge')), 'City Trail 1 Izmailovo')
    fields = [show_date(visible_text(header.select_one('a.text-large')), baseline)]
    try:
        fields.extend(myrace_prices(page, baseline))
    except SourceError as error:
        fields.append(unavailable_field('price_rub', error))
    if header.select_one('a[href="/checkout/start/2234"]'):
        fields.append(make_field('registration_signal', 'checkout_link', None, '/checkout/start/2234'))
    return fields


def myrace_prices(page, baseline):
    # Verified on the organizer's course page, https://city-trail.ru/1.
    distances = {'basic': 5.8, 'medium': 10.6, 'hard': 20.1, 'boss': 30.5}
    cards = page.select('.event-details .event-details__title')
    activity_heading = next((card for card in cards if visible_text(card) == 'Активности'), None)
    block = activity_heading.find_next_sibling('div') if activity_heading else None
    if block is None or 'block-text' not in block.get('class', []):
        raise SourceError('MyRace activity prices are missing')
    prices = {}
    for row in block.select('.event-details-amount'):
        cells = row.find_all('div', recursive=False)
        if not cells:
            raise SourceError('MyRace activity row is empty')
        name, *amounts = cells
        label = visible_text(name)
        key = label.casefold()
        if key not in distances:
            continue
        if key in prices or len(amounts) != 1:
            raise SourceError(f'MyRace duplicate or malformed activity: {label}')
        text = visible_text(amounts[0])
        km = distances[key]
        prices[key] = check_price(text, baseline, km, label)
    if prices.keys() != distances.keys():
        raise SourceError('MyRace activity block is incomplete')
    return list(prices.values())


def parse_russiarunning(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), 'Арктический марафон 2027')
    fields = [show_date(visible_text(page.select_one('.event-date')), baseline)]
    rows = page.select('.distance-registration table.registration tr.info')
    try:
        fields.extend(arctic_prices(rows, baseline))
    except SourceError as error:
        fields.append(unavailable_field('price_rub', error))
    register_actions = offline_actions = 0
    for row in rows:
        action = row.select_one('.action-button a[href]')
        route = urlsplit(action['href']) if action else None
        if route and route.scheme == 'https' and route.netloc == 'russiarunning.com' and re.fullmatch(
            r'/ArcticMarathon_2027/[^/]+/Register', route.path
        ):
            register_actions += 1
        if row.select_one('.action-button [onclick*="offlineRegistration"], '
                          '.action-button [data-target="#offlineRegistrationModal"]'):
            offline_actions += 1
    proof = f'{register_actions} online distance links; {offline_actions} offline actions'
    signal = 'online_links' if register_actions else 'no_online_links'
    fields.append(make_field('registration_signal', signal, None, proof,
                             review=not register_actions or bool(offline_actions)))
    return fields


def arctic_prices(rows, baseline):
    prices = {}
    for row in rows:
        name = visible_text(row.select_one('td .event-name'))
        match = re.fullmatch(r'(\d+(?:[.,]\d+)?) (км|м)', name)
        if not match:
            raise SourceError('RussiaRunning distance could not be identified')
        value = float(match[1].replace(',', '.'))
        km = value / 1000 if match[2] == 'м' else value
        # The catalog abbreviates the two certified road lengths.
        slot_km = ROAD_LENGTHS.get(km, km)
        if slot_km in prices:
            raise SourceError('RussiaRunning duplicated a distance; price match is ambiguous')
        price = visible_text(row.select_one('td.text-center span.main-color'))
        prices[slot_km] = check_price(price, baseline, slot_km, name)
    if not prices or not baseline['prices'].keys() <= prices.keys():
        raise SourceError('RussiaRunning distance table is incomplete')
    return list(prices.values())


def published_datetime(value):
    if not isinstance(value, str) or 'T' not in value:
        raise SourceError('RussiaRunning timestamp is missing')
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError as error:
        raise SourceError('RussiaRunning timestamp is invalid') from error


def russiarunning_slots(payload, dates):
    rows = payload.get('races')
    if not isinstance(rows, list) or not rows:
        raise SourceError('RussiaRunning slot list is missing')
    slots = []
    codes = set()
    for row in rows:
        if not isinstance(row, dict):
            raise SourceError('RussiaRunning slot is malformed')
        name = row.get('name')
        if (row.get('disciplineCode') not in ('run', 'trail') or row.get('isVirtualRace') is True
                or (isinstance(name, str) and VIRTUAL_RUN.search(name))):
            continue
        km, code = (row.get(key) for key in ('distance', 'code'))
        if (type(km) not in (int, float) or not 0 < km <= 1000 or not isinstance(code, str)
                or not code or code in codes or not isinstance(name, str) or not name.strip()):
            raise SourceError('RussiaRunning slot identity or distance is ambiguous')
        start = published_datetime(row.get('raceDate'))
        if not dates[0] <= start.date().isoformat() <= dates[1]:
            raise SourceError('RussiaRunning slot date is outside the event range')
        codes.add(code)
        slots.append((row, start, ROAD_LENGTHS.get(km, km)))
    if not slots:
        raise SourceError('RussiaRunning lists no in-person running slots')
    return slots


def russiarunning_lineup_change(slots, known_slots, catalog_distances):
    known = Counter(slot['km'] for slot in known_slots) | Counter(catalog_distances)
    missing = known - Counter(km for _, _, km in slots)
    if missing:
        return 'Среди слотов отсутствуют дистанции или варианты из календаря, км: ' + ', '.join(map(str, sorted(missing)))
    known_repeated = Counter((slot['km'], slot.get('date')) for slot in known_slots
                             if known[slot['km']] > 1 and slot.get('date'))
    observed_days = Counter((km, start.date().isoformat()) for _, start, km in slots)
    if known_repeated - observed_days:
        return 'Повторяющиеся дистанции не совпадают с календарём по дням'
    return None


def russiarunning_start_times(slots, baseline):
    field_name = 'slot_start'
    known_slots = baseline['slots']
    matching_days = Counter((km, start.date().isoformat()) for _, start, km in slots)
    slots_by_length = Counter(km for _, _, km in slots)
    fields = []
    for row, start, km in slots:
        if row.get('hideRaceDate') is True:
            continue
        day = start.date().isoformat()
        possible = [slot for slot in known_slots if slot['km'] == km]
        same_day = [slot for slot in possible if slot.get('date') == day]
        match = same_day or possible
        old = match[0] if len(match) == 1 else {}
        ambiguous = bool(old.get('time')) and (matching_days[km, day] if same_day else slots_by_length[km]) != 1
        known = f"{old.get('date', baseline['dates'][0])} {old['time']}" if old.get('time') else None
        proof = f"{row['code']}: {row['distance']} км, raceDate={row['raceDate']}"
        timestamp = start.isoformat(' ', timespec='minutes')
        fields.append(make_field(field_name, timestamp, known, proof, row['name'],
                                 review=ambiguous or (len(match) > 1 and any(slot.get('time') for slot in match))
                                 or start.time() == datetime.min.time()))
    return fields or [unavailable_field(field_name, 'Платформа не показывает время стартов')]


def parse_russiarunning_api(data, baseline, *, code):
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get('code') != code:
        raise SourceError('RussiaRunning event code does not match')
    dates = [published_datetime(payload.get(key)).date().isoformat() for key in ('beginDate', 'endDate')]
    if any(not day.startswith('2027-') for day in dates) or dates[0] > dates[1]:
        raise SourceError('RussiaRunning event dates are inconsistent with the season')
    fields = [make_field('date_range', dates, baseline['dates'], f'{code}: beginDate / endDate')]
    try:
        slots = russiarunning_slots(payload, dates)
    except SourceError as error:
        return fields + [unavailable_field('slot_start', error), unavailable_field('registration', error)]

    fields.extend(russiarunning_start_times(slots, baseline))
    lineup_change = russiarunning_lineup_change(slots, baseline['slots'], baseline.get('distances', ()))
    if lineup_change:
        fields.append(unavailable_field('slot_start', lineup_change))
        fields.append(unavailable_field('registration', lineup_change))
        return fields

    try:
        windows = []
        for row, start, _ in slots:
            opens = published_datetime(row.get('registrationOpenDate'))
            closes = published_datetime(row.get('registrationCloseDate'))
            if not opens <= closes <= start:
                raise SourceError('RussiaRunning slot has an inconsistent registration window')
            windows.append((opens, closes))
        first = min(opens for opens, _ in windows).date().isoformat()
        last = max(closes for _, closes in windows).date().isoformat()
        fields.append(make_field('registration_window', [first, last], None, f'{len(slots)} очных слотов'))
    except SourceError as error:
        fields.append(unavailable_field('registration_window', error))

    if all(row.get('isParticipantLimitReached') is True and row.get('availableRegistrationsCount') in (0, None)
           for row, _, _ in slots):
        fields.append(make_field('registration', 'soldout', baseline['state'],
                                 f'isParticipantLimitReached=true: {len(slots)} из {len(slots)} дистанций'))
    else:
        available = sum(row.get('isParticipantLimitReached') is False and row.get('disableRegistration') is False
                        and row.get('hideAvailabilityParticipantsCount') is not True
                        and type(row.get('availableRegistrationsCount')) is int and row['availableRegistrationsCount'] > 0
                        for row, _, _ in slots)
        signal = 'available_slots' if available else 'no_verified_availability'
        fields.append(make_field('registration_signal', signal, None, f'Места показаны на {available} из {len(slots)} дистанций',
                                 review=not available))
    return fields


def parse_kazan(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), 'СберПрайм Казанский марафон 2027')
    fields = [show_date(visible_text(page.select_one('.event-date')), baseline)]
    labels = [visible_text(node) for node in page.select('.distance-registration table.registration tr.info .event-name')]
    lengths = [match[0] for label in labels if (match := KM_PATTERN.match(label))]
    if len(lengths) != len(labels) or not lengths:
        return fields + [unavailable_field('distances_km', 'Таблица дистанций Казанского марафона неполна')]
    return fields + [compare_distance_list(lengths, baseline, provider='RussiaRunning / Kazan')]


def parse_grut_page(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#about .story-text')), 'Golden Ring Ultra-Trail 100')
    fields = [show_date(visible_text(page.select_one('#about .story-left h2')), baseline)]
    block = ' '.join(visible_text(node) for node in page.select('#reg .reg:not([hidden])'))
    soldout = re.search(r'регистрация.{0,90}закрыта по достижению лимит[^!?.]*', block, re.I)
    open_now = re.search(r'регистрация открыта', block, re.I)
    if bool(soldout) != bool(open_now):
        proof = (soldout or open_now)[0]
        fields.append(make_field('registration', 'soldout' if soldout else 'open', baseline['state'], proof))
    else:
        fields.append(make_field('registration_signal', 'ambiguous' if soldout else 'missing', None,
                                 block or 'Registration section not found', review=True))
    return fields


def parse_grut_rules(data, baseline):
    reader = PdfReader(BytesIO(data))
    if len(reader.pages) < 2:
        raise SourceError('GRUT regulations are truncated')
    first = normalize(reader.pages[0].extract_text())
    require_title(first[:200], 'Golden Ring Ultra Trail 100')
    date_heading = re.search(r'Дата мероприятия:\s*([^\.]{5,70}?года)', first)
    fields = [show_date(date_heading[1] if date_heading else '', baseline)]
    second = normalize(reader.pages[1].extract_text())
    table = re.search(r'3\.3\.\s*Дистанции:\s*(.*?)\s*4\.\s*Руководство', second)
    if not table:
        raise SourceError('GRUT regulations distance section is missing')
    for name, alias in [('Hard Night 10K', r'Hard Night 10[КK]'), ('Suvorov Extreme 30K', r'Suvorov Extreme 30[КK]'),
                        ('T100', 'T100')]:
        row = re.search(rf'{alias}\)?\s*[-–—]\s*(\d+(?:,\d+)?)\s*км,\s*набор\s+(\d+)\s*м', table[1], re.I)
        if not row:
            raise SourceError(f'GRUT regulations distance row is missing: {name}')
        slot = next((slot for slot in baseline['slots'] if slot.get('name', '').startswith(name)), {})
        fields.append(make_field('km', float(row[1].replace(',', '.')), slot.get('km'), row[0], name))
        fields.append(make_field('ascent_m', int(row[2]), slot.get('ascent'), row[0], name))
    return fields


def compare_distance_list(labels, baseline, *, provider):
    observed = set()
    for label in labels:
        match = KM_PATTERN.fullmatch(label)
        if match:
            observed.add(float(match[1].replace(',', '.')))
    if not observed:
        raise SourceError(f'{provider} individual distances could not be found')
    return make_field('distances_km', sorted(observed), baseline['distances'] or None, ' / '.join(labels))


def parse_wildtrail(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.title), 'Dagestan Wild Trail')
    heading = page.select_one('h1.tn-atom')
    title = visible_text(heading)
    require_title(title, 'Гуниб')
    fields = [show_date(title, baseline)]
    markers = ('/dwt/unikda100', '/dwt/extreme')
    sections = []
    for marker in markers:
        anchor = page.select_one(f'a[href$="{marker}"]')
        section = anchor.find_parent(class_='t-rec') if anchor else None
        sections.append(section)
    if sections[0] is None or sections[0] is not sections[1]:
        raise SourceError('Wild Trail distance card section could not be identified')
    labels = [normalize(text) for node in sections[0].select('.tn-atom') for text in node.stripped_strings]
    distances = [label for label in labels if KM_PATTERN.fullmatch(label)]
    fields.append(compare_distance_list(distances, baseline, provider='Wild Trail'))
    hero = heading.find_parent(class_='t-rec')
    actions = visible_text(hero)
    opens = bool(re.search(r'\bрегистрация открыта\b', actions, re.I))
    closes = bool(re.search(r'\bрегистрация закрыта\b', actions, re.I))
    if opens != closes:
        fields.append(make_field('registration', 'open' if opens else 'closed', baseline['state'],
                                 'Регистрация открыта' if opens else 'Регистрация закрыта'))
    else:
        fields.append(make_field('registration_signal', 'ambiguous' if opens else 'missing', None,
                                 'Wild Trail event header', review=True))
    return fields


def parse_runningcommunity(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    names = {'московский марафон', 'сберпрайм московский марафон', 'the moscow marathon',
             'sberprime moscow marathon', 'moscow marathon'}
    matching = [card for card in page.select('.marathon-tiles-item')
                if visible_text(card.select_one('.marathon-tiles-item__name')).casefold() in names
                and visible_text(card.select_one('.marathon-tiles-item__year')) == '2027']
    if len(matching) != 1:
        raise SourceError('Running Community needs exactly one matching Moscow Marathon card for 2027')
    card = matching[0]
    day = visible_text(card.select_one('.marathon-tiles-item__day'))
    month = visible_text(card.select_one('.marathon-tiles-item__month')).casefold()
    russian_month = MONTHS[ENGLISH_MONTHS.index(month)] if month in ENGLISH_MONTHS else month
    fields = [show_date(f'{day} {russian_month} 2027', baseline)]
    target = card.get('href', '')
    if not re.fullmatch(r'#marathonItem\d+', target):
        raise SourceError('Running Community details panel link is missing')
    panel = page.select_one(target)
    if panel is None or visible_text(panel.select_one('.big-slider-item__info-name')).casefold() not in names:
        raise SourceError('Running Community details panel identity does not match')
    labels = [visible_text(item) for item in panel.select('.distances__item')]
    fields.append(compare_distance_list(labels, baseline, provider='Running Community'))
    badge = visible_text(card.select_one('.marathon-tiles-item__badge'))
    if badge:
        fields.append(make_field('registration_signal', badge, None, badge))
    return fields


def parse_heroleague(data, baseline):
    payload = json.loads(data)
    rows = payload.get('values') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise SourceError('Hero League city list is missing')
    entries = [row for row in rows if isinstance(row, dict) and row.get('event_public_id') == 'zabeg2027'
               and row.get('public') is True and isinstance(row.get('city'), dict)
               and row['city'].get('name_ru') == 'Ижевск']
    if len(entries) != 1:
        raise SourceError('Hero League needs exactly one public Izhevsk entry for 2027')
    entry = entries[0]
    subject = entry.get('public_id', '')
    if not isinstance(subject, str) or not re.fullmatch(r'zabeg2027_\d+_\d+', subject):
        raise SourceError('Hero League Izhevsk event identifier is missing')
    keys = ('start_time', 'registration_open', 'registration_close')
    if not all(isinstance(entry.get(key), str) and entry[key] for key in keys):
        raise SourceError('Hero League dates or registration window are missing')
    start, opens, closes = (datetime.fromisoformat(entry[key]).date() for key in keys)
    if start.year != 2027 or not opens <= closes <= start:
        raise SourceError('Hero League dates are inconsistent with the selected season')
    dates = [start.isoformat()] * 2
    return [
        make_field('date_range', dates, baseline['dates'], f'{subject}: start_time={entry["start_time"]}'),
        make_field('registration_window', [opens.isoformat(), closes.isoformat()], None,
                   f'{subject}: registration_open={entry["registration_open"]}; registration_close={entry["registration_close"]}'),
    ]


MARATHONEC_URL = 'https://marathonec.ru/calendar-beg/'
# Editorial or registration URLs already checked against the organizer's event.
MARATHONEC_ALIASES = {
    'https://marathonec.ru/lake-ice-race/': 'Lake Ice Race · Гонка по льду',
    'https://marathonec.ru/marafon-doroga-zhizni-gid/': 'Зимний марафон «Дорога жизни»',
    'https://marathonec.ru/gid-vladivostok-ice-run/': 'Vladivostok Ice Run',
    'https://marathonec.ru/ladoga-winter-trail-2/': 'Ladoga Winter Trail',
    'https://marathonec.ru/baikal-ice-trail-gid/': 'Baikal Ice Trail',
    'https://marathonec.ru/zimnij-gornyj-trejl-avrora/': 'Aurora Trail',
    'https://marathonec.ru/iremel-yarish/': 'Ирәмәл Ярыш',
    'https://marathonec.ru/sirius-avtodrom-gid/': 'Сириус Автодром',
    'https://marathonec.ru/trail-beshtaugorsky-krest/': 'Бештаугорский Крест',
    'https://marathonec.ru/trejl-beshtaugorskij-krest-zimnij/': 'Бештаугорский Крест — зимний',
    'https://marathonec.ru/dagestan-wild-trail-2026/': 'Dagestan Wild Trail',
    'https://marathonec.ru/crazy-owl-50/': 'Сумасшедшая Сова · CrazyOwl50',
    'https://marathonec.ru/krasochnyj-zabeg-v-krasnoyarske/': 'Красочный забег · Красноярск',
    'https://marathonec.ru/t-bank-rosa-wild-trail/': 'Rosa Wild Fest',
    'https://marathonec.ru/vottovaara-mountain-race/': 'Воттоваара Ультра · Vottovaara Mountain Race',
    'https://toplist.run/race/ftr-alol-ultra-trail-unreal-2027': 'Alol Ultra Trail Unreal',
    'https://toplist.run/race/baskunchak-ultra-discovery-2027': 'Baskunchak Ultra Discovery',
    'https://toplist.run/race/medovyi-zabeg-2027': 'Медовый забег',
    'https://toplist.run/race/zhenskaya-semerka-2027': 'Красмарафон «Женская семёрка»',
    'https://toplist.run/race/alpindustria-elbrus-race-2027': 'Alpindustria Elbrus World Race',
    'https://reg.russiarunning.com/event/cwut27': 'Крымский зимний ультратрейл',
    'https://marathonec.ru/novgorod-ice-2/': 'Novgorod ICE',
    'https://marathonec.ru/3-vershyny/': 'Три вершины',
    'https://toplist.run/race/russkaya-tropa-2027': 'Русская тропа',
    'https://marathonec.ru/bolshoj-enisejskij-trejl-2/': 'Большой Енисейский трейл',
    'https://toplist.run/race/fury-trail-2027-2026': 'Fury Trail',
    'https://marathonec.ru/perm-marathon-gid/': 'Пермский марафон',
    'https://marathonec.ru/kislovodskiy-marafon-gid/': 'Кисловодский марафон KAVKAZ.RUN',
}


def race_name_key(name):
    text = re.sub(r'\b2027\b', '', name.casefold().replace('ё', 'е'))
    return re.sub(r'[\W_]+', ' ', text).strip()


def event_url_key(value):
    if not value:
        return None
    url = urlsplit(value)
    host = (url.hostname or '').removeprefix('www.')
    path = url.path.rstrip('/')
    if host in {'reg.russiarunning.com', 'events.run-rus.com', 'russiarunning.com'} and path.startswith('/event/'):
        return ('russiarunning', path.casefold(), '')
    return (host, path, url.query)


def parse_marathonec(data, baselines):
    soup = BeautifulSoup(data, 'html.parser')
    header = next((row for row in soup.select('table tr') if
                   [visible_text(cell).casefold() for cell in row.find_all(['th', 'td'], recursive=False)[:4]]
                   == ['дата', 'название забега', 'дистанции', 'город']), None)
    if header is None:
        raise SourceError('Marathonec calendar table is missing')

    known = []
    for name, baseline in baselines.items():
        urls = {event_url_key(url) for url in baseline['links'] if url}
        known.append((name, race_name_key(name), race_name_key(baseline['place']), baseline['dates'], urls))
    url_counts = Counter(url for *_, urls in known for url in urls)
    aliases = {event_url_key(url): name for url, name in MARATHONEC_ALIASES.items()}

    findings = []
    seen = set()
    season_rows = 0
    for row in header.find_parent('table').find_all('tr'):
        cells = row.find_all('td', recursive=False)
        if len(cells) < 9:
            continue
        raw_date, name, distances, place = map(visible_text, cells[:4])
        if not re.fullmatch(r'\d{2}/\d{2}/2027', raw_date):
            continue
        day, month, year = map(int, raw_date.split('/'))
        try:
            day_key = date(year, month, day).isoformat()
        except ValueError:
            continue
        categories = set(visible_text(cells[8]).split()) & {'shosse', 'trejl'}
        title = race_name_key(name)
        place_key = race_name_key(place)
        if not categories or not title or not place_key or place_key == 'вся россия':
            continue
        season_rows += 1
        anchor = cells[1].find('a', href=True)
        try:
            link = urljoin(MARATHONEC_URL, anchor['href']) if anchor else ''
            parsed = urlsplit(link)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
                link = ''
        except ValueError:
            link = ''
        link_key = event_url_key(link)
        entry = (day_key, title, place_key)
        if entry in seen:
            continue
        seen.add(entry)
        possible = []
        for existing_name, existing, location, dates, urls in known:
            same_location = f' {place_key} ' in f' {location} '
            matching_name = title == existing or (len(title.split()) > 1 and f' {title} ' in f' {existing} ')
            same_link = aliases.get(link_key) == existing_name or (link_key in urls and url_counts[link_key] == 1)
            if same_link or (matching_name and same_location) or (title == existing and len(title.split()) >= 3):
                possible.append((existing_name, dates, same_link or same_location))
        if any(confirmed and start <= day_key <= end for _, (start, end), confirmed in possible):
            continue
        observed = {'date': day_key, 'name': name, 'place': place, 'distances': distances,
                    'categories': sorted(categories), 'link': link,
                    'possible_matches': [existing for existing, _, _ in possible]}
        findings.append(make_field('race_lead', observed, None, f'{raw_date} · {name} · {place}'))
    if not season_rows:
        raise SourceError('Marathonec calendar has no running rows for 2027')
    return findings


@dataclass(frozen=True)
class Source:
    key: str
    race: str | None
    url: str
    media_type: str
    parse: Callable[[bytes, dict], list[dict]]
    checks: tuple[str, ...]


def russiarunning_api_source(key, race, code):
    url = f'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode={code}'
    return Source(key, race, url, 'application/json', partial(parse_russiarunning_api, code=code),
                  ('date_range', 'slot_start', 'registration_window', 'registration'))


# Stable calendar IDs and verified 2027 registration event codes.
RUSSIARUNNING_CODES = {
    3: 'ICE2027',
    4: 'BeshtaugorskiyKrestZimniy2027',
    5: 'snow2027',
    8: 'storm2027',
    9: 'SiriusAutodrom2027',
    10: 'BeshtaugorskiyKrest2027',
    12: 'ArenaPolumarafon2027',
    16: 'ZABEGMAYSKAYaGROZA202725042027',
    18: 'BZK_Tutaev_27',
    23: 'TsarskoselskiyMarafon2027',
    26: 'BZK_Myshkin_27',
    27: 'POLUMARAFONZABEGRF',
    29: 'BZK_Pereslavl_27',
    32: 'BZK_Kostroma_27',
    38: 'BaltiyskiytreylBelyenochi2027',
    39: 'BZK_Uglich_27',
    41: 'BZK_SPosad_27',
    42: 'TreylShigirskiyidol2027',
    49: 'BZK_Rybinsk_27',
    52: 'BZK_Rostov_27',
    56: '100yPeterburgskiyMarafonPushkinPeterburg',
    57: 'BZK_Yaroslavl_27',
    58: 'NochnoyzabegLaserNightRun2027',
    61: 'BZK_Moscow_27',
    64: 'ArenaMarafon2027',
    74: 'ArcticMarathon_2027',
    75: 'Nochnoyzabeg2027',
    79: 'OsenniyPavlovskiyzabeg2027',
    89: 'ICERUN27',
    96: 'FernFlower',
    103: 'ultratrailvosmerka2027',
    107: 'Chelyabinskiymarafon2027',
    109: 'ULTRATREYLTRIDTsATKA2027',
    111: 'cwut27',
    112: 'TWT2027',
    113: 'ZimniyzabegDAGRUN2027',
    116: 'NOVGORODICE2027',
    118: 'argamak2027',
    119: 'SCARLETSAILS2027',
    120: 'POMARUNCUP2027',
    121: 'WOLFTRAIL2027',
    123: 'KislovodskiymarafonKAVKAZRUN2027',
    128: 'Permskiymarafon2027',
}
EXISTING_RUSSIARUNNING_KEYS = {112: 'russiarunning-tula', 116: 'russiarunning-novgorod', 120: 'russiarunning-poma'}


SOURCES = (
    Source('myrace', 'City Trail 1 Izmailovo', 'https://myrace.info/events/2234', 'text/html', parse_myrace,
           ('date_range', 'price_rub', 'registration')),
    Source('russiarunning', 'Арктический марафон', 'https://events.run-rus.com/event/ArcticMarathon_2027',
           'text/html', parse_russiarunning, ('date_range', 'price_rub', 'registration')),
    Source('grut', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/grut/ru', 'text/html', parse_grut_page,
           ('date_range', 'registration')),
    Source('rules', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/files/regulations/grut_regulation.pdf',
           'application/pdf', parse_grut_rules, ('date_range', 'km', 'ascent_m')),
    Source('wildtrail', 'Dagestan Wild Trail', 'https://wildtrail.ru/dwt/', 'text/html', parse_wildtrail,
           ('date_range', 'distances_km', 'registration')),
    Source('runningcommunity', 'СберПрайм Московский марафон', 'https://runc.run/', 'text/html', parse_runningcommunity,
           ('date_range', 'distances_km', 'registration')),
    Source('heroleague-cities', 'ЗаБег.РФ · Ижевск', 'https://xn--80acghh.xn--p1ai/cities.json',
           'application/json', parse_heroleague, ('date_range', 'registration_window')),
    Source('russiarunning-kazan', 'СберПрайм Казанский марафон', 'https://events.run-rus.com/event/kazanmarathon2027',
           'text/html', parse_kazan, ('date_range', 'distances_km')),
    Source('marathonec', None, MARATHONEC_URL, 'text/html', parse_marathonec, ()),
)


def load_baselines():
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    result = {}
    with (ROOT / 'work/races.txt').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.reader(stream, delimiter='|', quoting=csv.QUOTE_NONE):
            if not row or row[0].startswith('#'):
                continue
            race_id, start, end, _, _, _, _, _, name, place, _, distances, _, evidence, *site = row
            detail = details.get(name, {})
            slots = detail.get('slots', [])
            result[name] = {'id': int(race_id), 'dates': ['2027-' + start, '2027-' + (end or start)], 'slots': slots,
                            'distances': catalog_distances(distances, slots),
                            'prices': {slot['km']: slot['price'] for slot in slots if 'price' in slot},
                            'state': detail.get('state'), 'place': place,
                            'links': [evidence, *site, detail.get('regUrl'), detail.get('dataUrl'), detail.get('profile')]}
    return result


def configured_sources(baselines):
    names = {race['id']: name for name, race in baselines.items()}
    russiarunning = (
        russiarunning_api_source(EXISTING_RUSSIARUNNING_KEYS.get(race_id, f'russiarunning-{race_id}'),
                                 names[race_id], code)
        for race_id, code in RUSSIARUNNING_CODES.items() if race_id in names
    )
    return (*SOURCES, *russiarunning)


def fetch_remote(source, opener):
    request = Request(source.url, headers={'User-Agent': 'ZabegiRossii2027SourceCheck/0.1',
                                           'Accept': source.media_type})
    for attempt in range(2):
        try:
            with opener.open(request, timeout=20) as reader:
                if reader.status != 200 or reader.headers.get_content_type() != source.media_type:
                    raise SourceError('unexpected HTTP response or content type')
                data = reader.read(MAX_BYTES + 1)
                content_length = reader.headers.get('Content-Length')
                if content_length and content_length.isdecimal() and len(data) <= MAX_BYTES:
                    expected = int(content_length)
                    if len(data) < expected:
                        raise IncompleteRead(data, expected - len(data))
                return data
        except HTTPError as error:
            error.close()
            if attempt or error.code not in (500, 502, 503, 504):
                raise
        except URLError as error:
            if attempt or not isinstance(error.reason, (TimeoutError, ConnectionError)):
                raise
        except (TimeoutError, ConnectionError, IncompleteRead):
            if attempt:
                raise
        time.sleep(3)


def fetch(source, opener, fixture_dir):
    if fixture_dir is not None:
        with (fixture_dir / (source.key + '.source')).open('rb') as reader:
            data = reader.read(MAX_BYTES + 1)
    else:
        data = fetch_remote(source, opener)
    if not data.strip() or len(data) > MAX_BYTES:
        raise SourceError('empty response or resource exceeds size limit')
    if source.media_type == 'application/pdf' and not data.startswith(b'%PDF-'):
        raise SourceError('response is not a PDF')
    return data


def source_checks(source, result):
    decisions = {}
    for field in source.checks:
        names = {field, 'registration_signal'} if field == 'registration' else {field}
        matches = [item['decision'] for item in result.get('fields', []) if item['field'] in names]
        if 'error' in result:
            decisions[field] = 'error'
        elif 'review' in matches:
            decisions[field] = 'review'
        else:
            decisions[field] = 'observed' if matches else 'missing'
    return decisions


def run(fixture_dir=None):
    baselines = load_baselines()
    sources = configured_sources(baselines)

    def check(source):
        result = {'source': source.key, 'race': source.race, 'url': source.url,
                  'checked_at': datetime.now(timezone.utc).isoformat()}
        try:
            opener = build_opener(NoRedirect())
            data = fetch(source, opener, fixture_dir)
            result['sha256'] = hashlib.sha256(data).hexdigest()
            baseline = baselines if source.race is None else baselines[source.race]
            result['fields'] = source.parse(data, baseline)
        except (ValueError, HTTPException, URLError, OSError, PdfReadError) as error:
            result['error'] = normalize(str(error))[:240]
        result['checks'] = source_checks(source, result)
        result['status'] = ('error' if 'error' in result else
                            'partial' if any(value != 'observed' for value in result['checks'].values()) else 'observed')
        return result

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(check, sources))
    decisions = Counter(field['decision'] for result in results for field in result.get('fields', ()))
    coverage = {
        'catalog_races': len(baselines),
        'monitored_races': len({source.race for source in sources if source.race}),
        'source_status': dict(Counter(result['status'] for result in results)),
        'check_status': dict(Counter(status for result in results for status in result['checks'].values())),
    }
    return {'mode': 'compare_only', 'input': 'fixtures' if fixture_dir else 'live', 'sources': results,
            'failed': coverage['source_status'].get('error', 0), 'decisions': dict(decisions), 'coverage': coverage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('.pilot/report.json'))
    parser.add_argument('--fixtures', type=Path, help='Read prepared samples instead of the network')
    args = parser.parse_args()
    report = run(args.fixtures)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'failed': report['failed'], **report['decisions'], 'coverage': report['coverage']}, ensure_ascii=False))
    return bool(report['failed'])


if __name__ == '__main__':
    raise SystemExit(main())
