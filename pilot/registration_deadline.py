"""Срок окончания приёма заявок (`deadline`, `deadlineTime`), прочитанный с RussiaRunning.

Площадка отдаёт у каждой дистанции `registrationCloseDate` без часового пояса. По данным
сохранённого отчёта (22.12.2026) и ответов API у 130 стартов это время по Гринвичу (UTC):
23:59 по Москве приходит как 20:59, 23:59 по Екатеринбургу — как 18:59, 23:59 по Новосибирску — как
16:59, полночь по Омску — как 18:00; у события есть и собственный пояс (`timeZoneOffset`, часы).
Сайт сравнивает срок с местной датой старта (`raceOffset` в `work/planning.js`, по умолчанию +03:00),
поэтому срок записывается в поясе сайта, а часы — только если пояс площадки с ним совпадает.

Правило общего срока (решение 22.12.2026) — «сайт не закрывает запись, пока открыта хоть одна
взрослая дистанция, и не обещает лишнего»:

1. Срок решают только взрослые беговые дистанции. Детские, благотворительные, корпоративные и
   виртуальные слоты общий срок не определяют: они могут закрываться раньше или позже.
2. Берётся самый поздний срок среди этих дистанций — по нему запись точно не закрыта, пока
   открыта любая из них.
3. Если у дистанций разные дни окончания, общий срок не ставится: фраза «приём заявок до …»
   вводила бы в заблуждение тех, чья дистанция закрылась раньше.
4. Если в один день, но в разные часы, — только день. Часы — только когда они у всех одни и те же.
   Конец суток (23:59 или 00:00 следующего дня) записывается без часов: «до такого-то числа».
5. Заглушки не берутся: срок в день старта дистанции или позже («регистрация до старта» ничего не
   добавляет — после старта сайт и так закрывает запись), срок в прошлом, год вне 2026–2027,
   срок раньше открытия. Одна такая дистанция — и общий срок не ставится.
"""
import re
from datetime import date, datetime, timedelta

from pilot.scope_policy import is_kids, likely_kids

RULE = 'registration-deadline-2026-12-22'

# Пояса регионов — копия `raceUtcOffsets` из work/planning.js (сверяется тестом). Региона нет —
# сайт считает по +03:00, как и мы.
REGION_OFFSETS = {
    'KGD': '+02:00', 'AD': '+03:00', 'CR': '+03:00', 'DA': '+03:00', 'IVA': '+03:00', 'KB': '+03:00',
    'KC': '+03:00', 'KDA': '+03:00', 'KLU': '+03:00', 'KO': '+03:00', 'KOS': '+03:00', 'KR': '+03:00',
    'LEN': '+03:00', 'LIP': '+03:00', 'ME': '+03:00', 'MOS': '+03:00', 'MOW': '+03:00', 'MUR': '+03:00',
    'NGR': '+03:00', 'NIZ': '+03:00', 'PSK': '+03:00', 'ROS': '+03:00', 'SIR': '+03:00', 'SPE': '+03:00',
    'STA': '+03:00', 'TA': '+03:00', 'TUL': '+03:00', 'TVE': '+03:00', 'VGG': '+03:00', 'VLA': '+03:00',
    'VOR': '+03:00', 'YAR': '+03:00', 'AST': '+04:00', 'SAM': '+04:00', 'UD': '+04:00', 'BA': '+05:00',
    'CHE': '+05:00', 'ORE': '+05:00', 'PER': '+05:00', 'SVE': '+05:00', 'OMS': '+06:00', 'AL': '+07:00',
    'ALT': '+07:00', 'KEM': '+07:00', 'KK': '+07:00', 'KYA': '+07:00', 'NVS': '+07:00', 'IRK': '+08:00',
    'KHA': '+10:00', 'PRI': '+10:00', 'CHU': '+12:00', 'KAM': '+12:00',
}
DEFAULT_OFFSET = '+03:00'
SEASON_YEARS = (2026, 2027)
# Благотворительные и корпоративные слоты: свои сроки, на общий не влияют.
SPECIAL_NAME = re.compile(r'благотвор|корпоратив|для\s+(?:компани|сотрудник)|партн[её]рск', re.I)
END_OF_DAY = ('23:59', '00:00')


def offset(text):
    sign = -1 if text[0] == '-' else 1
    return sign * timedelta(hours=int(text[1:3]), minutes=int(text[4:6]))


def site_offset(baseline):
    """Пояс, в котором сайт считает дату и время старта этого забега."""
    return offset(baseline.get('utc_offset') or REGION_OFFSETS.get(baseline.get('region'), DEFAULT_OFFSET))


def platform_offset(payload):
    """Пояс события по данным площадки (`timeZoneOffset`, часы) или None, если значение не годится."""
    value = payload.get('timeZoneOffset')
    if type(value) not in (int, float) or isinstance(value, bool) or not -12 <= value <= 14 or (value * 4) % 1:
        return None
    return timedelta(hours=value)


def utc_moment(value):
    """Время площадки без пояса — это UTC; с поясом переводится в UTC. Не время — None."""
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.replace(tzinfo=None) if moment.tzinfo is None else (moment - moment.utcoffset()).replace(tzinfo=None)


def slot_kind(row, km, baseline):
    """'adult' — слот решает общий срок; иначе 'kids' или 'special' (благотворительный, корпоративный)."""
    bound = row.get('catalog_slot_id')
    known = next((s for s in baseline.get('slots', ()) if bound is not None and s.get('id') == bound), None)
    if known is not None:
        if is_kids(known):
            return 'kids'
    elif likely_kids(dict(name=row.get('name'), km=km, catalog_id=None)):
        return 'kids'
    if row.get('organizationRegistration') is True or SPECIAL_NAME.search(row.get('name') or ''):
        return 'special'
    return 'adult'


def boundary(moment):
    """Момент закрытия в поясе сайта: 23:59 считается концом суток, то есть полуночью следующего дня."""
    if moment.strftime('%H:%M') == '23:59':
        return datetime.combine(moment.date() + timedelta(days=1), datetime.min.time())
    return moment.replace(second=0, microsecond=0)


def last_open_day(closing):
    return (closing - timedelta(minutes=1)).date()


def derive(slots, baseline, *, platform=None, now):
    """Общий срок взрослых дистанций: (значение, причина). Значение — {'date', 'time'} или None.

    `slots` — слоты RussiaRunning (строка API, начало, км); `now` — момент проверки по Гринвичу
    без пояса; `platform` — пояс события по данным площадки."""
    zone = site_offset(baseline)
    deciding, ignored = [], 0
    for row, start, km in slots:
        if slot_kind(row, km, baseline) != 'adult':
            ignored += 1
            continue
        deciding.append((row, start))
    if not deciding:
        return None, 'Нет взрослых дистанций, которые решают общий срок'
    closings = []
    for row, start in deciding:
        close, opens = utc_moment(row.get('registrationCloseDate')), utc_moment(row.get('registrationOpenDate'))
        if close is None:
            return None, 'У взрослой дистанции нет срока окончания приёма'
        if close.year not in SEASON_YEARS or (opens is not None and close < opens):
            return None, 'Срок окончания не похож на настоящий: год вне сезона или раньше открытия'
        closing = boundary(close + zone)
        if last_open_day(closing) >= start.date():
            return None, 'Срок в день старта или позже: он ничего не добавляет к закрытию записи на старте'
        closings.append(closing)
    last = max(closings)
    if last <= now + zone:
        return None, 'Срок уже прошёл'
    days = {last_open_day(closing) for closing in closings}
    if len(days) > 1:
        return None, 'У взрослых дистанций разные дни окончания приёма'
    value = dict(date=last_open_day(last).isoformat(), time=None)
    end_of_day = last.time() == datetime.min.time()
    if not end_of_day and len(set(closings)) == 1 and platform == zone:
        value['time'] = last.strftime('%H:%M')
    return value, None


def moment(value):
    """Срок из календаря как момент закрытия (без пояса, в поясе сайта): день без часов — конец суток."""
    if not isinstance(value, dict) or not value.get('date'):
        return None
    day = date.fromisoformat(value['date'])
    if value.get('time'):
        return datetime.combine(day, datetime.strptime(value['time'], '%H:%M').time())
    return datetime.combine(day + timedelta(days=1), datetime.min.time())


def same_moment(first, second):
    """Одинаковый ли это срок: «3 января, 00:00» и «до 2 января» закрывают запись в один миг."""
    try:
        return moment(first) == moment(second) and moment(first) is not None
    except (ValueError, TypeError):
        return False


def valid_value(value):
    if not isinstance(value, dict) or set(value) != {'date', 'time'}:
        return False
    try:
        date.fromisoformat(value['date'])
        if value['time'] is not None:
            if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value['time']):
                return False
    except (ValueError, TypeError):
        return False
    return value['date'] == date.fromisoformat(value['date']).isoformat()


def current(detail):
    """Срок, записанный в календаре: ({'date', 'time'} или None, источник или None)."""
    if not detail.get('deadline'):
        return None, None
    return dict(date=detail['deadline'], time=detail.get('deadlineTime') or None), detail.get('deadlineSource')


def label(value):
    if not value:
        return '—'
    return value['date'] + (' ' + value['time'] if value.get('time') else '')


def change_reason(change, proof, day):
    """Почему правку срока нельзя применять автоматически (или None). `day` — день прогона по Москве."""
    new, old = change['new'], change['old']
    if isinstance(day, str):
        day = date.fromisoformat(day)
    source = change.get('old_source')
    if new is None:
        if not proof.get('clears') or not source or not old or old['date'] >= day.isoformat():
            return 'Срок не снимается автоматически'
        return None
    if not valid_value(new):
        return 'Неверный срок приёма заявок'
    if proof.get('rank') != 1 or not proof.get('explicit'):
        return 'Срок приёма заявок читается только с площадки регистрации'
    if not day.isoformat() <= new['date'] <= change['end']:
        return 'Срок вне периода от дня прогона до конца старта'
    if old and not source:
        # Значение внесено вручную. Автоматика его не затирает, пока оно не устарело.
        if not same_moment(old, new) and old['date'] >= day.isoformat():
            return 'Срок внесён вручную и расходится с площадкой: решает исполнитель'
    return None
