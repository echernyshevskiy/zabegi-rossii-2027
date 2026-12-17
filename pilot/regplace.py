"""Карточка события на reg.place: дата, дистанции, регистрация и текущая цена.

Источник подключается сам, когда у старта каталога ровно одна ссылка вида
https://reg.place/events/<код> (страница забега или regUrl). Время старта не берём:
в программе одна общая строка «Старт забега», а не часы дистанций.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

EVENT = re.compile(r'/events/[A-Za-z0-9_-]{1,160}')
AMOUNT = re.compile(r'(\d[\d ]*(?:,\d{1,2})?) ₽')


def event_url(links):
    """Единственная карточка события среди ссылок старта или None."""
    found = set()
    for link in links:
        parsed = urlsplit(link or '')
        path = parsed.path.rstrip('/')
        if parsed.scheme == 'https' and parsed.netloc == 'reg.place' and EVENT.fullmatch(path):
            found.add('https://reg.place' + path)
    return found.pop() if len(found) == 1 else None


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def rubles(value):
    """«От 2 105,26 ₽» → 2105: в каталоге целые рубли, копейки сервисного сбора округляем."""
    match = AMOUNT.search(value)
    if not match:
        return None
    return int(Decimal(match[1].replace(' ', '').replace(',', '.')).quantize(Decimal(1), ROUND_HALF_UP))


def kilometres(card):
    for item in card.select('.race-card__meta-item'):
        if text(item.select_one('.race-card__meta-label')) == 'Дистанция':
            match = re.search(r'(\d[\d ]*(?:,\d+)?) (км|м)$', text(item))
            if match:
                km = float(match[1].replace(' ', '').replace(',', '.'))
                return km / 1000 if match[2] == 'м' else km
    return None


def deadline(note):
    match = re.search(r'Регистрация до (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \(UTC([+-]\d{1,2})\)', note)
    return match and datetime.fromisoformat(match[1]).replace(tzinfo=timezone(timedelta(hours=int(match[2]))))


def parse(data, baseline, *, url, now=None):
    from pilot.check_sources import SourceError, check_price, make_field, unavailable_field
    from pilot.registration_status import text_status
    from work.course_data import is_relay_course
    now = now or datetime.now(timezone.utc)
    page = BeautifulSoup(data, 'html.parser')
    identity = page.select_one('meta[property="og:url"]')
    intro = page.select_one('.event-page__intro')
    if intro is None or identity is None or identity.get('content', '').rstrip('/') != url:
        raise SourceError('reg.place: это не карточка выбранного события')
    raw = text(intro.select_one('.event-page__date'))
    days = [date(int(y), int(m), int(d)).isoformat() for d, m, y in re.findall(r'(\d{2})\.(\d{2})\.(\d{4})', raw)]
    if len(days) not in (1, 2) or days[0] > days[-1] or any(not day.startswith('2027-') for day in days):
        raise SourceError('reg.place: дата события не относится к сезону 2027')
    fields = [make_field('date_range', [days[0], days[-1]], baseline['dates'], 'reg.place ' + raw)]

    cards = page.select('#races article.race-card')
    action = intro.select_one('.event-page__actions a.btn-cta[href]')
    closes = deadline(text(intro.select_one('.event-page__registration-note')))
    explicit = {text_status(string) for string in intro.stripped_strings} - {None}
    can_register = (action is not None and text(action).startswith('Зарегистрироваться')
                    and action['href'] in (url + '/registration', urlsplit(url).path + '/registration')
                    and any('race-card--available' in card.get('class', []) for card in cards))
    open_now = can_register and not explicit and closes is not None and now <= closes
    if open_now:
        field = make_field('registration', 'open', baseline.get('state'),
                           'Кнопка «Зарегистрироваться», приём до ' + closes.strftime('%d.%m.%Y %H:%M'))
        field['course_states'] = [dict(name=text(card.select_one('.race-card__title')), state='open',
                                       reason='Дисциплина доступна') for card in cards
                                  if 'race-card--available' in card.get('class', [])]
        fields.append(field)
    elif len(explicit) == 1 and not can_register:
        state = explicit.pop()
        proof = next(string for string in intro.stripped_strings if text_status(string) == state)
        fields.append(make_field('registration', state, baseline.get('state'), proof))
    else:
        fields.append(unavailable_field('registration', 'reg.place: статус регистрации не указан однозначно'))

    amounts = []
    for card in cards:
        title, km = text(card.select_one('.race-card__title')), kilometres(card)
        button = text(card.select_one('.race-card__button--primary'))
        if km is None or 'race-card--available' not in card.get('class', []) or not open_now:
            continue
        relay = bool(re.search(r'эстафет', title, re.I))
        known = [slot for slot in baseline['slots'] if slot['km'] == km and is_relay_course(slot) == relay
                 and slot.get('audience', 'adult') == 'adult']
        twins = [other for other in cards if kilometres(other) == km
                 and bool(re.search(r'эстафет', text(other.select_one('.race-card__title')), re.I)) == relay]
        if len(known) != 1 or len(twins) != 1:
            continue
        value = rubles(button)
        listed = {rubles(text(node)) for node in card.select('.race-price__amount')} - {None}
        if value is None or listed and value not in listed:
            amounts.append(dict(unavailable_field('price_rub', f'Текущая цена «{button}» не совпадает со списком цен'),
                                subject=title, slot_km=km, slot_id=known[0]['id']))
            continue
        field = check_price(f'{value} ₽', baseline, km, title, sid=known[0]['id'])
        if field['decision'] != 'review':
            field['evidence'] = button
        amounts.append(field)
    return fields + amounts


def definitions(baselines):
    from functools import partial
    from pilot.check_sources import Source
    for name, baseline in baselines.items():
        url = event_url(baseline['links'])
        if url:
            yield Source(f"regplace-{baseline['id']}", name, url, 'text/html', partial(parse, url=url),
                         ('date_range', 'registration', 'price_rub'))
