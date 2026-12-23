"""Bounded public-calendar discovery. Leads are editorial input, never auto edits."""

import json
import re
from collections import Counter
from datetime import date
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup


URLS = {
    'ironstar-index': 'https://iron-star.com/event/f/sport-is-run',
    'runc-index': 'https://runc.run/',
    'firstbegovoy-index': 'https://1begovoy.ru/events?sport=run',
    'zabeg-index': 'https://xn--80acghh.xn--p1ai/cities.json',
    'getrun-index': 'https://get.run/races/europe/russia/',
    'probeg-index': 'https://probeg.org/races/country/RU/?date_region=2&hide_parkruns=1',
    # Главная без параметров показывает все предстоящие события (robots.txt закрывает /*?*).
    'grom-index': 'https://grom.place/',
}
# Виды спорта фильтра grom.place. Берётся только «Бег»; незнакомый вид — ошибка, а не пропуск.
GROM_SPORTS = {'Бег', 'Лыжи', 'Триатлон', 'Дуатлон', 'Акватлон', 'Плавание', 'Велогонка', 'Борьба'}
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
NON_RUNNING = re.compile(r'триатлон|дуатлон|акватлон|плавани|лыж|велогон|ходьб|каникросс|с питомцем|с собаками|быстрый п[её]с|swim|triathlon|aquathlon|indoor|в помещении|манеж|стадион', re.I)
VIRTUAL = re.compile(r'виртуальн|онлайн.забег|virtual|абонемент', re.I)
FOREIGN = re.compile(r'беларус|казахстан|кыргыз|киргиз|узбекистан|египет|шарм|турци|лондон|армени|азербайджан|грузи[яи]|серби|эмират|китай|кипр', re.I)
# Positive discipline/venue scopes reviewed on IRONSTAR's run calendar. Unknown
# brands/venues are not interpreted as running in Russia from a running leg alone.
IRON_BRANDS = re.compile(r'^(?:IRONLADY|MANSTAR|STARKIDS|ROSA RUN)\b', re.I)
IRON_RUSSIA = {'воронеж', 'нижний новгород', 'завидово', 'сириус сочи', 'сочи',
               'москва', 'санкт петербург', 'роза хутор', 'эстосадок', 'казань', 'геленджик'}
EDITIONS = ({'зимний', 'зимняя', 'зимние', 'winter', 'snow'},
            {'весна', 'весенний', 'весенняя', 'spring'},
            {'летний', 'летняя', 'лето', 'summer'},
            {'осенний', 'осенняя', 'осень', 'autumn'})


def edition(title):
    tokens = set(title.split())
    return {i for i, words in enumerate(EDITIONS) if words & tokens}


def text(node):
    return node.get_text(' ', strip=True) if node else ''


def dated(value):
    """Require an explicit year in the date field, not in the event title."""
    value = ' '.join(value.replace('\xa0', ' ').split()).casefold()
    iso = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', value)
    numeric = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(\d{4})', value)
    russian = re.fullmatch(r'(\d{1,2})(?:\s*[-–—]\s*\d{1,2})?\s+(' + '|'.join(MONTHS) + r')\s+(\d{4})(?:,\s*\d{1,2}:\d{2})?', value)
    try:
        if iso:
            result = date(*map(int, iso.groups()))
        elif numeric:
            result = date(int(numeric[3]), int(numeric[2]), int(numeric[1]))
        elif russian:
            result = date(int(russian[3]), MONTHS.index(russian[2]) + 1, int(russian[1]))
        else:
            return None
    except ValueError:
        return None
    return result.isoformat()


def checked_page(data, key):
    # bs4 repairs truncated HTML; a repaired partial download is not a full scan.
    if not re.search(br'</html\s*>\s*$', data.strip(), re.I):
        raise ValueError(f'{key}: incomplete HTML calendar')
    page = BeautifulSoup(data, 'html.parser')
    selectors = {'ironstar-index': 'a.event-item', 'runc-index': '.marathon-tiles-item',
                 'firstbegovoy-index': 'li:has(h2)',
                 'getrun-index': 'article.rc-row',
                 'probeg-index': 'article.calendar-item',
                 'grom-index': 'section.competitions__item'}
    if not page.select(selectors[key]):
        raise ValueError(f'{key}: calendar cards missing; not a verified empty season')
    if key == 'getrun-index':
        # Вкладка «Актуальные» называет число карточек: меньше на странице — список неполный.
        total = text(page.select_one('[data-rc-tab-btn="act"] .rc-seg__cnt')).replace('\xa0', '').replace(' ', '')
        if not total.isdecimal() or int(total) != len(page.select(selectors[key])):
            raise ValueError('Get.run: number of cards does not match the calendar counter')
    if key == 'probeg-index' and not page.select_one('select[name="country"] option[value="RU"][selected]'):
        raise ValueError('ProБЕГ: Russian calendar scope not confirmed')
    if key == 'firstbegovoy-index' and not page.select_one('select[name="sport"] option[value="run"][selected]'):
        raise ValueError('Первый Беговой: running filter not confirmed')
    return page


def collect(key, first, load, *, max_pages=10, max_bytes=5_000_000):
    """Follow only explicit next links, retaining host, route and every filter."""
    base = URLS[key]
    origin = urlsplit(base)
    filters = parse_qs(origin.query)
    pages, total, raw = [], 0, first
    for number in range(1, max_pages + 1):
        total += len(raw)
        if total > max_bytes:
            raise ValueError(f'{key}: calendar exceeds collection byte limit')
        page = checked_page(raw, key)
        pages.append(raw)
        if key == 'firstbegovoy-index':
            links = [a for a in page.select('a[href]') if text(a).startswith('Следующая')]
        elif key == 'probeg-index':
            links = [a for a in page.select('a[href]') if text(a) == '→']
        else:
            return raw
        targets = {urljoin(base, a['href']) for a in links}
        if not targets:
            # A changed arrow/label must not silently turn page 1 into a full scan.
            for anchor in page.select('a[href]'):
                target = urlsplit(urljoin(base, anchor['href']))
                numbers = parse_qs(target.query).get('page', [])
                if (target.netloc == origin.netloc and target.path == origin.path
                        and any(n.isdecimal() and int(n) > number for n in numbers)):
                    raise ValueError(f'{key}: pagination exists but next control is missing')
            return b'\n'.join(pages)
        if len(targets) != 1:
            raise ValueError(f'{key}: ambiguous next page')
        target = targets.pop()
        parsed = urlsplit(target)
        if (parsed.scheme != 'https' or parsed.netloc != origin.netloc or parsed.path != origin.path
                or parsed.fragment or parse_qs(parsed.query) != dict(filters, page=[str(number + 1)])):
            raise ValueError(f'{key}: next page left the reviewed route or filters')
        if number == max_pages:
            raise ValueError(f'{key}: calendar exceeds page limit')
        raw = load(target)


def safe_link(base, href):
    link = urljoin(base, href or '')
    parsed = urlsplit(link)
    return link if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password else ''


def record(key, name, when, place, href, distances='', *, provider_id=None, kind=None, race_id=None):
    if kind is None and re.search(r'трейл|trail', name, re.I):
        kind = 'trail'
    return dict(name=name, date=dated(when), place=place, link=safe_link(URLS[key], href),
                distances=distances, categories=['trejl'] if kind == 'trail' else ['shosse'] if kind == 'road' else [],
                provider_event_id=provider_id, verified_race_id=race_id)


def extract(key, data, baselines):
    from pilot.check_sources import SOURCE_REGISTRY, race_name_key
    if key == 'zabeg-index':
        payload = json.loads(data)
        entries = payload.get('values') if isinstance(payload, dict) else None
        if not isinstance(entries, list) or not entries:
            raise ValueError('ЗаБег.РФ: public city list missing')
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError('ЗаБег.РФ: invalid city record')
            if not entry.get('public') or entry.get('event_public_id') != 'zabeg2027':
                continue
            code = entry.get('public_id', '')
            if not isinstance(code, str) or not re.fullmatch(r'zabeg2027_\d+(?:_\d+)?', code):
                raise ValueError('ЗаБег.РФ: unexpected city identity')
            city = entry.get('city', {})
            if (not isinstance(city, dict) or not isinstance(city.get('name_ru'), str)
                    or not isinstance(entry.get('start_time'), str)
                    or not isinstance(entry.get('external_url', ''), str)):
                raise ValueError('ЗаБег.РФ: invalid city metadata')
            # OKATO identifies the Russian municipality; no inference from lat/lon.
            if not city.get('okato'):
                continue
            external = safe_link(URLS[key], entry['external_url']) if entry.get('external_url') else ''
            yield record(key, 'ЗаБег.РФ · ' + city['name_ru'], entry['start_time'].split('T')[0],
                         city['name_ru'], external or URLS[key].rsplit('/', 1)[0] + '/', provider_id=code, kind='road')
        return
    page = checked_page(data, key)
    if key == 'ironstar-index':
        for card in page.select('a.event-item'):
            brand, place = text(card.select_one('.title')), text(card.select_one('.place'))
            if not IRON_BRANDS.search(brand) or race_name_key(place) not in IRON_RUSSIA:
                continue
            title = card.get('title', '').split(' - ')[0] or f'{brand} {place}'
            yield record(key, title, text(card.select_one('.date')), place, card.get('href'),
                         ', '.join(text(x) for x in card.select('.distance')), kind='road')
    elif key == 'runc-index':
        cards = page.select('.marathon-tiles-item')
        for card in cards:
            if text(card.select_one('.marathon-tiles-item__year')) != '2027':
                continue
            name = text(card.select_one('.marathon-tiles-item__name'))
            anchor = card.get('href', '')
            if not re.fullmatch(r'#marathonItem\d+', anchor):
                raise ValueError('RUNC: details anchor changed')
            panel = page.select_one(anchor)
            if panel is None or race_name_key(text(panel.select_one('.big-slider-item__info-name'))) != race_name_key(name):
                raise ValueError('RUNC: calendar/details identity mismatch')
            matching = []
            for code, config in SOURCE_REGISTRY['community_events'].items():
                if race_name_key(name) not in {race_name_key(x) for x in config['titles']}:
                    continue
                siblings = [c for c in cards if text(c.select_one('.marathon-tiles-item__year')) == '2027'
                            and race_name_key(text(c.select_one('.marathon-tiles-item__name'))) == race_name_key(name)]
                if 'occurrence' not in config or siblings.index(card) == config['occurrence']:
                    matching.append(int(code))
            if race_name_key(name) in {race_name_key('СберПрайм Московский марафон'), race_name_key('Московский марафон')}:
                matching.extend(b['id'] for n, b in baselines.items() if 'московский марафон' in race_name_key(n))
            race_id = matching[0] if len(set(matching)) == 1 else None
            baseline = next((b for b in baselines.values() if b['id'] == race_id), None)
            when = ' '.join(text(card.select_one('.marathon-tiles-item__' + part)) for part in ('day', 'month', 'year'))
            yield record(key, name, when, baseline['place'] if baseline else 'Локация уточняется', anchor,
                         ', '.join(text(x) for x in panel.select('.distances__item')),
                         provider_id=race_name_key(name) + ':' + text(card.select_one('.marathon-tiles-item__month')),
                         race_id=race_id)
    elif key == 'firstbegovoy-index':
        for card in page.select('li:has(h2)'):
            divs = card.find_all('div', recursive=False)
            details = card.select_one('a[href^="/events/"]')
            if not details or len(divs) < 2:
                raise ValueError('Первый Беговой: event metadata changed')
            place = next((text(x) for x in divs if 'text-sm' in x.get('class', []) and 'text-muted-foreground' in x.get('class', [])), '')
            distances = ', '.join(text(x) for x in divs if 'text-xs' in x.get('class', []))
            yield record(key, text(card.select_one('h2')), text(divs[0]), place, details['href'], distances)
    elif key == 'getrun-index':
        # Разметка сайта с декабря 2026: строка .rc-row, полная дата — в кнопке «В план».
        for card in page.select('article.rc-row'):
            anchor, button = card.select_one('.rc-title a[href]'), card.select_one('[data-plan-date]')
            notes = card.select('.rc-sub span:not(.rc-dot)')
            if not anchor or not button or not notes:
                raise ValueError('Get.run: event metadata changed')
            if not urlsplit(safe_link(URLS[key], anchor['href'])).path.startswith('/races/europe/russia/'):
                continue
            # Тип забега сайт указывает не всегда; без него вид определяется по названию.
            kind = text(notes[1]) if len(notes) > 1 else ''
            if kind and not re.search(r'трейловый|городской|скайранинг', kind, re.I) or NON_RUNNING.search(kind):
                continue
            when = dated(button['data-plan-date'])
            visible = re.fullmatch(r'(\d{1,2}) ([а-я]{3})[а-я]*\.?', text(card.select_one('.rc-date__day')).casefold())
            if not when or not visible:
                raise ValueError('Get.run: event date changed')
            day = date.fromisoformat(when)
            if (int(visible[1]), visible[2]) != (day.day, MONTHS[day.month - 1][:3]) or card.get('data-ym') != when[:7]:
                raise ValueError('Get.run: structured and visible dates disagree')
            yield record(key, text(anchor), when, text(notes[0]), anchor['href'],
                         ', '.join(text(x) for x in card.select('.rc-dist')),
                         kind='trail' if 'трейл' in kind.casefold() else 'road' if kind else None)
    elif key == 'grom-index':
        for card in page.select('section.competitions__item'):
            anchor = card.select_one('a.competitions__item-link[href]')
            sport = card.select('.competitions__category [data-category]')
            name = text(card.select_one('.competitions__title'))
            when = dated(text(card.select_one('.competitions__date')))
            place = text(card.select_one('.competitions__address--desktop')).replace(' ,', ',')
            if not anchor or len(sport) != 1 or text(sport[0]) not in GROM_SPORTS or not name or not when or not place:
                raise ValueError('Grom: event card changed: вид, дата, название или место не читаются' +
                                 (f' ({name})' if name else ''))
            if (sport[0].get('data-category') == 'run') != (text(sport[0]) == 'Бег'):
                raise ValueError('Grom: event card changed: вид спорта противоречив (' + name + ')')
            if text(sport[0]) != 'Бег':
                continue
            if not re.fullmatch(r'https://grom\.place/competitions/[A-Za-z0-9_-]+', anchor['href']):
                raise ValueError('Grom: event card changed: незнакомый адрес события (' + name + ')')
            yield record(key, name, when, place, anchor['href'],
                         ', '.join(text(x) for x in card.select('.competitions__description li')))
    elif key == 'probeg-index':
        for card in page.select('article.calendar-item'):
            anchor, when = card.select_one('h3 a[href]'), text(card.select_one('.when-line'))
            labels = [text(x) for x in card.select('.planned span.badge')]
            if not anchor or not re.fullmatch(r'/event/\d+/', anchor.get('href', '')):
                raise ValueError('ПроБЕГ: event identity changed')
            # A multisport race's running leg is not a standalone running event.
            if NON_RUNNING.search(' '.join(labels)):
                continue
            if not any(re.search(r'\d\s*(?:км|м)\b|марафон|миля|час', x, re.I) for x in labels):
                continue
            lead = record(key, text(anchor), when, text(card.select_one('.meta')), anchor['href'], ', '.join(labels))
            lead['alternate_links'] = [safe_link(URLS[key], a['href']) for a in card.select('.links a[href]')
                                       if text(a) in ('Сайт', 'Регистрация')]
            yield lead


def parse(data, baselines, *, key):
    from pilot.check_sources import (SOURCE_REGISTRY, event_url_key, location_key, make_field, race_name_key)
    known_urls = {n: {event_url_key(u) for u in b['links'] if u} for n, b in baselines.items()}
    counts = Counter(u for urls in known_urls.values() for u in urls)
    aliases = {event_url_key(u): code for u, code in SOURCE_REGISTRY['discovery_aliases'].items()}
    fields, seen, dated_cards = [], set(), 0
    for lead in extract(key, data, baselines):
        day, name, place = lead['date'], lead['name'], lead['place']
        if not day:
            continue
        dated_cards += 1
        if not day.startswith('2027-') or not name or not place or not lead['link']:
            continue
        if NON_RUNNING.search(name) or VIRTUAL.search(name) or FOREIGN.search(place):
            continue
        url_key = event_url_key(lead['link'])
        url_keys = {event_url_key(u) for u in [lead['link'], *lead.get('alternate_links', [])] if u}
        identity = (race_name_key(name), location_key(place), day)
        if identity in seen:
            continue
        seen.add(identity)
        title = race_name_key(re.sub(r'\b20\d{2}\b', '', name))
        location = location_key(place)
        old_title_year = bool(re.search(r'\b20(?!27)\d{2}\b', name))
        possible = []
        for n, b in baselines.items():
            existing = race_name_key(n)
            same_name = title == existing or (min(len(title.split()), len(existing.split())) > 1 and
                        (f' {title} ' in f' {existing} ' or f' {existing} ' in f' {title} '))
            compatible_edition = edition(title) == edition(existing)
            generic = {'область', 'край', 'республика', 'окрестности', 'район', 'гора', 'город', 'поселок'}
            local_tokens = set(location.split()) - generic
            known_tokens = set(location_key(b['place']).split()) - generic
            same_place = bool(local_tokens & known_tokens)
            # Partial distinctive names only suggest a duplicate, never confirm it.
            shared_words = ((set(title.split()) & set(existing.split()))
                            - local_tokens - known_tokens
                            - {'марафон', 'полумарафон', 'забег', 'трейл', 'running', 'trail'})
            similar_name = same_place and any(len(word) >= 7 for word in shared_words)
            # Shared RUNC root/Hero registration URLs do not identify a race.
            same_url = key != 'runc-index' and any(u in known_urls[n] and counts[u] == 1 and u[1]
                                                  for u in url_keys)
            rank = (3 if lead['verified_race_id'] == b['id'] or aliases.get(url_key) == b['id'] else
                    2 if same_url and same_name and compatible_edition else
                    1 if same_name and same_place and compatible_edition else 0)
            if rank or same_name or same_url or similar_name:
                possible.append((n, rank))
        strongest = max((rank for _, rank in possible), default=0)
        matches = [n for n, rank in possible if rank == strongest and rank > 0]
        matched = baselines[matches[0]] if len(matches) == 1 else None
        if matched and matched['dates'][0] <= day <= matched['dates'][1] and not old_title_year:
            # Discovery confirms dates only, never price/registration/distances.
            continue
        lead.pop('verified_race_id')
        lead.update(possible_matches=[n for n, _ in possible], race_id=matched['id'] if matched else None,
                    category='ambiguous' if old_title_year else
                    'date_conflict' if matched else 'ambiguous' if possible else 'new')
        fields.append(make_field('race_lead', lead, None, f'{day} · {name} · {place}'))
    # Зимой на grom.place может не быть ни одного забега — это не поломка: карточки уже проверены.
    if not dated_cards and key != 'grom-index':
        raise ValueError(f'{key}: no explicitly dated calendar cards; manual inspection required')
    return fields
