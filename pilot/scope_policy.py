"""Что сборщик больше не отслеживает — решение владельца от 14 декабря 2026 года.

1. Положения — только запасной источник данных о забеге (даты, время, лимиты, дистанции).
   Слежение за редакциями и ссылками положений как отдельная задача отключено: такие
   вопросы не попадают в очередь, а недельный список документов исполнителя не ведётся.
2. Ссылки на регистрацию и страницы, кроме сайта у названия, на сайте не показываются и
   не поддерживаются: открытая регистрация больше не требует ссылки на оформление.
3. Детские дистанции не проверяются по цене, времени, лимиту, длине и составу; в карточке
   они остаются как информация.
4. Лесенки цен не отслеживаются: показывается только текущая цена, без срока её действия
   и расписания повышений.

Тексты источников по-прежнему читаются: правило отсекает только вопросы и правки.

Исключение из пункта 1 (решение владельца 25 декабря 2026 года): если до старта не больше
30 дней и официальная страница этого старта заменила файл положения, сводка дня показывает
одну справочную строку (pilot/regulation_notice.py). Это не вопрос: очередь, задачи и данные
календаря не меняются, остальное в пункте 1 действует.

Дополнение от 15 декабря 2026 года (с согласия владельца): при сверке состава дистанций
детскими считаются и старты площадки без пометки «детский» — по названию (мальчики, девочки,
юноши, девушки, «для детей») и по длине до 1 км, если площадка не привязала их к взрослой
дистанции каталога. Эстафеты в составе не сверяются: их отсутствие или появление на площадке
не создаёт вопроса (цены, время и прочие поля эстафет проверяются как раньше).

Решение владельца 1 января 2027 года: каникросс, корпоративные забеги и северная
(скандинавская) ходьба проекту не интересны. Такие строки не добавляются дистанциями
новых стартов и при сверке состава не создают вопросов.
"""
import re

DECIDED = '2026-12-14'
RESOLVED_BY = 'scope-policy-' + DECIDED

# Вопросы о положениях как о самостоятельных документах.
DOCUMENT_FIELDS = frozenset({'regulation_link', 'regulation_revision', 'regulation_changes'})
# Срок действия цены и расписание будущих повышений.
PRICE_LADDER_FIELDS = frozenset({'price_until', 'tariff_schedule'})
RETIRED_FIELDS = DOCUMENT_FIELDS | PRICE_LADDER_FIELDS
# Поля, которые у детских дистанций не проверяются.
KIDS_EXCLUDED_FIELDS = frozenset({'ascent_m', 'price_rub', 'slot_start', 'time_limit_min', 'km', 'course_binding',
                                  'course_addition'} | PRICE_LADDER_FIELDS)
DOCUMENT_TASKS = False
# Сверять ли эстафеты при сравнении состава площадки с каталогом.
RELAY_COMPOSITION = False
KIDS_NAME = re.compile(r'детск|для\s+детей|мальчик|девочк|юнош|девушк|\bkids\b|\bподростки\s+\d{1,2}\s*[-–]\s*(?:1[0-7]|[1-9])\b', re.I)
KIDS_MAX_KM = 1
NOT_OUR_FORMAT = re.compile(r'кани.?кросс|cani.?cross|с\s+собак|корпоратив', re.I)
WALKING = re.compile(r'(?:северн|скандинавск|нордическ)\w*\s+ходьб|nordic\s*walking', re.I)
# «Бег и скандинавская ходьба» — общая дистанция, бегуны на ней есть.
ALSO_RUNNING = re.compile(r'(?<![а-яё])(?:за)?бег\s*(?:и|/|,)|(?:\sи|/)\s*(?:за)?бег(?![а-яё])', re.I)


def not_our_distance(name):
    name = str(name or '')
    return bool(NOT_OUR_FORMAT.search(name) or WALKING.search(name) and not ALSO_RUNNING.search(name))


def is_kids(slot):
    return isinstance(slot, dict) and slot.get('audience') == 'kids'


def adult(rows):
    """Строки состава без детских стартов (для сравнения состава площадки с календарём)."""
    if not KIDS_EXCLUDED_FIELDS:
        return list(rows)
    return [row for row in rows if not is_kids(row)]


def likely_kids(row):
    """Строка площадки — детский старт, даже без пометки audience: по названию или длине до 1 км.

    Строка, привязанная к дистанции каталога, судится по этой дистанции (см. composition).
    """
    if is_kids(row):
        return True
    if not isinstance(row, dict) or row.get('catalog_id') is not None or row.get('audience') == 'adult':
        return False
    if KIDS_NAME.search(row.get('name') or ''):
        return True
    km = row.get('km')
    return type(km) in (int, float) and 0 < km <= KIDS_MAX_KM


def composition_slots(slots):
    """Дистанции каталога для сверки состава: без детских и, по правилу, без эстафет."""
    from work.course_data import is_relay_course
    return [s for s in adult(slots) if RELAY_COMPOSITION or not is_relay_course(s)]


def composition(rows, slots=None):
    """Строки площадки для сверки состава: без детских (в том числе без пометки) и без эстафет.

    Строка, привязанная к детской или эстафетной дистанции каталога, уходит вместе с ней;
    привязанная к взрослой — остаётся.
    """
    if not KIDS_EXCLUDED_FIELDS:
        return list(rows)
    kept = {s.get('id') for s in composition_slots(slots)} if slots is not None else None
    result = []
    for row in rows:
        bound = row.get('catalog_id') if isinstance(row, dict) else None
        if bound is not None and kept is not None:
            if bound in kept:
                result.append(row)
            continue
        if likely_kids(row) or not_our_distance(row.get('name')) or (not RELAY_COMPOSITION and row.get('relay')):
            continue
        result.append(row)
    return result


def field_out_of_scope(field, slot=None):
    """Поле наблюдения не проверяется: отключённое поле или детская дистанция."""
    return field in RETIRED_FIELDS or (field in KIDS_EXCLUDED_FIELDS and is_kids(slot))


def entry_out_of_scope(item, baselines):
    """Вопрос очереди вне проверки: отключённое поле или все его дистанции — детские."""
    field = item.get('field')
    if field in RETIRED_FIELDS:
        return True
    if field not in KIDS_EXCLUDED_FIELDS:
        return False
    race = next((r for r in baselines.values() if r.get('id') == item.get('race_id')), None)
    if race is None:
        return False
    slots = {s.get('id'): s for s in race.get('slots', [])}
    from pilot.course_identity import bindings
    ids = set()
    for o in item.get('observations', []):
        if o.get('decision') == 'ignored':
            continue
        if o.get('slot_id') is None and o.get('source_code'):
            # Чтение без номера, но с кодом, который человек уже привязал к дистанции (course_bindings.json).
            rule = bindings().get(o['source'], {}).get('fields', {}).get(f"{field}|{o['source_code']}")
            ids.add(rule['id'] if rule and bindings()[o['source']].get('race_id') == race.get('id') else None)
        else:
            ids.add(o.get('slot_id'))
    ids.discard(None)
    proof = (item.get('proposal_evidence') or {}).get('slot_id')
    if proof is not None:
        ids.add(proof)
    return bool(ids) and all(is_kids(slots.get(sid)) for sid in ids)


def legacy_scope():
    """Прежняя полная проверка — для тестов кода, который выключен правилом, но сохранён."""
    from unittest.mock import patch
    return patch.multiple(__name__, RETIRED_FIELDS=frozenset(), KIDS_EXCLUDED_FIELDS=frozenset(),
                          PRICE_LADDER_FIELDS=frozenset(), DOCUMENT_TASKS=True, RELAY_COMPOSITION=True)
