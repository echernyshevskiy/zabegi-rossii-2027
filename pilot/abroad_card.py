"""Слежение за всей сверенной карточкой: фрагменты официальных страниц в плановых прогонах.

Находка появляется, когда фрагмент не найден в двух плановых прогонах подряд (внутри
прогона страница с пропажей читается ещё раз), и закрывается сама, когда фрагмент
вернулся или профиль обновили. Данные каталога здесь не меняются. Дату на первой странице
проверяет abroad_date_alerts: она заметна сразу, с первого прогона.
"""
import re

from pilot import price_steps
from pilot.auto_apply import moscow_day
from pilot.review_queue import safe_link, table_cell

LIMIT_WORDS = re.compile(r'limit|cut.?off|zeitlimit|zielschluss|barrière|tiempo máximo|tempo massimo|контрольн', re.I)
PRICE_WORDS = re.compile(r'[€$£¥]|\b(?:USD|EUR|GBP|TRY|CHF|JPY|UZS|KZT|AED|ZAR|CZK|CNY|AMD|GEL|KGS|THB|MAD)\b'
                         r'|soʻm|сум\b|тенге|₸|\bfees?\b|\bprice|\btarif|\bKč\b', re.I)
REGISTRATION_WORDS = re.compile(r'regist|entry|entries|ballot|inscri|iscri|anmeld|sold ?out|waiting list|fully booked|'
                                r'enter now|on sale|приём|регистрац|заяв|ro.yxat|ochiq', re.I)
CLOCK = re.compile(r'\b(?:[01]?\d|2[0-3])[:.h][0-5]\d\b|\b\d{1,2}\s?[ap]\.?m\b', re.I)


def kind(profile, url, fragment):
    """Что именно пропало — простыми словами."""
    if any(s['url'] == url and fragment in price_steps.variants(s) for s in price_steps.steps(profile)):
        return 'цена по расписанию'
    if LIMIT_WORDS.search(fragment):
        return 'лимит времени'
    amounts = {s['price'] for s in profile.get('detail', {}).get('slots', []) if s.get('price')}
    if PRICE_WORDS.search(fragment) or any(price_steps.has_amount(fragment, a) for a in amounts if a >= 20):
        return 'цена'
    if REGISTRATION_WORDS.search(fragment):
        return 'регистрация'
    if CLOCK.search(fragment):
        return 'время'
    return 'другая сверенная строка'


def checker(profile, url, now=None):
    """Функция «байты страницы -> что на ней не найдено» для источника этого адреса."""
    date = profile.get('date_fragment') if url == profile['url'] else None
    required = {f: v for f, v in price_steps.required_fragments(profile, url, now).items() if f != date}
    checks = []
    if profile.get('commerce'):
        from pilot.foreign_commerce import page_checks
        checks = page_checks(profile, url, now)
    if not required and not checks:
        return None

    def check(data):
        from pilot.abroad_additions import page_text
        text = page_text(data)
        missing = [f for f, variants in required.items() if not any(v in text for v in variants)]
        # Ни одной сверенной строки: сайт отдал другую страницу, а не поправил одну фразу.
        foreign = len(missing) == len(required) > 1 and not (date and date in text)
        result = dict(missing=missing, foreign=foreign)
        if checks:
            from pilot.foreign_commerce import matched
            result['commerce'] = matched(checks, text)
        return result
    return check


def merge_reads(first, second):
    """Повторное чтение в том же прогоне: пропавшим считается то, чего нет в обоих."""
    # Only the initial response is tied to the date and digest in the report.
    return dict(first, missing=[f for f in first['missing'] if f in second['missing']],
                foreign=first['foreign'] and second['foreign'])


def update(report, baselines, profiles, previous):
    """previous и результат: номер старта -> название и состояние по каждой странице."""
    names = {str(race['id']): name for name, race in baselines.items()}
    watched = {rid: p for rid, p in profiles.items()
               if p.get('provider') in ('reviewed_abroad', 'reviewed_pages')
               and p['row'].split('|')[8] == names.get(rid)
               # После старта организатор переделывает страницы под следующий сезон: это не находка.
               and not (report.get('day') and report['day'] > baselines[names[rid]].get('dates', ['', '9999'])[1])}
    state = {}
    for rid, entry in previous.items():
        if rid not in watched:
            continue
        pages = {}
        for url, page in entry['pages'].items():
            required = set(price_steps.required_fragments(watched[rid], url))
            missing = [f for f in page['missing'] if f in required]
            if missing:
                pages[url] = dict(page, missing=missing, confirmed=[f for f in page['confirmed'] if f in required])
        if pages:
            state[rid] = dict(race=names[rid], pages=pages)
    # «Два плановых прогона подряд»: ручные запуски и повторы состояние не двигают.
    if report.get('input') != 'live' or report.get('trigger') != 'scheduled':
        return state
    for source in report['sources']:
        match = re.fullmatch(r'(?:announcement|card)-(\d+)(?:-\d+)?', source['source'])
        rid = match and match[1]
        if rid not in watched or source.get('reused') or source.get('race') != names[rid]:
            continue
        url, result = source['url'], source.get('card')
        pages = state.get(rid, {}).get('pages', {})
        prior = pages.get(url)
        if result is None:  # страница не прочитана: это сигнал «Источник недоступен», а не находка
            if prior and not prior['confirmed']:
                del pages[url]
        elif not result['missing']:
            pages.pop(url, None)
        else:
            missing = result['missing']
            confirmed = [f for f in missing if prior and f in prior['missing']]
            since = prior['since'] if prior and prior['confirmed'] else moscow_day(source['checked_at']).isoformat()
            pages = state.setdefault(rid, dict(race=names[rid], pages={}))['pages']
            pages[url] = dict(missing=missing, confirmed=confirmed, since=since, foreign=result['foreign'],
                              kinds={f: kind(watched[rid], url, f) for f in missing})
        if rid in state and not state[rid]['pages']:
            del state[rid]
    return state


def findings(state):
    """Подтверждённые находки: по одной на старт."""
    result = {}
    for rid, entry in state.items():
        pages = {url: page for url, page in entry['pages'].items() if page['confirmed']}
        if pages:
            result[rid] = dict(
                race=entry['race'], since=min(p['since'] for p in pages.values()),
                pages=[dict(url=url, foreign=p['foreign'], fragments=p['confirmed'],
                            kinds=[p['kinds'][f] for f in p['confirmed']]) for url, p in sorted(pages.items())])
    return result


def signature(finding):
    return sorted([page['url'], fragment] for page in finding['pages'] for fragment in page['fragments'])


def describe(page):
    if page['foreign']:
        return 'вместо страницы открывается другая: нет ни одной сверенной строки'
    parts = []
    for name in dict.fromkeys(page['kinds']):
        lines = [f for f, k in zip(page['fragments'], page['kinds']) if k == name]
        shown = lines[0] if len(lines[0]) <= 80 else lines[0][:79] + '…'
        parts.append(f'{name}: «{shown}»' + (f' и ещё {len(lines) - 1}' if len(lines) > 1 else ''))
    return '; '.join(parts)


def render(found, limit=None):
    if not found:
        return []
    def cell(value):
        return table_cell(value).replace('@', '@\u200b')
    lines = ['## Зарубежные старты: на официальной странице изменилось', '',
             'Сверенных строк нет в двух плановых прогонах подряд. Данные календаря не менялись: '
             'карточку нужно перепроверить. «Цена по расписанию» — новую цену сборщик не поставил.', '',
             '| № | Старт | Что не найдено | Не найдено с |', '| --- | --- | --- | --- |']
    rows = sorted(found.items(), key=lambda pair: int(pair[0]))
    for rid, item in rows[:limit]:
        what = '<br>'.join(f"[страница]({safe_link(p['url'])}) — {cell(describe(p))}" for p in item['pages'])
        lines.append(f"| {rid} | {cell(item['race'])} | {what} | {item['since']} |")
    if limit is not None and len(rows) > limit:
        lines += ['', f'Ещё стартов с расхождениями: {len(rows) - limit} — полный список в рабочей очереди исполнителя.']
    return [*lines, '']
