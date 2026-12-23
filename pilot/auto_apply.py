"""Offline policy preview. No catalogue writes, GitHub calls or merge capability."""

from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from urllib.parse import urlsplit

MOSCOW = timezone(timedelta(hours=3))
ALLOWED = {'registration', 'price_rub', 'slot_start', 'time_limit_min'}


def identity(change):
    return [change['race_id'], change['field'], change.get('slot_id')]


def value_key(change):
    return json.dumps([identity(change), change['new']], sort_keys=True, ensure_ascii=False)


def rollback_blocks(history):
    """An observed new source value releases a rollback veto; the same value doesn't."""
    blocked = {}
    for event in history:
        key = json.dumps(identity(event))
        if event['kind'] == 'rollback':
            blocked[key] = event['new']  # the automatically applied value being reverted
        elif event['kind'] == 'source_observed' and key in blocked and event['new'] != blocked[key]:
            del blocked[key]
    return {json.dumps([json.loads(key), value], sort_keys=True, ensure_ascii=False)
            for key, value in blocked.items()}


# Предел задания compare в source-pilot.yml: дольше прогон идти не может.
RUN_LIMIT = timedelta(minutes=18)


def moscow_time(stamp):
    value = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('A source check must include a timezone')
    return value.astimezone(MOSCOW)


def moscow_day(stamp):
    return moscow_time(stamp).date()


def read_in_run(stamp, day):
    """Свежо ли чтение для прогона дня `day`: тот же день по Москве или следующий, но не позже
    RUN_LIMIT после полуночи — так читает прогон, начатый до неё. Вчерашнее чтение не проходит."""
    checked = moscow_time(stamp)
    if not day:
        return False
    if isinstance(day, str):
        day = date.fromisoformat(day)
    midnight = datetime.combine(day + timedelta(days=1), time(), MOSCOW)
    return checked.date() == day or midnight <= checked < midnight + RUN_LIMIT


def trusted_url(url):
    try:
        parsed = urlsplit(url)
        return parsed.scheme == 'https' and bool(parsed.hostname) and not (parsed.username or parsed.password)
    except ValueError:
        return False


def active(evidence, day):
    try:
        return (date.fromisoformat(evidence.get('valid_from') or day.isoformat()) <= day
                <= date.fromisoformat(evidence['valid_through']))
    except (ValueError, KeyError, TypeError):
        return False


def reason(change, *, day, blocked):
    if change.get('policy_version') == 2:
        from pilot.autopilot import reason as current_reason
        return current_reason(change, day=day, blocked=blocked)
    field, old, new = change['field'], change['old'], change['new']
    evidence = change.get('evidence', [])
    if change.get('suspicious') or any(e.get('suspicious') for e in evidence):
        return 'Находка помечена подозрительной'
    if field not in ALLOWED:
        return 'Поле вне трёх разрешённых категорий'
    if value_key(change) in blocked:
        return 'Это значение уже применяли автоматически и затем откатили; нового значения источника ещё нет'
    if not evidence or any(not trusted_url(e.get('url', '')) for e in evidence):
        return 'Нет проверяемой HTTPS-ссылки на источник'
    if any(e.get('unavailable') for e in evidence if e.get('rank', 0) >= 3):
        return 'Старший источник недоступен или не подтверждён'
    usable = [e for e in evidence if not e.get('service') and not e.get('unavailable')]
    if not usable:
        return 'Нет однозначного наблюдения'
    try:
        if not all(read_in_run(e['checked_at'], day) for e in usable):
            return 'Наблюдение устарело для дня прогона по Москве'
    except (KeyError, ValueError, TypeError):
        return 'Не подтверждено время проверки источника'
    highest = max(e.get('rank', 0) for e in usable)
    senior = [e for e in usable if e.get('rank', 0) == highest]
    if any(e.get('value') != new for e in senior):
        return ('Старшие источники расходятся между собой' if len({digest(e.get('value')) for e in senior}) > 1
                else 'Старший источник не подтверждает предложенное значение')
    if any(e.get('decision') == 'review' for e in usable):
        return 'Источник требует ручной проверки'
    if field == 'registration':
        platforms = [e for e in usable if e.get('role') == 'registration' and e.get('explicit')]
        if new not in {'open', 'planned', 'soldout', 'closed'} or not platforms:
            return 'Нет явного статуса площадки регистрации; кнопка и остаток мест недостаточны'
        if any(e['value'] != new for e in usable):
            return 'Источники расходятся по статусу регистрации'
        try:
            early = date.fromisoformat(change['start']) - day > timedelta(days=3)
        except (KeyError, TypeError, ValueError):
            return 'Не подтверждена дата старта'
        if new == 'closed' and early and not any(e.get('published_close') for e in platforms):
            return 'Регистрация закрыта раньше чем за 3 дня до старта, опубликованного срока нет'
        return None
    if change.get('slot_id') is None or not change.get('binding_verified'):
        return 'Нет однозначной привязки к постоянному номеру дистанции'
    if field == 'price_rub':
        if type(old) is not int or type(new) is not int or old <= 0 or new <= 0:
            return 'Нет прежней платной цены или переход между платным и бесплатным участием'
        if new < old:
            return 'Цена снизилась'
        if new > old * 1.5:
            return 'Рост цены больше 50%'
        if any(e['value'] != new for e in usable):
            return 'Источники расходятся по цене'
        platforms = [e for e in usable if e.get('role') == 'registration' and e.get('binding_verified')]
        if not platforms:
            return 'Нет цены площадки регистрации'
        tariff = any(e.get('role') == 'regulation' and e.get('tariff_verified') and active(e, day)
                     for e in usable)
        # Different hosts alone do not establish independence (mirrors/one operator).
        independent = any(e.get('independence_group') and p.get('independence_group')
                          and e['independence_group'] != p['independence_group']
                          for p in platforms for e in usable)
        if not (tariff or independent):
            return 'Нет действующего тарифа положения или второго независимого источника той же цены'
        periods = {e['valid_through'] for e in usable if e.get('tariff_verified') and active(e, day)}
        if len(periods) > 1:
            return 'Источники расходятся по сроку цены'
        return None
    if old not in (None, ''):
        return 'Непустое время или лимит нельзя перезаписывать'
    documents = [e for e in usable if e.get('role') == 'regulation' and e.get('document_verified')]
    if not documents:
        return 'Не подтверждены название, сезон и контрольная сумма редакции положения'
    if any(e['value'] != new for e in usable):
        return 'Площадка регистрации или другой источник противоречит положению'
    if field == 'time_limit_min' and (type(new) is not int or not 0 < new <= 43200):
        return 'Неоднозначный лимит времени'
    if field == 'slot_start':
        try:
            stamp = datetime.strptime(new, '%Y-%m-%d %H:%M')
            if stamp.strftime('%H:%M') == '00:00' or not change['start'] <= stamp.date().isoformat() <= change['end']:
                return 'Время старта неоднозначно или вне программы'
        except (TypeError, ValueError, KeyError):
            return 'Неоднозначное время старта'
    return None


def classify(changes, *, day, auto_apply='off', history=()):
    """Classify one run atomically; preview with on still never applies anything."""
    if any(c.get('policy_version') == 2 for c in changes):
        if not all(c.get('policy_version') == 2 for c in changes):
            raise ValueError('Нельзя смешивать версии политики в одном наборе')
        from pilot.autopilot import classify as current_classify
        return current_classify(changes, day=day, auto_apply=auto_apply, history=history)
    if isinstance(day, str):
        day = date.fromisoformat(day)
    blocked = rollback_blocks(history)
    automatic, owner = [], []
    for change in changes:
        if change['old'] == change['new'] and not change.get('suspicious'):
            continue
        why = reason(change, day=day, blocked=blocked)
        if why is None and auto_apply != 'on':
            why = 'AUTO_APPLY выключен или имеет неизвестное значение'
        if why:
            owner.append(dict(change, reason=why))
        else:
            periods = {e['valid_through'] for e in change['evidence']
                       if e.get('tariff_verified') and active(e, day)}
            automatic.append(dict(change, **({'price_until': next(iter(periods))}
                                            if change['field'] == 'price_rub' and periods else {})))
    counts = Counter(c['race_id'] for c in automatic)
    alerts = []
    if len(automatic) > 20 or any(count > 5 for count in counts.values()):
        sources = sorted({e['url'] for c in automatic for e in c['evidence']})
        alerts.append('Слишком много изменений сразу — вероятно, сломался разборщик источника: '
                      + ', '.join(sources))
        owner.extend(dict(c, reason=alerts[0]) for c in automatic)
        automatic = []
    return dict(automatic=automatic, owner=owner, alerts=alerts, applied=0, mode='preview')


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
