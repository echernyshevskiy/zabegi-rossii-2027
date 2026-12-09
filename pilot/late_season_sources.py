"""Reviewed late-season announcement and O-time routes; no guessed year or course."""
from datetime import datetime, timezone, timedelta
import hashlib
import re

from bs4 import BeautifulSoup, Tag

from pilot.discovery_primary import fingerprint

MOSCOW = timezone(timedelta(hours=3))


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def day(value):
    return datetime.strptime(value, '%d.%m.%Y').date().isoformat()


def section(page, anchor):
    from pilot.check_sources import displayed
    nodes = page.select(f'a[name="{anchor}"]')
    if len(nodes) != 1 or not displayed(nodes[0]):
        raise ValueError('Missing or ambiguous O-time section')
    parts = []
    for node in nodes[0].next_siblings:
        if isinstance(node, Tag) and node.name == 'a' and node.get('name', '').startswith('start'):
            break
        parts.append(str(node))
    return BeautifulSoup(''.join(parts), 'html.parser')


def inspect(data, profile):
    from pilot.check_sources import displayed
    if profile['html_kind'] != 'otime' and not re.search(br'</html\s*>\s*$', data.strip(), re.I):
        raise ValueError('Incomplete source HTML')
    page = BeautifulSoup(data, 'html.parser')
    if profile['html_kind'] == 'volgograd_calendar':
        headings = [h for h in page.select('h2') if text(h) == 'беговые приключения на 2027 год']
        if len(headings) != 1 or not displayed(headings[0]):
            raise ValueError('Explicit 2027 organiser calendar missing or ambiguous')
        calendar = None
        for node in headings[0].find_all_next(['h2', 'div']):
            if node.name == 'h2':
                break
            if 't513' in node.get('class', []):
                calendar = node
                break
        if calendar is None:
            raise ValueError('No calendar bound to the 2027 heading')
        rows = [r for r in calendar.select('.t513__row') if text(r.select_one('.t513__title')) == profile['event_title']]
        if len(rows) != 1:
            raise ValueError('Reviewed announcement missing or ambiguous')
        if not displayed(rows[0]):
            raise ValueError('Announcement is hidden')
        label = text(rows[0].select_one('.t513__time'))
        from pilot.calendar_discovery import dated
        start = dated(label + ' 2027')
        if not start or not start.startswith('2027-'):
            raise ValueError('Explicit organiser date missing')
        facts = dict(name=profile['event_title'], dates=[start, start], place='Калач-на-Дону — Пятиморск',
                     organizer='Волгоград Марафон', distances_km=[], regulation_links=[])
        # Only the scoped announcement is proof; unrelated events/footer years
        # cannot confirm this race, and a new registration link requires review.
        proof = dict(facts=facts, announcement=text(rows[0]),
                     links=[a['href'] for a in rows[0].select('a[href]')])
        return facts, proof, dict(state='unknown')
    if profile['html_kind'] != 'otime':
        raise ValueError('Unknown reviewed HTML route')
    # This legacy endpoint omits </html>; require its terminal footer instead.
    if not page.select_one('#mainfooter a[href="https://reg.o-time.ru/img/privat.pdf"]') or not data.rstrip().endswith(b'</div>'):
        raise ValueError('Incomplete O-time page')
    headings = page.select('.logonameback3')
    if (len(headings) != 1 or profile['event_title'] not in text(headings[0]) or not displayed(headings[0])
            or re.search(r'отмен|перенос|cancel|postpon', text(headings[0]), re.I)):
        raise ValueError('O-time event identity differs from reviewed card')
    found = re.search(r'\b\d{2}\.\d{2}\.\d{4}\b', text(headings[0]))
    if not found or not found[0].endswith('.2027'):
        raise ValueError('O-time event year/date missing')
    start = day(found[0])
    reg, programme, location = (section(page, name) for name in ('startReg', 'startTime', 'startRoad'))
    documents = [a['href'] for a in reg.select('a[href]') if a['href'] == profile['document_url']]
    if len(documents) != 1:
        raise ValueError('Reviewed regulation link missing or changed')
    opening = r'(?:Entry is open till|Регистрация открыта до|Заявка открыта до)\s*(\d{2}\.\d{2}\.2027)'
    labels = [node for node in reg.select('i') if displayed(node) and re.search(opening, text(node))]
    deadline = re.search(opening, text(labels[0])) if len(labels) == 1 else None
    registration_link = reg.select_one('a[href="https://reg.o-time.ru/step1.php?ev=0&event=27050"]')
    green = reg.select_one('img[src$="/green.gif"]')
    state = 'open' if deadline and registration_link and displayed(registration_link) and green and displayed(green) else None
    if state is None:
        raise ValueError('No unambiguous current O-time registration state')
    prices = {}
    for row in reg.select('table tr'):
        if not displayed(row):
            raise ValueError('Hidden O-time ticket')
        cells = row.find_all('td', recursive=False)
        label = re.fullmatch(r'(5|10) км:', text(cells[0])) if len(cells) == 2 else None
        if not label:
            raise ValueError('Unreviewed O-time ticket layout')
        highlighted = cells[1].select('[style*="background-color:yellow"]')
        if len(highlighted) != 1 or not displayed(highlighted[0]) or not re.fullmatch(r'\d+ ₽', text(highlighted[0])):
            raise ValueError('No single explicitly highlighted current ticket price')
        km = int(label[1])
        if km in prices:
            raise ValueError('Repeated O-time distance')
        prices[km] = int(text(highlighted[0]).split()[0])
    if set(prices) != {5, 10}:
        raise ValueError('O-time course lineup changed')
    until = re.search(r'Указанные взносы действуют до (\d{2}\.\d{2}\.2027)', text(reg))
    if not until:
        raise ValueError('Current tariff period missing')
    starts = {}
    for row in programme.select('table tr'):
        if not displayed(row):
            raise ValueError('Hidden programme row')
        cells = row.find_all('td', recursive=False)
        if len(cells) != 2:
            raise ValueError('Unknown programme row')
        km = re.search(r'старт участников на дистанци[юи] (5|10) км', text(cells[1]), re.I)
        if km:
            if int(km[1]) in starts:
                raise ValueError('Ambiguous programme start')
            starts[int(km[1])] = datetime.strptime(text(cells[0]), '%H:%M').strftime('%H:%M')
    if set(starts) != {5, 10}:
        raise ValueError('O-time running starts missing')
    coordinates = re.search(r'\b(59\.\d+)\s+(30\.\d+)\b', text(location))
    if not coordinates:
        raise ValueError('Reviewed start location missing')
    facts = dict(name=profile['event_title'], dates=[start, start], place='Санкт-Петербург, парк Александрино',
                 organizer='СПОРТ ДРАЙВ', distances_km=[5, 10], regulation_links=documents)
    proof = dict(facts=facts, prices=prices, price_until=day(until[1]), starts=starts,
                 deadline=day(deadline[1]), coordinates=[float(coordinates[1]), float(coordinates[2])])
    return facts, proof, dict(state=state, deadline=proof['deadline'])


def observed(data, profile, *, now=None):
    facts, proof, registration = inspect(data, profile)
    if fingerprint(facts) != profile['facts_sha256'] or fingerprint(proof) != profile['review_sha256']:
        raise ValueError('Reviewed announcement or O-time facts changed; editorial review required')
    now = (now or datetime.now(timezone.utc)).astimezone(MOSCOW)
    if registration.get('deadline') and now.date().isoformat() > registration['deadline']:
        registration['state'] = 'closed'
    return facts, proof, registration


def price_is_current(proof, *, now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(MOSCOW)
    return bool(proof.get('price_until')) and now.date().isoformat() <= proof['price_until']


def confirm(profile, *, fetch=None):
    from pilot.discovery_primary import request
    from pilot.document_monitor import download
    from urllib.parse import urlsplit
    facts, proof, registration = observed((fetch or request)(profile['url']), profile)
    if registration['state'] != profile['detail']['state']:
        raise ValueError('Current registration differs from proposed card')
    if proof.get('price_until') and not price_is_current(proof):
        raise ValueError('Proposed price has expired')
    for document in profile.get('documents', []):
        raw = fetch(document['url']) if fetch else download(document['url'], {urlsplit(document['url']).hostname})[0]
        if hashlib.sha256(raw).hexdigest() != document['sha256']:
            raise ValueError('Reviewed regulation changed')
    return dict(facts=facts, registration=registration, facts_sha256=profile['facts_sha256'], review_sha256=profile['review_sha256'])
