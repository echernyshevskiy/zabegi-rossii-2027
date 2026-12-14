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
"""

DECIDED = '2026-12-14'
RESOLVED_BY = 'scope-policy-' + DECIDED

# Вопросы о положениях как о самостоятельных документах.
DOCUMENT_FIELDS = frozenset({'regulation_link', 'regulation_revision', 'regulation_changes'})
# Срок действия цены и расписание будущих повышений.
PRICE_LADDER_FIELDS = frozenset({'price_until', 'tariff_schedule'})
RETIRED_FIELDS = DOCUMENT_FIELDS | PRICE_LADDER_FIELDS
# Поля, которые у детских дистанций не проверяются.
KIDS_EXCLUDED_FIELDS = frozenset({'price_rub', 'slot_start', 'time_limit_min', 'km', 'course_binding',
                                  'course_addition'} | PRICE_LADDER_FIELDS)
DOCUMENT_TASKS = False


def is_kids(slot):
    return isinstance(slot, dict) and slot.get('audience') == 'kids'


def adult(rows):
    """Строки состава без детских стартов (для сравнения состава площадки с календарём)."""
    if not KIDS_EXCLUDED_FIELDS:
        return list(rows)
    return [row for row in rows if not is_kids(row)]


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
    ids = {o.get('slot_id') for o in item.get('observations', []) if o.get('decision') != 'ignored'}
    ids.discard(None)
    proof = (item.get('proposal_evidence') or {}).get('slot_id')
    if proof is not None:
        ids.add(proof)
    return bool(ids) and all(is_kids(slots.get(sid)) for sid in ids)


def legacy_scope():
    """Прежняя полная проверка — для тестов кода, который выключен правилом, но сохранён."""
    from unittest.mock import patch
    return patch.multiple(__name__, RETIRED_FIELDS=frozenset(), KIDS_EXCLUDED_FIELDS=frozenset(),
                          PRICE_LADDER_FIELDS=frozenset(), DOCUMENT_TASKS=True)
