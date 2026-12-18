"""Страницы забегов Бегового сообщества: бот сам находит их по календарю runc.run.

Пока у старта в календаре метка «Скоро», страницы нет и проверять нечего. Когда появляется
кнопка «Подробнее», источник открывает её ссылку и читает статус, цены и время старта по общему
шаблону сайтов *.runc.run. Правила собираются из самой страницы и передаются в parse_page,
то есть действуют те же доказательства, что и для страниц, прописанных в official_events.
Старты с ручной записью в official_events сюда не попадают.
"""
from functools import partial
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

COMMUNITY_URL = 'https://runc.run/'
ROW = (r'(?:с\s+)?(?P<from>\d{2}\.\d{2}\.\d{4})\s+по\s+(?P<through>\d{2}\.\d{2}\.\d{4})'
       r'\s+[—–-]\s+(?P<fee>\d[\d\s]{2,7}?)\s+рублей')
FEE_END = ['Для иностранных граждан', 'Для юношей', 'Для спортсменов', 'Регистрационный взнос',
           'Обратите внимание', 'скидк', 'Скидк']
DATE = (r'(?:(?P<first>\d{1,2}\s+[а-яё]+)\s*[-–—]\s*)?'
        r'(?P<date>\d{1,2}(?:\s*[-–—]\s*\d{1,2})?\s+[а-яё]+\s+2027)')
BUTTON = dict(selector='.run-intro-botton-buttons a.btn', text='Зарегистрироваться',
              href=r'https://runc\.run/race/\d+/')


def page_url(value):
    parsed = urlsplit(value or '')
    if (parsed.scheme == 'https' and re.fullmatch(r'[a-z0-9-]+\.runc\.run', parsed.netloc)
            and re.fullmatch(r'/?(?:ru/?)?', parsed.path) and not parsed.query):
        return f"https://{parsed.netloc}{parsed.path or '/'}"
    return None


def event_link(data, *, titles, occurrence):
    """Ссылка «Подробнее» нужного старта в календаре; None, пока страницы нет."""
    from pilot.check_sources import SourceError, community_card, visible_text
    page = BeautifulSoup(data, 'html.parser')
    card, panel = community_card(page, titles, occurrence)
    if panel is None or visible_text(card.select_one('.marathon-tiles-item__badge')):
        return None
    links = {a.get('href') for a in panel.select('.big-slider-item__buttons a[href]')
             if visible_text(a) == 'Подробнее'}
    if not links:
        return None
    url = page_url(next(iter(links))) if len(links) == 1 else None
    if url is None:
        raise SourceError('Беговое сообщество: ссылка «Подробнее» неоднозначна или ведёт на другой сайт')
    return url


def other_day_link(data):
    """Страница другого дня того же старта (плитки «17 апреля / 18 апреля»)."""
    from pilot.check_sources import SourceError
    page = BeautifulSoup(data, 'html.parser')
    links = {page_url(a['href']) for a in page.select('.day-tiles-list a.day-tiles-item[href]')}
    if not links:
        return None
    if len(links) != 1 or None in links:
        raise SourceError('Беговое сообщество: страница другого дня неоднозначна')
    return links.pop()


def follow(source, find):
    def companion(data):
        url = find(data)
        return source(url) if url else None
    return companion


def kilometres(label):
    match = re.fullmatch(r'(\d{1,3}(?:[.,]\d{1,3})?) км', label.strip())
    return float(match[1].replace(',', '.')) if match else None


def slot_for(label, baseline):
    """Личная взрослая дистанция каталога; 42 и 42,2 км — одна и та же."""
    from work.course_data import is_relay_course
    km = kilometres(label)
    known = [s for s in baseline['slots'] if km is not None and abs(s['km'] - km) < 0.25
             and s.get('audience', 'adult') == 'adult' and not is_relay_course(s)]
    return known[0] if len(known) == 1 else None


def build_event(page, baseline):
    """Правила parse_page для этой страницы и подписи дистанций, которых нет в каталоге."""
    from pilot.check_sources import visible_text
    header = [visible_text(node) for node in page.select('.run-intro-distances__item')]
    header = [part.strip() for text in header for part in text.split('•') if kilometres(part.strip()) is not None]
    prices, unknown = [], []
    for index, block in enumerate(page.select('.info-content')):
        if visible_text(block.select_one('.info-content__heading')) != 'Стоимость':
            continue
        tab = next((p['data-run-page-tab-content'] for p in block.parents
                    if p.has_attr('data-run-page-tab-content')), None)
        label = visible_text(page.select_one(f'[data-run-page-tab-item="{tab}"] span')) if tab else ''
        if kilometres(label) is None:
            label = header[0] if len(set(header)) == 1 else ''
        slot = slot_for(label, baseline)
        if slot is None:
            unknown.append(label or 'без дистанции')
            continue
        block['data-fee-block'] = str(index)
        prices.append(dict(selector=f'[data-fee-block="{index}"] .info-content__body', start='Для граждан РФ',
                           end=FEE_END, row=ROW, columns={'fee': slot['id']}))
    starts = []
    for label in dict.fromkeys(header):
        slot = slot_for(label, baseline)
        pattern = r'(?P<time>\d{2}:\d{2}) Старт забега на (?:дистанцию )?' + re.escape(label) + r'(?![.,]?\d).*'
        if slot and any(re.fullmatch(pattern, visible_text(row), re.I) for row in page.select('#Schedule tr')):
            starts.append(dict(selector='#Schedule tr', id=slot['id'], pattern=pattern))
    heading = visible_text(page.select_one('h1'))
    return dict(url=COMMUNITY_URL, identity=dict(selector='h1', pattern=re.escape(heading)),
                date=dict(selector='.run-intro__date', pattern=DATE), prices=prices, starts=starts,
                registration=dict(selector='.run-intro', button=BUTTON)), unknown


def parse(data, baseline, *, companion, titles, occurrence=None, registration=True, today=None):
    from pilot.check_sources import (SourceError, community_card, community_dates, make_field,
                                     race_name_key, unavailable_field, visible_text)
    from pilot.document_links import page_links
    from pilot.official_pages import parse_page
    card, _ = community_card(BeautifulSoup(data, 'html.parser'), titles, occurrence)
    if companion is None:
        badge = visible_text(card.select_one('.marathon-tiles-item__badge')) or 'Страницы забега ещё нет'
        return [make_field('registration_signal', badge, None, badge),
                dict(unavailable_field('price_rub', 'Страница забега ещё не опубликована'), not_published=True),
                make_field('regulation_links', [], None, 'Страницы забега ещё нет')]
    page = BeautifulSoup(companion, 'html.parser')
    title = f" {race_name_key(visible_text(page.select_one('h1')))} "
    if not any(f' {race_name_key(name)} ' in title for name in titles):
        raise SourceError('Страница забега Бегового сообщества относится к другому старту')
    event, unknown = build_event(page, baseline)
    fields = parse_page(str(page), baseline, event=event, today=today)
    dates = next(f for f in fields if f['field'] == 'date_range')
    links = make_field('regulation_links', page_links(companion, COMMUNITY_URL), None,
                       'Положение на странице забега')
    if dates['observed'] != community_dates(card):
        return [unavailable_field('registration', 'Дата на странице забега расходится с календарём Бегового сообщества'),
                unavailable_field('price_rub', 'Дата на странице забега расходится с календарём Бегового сообщества'),
                links]
    result = [f for f in fields if f['field'] not in ('date_range', 'regulation_links')
              and (registration or f['field'] != 'registration')]
    for field in result:
        if field['field'] == 'registration' and field['decision'] != 'review':
            field['explicit'] = True
    result += [unavailable_field('price_rub', f'Цена для «{label}»: такой дистанции нет в каталоге', label)
               for label in unknown]
    if not event['prices'] and not unknown:
        result.append(dict(unavailable_field('price_rub', 'На странице забега нет блока стоимости'),
                           not_published=True))
    return result + [links]


def definitions(baselines):
    from pilot.check_sources import MOSCOW_MARATHON_TITLES, SOURCE_REGISTRY, Source, official_race
    names = {race['id']: name for name, race in baselines.items()}
    manual = {official_race(key) for key in SOURCE_REGISTRY['official_events']}
    events = {59: dict(titles=MOSCOW_MARATHON_TITLES),
              **{int(k): v for k, v in SOURCE_REGISTRY['community_events'].items()}}
    for race_id, event in sorted(events.items()):
        name = names.get(race_id)
        if name is None or race_id in manual:
            continue
        rule = dict(titles=tuple(event['titles']), occurrence=event.get('occurrence'))
        find = partial(event_link, **rule)

        def source(key, parse_rule, companion, name=name):
            return Source(key, name, COMMUNITY_URL, 'text/html', partial(parse, **parse_rule),
                          ('registration', 'price_rub'), timeout=30, connect_timeout=15, companion=companion)

        def page(key, companion=None):
            return lambda url: Source(key, name, url, 'text/html', None, (), timeout=30,
                                      connect_timeout=15, companion=companion)

        key = f'runningcommunity-page-{race_id}'
        yield source(key, rule, follow(page(key + '-event'), find))
        dates = baselines[name]['dates']
        if dates[0] != dates[1]:
            second = follow(page(key + '-day2-event'), other_day_link)
            yield Source(key + '-day2', name, COMMUNITY_URL, 'text/html',
                         partial(parse, registration=False, **rule), ('price_rub',), timeout=30,
                         connect_timeout=15, companion=follow(page(key + '-event', second), find))
