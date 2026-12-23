"""Адреса площадок регистрации, которые сборщик читает сам. Только стандартная библиотека Python:
модуль подключают и задания GitHub без pip install (заявки участников)."""
import re
from urllib.parse import parse_qs, quote, urlsplit


def route(url):
    try:
        p = urlsplit(url)
        invalid = p.scheme != 'https' or p.username or p.password or p.port not in (None, 443)
    except ValueError:
        return None
    if invalid:
        return None
    if any(not key.lower().startswith('utm_') and key not in ('scrollToTop',) for key in parse_qs(p.query)):
        return None
    if p.hostname in ('reg.russiarunning.com', 'events.run-rus.com', 'russiarunning.com'):
        match = re.fullmatch(r'/event/([A-Za-z0-9_.-]{1,160})/?', p.path)
        if match:
            code = match[1]
            return dict(provider='russiarunning', code=code,
                        url='https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=' + quote(code, safe=''))
    if p.hostname == 'myrace.info' and re.fullmatch(r'/events/[1-9][0-9]*/?',p.path):
        return dict(provider='myrace',url='https://myrace.info'+p.path.rstrip('/'))
    if p.hostname == 'racetime.online' and re.fullmatch(r'/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?', p.path):
        return dict(provider='racetime', url='https://racetime.online' + p.path.rstrip('/'))
    # Карточка события reg.place (18.12.2026); страница регистрации ведёт на ту же карточку.
    match = re.fullmatch(r'/events/([A-Za-z0-9_-]{1,160})(?:/registration)?/?', p.path or '')
    if p.hostname == 'reg.place' and match:
        return dict(provider='regplace', url='https://reg.place/events/' + match[1])
    # Карточка события grom.place (23.12.2026); страница регистрации ведёт на ту же карточку.
    match = (re.fullmatch(r'/competitions/([A-Za-z0-9_-]{1,160})/?', p.path or '')
             or re.fullmatch(r'/competition/registration/[0-9]{1,9}-([A-Za-z0-9_-]{1,160})/?', p.path or ''))
    if p.hostname == 'grom.place' and match:
        return dict(provider='grom', url='https://grom.place/competitions/' + match[1])
    return None
