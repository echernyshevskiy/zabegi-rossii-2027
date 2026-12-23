"""Карточка события на grom.place: дата, место, дистанции, время старта, регистрация, цена.

Одно чтение страницы для автодобавления (``candidate_cards``), первичной проверки
(``primary_platforms``) и ежедневной сверки регистрации и цен (``commercial``).
Изменённая вёрстка — понятная ошибка, а не догадка. Страницы участников (``/members``)
и адреса с параметрами (robots.txt) не запрашиваются.
"""
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

EVENT = re.compile(r'/competitions/([A-Za-z0-9_-]{1,160})/?')
REGISTRATION = re.compile(r'/competition/registration/[0-9]{1,9}-([A-Za-z0-9_-]{1,160})/?')
TIER = re.compile(r'(?:(?:Стоимость участия\s+)?(?:с\s+\d+\s+по\s+\d+\s+слот|Слоты(?:\s+с)?\s+\d+\s*(?:-|–|по)\s*\d+)\s*[-–—]?\s*)?'
                  r'(?:от\s+)?(\d[\d ]*)\s*₽')


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def event_url(links):
    """Единственная карточка события grom.place среди ссылок старта или None."""
    found = set()
    for link in links:
        parsed = urlsplit(link or '')
        match = EVENT.fullmatch(parsed.path)
        if parsed.scheme == 'https' and parsed.netloc == 'grom.place' and match and not parsed.query:
            found.add('https://grom.place/competitions/' + match[1])
    return found.pop() if len(found) == 1 else None


def one(page, selector, label):
    nodes = page.select(selector)
    if len(nodes) != 1 or not text(nodes[0]):
        raise ValueError('Grom: на карточке не читается ' + label)
    return nodes[0]


def tiers(lines):
    """Строки «с 1 по 100 слот — 2500 ₽» → [(верхняя граница или None, цена)]."""
    found = []
    for line in lines:
        line = ' '.join(line.replace('*', ' ').split())
        match = TIER.fullmatch(line)
        if not match:
            raise ValueError('Grom: незнакомая запись тарифа «' + line[:80] + '»')
        upper = re.search(r'\d+\s*(?:-|–|по)\s*(\d+)', line)
        found.append((int(upper[1]) if upper else None, int(match[1].replace(' ', ''))))
    return found


def current_price(tables, remaining):
    """Действующая цена или None, если страница не даёт однозначного ответа.

    Сайт не отмечает текущую ступень: есть только «осталось N мест» и ступени по номерам
    мест, причём в таблице дистанций и в блоке «Стоимость» границы бывают разными.
    Цена берётся, когда ступень одна, или когда все таблицы, не противоречащие остатку,
    указывают одну и ту же текущую ступень.
    """
    tables = [t for t in tables if t]
    if not tables:
        return None
    if all(len(t) == 1 for t in tables):
        prices = {t[0][1] for t in tables}
        return prices.pop() if len(prices) == 1 else None
    if remaining is None:
        return None
    prices = set()
    for table in tables:
        uppers = [upper for upper, _ in table]
        if None in uppers or uppers != sorted(set(uppers)):
            return None
        if remaining > uppers[-1]:  # мест осталось больше, чем есть в этой таблице: она устарела
            continue
        number = uppers[-1] - remaining + 1
        prices.add(next((price for upper, price in table if number <= upper), None))
    return prices.pop() if len(prices) == 1 else None


def price_section(page):
    """Блок «Стоимость»: название дистанции → строки тарифов."""
    result = {}
    for section in page.select('section[data-accordion="element"]'):
        if text(section.select_one('button[data-accordion="button"]')) != 'Стоимость':
            continue
        for items in section.select('ul'):
            heading = items.find_previous('b')
            lines = [text(li) for li in items.select('li') if '₽' in li.get_text()]
            if heading is not None and lines:
                result[text(heading).casefold()] = lines
    return result


def ages(value):
    value = value.casefold()
    if match := re.fullmatch(r'(?:[сc]\s+)?(\d{1,2})\s*(?:-|–|до)\s*(\d{1,2})\s+лет', value):
        return int(match[1]), int(match[2])
    if match := re.fullmatch(r'(?:[сc]|от)\s+(\d{1,2})\s+(?:лет|года)', value):
        return int(match[1]), None
    if match := re.fullmatch(r'до\s+(\d{1,2})\s+(?:лет|года)', value):
        return None, int(match[1])
    raise ValueError('Grom: незнакомая запись возраста «' + value[:40] + '»')


def courses(page):
    tables = [table for table in page.select('table')
              if {'Старт', 'Пол', 'Возраст', 'Дистанция'} <= {text(th) for th in table.select('th')}]
    if len(tables) != 1:
        raise ValueError('Grom: таблица дистанций не найдена или неоднозначна')
    section, result = price_section(page), []
    header = [text(th) for th in tables[0].select('th')]
    if header[-4:-1] != ['Пол', 'Возраст', 'Дистанция'] or len(header) == 7 and header[1] != 'Слоты':
        raise ValueError('Grom: изменились столбцы таблицы дистанций')
    for row in tables[0].select('tr'):
        cells = row.find_all('td', recursive=False)
        if not cells:
            continue
        # У бесплатных событий нет колонки «Слоты».
        if len(cells) != len(header) or len(cells) not in (6, 7):
            raise ValueError('Grom: изменились столбцы таблицы дистанций')
        title, *middle, start, sex, age, metres, action = cells
        left = middle[0] if middle else None
        name = text(title.select_one('h4'))
        length = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*м', text(metres))
        anchor = action.select_one('a[href]')
        code = anchor and re.search(r'[?&]disciplineIds(?:%5B|\[)0(?:%5D|\])=(\d+)$', anchor['href'])
        if not name or not length or not code or text(sex) not in ('M/Ж', 'М/Ж', 'Ж', 'M', 'М'):
            raise ValueError('Grom: не читается строка дистанции «' + (name or text(title))[:60] + '»')
        time = text(start)
        if time and not re.fullmatch(r'(?:[01]?\d|2[0-3]):[0-5]\d', time):
            raise ValueError('Grom: незнакомая запись времени старта «' + time[:40] + '»')
        low, high = ages(text(age))
        remaining = re.fullmatch(r'осталось\s+(\d+)', text(left))
        lines = [text(span) for span in title.select('span') if '₽' in span.get_text()]
        value = current_price([tiers(lines), tiers(section.get(name.casefold(), []))],
                              int(remaining[1]) if remaining else None)
        result.append(dict(name=name, km=float(length[1].replace(',', '.')) / 1000, code='discipline:' + code[1],
                           time=time.zfill(5) if time else None, sex=text(sex), min_age=low, max_age=high,
                           price=value, relay=bool(re.search(r'эстафет', name, re.I))))
    if not result or len({c['code'] for c in result}) != len(result):
        raise ValueError('Grom: дистанции отсутствуют или повторяются')
    return result


def read(data, url, *, with_courses=True):
    from pilot.check_sources import displayed, extract_date
    if not re.search(br'</html\s*>\s*$', data.strip(), re.I):
        raise ValueError('Grom: страница получена не полностью')
    page = BeautifulSoup(data, 'html.parser')
    identity = page.select_one('meta[property="og:url"]')
    if identity is None or identity.get('content', '').rstrip('/') != url:
        raise ValueError('Grom: это не карточка выбранного события')
    title = text(one(page, '.competitions__title', 'название'))
    category = one(page, '.competitions__category [data-category]', 'вид спорта')
    if category.get('data-category') != 'run' or text(category) != 'Бег':
        raise ValueError('Grom: вид соревнования — не бег')
    raw = text(one(page, '.competitions__date', 'дата'))
    try:
        dates = extract_date(raw, expected_year=2027)
    except ValueError as error:
        raise ValueError('Grom: дата на карточке не относится к сезону 2027: ' + raw[:40]) from error
    place = text(one(page, '.competitions__address--desktop', 'место')).replace(' ,', ',')
    closes = re.fullmatch(r'до (\d{1,2} [а-яё]+ (202[67])) года', text(page.select_one('.information-modal__registration-date')), re.I)
    deadline = extract_date(closes[1], expected_year=int(closes[2]))[0] if closes else None
    slug = EVENT.fullmatch(urlsplit(url).path)[1]
    active = {a.get('href') for a in page.select('a[data-button-registration="registration-active"]')
              if displayed(a) and a.get('aria-disabled') != 'true' and text(a) == 'Регистрация'}
    registration = None
    if len(active) == 1:
        link = urlsplit(next(iter(active)))
        match = REGISTRATION.fullmatch(link.path)
        if link.scheme == 'https' and link.netloc == 'grom.place' and not link.query and match and match[1] == slug:
            registration = link.geturl()
    return dict(title=title, dates=dates, place=place, deadline=deadline, registration=registration,
                courses=courses(page) if with_courses else [])
