"""Мэрство: список из листа «Мэрство» и недельная проверка картинок на странице Силы (29.12.2026).

Запускается заданием `mayors` в `source-pilot.yml`, после сохранения очереди. Две независимые части:

1. Таблица. `?read=mayors` отдаёт города, страны и километры без ников (team/apps_script/Mayors.gs).
   Верные строки переписывают `work/mayors.json`; PR открывает и сливает `pilot/mayors_pr.py`.
   Таблица не ответила, старый скрипт, пустой список или пропало больше 20% городов — список
   остаётся прежним.
2. Картинки. Раз в неделю сравниваются адреса и содержимое картинок списка мэров (без обложки и
   карты). Картинки не сохраняются, читает их человек.

Состояние — `mayors-state.json` в ветке `pilot/review-state`: номера строк, города с сайта и
отпечатки картинок. Ответ таблицы целиком не печатается и не сохраняется: репозиторий публичный.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from work.abroad_data import load_countries
from work.mayor_data import EXTRA_COUNTRIES, city_key, load_cities, load_mayors, number, words

LIST = Path('work/mayors.json')
CITIES = Path('work/mayor_cities.json')
FEED = 'mayors-v1'
# Та же проверка, что в Mayors.gs: только русское название, без ников и разметки.
NAME = re.compile(r'[А-ЯЁ][А-ЯЁа-яё .’\'()-]{0,59}')
KM_LIMIT = 2000
# Доля пропавших городов, после которой список не меняется без человека.
MAX_LOST = 0.2
PAGE = 'https://powerofterritory.ru/diary/mayor-system-in-power-of-running'
PAGE_HOST = 'powerofterritory.ru'
# Картинки списка идут после этого заголовка; первая из них — карта.
MAP_HEADING = 'Карта мэров'
IMAGE = re.compile(r'<img\b[^>]*?\bsrc="([^"]*/images_diary/[^"]+)"', re.I)
# Три запуска в день: чуть меньше семи суток, чтобы проверка не уезжала на восьмые.
PAGE_EVERY = timedelta(days=6, hours=18)
PAGE_PATIENCE = timedelta(weeks=3)
AGENT = {'User-Agent': 'zabegi-source-pilot'}
BOT = 'github-actions[bot]'

PROBLEMS = {
    'km': 'непонятное значение километров (нужно число больше нуля и меньше 2000)',
    'show': 'в колонке «Показывать» должно быть «да», «нет» или пусто',
    'city': 'пустое или неподходящее название города (пишите по-русски)',
    'country': 'страна не указана или сайт её не знает (пишите так, как на сайте)',
    'duplicate': 'город повторяется; взята первая строка',
}


def download(url, limit, attempts=1):
    request = Request(url, headers=AGENT)
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(request, timeout=40) as response:
                data = response.read(limit + 1)
            break
        except OSError:  # Google иногда обрывает первое TLS-соединение
            if attempt == attempts:
                raise
    if len(data) > limit:
        raise ValueError('Ответ больше ожидаемого')
    return data


def read_feed(fetch=download):
    endpoint = json.loads(Path('work/team_config.json').read_text(encoding='utf-8'))['endpoint']
    return json.loads(fetch(endpoint + '?read=mayors', 500_000, 2))


def safe_name(value):
    return value if isinstance(value, str) and value == value.strip() and NAME.fullmatch(value) and words(value) else ''


def known_countries():
    return {'Россия', *load_countries('work/natural-earth-countries.json').values(), *EXTRA_COUNTRIES}


def entry_of(row, countries):
    """(запись для mayors.json, None) или (None, код ошибки)."""
    city, country, km = safe_name(row.get('city')), safe_name(row.get('country')), row.get('km')
    if not city:
        return None, 'city'
    if country not in countries:
        return None, 'country'
    if km is not None and not (number(km) and 0 < km < KM_LIMIT):
        return None, 'km'
    entry = {'place': city, 'country': country}
    if km is not None:
        entry['km'] = int(km) if km == int(km) else km
    return entry, None


def apply_feed(reply, current, countries):
    """Новый список по ответу таблицы.

    status: applied, unchanged — список прочитан; unavailable, old_script, no_sheet, bad_headers,
    empty, shrunk — список остаётся прежним. У строки с ошибкой остаётся прежняя запись города.
    """
    result = dict(status='unavailable', places=current, errors=[], added=[], removed=[], changed=[], lost=[])
    if not isinstance(reply, dict):
        return result
    if reply.get('feed') != FEED:
        # Старый скрипт на незнакомый параметр отвечает обычной сводкой отметок.
        return dict(result, status='old_script' if reply.get('ok') is True else 'unavailable')
    if reply.get('ok') is not True:
        return result
    if reply.get('problem') in ('no_sheet', 'bad_headers'):
        return dict(result, status=reply['problem'])
    rows, refused = reply.get('mayors'), reply.get('errors')
    if not (isinstance(rows, list) and isinstance(refused, list)
            and all(isinstance(item, dict) and type(item.get('row')) is int for item in rows + refused)):
        return result
    previous = {city_key(e['place'], e['country']): e for e in current}
    names = {key[0] for key in previous} | {key[0] for key in load_cities(CITIES)}
    fresh, errors = {}, []

    def fail(row, problem, city):
        errors.append(dict(row=row, problem=problem, **({'place': city} if city else {})))

    for item in refused:
        problem = item.get('problem') if item.get('problem') in PROBLEMS else 'city'
        # Если страна не распознана, колонки могли съехать: называется только уже известный город.
        city = safe_name(item.get('city'))
        fail(item['row'], problem, city if problem != 'country' or ' '.join(words(city)) in names else '')
    for item in rows:
        entry, problem = entry_of(item, countries)
        if problem:
            city = safe_name(item.get('city'))
            fail(item['row'], problem, city if problem == 'km' or ' '.join(words(city)) in names else '')
            continue
        key = city_key(entry['place'], entry['country'])
        if key in fresh:
            fail(item['row'], 'duplicate', entry['place'])
        else:
            fresh[key] = entry
    errors.sort(key=lambda error: error['row'])
    for error in errors:
        if 'place' in error and error['problem'] != 'duplicate':
            name = ' '.join(words(error['place']))
            matches = [key for key in previous if key[0] == name]
            if len(matches) == 1:
                fresh.setdefault(matches[0], previous[matches[0]])
    result['errors'] = errors
    lost = [entry['place'] for key, entry in previous.items() if key not in fresh]
    if not fresh:
        return dict(result, status='empty')
    if len(lost) > MAX_LOST * len(previous):
        return dict(result, status='shrunk', lost=lost)
    # Порядок прежний, новые — в конце: перестановка строк в таблице не меняет файл.
    places = [fresh[key] for key in previous if key in fresh]
    places += [entry for key, entry in fresh.items() if key not in previous]
    added = [entry['place'] for key, entry in fresh.items() if key not in previous]
    changed = [(entry['place'], previous[key].get('km'), entry.get('km'))
               for key, entry in fresh.items() if key in previous and previous[key] != entry]
    status = 'applied' if added or lost or changed else 'unchanged'
    return dict(result, status=status, places=places, added=added, removed=lost, changed=changed)


def list_text(places):
    rows = ',\n'.join(' ' + json.dumps(entry, ensure_ascii=False) for entry in places)
    return '{"places": [\n' + rows + '\n]}\n'


def current_places():
    places = json.loads(LIST.read_text(encoding='utf-8-sig'))['places']
    return [{k: entry[k] for k in ('place', 'country', 'km') if k in entry} for entry in places]


def write_list(places, countries):
    """Заменяет файл только тем, что принимает сборка сайта."""
    with tempfile.TemporaryDirectory() as directory:
        draft = Path(directory) / 'mayors.json'
        draft.write_text(list_text(places), encoding='utf-8')
        load_mayors(draft, countries, CITIES)
        LIST.write_text(draft.read_text(encoding='utf-8'), encoding='utf-8')


def km_text(km):
    return 'без км' if km is None else f'{km:g} км'.replace('.', ',')


def change_lines(result):
    lines = []
    if result['added']:
        lines.append('- Добавлены: ' + ', '.join(result['added']))
    if result['removed']:
        lines.append('- Убраны: ' + ', '.join(result['removed']))
    lines += [f'- {place}: {km_text(old)} → {km_text(new)}' for place, old, new in result['changed']]
    return lines


def row_line(error):
    place = f', {error["place"]}' if 'place' in error else ''
    return f'- строка {error["row"]}{place}: {PROBLEMS[error["problem"]]}'


def report(result):
    """Сводка запуска: только то, что уже можно показать публично."""
    status = {'applied': 'список обновляется', 'unchanged': 'изменений нет', 'unavailable': 'таблица не ответила',
              'old_script': 'скрипт таблицы ещё не обновлён', 'no_sheet': 'листа «Мэрство» ещё нет',
              'bad_headers': 'заголовки листа изменены', 'empty': 'список в таблице пуст',
              'shrunk': 'пропало слишком много городов'}[result['status']]
    lines = ['## Мэрство', '', f'Таблица: {status}.', *change_lines(result), *map(row_line, result['errors'])]
    if result['status'] in ('applied', 'unchanged'):
        cities = load_cities(CITIES)
        bare = [e['place'] for e in result['places'] if city_key(e['place'], e['country']) not in cities
                and e['place'] in result['added']]
        if bare:
            lines += ['', 'Новые города без координат (точное совпадение есть, «мэр рядом» — нет; крупному '
                          'городу допишите координаты в work/mayor_cities.json): ' + ', '.join(bare)]
    return '\n'.join(lines) + '\n'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def signal(part, title, key, lines):
    marker = f'<!-- mayors:{part}:{key} -->'
    return dict(part=part, title=title, marker=marker, body='\n'.join([marker, '', *lines]) + '\n')


def sheet_signals(result, state):
    """Что сообщить о таблице и что запомнить, чтобы не повторяться."""
    status, signals = result['status'], []
    if status in ('unavailable', 'old_script', 'no_sheet'):
        return signals
    keys = [f'{" ".join(words(e.get("place", ""))) or e["row"]}:{e["problem"]}' for e in result['errors']]
    new = [(key, error) for key, error in zip(keys, result['errors']) if key not in state.get('rows', [])]
    if new:
        signals.append(signal('rows', 'Мэрство: ошибки в строках листа', digest([key for key, _ in new]), [
            'Эти строки листа «Мэрство» не прочитаны; остальные применяются, у названных городов на '
            'сайте остаётся прежнее значение.', '', *[row_line(error) for _, error in new], '',
            'Исправьте строки в таблице: следующий прогон прочитает их сам. После этого задачу можно закрыть.']))
    if status != 'bad_headers':
        state['rows'] = keys
    problem = None
    if status == 'bad_headers':
        problem = 'bad_headers'
        lines = ['Заголовки первой строки листа «Мэрство» изменены, список на сайте остаётся прежним.',
                 '', 'Верните заголовки по team/MAYORS.md. После этого задачу можно закрыть.']
    elif status == 'shrunk':
        problem = 'shrunk:' + digest(sorted(result['lost']))
        lines = [f'В таблице нет {len(result["lost"])} городов из тех, что сейчас на сайте: это больше 20%, '
                 'поэтому список на сайте остаётся прежним.', '', ', '.join(result['lost']), '',
                 'Если это случайность — верните строки в таблицу. Если так и задумано — убирайте города '
                 'частями, не больше пятой части за раз (team/MAYORS.md).']
    if problem and problem != state.get('sheet'):
        title = ('Мэрство: изменены заголовки листа' if problem == 'bad_headers'
                 else 'Мэрство: список не обновлён, пропало слишком много городов')
        signals.append(signal('sheet', title, problem, lines))
    if status != 'empty':
        state['sheet'] = problem
    return signals


def page_images(fetch=download):
    """[{url, sha256}] картинок списка мэров: после заголовка карты и без самой карты."""
    text = fetch(PAGE, 3_000_000).decode('utf-8', 'replace')
    start = text.find(MAP_HEADING)
    urls = [urljoin(PAGE, src) for src in IMAGE.findall(text[start:])][1:] if start >= 0 else []
    if not 0 < len(urls) <= 20:
        raise ValueError('Картинки списка мэров на странице не найдены')
    images = []
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.hostname != PAGE_HOST:
            raise ValueError('Картинка списка лежит на чужом сайте')
        images.append(dict(url=url, sha256=hashlib.sha256(fetch(url, 15_000_000)).hexdigest()))
    return images


def check_page(state, now, fetch=download):
    """Раз в неделю; неудача повторяется в следующем прогоне."""
    page = dict(state.get('page') or {})
    checked = page.get('checked_at')
    if checked and now - datetime.fromisoformat(checked) < PAGE_EVERY and not page.get('failing_since'):
        return []
    try:
        images = page_images(fetch)
    except Exception as error:
        print(f'Страница мэров не прочитана: {type(error).__name__}.')
        page.setdefault('failing_since', now.isoformat())
        state['page'] = page
        if now - datetime.fromisoformat(page['failing_since']) <= PAGE_PATIENCE or page.get('reported'):
            return []
        page['reported'] = True
        return [signal('page', 'Мэрство: страница списка мэров не читается больше трёх недель',
                       'unread:' + page['failing_since'][:10], [
                           'Сборщик не может прочитать картинки списка мэров: страница недоступна или на ней '
                           'изменилась вёрстка.', '', PAGE])]
    before = page.get('images')
    state['page'] = dict(images=images, checked_at=now.isoformat())
    if not before or before == images:
        return []
    return [signal('page', 'Список мэров на сайте Силы обновился, нужно прочитать картинки',
                   digest([before, images]), [
                       'Картинки списка мэров на странице изменились. Прочитать их и внести изменения в лист '
                       '«Мэрство».', '', PAGE])]


def post(repo, item, runner=None):
    """Одна задача на событие: открытую с тем же признаком не повторяет."""
    runner = runner or subprocess.run
    result = runner(['gh', 'api', '--method', 'GET', '--paginate', '--slurp',
                     f'repos/{repo}/issues?state=open&per_page=100'],
                    capture_output=True, encoding='utf-8', check=True, timeout=60)
    for page in json.loads(result.stdout):
        for issue in page:
            if ((issue.get('user') or {}).get('login') == BOT and 'pull_request' not in issue
                    and item['marker'] in (issue.get('body') or '')):
                return
    runner(['gh', 'api', '--method', 'POST', f'repos/{repo}/issues', '--input', '-'],
           input=json.dumps({'title': item['title'], 'body': item['body']}, ensure_ascii=False),
           capture_output=True, encoding='utf-8', check=True, timeout=60)


def run(state, now, publish_signal, fetch=download):
    """Обе части; сбой одной не мешает другой. Возвращает новое состояние и результат таблицы."""
    before = {'version': 1, **deepcopy(state or {})}
    state = deepcopy(before)
    signals, result = [], None
    try:
        countries = known_countries()
        current = current_places()
        try:
            reply = read_feed(fetch)
        except (OSError, ValueError) as error:
            print(f'Таблица мэров не прочитана: {type(error).__name__}.')
            reply = None
        result = apply_feed(reply, current, countries)
        if result['status'] == 'applied':
            write_list(result['places'], countries)
        signals += sheet_signals(result, state)
    except Exception as error:
        print(f'::warning::Список мэров не обновлён: {type(error).__name__}.')
        result = None
    try:
        signals += check_page(state, now, fetch)
    except Exception as error:
        print(f'::warning::Проверка картинок мэров не выполнена: {type(error).__name__}.')
    for item in signals:
        try:
            publish_signal(item)
            print('Сигнал: ' + item['title'])
        except Exception as error:
            # Не запоминаем: следующий прогон сообщит ещё раз.
            print(f'::warning::Сигнал о мэрстве не создан: {type(error).__name__}.')
            part = item['part']
            if part in before:
                state[part] = before[part]
            else:
                state.pop(part, None)
    return state, result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--state', type=Path, default=Path('.pilot/mayors-previous-state.json'))
    parser.add_argument('--directory', type=Path, default=Path('.pilot'))
    args = parser.parse_args(argv)
    saved = json.loads(args.state.read_text(encoding='utf-8')) if args.state.exists() else None
    state, result = run(saved, datetime.now(timezone.utc), lambda item: post(args.repo, item))
    args.directory.mkdir(parents=True, exist_ok=True)
    (args.directory / 'mayors-state.json').write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    text = report(result) if result else '## Мэрство\n\nСписок не обработан, подробности в журнале.\n'
    (args.directory / 'mayors-result.json').write_text(json.dumps(dict(
        status=result and result['status'], changes=change_lines(result) if result else []),
        ensure_ascii=False) + '\n', encoding='utf-8')
    (args.directory / 'mayors.md').write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
