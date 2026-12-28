"""Ступени цен зарубежных стартов по расписанию, опубликованному организатором.

В профиле reviewed_abroad список price_steps: дистанция, сумма, первый и последний момент
действия по часам старта (utcOffset) и фрагмент официальной страницы с этой суммой.
Сборщик предлагает цену ступени, только когда она уже действует и фрагмент сейчас есть
на странице. На сайте видна только действующая цена: будущие ступени остаются в профиле.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import re

STAMP = '%Y-%m-%d %H:%M'
REQUIRED = {'slot_id', 'price', 'from', 'url', 'fragment'}
OPTIONAL = {'until', 'parts', 'replaces'}
# fragment — строка или несколько вариантов одной и той же строки (вид страницы до и после начала ступени).
PRICE_KEYS = ('price', 'priceUntil', 'priceSource')


def local_stamp(profile, now=None):
    """Текущая минута по часам старта."""
    sign, hours, minutes = re.fullmatch(r'([+-])(\d\d):(\d\d)', profile['detail']['utcOffset']).groups()
    offset = timedelta(hours=int(hours), minutes=int(minutes)) * (-1 if sign == '-' else 1)
    return (now or datetime.now(timezone.utc)).astimezone(timezone(offset)).strftime(STAMP)


def steps(profile):
    return profile.get('price_steps', []) if profile.get('provider') == 'reviewed_abroad' else []


def active(profile, now=None):
    """Действующие сейчас ступени: номер дистанции -> ступень."""
    if not steps(profile):
        return {}
    moment = local_stamp(profile, now)
    return {s['slot_id']: s for s in steps(profile)
            if s['from'] <= moment and ('until' not in s or moment <= s['until'])}


def variants(step):
    value = step['fragment']
    return value if isinstance(value, list) else [value]


def found(step, text):
    """Вариант фрагмента ступени, который есть в тексте страницы, или None."""
    return next((f for f in variants(step) if f in text), None)


def urls(profile):
    return list(dict.fromkeys(s['url'] for s in steps(profile)))


def required_fragments(profile, url, now=None):
    """Что сейчас должно быть на странице url: подпись строки -> допустимые варианты.

    Фрагменты профиля, кроме заменённых уже начавшейся ступенью (replaces: старая цена
    законно исчезает), и ступени, срок которых ещё не прошёл: будущие тоже, чтобы
    изменение таблицы организатора было видно заранее.
    """
    moment = local_stamp(profile, now) if steps(profile) else ''
    replaced = {f for s in steps(profile) if s['from'] <= moment for f in s.get('replaces', [])}
    result = {f: [f] for page in profile.get('pages', []) if page['url'] == url
              for f in page['fragments'] if f not in replaced}
    for step in steps(profile):
        if step['url'] == url and ('until' not in step or moment <= step['until']):
            result[variants(step)[0]] = variants(step)
    return result


def slot_values(step):
    """Что ступень пишет в дистанцию карточки: цену и, если срок известен, его и источник."""
    result = {'price': step['price']}
    if 'until' in step:
        result.update(priceUntil=step['until'][:10], priceSource=step['url'])
    return result


def stepped_slots(before, after, profile, now=None):
    """Дистанции, чья цена в after отличается от before ровно на действующую ступень.

    None — если в карточке изменено что-то ещё или цена не та, что действует по профилю.
    """
    current = active(profile, now)
    if not current or not before or not after:
        return None
    expected, changed = deepcopy(before), []
    by_id = {s.get('id'): s for s in after.get('slots', [])}
    for slot in expected.get('slots', []):
        step, target = current.get(slot.get('id')), by_id.get(slot.get('id'))
        if step is None or target is None or all(slot.get(k) == target.get(k) for k in PRICE_KEYS):
            continue
        for key in PRICE_KEYS:
            slot.pop(key, None)
        slot.update(slot_values(step))
        changed.append(step)
    return changed if changed and expected == after else None


def has_amount(fragment, amount):
    plain = re.sub(r"(?<=\d)[ \u00a0\u202f,.'](?=\d{3}(?!\d))", '', fragment)
    return re.search(rf'(?<![\d.,]){amount}(?!\d)', plain) is not None


def check(profile):
    """Проверка price_steps профиля; ошибки редактора не должны дойти до цены на сайте."""
    if 'price_steps' not in profile:
        return
    if profile.get('provider') != 'reviewed_abroad' or not isinstance(profile['price_steps'], list) or not profile['price_steps']:
        raise ValueError('price_steps: непустой список и только у зарубежного профиля')
    if not profile.get('reviewed_on'):
        raise ValueError('price_steps: нужна дата сверки reviewed_on')
    detail = profile['detail']
    slots = {s['id']: s for s in detail.get('slots', [])}
    last = {}
    for step in sorted(profile['price_steps'], key=lambda s: (s.get('slot_id', 0), s.get('from', ''))):
        if not REQUIRED <= set(step) <= REQUIRED | OPTIONAL:
            raise ValueError('price_steps: неверный набор ключей ступени')
        if step['slot_id'] not in slots or 'price' not in slots[step['slot_id']]:
            raise ValueError('price_steps: ступень только для дистанции карточки с ценой')
        for key in ('from', 'until'):
            if key in step and datetime.strptime(step[key], STAMP).strftime(STAMP) != step[key]:
                raise ValueError('price_steps: срок в виде «ГГГГ-ММ-ДД ЧЧ:ММ» по часам старта')
        first, until = step['from'], step.get('until')
        if until is not None and (until < first or until[:10] > profile_end(profile)):
            raise ValueError('price_steps: конец ступени раньше начала или позже старта')
        if slots[step['slot_id']].get('priceUntil', '') >= first[:10]:
            raise ValueError('price_steps: цена карточки действует дольше начала ступени — уберите или поправьте ступень')
        if first[:10] <= profile['reviewed_on']:
            raise ValueError('price_steps: уже начавшаяся ступень должна быть в самой карточке')
        previous = last.get(step['slot_id'])
        if previous is not None and first <= previous:
            raise ValueError('price_steps: ступени одной дистанции не пересекаются')
        last[step['slot_id']] = until or '9999'
        parts = step.get('parts', [step['price']])
        if (type(step['price']) is not int or step['price'] <= 0 or sum(parts) != step['price'] or not variants(step)
                or not all(isinstance(f, str) and len(f) >= 8 and all(has_amount(f, p) for p in parts) for f in variants(step))):
            raise ValueError('price_steps: сумма ступени должна быть видна в её фрагменте')
        if not step['url'].startswith('https://'):
            raise ValueError('price_steps: нужна официальная страница по https')


def profile_end(profile):
    row = profile['row'].split('|')
    return '2027-' + (row[2] or row[1])
