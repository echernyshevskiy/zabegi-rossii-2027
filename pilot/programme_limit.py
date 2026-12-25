"""Лимит времени из программы на странице события площадки регистрации (25.12.2026).

Часть организаторов называет закрытие финиша только в программе на площадке, не в положении.
Лимит — это минуты от старта дистанции до закрытия финиша того же дня. Считаем, только когда
оба времени названы однозначно; всё сомнительное пропускаем без вопросов. Промежуточные
отсечки, лимит слотов и темп лимитом не считаются.

Заполняется только пустой лимит. Расхождение с положением ловят автоматика и очередь
(`autopilot.best_evidence`, `review_queue.field_observations`): значение не подставляется.
"""
import json
import re

from bs4 import BeautifulSoup

from pilot.start_programme import (CLOCK, COMMON, CUTOFF, DATE_LIKE, LEADING, OTHER, START, UNSURE,
                                   UNSURE_PAGE, header_day, lengths, lines, same_length, weekdays_match)
from work.course_data import is_relay_course

# Только карточка события RussiaRunning: формат программы проверен на ней.
API = 'https://reg.russiarunning.com/api/events/detailedEvent?'
FIELD = 'programHtml'
ANY_CLOCK = re.compile(rf'(?<![\d.:]){CLOCK}')
CLOSING = re.compile(r'закрыти\w|закрыва\w+|закрыт[аыо]?\b', re.I)
COURSE = re.compile(r'финиш|трасс|дистанци', re.I)
# Закрывается не финиш.
NOT_FINISH = re.compile(r'регистрац|выдач|городк|камер|хранени|парковк|движени|проезд|сектор|коридор', re.I)
# Отсечка по пути, а не закрытие финиша.
CHECKPOINT = re.compile(r'отметк|отсеч|промежуточ|\bкп\b|контрольн\w+\s+(?:пункт|точк)|\bкруг|'
                        r'\bна\s+\d+(?:[.,]\d+)?-?м\s+(?:км|километре)\b|\bкилометре\b', re.I)
# Закрытие всех дистанций сразу; одиночное «закрытие дистанции» без длины неизвестно чьё.
ALL_CLOSE = re.compile(r'финиш|трасс|дистанций|\bвсе(?:х)?\b', re.I)
# Свой лимит программы или несколько стартов: закрытие финиша тогда не описывает лимит дистанции.
OWN_LIMIT = re.compile(r'(?:лимит\w*\s+(?:по\s+)?времени|контрольное\s+время|временной\s+лимит)[^.;]{0,40}?\d', re.I)
DRAFT = re.compile(r'\bпроект\w*\s+(?:программ|расписани)', re.I)
# «5 км (с 12 лет)» — взрослый старт с допуском по возрасту: второе время такой дистанции нельзя пропустить.
AGE_NOTE = re.compile(r'\(\s*(?:с|от)\s+\d+[^()]*?(?:лет|года)[^()]*\)', re.I)
WAVES = re.compile(r'\bволн|раздельн\w+\s+старт', re.I)


def clock(match):
    return int(match[1]) * 60 + int(match[2])


def named(text, slots):
    """Дистанции по длинам в строке; None — длина названа, но однозначной дистанции у неё нет."""
    result = []
    for length in lengths(text):
        matches = [s for s in slots if same_length(length, s['km'])]
        if len(matches) != 1:
            return None
        result.append(matches[0]['id'])
    return result


def read(html, race):
    """{номер дистанции: (минуты, строки программы)}; пусто, если программу нельзя прочитать целиком."""
    dates = race['dates']
    _, rows = lines(html)
    text = ' '.join(rows)
    if (not weekdays_match(text) or UNSURE_PAGE.search(text) or DRAFT.search(text) or OWN_LIMIT.search(text) or WAVES.search(text)
            or set(re.findall(r'(?<!\d)20[2-9]\d(?!\d)', text)) - {'2027'}):
        return {}
    slots = race.get('slots', [])
    current = dates[0] if dates[0] == dates[1] else None
    starts, closes, common_starts, common_closes = {}, {}, set(), set()
    for row in (part.strip() for line in rows for part in line.split(';')):
        if (day := header_day(row)) is not None:
            current = day
            continue
        closing = CLOSING.search(row) and COURSE.search(row) and not NOT_FINISH.search(row)
        if closing and CHECKPOINT.search(row):
            continue
        aged = False
        if not closing:
            row = CUTOFF.sub('', row)
            if OTHER.search(row):
                aged, row = True, AGE_NOTE.sub('', row)
            if not START.search(row) or OTHER.search(row):
                continue
        times = list(ANY_CLOCK.finditer(row))
        if not times:
            continue
        # Два времени в строке, оговорка, другая дата или неизвестный день — программу не угадываем.
        if (len(times) != 1 or UNSURE.search(row) or DATE_LIKE.search(row)
                or not current or not dates[0] <= current <= dates[1]):
            return {}
        stamp = current, clock(times[0])
        lead = LEADING.match(row)
        rest = row[lead.end():] if lead else row[:times[0].start()] + row[times[0].end():]
        ids = named(rest, slots)
        if ids is None:
            if aged:  # длина с возрастной пометкой, которой в календаре нет, чужих стартов не меняет
                continue
            return {}
        if closing:
            if ids:
                for sid in ids:
                    closes.setdefault(sid, set()).add(stamp)
            elif ALL_CLOSE.search(rest):
                common_closes.add(stamp)
            else:
                return {}
        elif ids:
            for sid in ids:
                starts.setdefault(sid, set()).add(stamp)
        elif COMMON.search(row):
            common_starts.add(stamp)
        else:
            return {}  # старт неизвестно какой дистанции может быть и её стартом
    result = {}
    for slot in slots:
        sid = slot.get('id')
        begin = starts.get(sid, set()) | common_starts
        end = closes.get(sid) or common_closes
        if len(begin) != 1 or len(end) != 1:
            continue
        (day, first), (last_day, last) = next(iter(begin)), next(iter(end))
        # Отдельное закрытие позже общего противоречит ему.
        if any(d == last_day and t < last for d, t in common_closes):
            continue
        if day != last_day or day != slot.get('date', dates[0]) or not 0 < first < last:
            continue
        result[sid] = (last - first, first, f'{first // 60:02d}:{first % 60:02d} старт, '
                                            f'{last // 60:02d}:{last % 60:02d} закрытие финиша')
    return result


def bound_codes(result, race):
    """{номер дистанции: коды площадки} — из списка дистанций и из привязки самой дистанции."""
    codes = {}
    for field in result.get('fields', ()):
        if field['field'] != 'course_inventory' or not isinstance(field.get('observed'), list):
            continue
        for row in field['observed']:
            if row.get('mapping_changed') or row.get('exclude_from_catalogue'):
                continue
            listed = {v['code'] for v in row['variants']}
            sid = row.get('catalog_id')
            if sid is None:
                # Та же привязка «источник + адрес + код», по которой сборщик узнаёт цену и время.
                matches = [s['id'] for s in race.get('slots', [])
                           if (b := s.get('sourceBinding', {})).get('source') == result.get('source')
                           and b.get('url') == result.get('url') and b.get('code') in listed
                           and row.get('km') is not None and same_length(row['km'], s['km'])]
                sid = matches[0] if len(matches) == 1 else None
            if type(sid) is int:
                codes.setdefault(sid, set()).update(listed)
    return codes


def known_limits(race):
    """Уже известные лимиты: [(номер дистанции, минуты, из положения ли)] — календарь и сверенное положение."""
    from pilot.check_sources import reviewed_regulations
    known = [(s.get('id'), s['limit'], False) for s in race.get('slots', []) if s.get('limit') is not None]
    document = reviewed_regulations().get(str(race.get('id')), {})
    return known + [(f.get('slot_id'), f['value'], True) for f in document.get('facts', [])
                    if f['field'] == 'time_limit_min']


def fields(data, result, race):
    """Наблюдения `time_limit_min` по дистанциям, которые площадка связала с постоянным номером."""
    codes = bound_codes(result, race)
    waiting = [s for s in race.get('slots', []) if s.get('id') in codes and 'limit' not in s
               and s.get('audience', 'adult') == 'adult' and not is_relay_course(s)]
    if not waiting:
        return []
    payload = json.loads(data)
    html = payload.get(FIELD)
    if not isinstance(html, str) or [str(payload.get(k))[:10] for k in ('beginDate', 'endDate')] != race['dates']:
        return []
    platform = {r.get('code'): str(r.get('raceDate'))[11:16] for r in payload.get('races') or () if isinstance(r, dict)}
    values = read(BeautifulSoup(html, 'html.parser').encode(), race)
    # Программа, спорящая с известным лимитом хотя бы одной дистанции, не точна и для остальных. Читаем из неё
    # только спорную пустую дистанцию из положения: автоматика её не подставит и спросит.
    disputed = [(sid, regulation) for sid, value, regulation in known_limits(race)
                if sid in values and values[sid][0] != value]
    if disputed:
        asked = {sid for sid, regulation in disputed if regulation}
        waiting = [s for s in waiting if s['id'] in asked]
    found = []
    for slot in waiting:
        if slot['id'] not in values:
            continue
        minutes, first, proof = values[slot['id']]
        started = f'{first // 60:02d}:{first % 60:02d}'
        # Старт программы обязан совпасть с календарём, а пока его там нет — с площадкой.
        known = {slot['time']} if slot.get('time') else {platform.get(code) for code in codes[slot['id']]}
        if known != {started}:
            continue
        found.append(dict(field='time_limit_min', subject=slot.get('name') or f"{slot['km']:g} км", observed=minutes,
                          baseline=None, decision='observed_only', evidence=f'Программа площадки: {proof}',
                          slot_id=slot['id'], slot_km=slot['km'], slot_audience='adult', slot_relay=False,
                          programme_limit=True))
    return found
