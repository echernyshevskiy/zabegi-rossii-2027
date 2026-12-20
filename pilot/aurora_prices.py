"""Current Aurora Trail tariffs from the API used by the organiser's page."""

from datetime import datetime
import json
import re

from bs4 import BeautifulSoup

from pilot.commercial import course, price_fields, text


URL = 'https://auroratrail.run/'
PRICE_URL = 'https://api.auroratrail.run/api/prices'
PRICE_CHANNEL = re.compile(r"\burl:\s*['\"]" + re.escape(PRICE_URL) + r"['\"]")


def price_feed(data, *, race, key):
    from pilot.check_sources import Source, SourceError

    page = BeautifulSoup(data, 'html.parser')
    if not any(PRICE_CHANNEL.search(script.get_text()) for script in page.select('script')):
        raise SourceError('Aurora Trail: страница больше не ссылается на проверенное API')
    return Source(key + '-prices', race, PRICE_URL, 'application/json', None, (), timeout=15, connect_timeout=8)


def parse(data, baseline, *, event, companion, now=None):
    from pilot.check_sources import MOSCOW, SourceError, displayed, extract_date

    now = now or datetime.now(MOSCOW)
    page = BeautifulSoup(data, 'html.parser')
    date_text = text(page.select_one('.at-hero__title'))
    if (not re.match(r'^Aurora Trail 2027\b', text(page.title))
            or extract_date(date_text, expected_year=2027) != baseline['dates']):
        raise SourceError('Aurora Trail: дата или сезон страницы изменились')
    if now.astimezone(MOSCOW).date().isoformat() >= baseline['dates'][0]:
        return price_fields([], baseline, proof='Старт уже наступил')

    payload = json.loads(companion)
    if not isinstance(payload, dict) or payload.get('success') is not True or not isinstance(payload.get('prices'), dict):
        raise SourceError('Aurora Trail: API не подтвердило текущие цены')
    try:
        updated = datetime.fromisoformat(payload['updated_at'])
        age = (now - updated).total_seconds()
    except (KeyError, TypeError, ValueError) as error:
        raise SourceError('Aurora Trail: API не указало время обновления') from error
    if not -300 <= age <= 86400:
        raise SourceError('Aurora Trail: ответ API устарел или датирован будущим')

    cards = page.select('.at-routes .at-card')
    observations = []
    for code, rule in event['bindings'].items():
        candidates = [card for card in cards if card.select_one(f'.at-price[data-at-price="{code}"]')]
        if len(candidates) != 1 or not displayed(candidates[0]):
            continue
        card = candidates[0]
        title = text(card.select_one('.at-card__name'))
        length = re.match(r'^(\d+(?:[.,]\d+)?) км ·', text(card.select_one('.at-card__meta')))
        actions = [a for a in card.select('.at-card__actions a[href]') if displayed(a)
                   and a.get('aria-disabled') != 'true' and text(a) == 'Регистрация'
                   and re.fullmatch(r'#order:' + re.escape(code) + r'=\d+', a['href'])]
        ticket = payload['prices'].get(code)
        if (not length or float(length[1].replace(',', '.')) != rule['km'] or len(actions) != 1
                or not isinstance(ticket, dict) or ticket.get('tilda_code') != code
                or ticket.get('distance_id') != rule['distance_id'] or ticket.get('name') != rule['title']
                or title.casefold() != rule['title'].casefold() or ticket.get('km') != rule['km']):
            continue
        slot = course(title, rule['km'], baseline, sid=rule['id'])
        amount = ticket.get('price')
        if (slot and slot.get('name') == rule['name'] and type(amount) is int and 0 <= amount <= 100_000_000):
            observations.append((slot, amount, {}))
    return price_fields(observations, baseline, proof='Текущий тариф API организатора, сверенный с кодом на странице')
