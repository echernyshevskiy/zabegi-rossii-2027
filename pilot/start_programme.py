"""Время старта из программы на странице площадки или организатора (20.12.2026).

Один читатель для всех: строка «старт» с часами и названной дистанцией (или раздел дистанции,
под которым стоит «старт»), в день старта 2027 года. Одно время на все дистанции берётся,
только когда программа прямо пишет об общем старте. Всё сомнительное пропускаем без вопросов.
Для №334 источник программы — публичные данные Racetime со временем группы «10 км».

Заполняются только пустые времена взрослых личных дистанций: записанное значение этот
читатель не подтверждает и не оспаривает.
"""
from datetime import date, datetime
from functools import partial
import json
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from pilot.course_identity import slot_by_id
from work.course_data import is_relay_course

PREFIX = 'programme-start-'
# Сайты, где формат программы проверен на живых страницах. Страница берётся из ссылок карточки.
HOSTS = frozenset({'krasmarafon.ru', 'racetime.online', 'reg.place', 'myrace.info', 'auroratrail.run',
                   'sib-events.ru', 'k-run.ru', 'turgoyak-sport.ru', 'taigatrail.run', 'startrail.ru',
                   'winerunning.ru', 'toplist.run', 'iron-star.com'})
MONTHS = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября',
          'ноября', 'декабря')
ENGLISH = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
           'november', 'december')
WEEKDAYS = ('понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье')
MONTH = '|'.join(MONTHS)
WEEKDAY = '|'.join(WEEKDAYS)
CLOCK = r'([01]?\d|2[0-3])[:.]([0-5]\d)(?![:.]?\d)'
# Заголовок дня: строка, которая начинается датой и не несёт ничего, кроме года и дня недели.
DAY_LINE = re.compile(rf'(?:(?:{WEEKDAY}),?\s*)?(\d{{1,2}})\s+({MONTH})(?:\s+(20\d\d))?(?:\s*(?:года|г\.?))?'
                      rf'(?:\s*[,(—–-]\s*(?:{WEEKDAY})\)?)?\s*[:.]?', re.I)
NUMERIC_DAY_LINE = re.compile(r'(\d\d)\.(\d\d)\.(20\d\d)\s*(?:г\.?|года)?\s*[:.]?')
WEEKDAY_DATE = re.compile(rf'(?<!\d)(\d{{1,2}})\s+({MONTH})(?:\s+2027)?(?:\s*(?:года|г\.))?\s*[,(]\s*({WEEKDAY})', re.I)
DATE_LIKE = re.compile(rf'(?<!\d)\d{{1,2}}\s+(?:{MONTH})|(?<!\d)\d\d\.\d\d\.20\d\d', re.I)
# Часы в начале строки: «19:30 Старт…», «10.10 – Старт…». Диапазон «12:00-12:05» — не старт.
LEADING = re.compile(rf'^(?:в\s+)?{CLOCK}(?!\s*[-–—]\s*\d{{1,2}}[:.]\d\d)\s*[-–—:|.]?\s*(?=\D)')
INLINE = re.compile(rf'\bстарт\w{{0,3}}\b[^.;:]{{0,60}}?(?:\bв\s+|[—–:-]\s*){CLOCK}', re.I)
START = re.compile(r'\bстарт(?:ы|уют|ует)?\b', re.I)
# Не старт взрослой личной дистанции.
OTHER = re.compile(r'дет(?:и|ей|ям|ск)|ребен|ребён|малыш|подрост|юнош|девуш|мальчик|девочк|\bг\.\s?р|\bлет\b|'
                   r'школ|ходьб|эстафет|каникросс|велос|\bbike\b|лыж|самокат|инклюзив|'
                   r'трансфер|отправлен|выезд|выдач|брифинг|награжд|открыти|закрыти|регистрац|разминк|'
                   r'накопител|кластер|сбор |проверк|контрольн|от старта|до старта|после старта|финиш\w* не', re.I)
UNSURE = re.compile(r'предварительн|ориентировочн|уточня|уточнен|примерно|около|[~≈]\s*\d{1,2}[:.]\d\d', re.I)
UNSURE_PAGE = re.compile(r'предварительн\w*\s+(?:расписани|программ|тайминг)|'
                         r'(?:расписани\w|программ\w|тайминг|врем\w\s+старт\w*)[^.]{0,40}?'
                         r'(?:предварительн|ориентировочн|уточня)', re.I)
COMMON = re.compile(r'\bвсе(?:х)?\s+дистанци|\bобщий\s+старт\b|\bстарт\s+общий\b', re.I)
SECTION = re.compile(r'^(?:длина\s+дистанции|дистанци[яи])\b', re.I)
RESET = re.compile(r'^(?:общая\s+программа|расписание|программа|дополнительн)', re.I)
DISTANCES = re.compile(r'(?<![\d.,+])((?:\d{1,3}(?:[.,]\d+)?\s*(?:(?:км|km|[кk])\b)?\s*(?:,|и|\+|/)\s*)*'
                       r'\d{1,3}(?:[.,]\d+)?)\s*(?:км|km|[кk])(?![\w])', re.I)
LETTER = re.compile(r'\bдистанци\w*\s+(?:на\s+)?«?(XS|XL|S|M|L)(?![\w])', re.I)
# Контрольное время после часов старта — не повод пропускать строку.
CUTOFF = re.compile(r'[,;.]\s*(?:контрольное\s+время|лимит).*$', re.I)
START_AT = re.compile(rf'\bстарт[^;]{{0,80}}?(?:\bв\s+|[—–]\s*в?\s*){CLOCK}', re.I)
MILE = re.compile(r'\b(?:1\s+)?мил[яи]\b', re.I)
# Racetime (22.12.2026): под заголовком «Дистанции» — список «3,2 км, 6,4 км, 9,6 км.», сразу за ним — «старт 10:00».
LIST_ROW = re.compile(r'(?:\d{1,3}(?:[.,]\d+)?\s*км\s*(?:,|;|и)?\s*)+\.?', re.I)
BARE_START = re.compile(rf'старт\s+{CLOCK}\.?', re.I)
# IRONSTAR (22.12.2026): страница «Программа» — таблица «Начало · Конец · Мероприятие · Место» под заголовком дня
# «05.06.2027, суббота»; старт забега — строка «18:00 18:40 Забег MANSTAR Адмиралтейская площадь».
TABLE_DAY = re.compile(rf'(\d\d)\.(\d\d)\.(20\d\d),\s*({WEEKDAY})', re.I)
TABLE_ROW = re.compile(rf'{CLOCK}(?:\s+{CLOCK})?\s+(?:старт\s+забега|забег|старт)\s+([A-Z][A-Z0-9]{{3,}})\b', re.I)
KIDS_ROW = re.compile(r'дет|мальчик|девочк|юнош|\bлет\b|эстафет|ходьб', re.I)
BRAND = re.compile(r'(?<![A-Za-z0-9])[A-Z][A-Z0-9]{3,}(?![A-Za-z0-9])')
CONTROL_TEN_PAGE = '/ti/Contr10ka2027-1'
CONTROL_TEN_URL = 'https://racetime.online' + CONTROL_TEN_PAGE
CONTROL_TEN_DAY = '2027-01-05'
CONTROL_TEN_GROUP = 'e2ab5ac2-6c96-4ad9-b4f6-f130fdf7e0fb'


def lines(data):
    """Видимые строки страницы: абзацы, строки списков и таблиц; отдельные часы склеены с подписью."""
    page = BeautifulSoup(data, 'html.parser')
    title = page.title.get_text(' ') if page.title else ''
    for node in page.select('script,style,template,noscript,title'):
        node.decompose()
    for node in page.find_all(['br', 'p', 'div', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section']):
        node.insert_before('\n'); node.append('\n')
    # «18:00» и подпись в соседних метках reg.place иначе слипаются в одно слово.
    for node in page.find_all(['td', 'th', 'span']):
        node.append(' ')
    rows = [' '.join(row.split()) for row in page.get_text('').split('\n')]
    rows = [row for row in rows if row]
    joined = []
    for row in rows:
        if joined and re.fullmatch(rf'(?:в\s+)?{CLOCK}\s*[-–—:|]?', joined[-1]) and not re.match(r'\d', row):
            joined[-1] += ' ' + row
        else:
            joined.append(row)
    return ' '.join(title.split()), joined


def season_confirmed(text, dates):
    """Страница называет день старта именно 2027 года."""
    first, last = (date.fromisoformat(d) for d in dates)
    month, english = MONTHS[first.month - 1], ENGLISH[first.month - 1]
    day = rf'0?{first.day}'
    span = rf'(?:\s*[-–—]\s*\d{{1,2}})?'
    return bool(re.search(rf'(?<!\d){day}{span}\s+(?:{month}|{english})\s+2027|'
                          rf'(?<!\d){first.day:02d}\.{first.month:02d}\.2027', text, re.I)
                or first != last and re.search(rf'(?<!\d){day}\s*[-–—]\s*0?{last.day}\s+{month}\s+2027', text, re.I))


def weekdays_match(text):
    """«18 июня (четверг)» в 2027 году — пятница: программа осталась от прошлого сезона."""
    for day, month, weekday in WEEKDAY_DATE.findall(text):
        try:
            actual = date(2027, MONTHS.index(month.lower()) + 1, int(day)).weekday()
        except ValueError:
            return False
        if WEEKDAYS[actual] != weekday.lower():
            return False
    return True


def header_day(row):
    """День из строки-заголовка: дата 2027 года, '' для другого сезона, None — не заголовок."""
    if match := DAY_LINE.fullmatch(row):
        day, month, year = int(match[1]), MONTHS.index(match[2].lower()) + 1, match[3]
    elif match := NUMERIC_DAY_LINE.fullmatch(row):
        day, month, year = int(match[1]), int(match[2]), match[3]
    else:
        return None
    try:
        return date(2027, month, day).isoformat() if year in (None, '2027') else ''
    except ValueError:
        return ''


def lengths(text):
    found = []
    for match in DISTANCES.finditer(text):
        found += [float(v.replace(',', '.')) for v in re.findall(r'\d+(?:[.,]\d+)?', match[1])]
    if MILE.search(text):
        found.append(1.609)
    return found


def named_slots(row, section, slots):
    """Дистанции, названные в строке: километрами или буквой («дистанцию L»); иначе — раздела."""
    result = []
    for letter in LETTER.findall(row):
        matches = [s for s in slots if (s.get('name') or '').split(' · ')[0] == letter.upper()]
        if len(matches) == 1:
            result += matches
    for length in lengths(row) or ([] if result else section):
        matches = [s for s in slots if same_length(length, s['km'])]
        if len(matches) == 1:
            result += matches
    return result


def same_length(named, km):
    if abs(named - km) < 0.05:
        return True
    return any(named == short and low <= km <= high for short, low, high in ((21, 21, 21.11), (42, 42, 42.2)))


def table_starts(rows, name, slots, dates):
    """Старт «забега <БРЕНД>» в таблице программы дня: бренд назван и в названии старта, дистанция одна.

    День берётся из заголовка «ДД.ММ.2027, день недели» (день недели обязан совпасть), строка с другим
    брендом (детский забег, разминка «для участников IRONLADY и MANSTAR», награждение) не читается.
    """
    brands = set(BRAND.findall(name))
    found = {}
    if len(slots) != 1 or not brands:
        return found
    day = None
    for row in rows:
        if head := TABLE_DAY.fullmatch(row):
            try:
                stamp = date(int(head[3]), int(head[2]), int(head[1]))
            except ValueError:
                day = ''
                continue
            day = stamp.isoformat() if head[3] == '2027' and WEEKDAYS[stamp.weekday()] == head[4].lower() else ''
            continue
        match = TABLE_ROW.match(row)
        if (not match or not day or not dates[0] <= day <= dates[1] or match[5].upper() not in brands
                or KIDS_ROW.search(row)):
            continue
        time = f'{int(match[1]):02d}:{match[2]}'
        if match[3] and (int(match[3]), int(match[4])) <= (int(match[1]), int(match[2])) or time == '00:00':
            continue
        found.setdefault(slots[0]['id'], {}).setdefault(f'{day} {time}', row)
    return found


def read(data, race, bare_start=False, name=''):
    """{номер дистанции: ('2027-ММ-ДД ЧЧ:ММ', строка программы)} для взрослых личных дистанций."""
    dates = race['dates']
    title, rows = lines(data)
    text = ' '.join([title, *rows])
    if not season_confirmed(text, dates) or not weekdays_match(text) or UNSURE_PAGE.search(text):
        return {}
    slots = [s for s in race.get('slots', []) if s.get('audience', 'adult') == 'adult' and not is_relay_course(s)]
    single = dates[0] == dates[1]
    current, section, common = dates[0] if single else None, [], []
    found, against = {}, {}
    previous = ''
    listed = []
    for row in rows:
        # Список дистанций сразу под заголовком «Дистанции» и «старт ЧЧ:ММ» следующей строкой — старт этого списка.
        if LIST_ROW.fullmatch(row) and SECTION.match(previous) and not LEADING.match(row):
            listed, previous = lengths(row), row
            continue
        if listed and (bare := BARE_START.fullmatch(row)) and current and dates[0] <= current <= dates[1]:
            if (time := f'{int(bare[1]):02d}:{bare[2]}') != '00:00':
                for slot in named_slots('', listed, slots):
                    found.setdefault(slot['id'], {}).setdefault(f'{current} {time}', row)
            listed, previous = [], row
            continue
        listed = []
        if (day := header_day(row)) is not None:
            current, section = day, []
            previous = row
            continue
        if SECTION.match(row) and not LEADING.match(row) and len(row) < 160:
            section = lengths(row)
            previous = row
            continue
        if RESET.match(row):
            section = []
        row = CUTOFF.sub('', row)
        # Фраза вроде «основной старт на 5 и 10 км — в 21:00» спорит с расписанием той же страницы.
        for sentence in re.split(r'(?<=[.!?])\s+(?=[А-ЯЁA-Z])', row):
            if said := START_AT.search(sentence):
                for slot in named_slots(sentence, [], slots):
                    against.setdefault(slot['id'], set()).add(f'{int(said[1]):02d}:{said[2]}')
        leading = LEADING.match(row)
        inline = None if leading else INLINE.search(row)
        clock = leading or inline
        # «Старт» заголовком и «Все дистанции — в 23:30» под ним.
        headed = bool(START.fullmatch(previous.rstrip(':')) and COMMON.match(row))
        if headed and not clock:
            clock = re.search(rf'\bв\s+{CLOCK}', row)
        previous = row
        if not clock or not (START.search(row) or headed) or OTHER.search(row) or UNSURE.search(row):
            continue
        rest = row[clock.end():] if leading else row
        # Дата внутри строки («старт 14.02 в 11:30») или вторые часы — не простая строка программы.
        if DATE_LIKE.search(rest) or re.search(r'(?<![\d.])\d{1,2}:\d\d', rest if leading else row[clock.end():]):
            continue
        time = f'{int(clock[1]):02d}:{clock[2]}'
        if not current or not dates[0] <= current <= dates[1] or time == '00:00':
            continue
        value = f'{current} {time}'
        if COMMON.search(row) and not lengths(rest):
            common.append((value, row))
            continue
        # TopList (решение владельца 22.12.2026, №114): одна строка «10:00 старт» в программе одного дня — общий старт.
        if bare_start and single and not lengths(rest) and re.fullmatch(r'старт(?:\s+забега)?', rest.strip(' .:-–—'), re.I):
            common.append((value, row))
            continue
        for slot in named_slots(rest, section, slots):
            found.setdefault(slot['id'], {}).setdefault(value, row)
    for slot_id, values in table_starts(rows, name, slots, dates).items():
        for value, row in values.items():
            found.setdefault(slot_id, {}).setdefault(value, row)
    if common:
        for slot in slots:
            for value, row in common:
                # Отдельное время дистанции уточняет общее; два разных общих старта не выбираем.
                if len({v for v, _ in common}) > 1:
                    break
                found.setdefault(slot['id'], {}).setdefault(value, row)
    result = {}
    for slot in slots:
        values = found.get(slot['id'], {})
        if len(values) != 1:
            continue
        value, row = next(iter(values.items()))
        # День дистанции — часть её привязки: перенос на другой день идёт только через проверку.
        if value[:10] == slot.get('date', dates[0]) and against.get(slot['id'], set()) <= {value[11:]}:
            result[slot['id']] = (value, row)
    return result


def waiting(race):
    """Взрослые личные дистанции без времени старта."""
    return [s for s in race.get('slots', []) if type(s.get('id')) is int and not s.get('time')
            and s.get('audience', 'adult') == 'adult' and not is_relay_course(s)]


def control_ten_slot(race):
    if (race['id'] != 334 or race['dates'] != [CONTROL_TEN_DAY] * 2
            or CONTROL_TEN_URL not in race.get('links', ())):
        return None
    slot = slot_by_id(race, 1)
    binding = dict(source='new-race-334', url=CONTROL_TEN_URL, code='distance:10.0')
    if (slot is not None and slot['km'] == 10 and slot.get('name') == '10 км' and slot in waiting(race)
            and slot.get('date', CONTROL_TEN_DAY) == CONTROL_TEN_DAY and slot.get('sourceBinding') == binding):
        return slot
    return None


def parse_control_ten(data, baseline):
    """Racetime stores the actual course start on the group’s link to its stage."""
    from pilot.check_sources import make_field

    slot = control_ten_slot(baseline)
    if slot is None:
        return []
    payload = json.loads(data)
    try:
        if payload['isSuccess'] is not True:
            return []
        event = payload['data']
        race = event['race']
        group, = event['groups']
        stage, = event['stages']
        course_stage, = group['stages']
        if (race['publicUrl'] != CONTROL_TEN_PAGE or race['displayName'] != 'Контрольная десятка-2027 (1 этап)'
                or group['guid'] != CONTROL_TEN_GROUP or group['displayName'] != '10 км'
                or group['isOnlineRace'] is not False or stage['urlName'] != '1' or stage['timeZone'] != 3
                or not stage['guid'] or course_stage['raceStageGuid'] != stage['guid']):
            return []
        start = datetime.fromisoformat(course_stage['startDateTime'])
    except (KeyError, TypeError, ValueError):
        return []
    if (start.date().isoformat() != CONTROL_TEN_DAY or start.tzinfo is not None
            or start.second or start.microsecond or (start.hour, start.minute) == (0, 0)):
        return []
    value = start.strftime('%Y-%m-%d %H:%M')
    return [dict(make_field('slot_start', value, None, 'Время старта группы «10 км» на Racetime', slot['name']),
                 slot_id=slot['id'], slot_km=slot['km'], slot_relay=False, slot_audience='adult',
                 slot_day=CONTROL_TEN_DAY)]


def parse(data, baseline, bare_start=False, name=''):
    from pilot.check_sources import make_field
    values = read(data, baseline, bare_start, name)
    fields = []
    for slot in waiting(baseline):
        if slot['id'] not in values:
            continue
        value, row = values[slot['id']]
        fields.append(dict(make_field('slot_start', value, None, row,
                                      slot.get('name') or f"{slot['km']:g} км"),
                           slot_id=slot['id'], slot_km=slot['km'], slot_relay=False, slot_audience='adult'))
    return fields


def pages(race):
    """Адреса страниц карточки, где читается программа."""
    result = []
    for link in race.get('links', ()):
        parts = urlsplit(link or '')
        host = (parts.hostname or '').removeprefix('www.')
        if (parts.scheme != 'https' or host not in HOSTS or parts.path in ('', '/')
                or parts.path.lower().endswith(('.pdf', '.doc', '.docx'))):
            continue
        # IRONSTAR: расписание лежит на отдельной странице «Программа» события.
        if host == 'iron-star.com':
            if not re.fullmatch(r'/event/[a-z0-9-]+/?', parts.path):
                continue
            link = f"https://iron-star.com{parts.path.rstrip('/')}/program"
        if link not in result:
            result.append(link)
    return result


def definitions(baselines):
    from pilot.check_sources import Source
    result = []
    for name, race in baselines.items():
        if not waiting(race):
            continue
        if control_ten_slot(race):
            result.append(Source(f'{PREFIX}334-racetime', name, 'https://racetime.online/api/afisha/race' + CONTROL_TEN_PAGE,
                                 'application/json', parse_control_ten, ()))
        for number, url in enumerate(pages(race), 1):
            # Без обязательных полей: молчащая страница не считается сбоем и не заменяет другие источники.
            result.append(Source(f"{PREFIX}{race['id']}-{number}", name, url, 'text/html',
                                  partial(parse, bare_start=urlsplit(url).hostname == 'toplist.run', name=name), ()))
    return result
