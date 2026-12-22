"""Interpret explicit registration controls without guessing platform enum codes."""

from datetime import datetime, timedelta, timezone
import re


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


_HEAD_WORDS = r'(?:внимание|друзья|увы|к сожалению|уважаемые участники)'
_CLOSED_SENTENCE = re.compile(
    rf'(?:{_HEAD_WORDS}[,!:\s-]*)*регистраци[яи]\s+'
    r'(?:на\s+(?:(?:всё\s+|все\s+|данное\s+|это\s+|наше\s+)?(?:мероприяти[ея]|забег|старт|соревновани[ея])|все\s+дистанции)\s+)?'
    r'(?:уже\s+|полностью\s+)?(?:закрыта|завершена)'
    r'(?:\s+на\s+(?:всё|все)\s+(?:мероприяти[ея]|дистанции))?')
ANNOUNCEMENT_SENTENCES = 3
CLOSED_PROOF = 'Регистрация закрыта'


def description_text(node):
    """Видимый текст описания, абзацы через перевод строки."""
    if node is None:
        return ''
    parts = []
    for string in node.find_all(string=True):
        chain = [string.parent, *string.parent.parents]
        if any(getattr(p, 'attrs', None) is not None and (
                p.has_attr('hidden') or p.get('aria-hidden') == 'true'
                or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', p.get('style', ''), re.I))
               for p in chain):
            continue
        if string.strip():
            parts.append(' '.join(string.split()))
    return '\n'.join(parts)


def announced_closed(description):
    """Организатор прямо пишет в начале описания, что регистрация на всё мероприятие закрыта.

    Только короткое самостоятельное предложение среди первых трёх. Условное и будущее
    («закрывается при…», «будет закрыта…»), срок, одна дистанция, онлайн-запись и рассказ
    о прошлом годе не подходят, поэтому и не совпадают с шаблоном целиком.
    """
    sentences = [s.strip(' \t«»"“”-–—:;,') for s in re.split(r'[.!?…\n]+', description or '')]
    sentences = [' '.join(s.casefold().split()) for s in sentences if s.strip()]
    return any(_CLOSED_SENTENCE.fullmatch(s) for s in sentences[:ANNOUNCEMENT_SENTENCES])


def myrace_state(badge_states, description):
    """Статус MyRace: прямое объявление о закрытии важнее метки «открыта» и кнопки записи.

    Возвращает (состояние, доказательство) или (None, None), если метки нет и объявления нет.
    Метки «мест нет», «ещё не открыта» и противоречивые метки объявлением не перебиваются.
    """
    states = set(badge_states) - {None}
    if len(states) <= 1 and states <= {'open', 'closed'} and announced_closed(description):
        return 'closed', CLOSED_PROOF
    if len(states) == 1:
        return next(iter(states)), None
    return None, None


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
