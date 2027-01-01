"""Зарубежные старты: редакторская сверка по точным фрагментам официальных страниц.

Робот не разбирает иностранные страницы и цены не в рублях. Поэтому зарубежный старт
добавляют вручную с профилем в race_additions.json: точная строка и карточка плюс
фрагменты официальных страниц (дата, цена, время), которые проверка находит заново.
Ежедневная сверка ищет только date_fragment — часть фрагмента первой страницы с датой.

Лотерея следующего сезона: в профиле `lottery_watch` — страница, шаблон блока о лотерее
и его текущий текст (для отбора по времени — ещё `kind: qualifying`). Блок изменился или пропал — находка «Анонсы организаторов»; карточку
и профиль обновляют владелец с Claude.
"""
import re
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

# Страницы иностранных организаторов бывают по 4–5 МБ (встроенные картинки и скрипты).
LIMIT = 8_000_000
MISSING_DATE = 'На официальной странице нет сверенной даты старта: '
# reviewed_pages — та же сверка по фрагментам для российского старта, у которого нет площадки
# и разборщика сайта (например, фестиваль на собственном сайте организатора, 16.12.2026).
PAGE_PROVIDERS = ('reviewed_abroad', 'reviewed_pages')
# Первая страница профиля reviewed_pages (дата 2027 и ежедневная сверка) — официальная страница
# организатора или его площадки регистрации, не агрегатор: сверка анонса идёт первым рангом.
# Исключения — старты ZELRUN, добавленные 17.12.2026 до этого правила: официальных страниц сезона
# 2027 у организатора ещё нет. Когда появятся, профиль переводят на них и убирают старт отсюда.
AGGREGATOR_EXCEPTIONS = {'259': 'Максима Кросс', '260': 'Зелран 5К', '261': 'Максима Кросс Классик'}


def check_profile(profile):
    row = profile['row'].split('|')
    if profile.get('provider') == 'reviewed_pages':
        if row[3].startswith('W-') or not re.fullmatch(r'[A-Z]{2,3}', row[3]):
            raise ValueError('Профиль reviewed_pages — только для российского региона; зарубежный — reviewed_abroad')
        from urllib.parse import urlsplit
        from pilot.autopilot import AGGREGATOR_HOSTS
        first = (urlsplit(str((profile.get('pages') or [{}])[0].get('url', ''))).hostname or '').removeprefix('www.')
        if first in AGGREGATOR_HOSTS and AGGREGATOR_EXCEPTIONS.get(row[0]) != row[8]:
            raise ValueError('Первая страница профиля reviewed_pages — официальная страница организатора, не агрегатор')
    elif not row[3].startswith('W-'):
        raise ValueError('Профиль зарубежного старта — только для кода страны W-…')
    pages = profile.get('pages')
    if not isinstance(pages, list) or not pages:
        raise ValueError('Нет официальных страниц для сверки зарубежного старта')
    for page in pages:
        fragments = page.get('fragments')
        if (not str(page.get('url', '')).startswith('https://') or not isinstance(fragments, list) or not fragments
                or not all(isinstance(f, str) and len(f.strip()) >= 4 for f in fragments)):
            raise ValueError('У официальной страницы нет ссылки https или фрагментов сверки')
    if profile.get('url') != pages[0]['url'] or not any('2027' in f for f in pages[0]['fragments']):
        raise ValueError('Первая страница профиля должна подтверждать дату старта 2027 года')
    date = profile.get('date_fragment')
    if (not isinstance(date, str) or '2027' not in date or len(date.strip()) < 8
            or not any(date in f for f in pages[0]['fragments'])):
        raise ValueError('date_fragment — часть сверенного фрагмента первой страницы с датой 2027 года')
    if 'lottery_watch' in profile:
        check_lottery_watch(profile['lottery_watch'])
    from pilot import price_steps
    price_steps.check(profile)
    if 'commerce' in profile:
        from pilot.foreign_commerce import validate
        validate(profile)


def check_lottery_watch(watch):
    if (set(watch) - {'kind'} != {'season', 'url', 'pattern', 'current'} or watch.get('kind', 'qualifying') != 'qualifying'
            or type(watch['season']) is not int
            or watch['season'] < 2028 or not str(watch['url']).startswith('https://')):
        raise ValueError('lottery_watch: сезон, страница https, шаблон и текущий текст блока о лотерее')
    if not isinstance(watch['current'], str) or re.fullmatch(watch['pattern'], watch['current']) is None:
        raise ValueError('lottery_watch: текущий текст блока о лотерее не подходит под шаблон')


def lottery_block(text, watch):
    """Первый блок о лотерее на странице или None."""
    found = re.search(watch['pattern'], text)
    return found and found.group(0)


def page_text(html):
    page = BeautifulSoup(html, 'html.parser')
    for tag in page.select('script,style,template,noscript'):
        tag.decompose()
    return ' '.join(page.get_text(' ', strip=True).split())


def proof(text, page):
    missing = [fragment for fragment in page['fragments'] if fragment not in text]
    if missing:
        raise ValueError('На официальной странице нет сверенного фрагмента: ' + '; '.join(missing))
    return ' … '.join(page['fragments'])


def daily_proof(text, profile):
    """Ежедневная сверка ищет только дату старта.

    Статус регистрации, цены и тексты у организаторов меняются часто; их сверяют полностью,
    когда карточку добавляют или обновляют (confirm). Пропала дата — источник красный.
    """
    if profile['date_fragment'] not in text:
        raise ValueError(MISSING_DATE + profile['date_fragment'])
    return profile['date_fragment']


def parse_lottery_watch(data, baseline, *, race, watch):
    """Находка, когда блок о лотерее на официальной странице изменился или пропал.

    Пока текст блока прежний — лотерея следующего сезона не объявлена. Новые даты не
    переносятся в каталог автоматически: их сверяют владелец с Claude.
    """
    block = lottery_block(page_text(data), watch)
    changed = block != watch['current']
    title, about = ('Отбор', 'блок об отборе') if watch.get('kind') == 'qualifying' else ('Лотерея', 'блок о лотерее')
    note = (f"{title} {watch['season']}: {about} без изменений" if not changed
            else f"{title} {watch['season']}: {about} на официальной странице изменился" if block
            else f"{title} {watch['season']}: прежний {about} пропал со страницы")
    from pilot.check_sources import make_field
    return [make_field('season_announcement', {'announced': changed, 'organizer': race, 'season': watch['season'],
                                              'url': watch['url'], 'note': note},
                       None, block or f'{about.capitalize()} не найден')]


def request(url, *, moved=True):
    with urlopen(Request(url, headers={'User-Agent': 'RunningCalendar/1.0'}), timeout=40) as response:
        final = response.geturl()
        if not moved and final != url:
            raise ValueError(f'Страница {url} перенаправляет на {final}: запишите в профиль конечный адрес')
        html = response.read(LIMIT + 1)
    if len(html) > LIMIT:
        raise ValueError('Слишком большой ответ источника')
    return html


def reader(profile, fetch=None):
    """Чтение страниц при сверке. Зарубежному профилю перенаправление не годится: ежедневная
    сверка по нему не переходит, и источник сразу стал бы «недоступен»."""
    if fetch:
        return fetch
    if profile.get('provider') == 'reviewed_abroad':
        return lambda url: request(url, moved=False)
    return request


def confirm(profile, fetch=None):
    """Каждая страница профиля читается заново; без ответа — ошибка, а не данные каталога."""
    check_profile(profile)
    read = reader(profile, fetch)
    result = [dict(url=page['url'], fragment=proof(page_text(read(page['url'])), page))
              for page in profile['pages']]
    if fetch is None and 'lottery_watch' in profile:
        read(profile['lottery_watch']['url'])  # её ежедневно читают тем же правилом
    return result


def confirm_steps(profile, steps, fetch=None):
    """Смена цены по расписанию: дата старта и фрагмент каждой ступени на живой странице.

    Прежние фрагменты цен здесь не требуются: старая цена на странице законно исчезает.
    """
    from pilot import price_steps
    check_profile(profile)
    read = reader(profile, fetch)
    pages = {url: page_text(read(url)) for url in dict.fromkeys([profile['url'], *(s['url'] for s in steps)])}
    result = [dict(url=profile['url'], fragment=proof(pages[profile['url']], dict(fragments=[profile['date_fragment']])))]
    for step in steps:
        fragment = price_steps.found(step, pages[step['url']]) or price_steps.variants(step)[0]
        result.append(dict(url=step['url'], fragment=proof(pages[step['url']], dict(fragments=[fragment]))))
    return result
