"""Interpret explicit registration controls without guessing platform enum codes."""

from datetime import datetime, timedelta, timezone


def text_status(text):
    text = ' '.join(text.split()).casefold().strip(' .!')
    return {
        'registration is open': 'open', 'registration open': 'open', 'регистрация открыта': 'open',
        'registration is closed': 'closed', 'registration closed': 'closed', 'регистрация закрыта': 'closed',
        'sold out': 'soldout', 'все места заняты': 'soldout', 'места закончились': 'soldout',
        'лимит участников достигнут': 'soldout',
        'registration has not started': 'planned', 'регистрация ещё не открыта': 'planned',
        'регистрация еще не открыта': 'planned',
        'registration opens soon':'planned', 'registration will open soon':'planned',
        'регистрация скоро откроется':'planned',
    }.get(text)


def window(opens, closes, now):
    try:
        first, last = datetime.fromisoformat(opens), datetime.fromisoformat(closes)
        if (first.tzinfo is None) != (last.tzinfo is None):
            return None
        if first > last:
            return None
        # The API does not annotate every registration timestamp with a zone.
        # Do not guess whether these particular fields are UTC or event-local.
        margin = timedelta(hours=14) if first.tzinfo is None else timedelta()
        if first.tzinfo is None:
            first, last = first.replace(tzinfo=timezone.utc), last.replace(tzinfo=timezone.utc)
        if now < first-margin:
            return 'planned'
        if now >= last+margin:
            return 'closed'
        if first+margin <= now < last-margin:
            return 'active'
    except (ValueError, TypeError):
        pass
    return None


def rr_course(row, now):
    timing = window(row.get('registrationOpenDate'), row.get('registrationCloseDate'), now)
    limit, disabled = row.get('isParticipantLimitReached'), row.get('disableRegistration')
    count, hidden = row.get('availableRegistrationsCount'), row.get('hideAvailabilityParticipantsCount')
    if limit is True and (type(count) is int and count > 0):
        return None, 'Лимит достигнут, но площадка показывает свободные места'
    if timing == 'closed':
        return 'closed', 'Срок регистрации истёк'
    if timing == 'planned':
        return (None, 'Лимит отмечен до открытия регистрации') if limit is True else ('planned', 'Регистрация ещё не началась')
    if limit is True and count in (0, None):
        return 'soldout', 'Площадка явно отметила достижение лимита'
    if disabled is True:
        return 'closed', 'Площадка явно отключила регистрацию'
    if (timing == 'active' and disabled is False and limit is False
            and ((type(count) is int and count > 0) or hidden is True)):
        return 'open', 'Срок действует, регистрация разрешена, лимит не достигнут'
    return None, 'Нет однозначных признаков доступности или близка граница срока'


def aggregate(rows):
    states = [row['state'] for row in rows]
    if not states:
        return None
    if 'open' in states:
        return 'open'
    if all(state == 'soldout' for state in states):
        return 'soldout'
    if all(state in ('closed','soldout') for state in states):
        return 'closed'
    if all(state in ('closed','soldout','planned') for state in states) and 'planned' in states:
        return 'planned'
    return None
