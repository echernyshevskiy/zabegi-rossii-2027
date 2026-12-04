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
from dataclasses import dataclass
from datetime import date, datetime, timezone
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
DATE_PATTERN = rf'(?<!\d)(\d{{1,2}})(?:[-–—]\d{{1,2}})*\s+({"|".join(MONTHS)})\s+(\d{{4}})\b'
KM_PATTERN = re.compile(r'(\d+(?:[.,]\d+)?) (?:км|km)', re.I)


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


def check_price(text, baseline, km, subject):
    field = make_field('price_rub', price_value(text), baseline['prices'].get(km), text, subject)
    field['slot_km'] = km
    return field


def show_date(text, baseline):
    dates = extract_date(text, expected_year=2027)
    return make_field('date_range', dates, baseline['dates'], text)


def parse_myrace(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    header = page.select_one('.event-header')
    if not header:
        raise SourceError('MyRace event header is missing')
    require_title(visible_text(header.select_one('.heading-huge')), 'City Trail 1 Izmailovo')
    fields = [show_date(visible_text(header.select_one('a.text-large')), baseline)]
    # Verified on the organizer's course page, https://city-trail.ru/1.
    distances = {'basic': 5.8, 'medium': 10.6, 'hard': 20.1, 'boss': 30.5}
    cards = page.select('.event-details .event-details__title')
    activity_heading = next((card for card in cards if visible_text(card) == 'Активности'), None)
    block = activity_heading.find_next_sibling('div') if activity_heading else None
    if block is None or 'block-text' not in block.get('class', []):
        raise SourceError('MyRace activity prices are missing')
    prices = {}
    for row in block.select('.event-details-amount'):
        name, *amounts = row.find_all('div', recursive=False)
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
    fields.extend(prices.values())
    if header.select_one('a[href="/checkout/start/2234"]'):
        fields.append(make_field('registration_signal', 'checkout_link', None, '/checkout/start/2234'))
    return fields


def parse_russiarunning(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), 'Арктический марафон 2027')
    fields = [show_date(visible_text(page.select_one('.event-date')), baseline)]
    seen = set()
    register_actions = offline_actions = 0
    for row in page.select('.distance-registration table.registration tr.info'):
        name = visible_text(row.select_one('td .event-name'))
        match = re.fullmatch(r'(\d+(?:[.,]\d+)?) (км|м)', name)
        if not match:
            raise SourceError('RussiaRunning distance could not be identified')
        value = float(match[1].replace(',', '.'))
        km = value / 1000 if match[2] == 'м' else value
        slot_km = round(km, 1)
        if slot_km in seen:
            raise SourceError('RussiaRunning duplicated a distance; price match is ambiguous')
        seen.add(slot_km)
        price = visible_text(row.select_one('td.text-center span.main-color'))
        fields.append(check_price(price, baseline, slot_km, name))
        action = row.select_one('.action-button a[href]')
        route = urlsplit(action['href']) if action else None
        if route and route.scheme == 'https' and route.netloc == 'russiarunning.com' and re.fullmatch(
            r'/ArcticMarathon_2027/[^/]+/Register', route.path
        ):
            register_actions += 1
        if row.select_one('.action-button [onclick*="offlineRegistration"], '
                          '.action-button [data-target="#offlineRegistrationModal"]'):
            offline_actions += 1
    if not baseline['prices'].keys() <= seen:
        raise SourceError('RussiaRunning distance table is incomplete')
    proof = f'{register_actions} online distance links; {offline_actions} offline actions'
    signal = 'online_links' if register_actions else 'no_online_links'
    fields.append(make_field('registration_signal', signal, None, proof,
                             review=not register_actions or bool(offline_actions)))
    return fields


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


SOURCES = (
    Source('myrace', 'City Trail 1 Izmailovo', 'https://myrace.info/events/2234', 'text/html', parse_myrace),
    Source('russiarunning', 'Арктический марафон', 'https://events.run-rus.com/event/ArcticMarathon_2027',
           'text/html', parse_russiarunning),
    Source('grut', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/grut/ru', 'text/html', parse_grut_page),
    Source('rules', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/files/regulations/grut_regulation.pdf',
           'application/pdf', parse_grut_rules),
    Source('wildtrail', 'Dagestan Wild Trail', 'https://wildtrail.ru/dwt/', 'text/html', parse_wildtrail),
    Source('runningcommunity', 'СберПрайм Московский марафон', 'https://runc.run/', 'text/html', parse_runningcommunity),
    Source('heroleague-cities', 'ЗаБег.РФ · Ижевск', 'https://xn--80acghh.xn--p1ai/cities.json',
           'application/json', parse_heroleague),
    Source('marathonec', None, MARATHONEC_URL, 'text/html', parse_marathonec),
)


def load_baselines():
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    result = {}
    with (ROOT / 'work/races.txt').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.reader(stream, delimiter='|', quoting=csv.QUOTE_NONE):
            if not row or row[0].startswith('#'):
                continue
            _, start, end, _, _, _, _, _, name, place, _, distances, _, evidence, *site = row
            detail = details.get(name, {})
            slots = detail.get('slots', [])
            result[name] = {'dates': ['2027-' + start, '2027-' + (end or start)], 'slots': slots,
                            'distances': catalog_distances(distances, slots),
                            'prices': {slot['km']: slot['price'] for slot in slots if 'price' in slot},
                            'state': detail.get('state'), 'place': place,
                            'links': [evidence, *site, detail.get('regUrl'), detail.get('dataUrl'), detail.get('profile')]}
    return result


def fetch_remote(source, opener):
    request = Request(source.url, headers={'User-Agent': 'ZabegiRossii2027SourceCheck/0.1',
                                           'Accept': source.media_type})
    for attempt in range(2):
        try:
            with opener.open(request, timeout=20) as reader:
                if reader.status != 200 or reader.headers.get_content_type() != source.media_type:
                    raise SourceError('unexpected HTTP response or content type')
                return reader.read(MAX_BYTES + 1)
        except HTTPError as error:
            if attempt or error.code not in (500, 502, 503, 504):
                raise
        except URLError as error:
            if attempt or not isinstance(error.reason, (TimeoutError, ConnectionError)):
                raise
        except (TimeoutError, ConnectionError):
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


def run(fixture_dir=None):
    baselines = load_baselines()
    opener = build_opener(NoRedirect())
    results = []
    for source in SOURCES:
        result = {'source': source.key, 'race': source.race, 'url': source.url,
                  'checked_at': datetime.now(timezone.utc).isoformat()}
        try:
            data = fetch(source, opener, fixture_dir)
            result['sha256'] = hashlib.sha256(data).hexdigest()
            baseline = baselines if source.race is None else baselines[source.race]
            result['fields'] = source.parse(data, baseline)
        except (SourceError, ValueError, URLError, OSError, PdfReadError) as error:
            result['error'] = normalize(str(error))[:240]
        results.append(result)
    decisions = Counter(field['decision'] for result in results for field in result.get('fields', ()))
    return {'mode': 'compare_only', 'input': 'fixtures' if fixture_dir else 'live', 'sources': results,
            'failed': sum('error' in result for result in results), 'decisions': dict(decisions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('.pilot/report.json'))
    parser.add_argument('--fixtures', type=Path, help='Read prepared samples instead of the network')
    args = parser.parse_args()
    report = run(args.fixtures)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'failed': report['failed'], **report['decisions']}, ensure_ascii=False))
    return bool(report['failed'])


if __name__ == '__main__':
    raise SystemExit(main())
