"""Зарубежные старты: редакторская сверка по точным фрагментам официальных страниц.

Робот не разбирает иностранные страницы и цены не в рублях. Поэтому зарубежный старт
добавляют вручную с профилем в race_additions.json: точная строка и карточка плюс
фрагменты официальных страниц (дата, цена, время), которые проверка находит заново.
Ежедневная сверка ищет только date_fragment — часть фрагмента первой страницы с датой.
"""
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

# Страницы иностранных организаторов бывают по 4–5 МБ (встроенные картинки и скрипты).
LIMIT = 8_000_000
MISSING_DATE = 'На официальной странице нет сверенной даты старта: '


def check_profile(profile):
    row = profile['row'].split('|')
    if not row[3].startswith('W-'):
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


def request(url):
    with urlopen(Request(url, headers={'User-Agent': 'RunningCalendar/1.0'}), timeout=40) as response:
        html = response.read(LIMIT + 1)
    if len(html) > LIMIT:
        raise ValueError('Слишком большой ответ источника')
    return html


def confirm(profile, fetch=None):
    """Каждая страница профиля читается заново; без ответа — ошибка, а не данные каталога."""
    check_profile(profile)
    return [dict(url=page['url'], fragment=proof(page_text((fetch or request)(page['url'])), page))
            for page in profile['pages']]
