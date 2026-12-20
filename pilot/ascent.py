"""Набор высоты взрослых дистанций, когда площадка регистрации пишет его явно (20.12.2026).

Берём только из названия дистанции («6 км / +175 м», «D+ 175», «набор 175 м») и отдельного
поля площадки. Общий текст события не читаем: в нём набор не привязан к дистанции.
Всё неоднозначное (диапазон, «до», «около», на круг, два разных числа) пропускаем.
Заполняется только пустое значение; записанный набор автоматика не меняет.
"""
import re

from work.course_data import is_relay_course

MAX_ASCENT = 20_000
NUMBER = r'(\d{1,2} \d{3}|\d{1,5})(?![\d.,]\d)'
UNIT = r'\s?(?:м|m)(?![\w²])'
PATTERNS = tuple(re.compile(pattern, re.I) for pattern in (
    # «+175 м» отдельной частью названия: перед плюсом разделитель, а не «5 км +500 м».
    r'(?:^|[/|(\[,;:·—–]|\s-)\s*\+\s?' + NUMBER + UNIT,
    r'(?<![\w])D\s?\+\s*[:=]?\s*' + NUMBER + r'(?:' + UNIT + r'|(?![\w]))',
    r'\bнабор\w{0,2}(?:\s+высот\w{0,2})?\s*[:=—–-]?\s*\+?\s?' + NUMBER + UNIT,
))
HEDGE = re.compile(r'(?:\b(?:до|от|около|примерно|более|менее|свыше|больше)\b|[~≈≥≤<>])[\s:=+]*$', re.I)
TAIL = re.compile(r'^\s*(?:[-–—]\s*\d|\+|(?:на|за|в)\s+(?:\w+\s+)?круг|/\s*круг)', re.I)


def from_label(label):
    """Набор в метрах из названия дистанции или None."""
    text = ' '.join(str(label or '').split())
    found = set()
    for pattern in PATTERNS:
        for match in pattern.finditer(text):
            value = int(match[1].replace(' ', ''))
            # Оговорка стоит перед словом «набор» либо перед самим числом.
            if (HEDGE.search(text[:match.start()]) or HEDGE.search(text[:match.start(1)])
                    or TAIL.search(text[match.end():]) or not 0 < value <= MAX_ASCENT):
                return None
            found.add(value)
    return found.pop() if len(found) == 1 else None


def published(label, climb=None):
    """Название и отдельное поле площадки: при расхождении не берём ничего."""
    named = from_label(label)
    listed = climb if type(climb) is int and 0 < climb <= MAX_ASCENT else None
    if named is not None and listed is not None and named != listed:
        return None
    return named if named is not None else listed


def row_value(row, listed=None):
    """Набор дистанции из списка площадки; `listed` — значения, уже сверенные с её отдельным полем."""
    if listed and row['code'] in listed:
        return listed[row['code']]
    names = [row.get('name'), *(variant.get('name') for variant in row.get('variants', []))]
    values = {from_label(name) for name in names} - {None}
    return values.pop() if len(values) == 1 else None


def fields(result, race):
    """Наблюдения `ascent_m` по дистанциям, которые список площадки уже связал с постоянным номером."""
    observed = {}
    for field in result.get('fields', ()):
        if field['field'] != 'course_inventory' or not isinstance(field.get('observed'), list):
            continue
        for row in field['observed']:
            if row.get('mapping_changed') or row.get('exclude_from_catalogue') or row.get('audience') == 'kids':
                continue
            value = row_value(row, field.get('ascents'))
            if value is not None and type(row.get('catalog_id')) is int:
                observed.setdefault(row['catalog_id'], set()).add(value)
    found = []
    for slot in race.get('slots', []):
        values = observed.get(slot.get('id'), ())
        if len(values) != 1 or 'ascent' in slot or slot.get('audience', 'adult') != 'adult':
            continue
        value = next(iter(values))
        found.append(dict(field='ascent_m', subject=slot.get('name') or f"{slot['km']:g} км", observed=value,
                          baseline=None, decision='observed_only', evidence=f'Площадка указывает набор {value} м',
                          slot_id=slot['id'], slot_km=slot['km'], slot_audience='adult',
                          slot_relay=is_relay_course(slot), platform_ascent=True))
    return found
