"""Проверка опубликованного сайта после выкладки.

Сайт считается исправным, если:
- главная отдаёт ровно ту страницу, что собрала публикация (сверка по SHA-256) — значит выкладка дошла и не застряла в кэше;
- все файлы оформления, кода и данных, на которые ссылаются страницы, открываются, включая
  контуры стран мира, которые код карты подключает при отдалении, и файл подробностей карточек;
- в опубликованных файлах нет имён частных лиц (организаторов-физлиц);
- в настоящем браузере отрисовывается список предстоящих и текущих стартов.

Запуск: python work/check_live_site.py https://…/ --index-sha … --races 196
Без хеша проверяется текущее содержимое сайта (удобно вручную).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'work'))
from organizer_data import is_person, label  # noqa: E402

DATA_FILES = ('races.json', 'organizer-statistics.json', 'proposal-publications.json')
WORLD_FILE = re.compile(rb'assets/world\.[0-9a-f]+\.js')
MAP_FILE = re.compile(rb'assets/map\.[0-9a-f]+\.js')
DETAILS_FILE = re.compile(rb'assets/details\.[0-9a-f]+\.js')
ARCHIVE_FILE = re.compile(rb'assets/archive-\d{2}\.[0-9a-f]+\.json')
RACE_ITEM = re.compile(r'<(?:article|li|div)\b[^>]*\bclass="race(?:\s[^"]*)?"')


def fetch(url, attempts=3, pause=5):
    sep = '&' if '?' in url else '?'
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(f'{url}{sep}live-check={time.time_ns()}',
                                             headers={'User-Agent': 'zabegi-live-check', 'Cache-Control': 'no-cache'})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, response.read()
        except Exception as error:  # сеть или 404 — повторяем, потом сообщаем
            last = error
            time.sleep(pause * (attempt + 1))
    return getattr(last, 'code', None) or 0, b''


def private_surnames():
    """Фамилии частных лиц из исходных данных — их не должно быть на сайте."""
    names = set()
    for line in (ROOT / 'work/races.txt').read_text(encoding='utf-8-sig').splitlines():
        cols = line.split('|')
        if len(cols) > 10 and not line.startswith('#'):
            names.update(part.strip() for part in re.split(r'[;,]', cols[10]) if part.strip())
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    names.update(d['organizer'] for d in details.values() if isinstance(d.get('organizer'), str))
    registry = json.loads((ROOT / 'work/organizers.json').read_text(encoding='utf-8-sig'))
    names.update(registry.get('private_people', []))
    for org in registry.get('organizers', []):
        names.update(a for a in org.get('aliases', []) if isinstance(a, str))
    surnames = set()
    for name in names:
        if name in registry.get('private_people', []) or is_person(name):
            words = [w for w in label(name).split() if w != 'ИП']
            # «Фамилия Имя Отчество» — фамилия первая; «Имя Фамилия» — последняя.
            if words:
                surnames.add(words[0] if len(words) >= 3 else words[-1])
    return sorted(surnames)


def browser():
    for name in ('google-chrome', 'chromium', 'chromium-browser', 'chrome'):
        if path := shutil.which(name):
            return path
    for path in (os.environ.get('CHROME_PATH', ''), r'C:\Program Files\Google\Chrome\Application\chrome.exe'):
        if path and Path(path).exists():
            return path
    return None


def stop(process):
    """Завершить браузер вместе с дочерними процессами: иначе они держат файлы и шаг висит."""
    if os.name == 'posix':
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    process.wait(timeout=30)


def dump_dom(command, timeout):
    """Страница после отрисовки или None, если браузер завис."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        output = Path(folder) / 'dom.html'
        with output.open('wb') as target:
            process = subprocess.Popen([*command[:1], f'--user-data-dir={Path(folder) / "profile"}', *command[1:]],
                                       stdout=target, stderr=subprocess.DEVNULL, start_new_session=os.name == 'posix')
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                stop(process)
                return None
        return output.read_bytes().decode('utf-8', 'replace')


def rendered_races(url, attempts=3, timeout=90):
    chrome = browser()
    if not chrome:
        return None, 'браузер не найден'
    for _ in range(attempts):
        dom = dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=30000',
                        '--dump-dom', f'{url}?live-check={time.time_ns()}'], timeout)
        if dom is not None:
            break
    else:
        return 0, f'браузер завис {attempts} раза подряд'
    start = dom.find('id="races"')
    count = len(RACE_ITEM.findall(dom[start:])) if start >= 0 else 0
    if not count and not re.search(r'<div id="catalog-content" class="catalog-content">', dom):
        return 0, 'список не открылся'
    return count, ''


def partition(code, files, all_ids, now):
    """Validate that the two periods cover the same IDs as the API catalogue."""
    source = re.search(rb'const races=(\[.*?\]);\r?\n', code)
    manifest = re.search(rb'const archiveManifest=(\{.*?\});\r?\n', code)
    if not manifest:
        return None
    active = json.loads(source[1]) if source else []
    archived = {race['id'] for ref in json.loads(manifest[1])['months'].values()
                for race in json.loads(files[ref])}
    ids = {race['id'] for race in active}
    if ids & archived or ids | archived != all_ids:
        raise ValueError('наборы ID календаря и архива расходятся с races.json')
    offsets = dict((key.decode(), offset.decode())
                   for key, offset in re.findall(rb"(\w+):'([+-]\d{2}:\d{2})'", code))
    return sum(datetime.fromisoformat(race['end']+'T23:59:59.999'+(
        race.get('detail', {}).get('utcOffset') or offsets.get(race['region'], '+03:00'))) >= now for race in active)


def check(base, *, index_sha=None, races=None, wait=600, render=True):
    base = base.rstrip('/') + '/'
    problems, notes = [], []
    pages = {'': index_sha}
    bodies = {}
    deadline = time.time() + wait
    for page, expected in pages.items():
        while True:
            status, body = fetch(base + page)
            digest = hashlib.sha256(body).hexdigest()
            if status == 200 and (not expected or digest == expected):
                bodies[page] = body
                break
            if time.time() > deadline:
                problems.append(f'{base + page}: ответ {status}, '
                                + ('страница не совпадает с собранной (выкладка не дошла или застряла в кэше)'
                                   if status == 200 else 'страница не открылась'))
                break
            time.sleep(20)
    files = {}
    code = b''
    for page, body in bodies.items():
        html = body.decode('utf-8', 'replace')
        refs = sorted(set(re.findall(r'(?:src|href)="(assets/[^"#?]+)"', html)))
        if not any(r.endswith('.js') for r in refs) or not any(r.endswith('.css') for r in refs):
            problems.append(f'{base + page}: на странице нет ссылки на код или оформление')
        for ref in refs + list(DATA_FILES):
            status, content = fetch(base + page + ref)
            if status != 200 or not content:
                problems.append(f'{base + page + ref}: ответ {status}, файл пустой или не открылся')
            files[page + ref] = content
            if ref.endswith('.json') and content:
                try:
                    json.loads(content)
                except ValueError:
                    problems.append(f'{base + page + ref}: данные повреждены (не читаются как JSON)')
        # Контуры стран мира страница подключает из кода карты, а не ссылкой в HTML.
        code = b''.join(content or b'' for ref, content in files.items() if ref.endswith('.js'))
        worlds = sorted({match.decode() for match in WORLD_FILE.findall(code)})
        if any(ref.endswith('.js') for ref in refs) and len(worlds) != 1:
            problems.append(f'{base + page}: в коде карты не найден файл контуров мира')
        for ref in worlds:
            status, content = fetch(base + page + ref)
            if status != 200 or not content.startswith(b'zabegiWorld(['):
                problems.append(f'{base + page + ref}: ответ {status}, контуры мира не открылись или повреждены')
            files[page + ref] = content
        # Контуры регионов России и соседей страница тоже подключает из кода — после списка.
        maps = sorted({match.decode() for match in MAP_FILE.findall(code)})
        if any(ref.endswith('.js') for ref in refs) and len(maps) != 1:
            problems.append(f'{base + page}: в коде не найден файл контуров карты')
        for ref in maps:
            status, content = fetch(base + page + ref)
            if status != 200 or not content.startswith(b'zabegiMap({'):
                problems.append(f'{base + page + ref}: ответ {status}, контуры карты не открылись или повреждены')
            files[page + ref] = content
        # Описания и другие подробности карточек — тоже отдельный файл, его подключает код.
        extras = sorted({match.decode() for match in DETAILS_FILE.findall(code)})
        if any(ref.endswith('.js') for ref in refs) and len(extras) != 1:
            problems.append(f'{base + page}: в коде не найден файл подробностей карточек')
        for ref in extras:
            status, content = fetch(base + page + ref)
            if status != 200 or not content.startswith(b'zabegiDetails({') or not content.endswith(b'});\n'):
                problems.append(f'{base + page + ref}: ответ {status}, подробности карточек не открылись или повреждены')
            files[page + ref] = content
        for ref in sorted({match.decode() for match in ARCHIVE_FILE.findall(code)}):
            status, content = fetch(base + page + ref)
            files[page + ref] = content
            try:
                if status != 200 or not isinstance(json.loads(content), list):
                    raise ValueError()
            except ValueError:
                problems.append(f'{base + page + ref}: ответ {status}, архив забегов не открылся или повреждён')
        files[page or 'index.html'] = body
    live_races = None
    all_ids = set()
    if content := files.get('races.json'):
        try:
            catalogue = json.loads(content)['races']
            live_races = len(catalogue)
            all_ids = {race['id'] for race in catalogue}
        except (ValueError, KeyError, TypeError):
            pass
    if races is not None and live_races != races:
        problems.append(f'races.json: стартов {live_races}, а собрано {races}')
    leaks = sorted({f'{surname} — {name}' for surname in private_surnames()
                    for name, content in files.items() if surname.encode() in content})
    problems += [f'Имя частного лица на сайте: {leak}' for leak in leaks]
    expected_cards = races if races is not None else live_races
    try:
        if (current := partition(code, files, all_ids, datetime.now(timezone.utc))) is not None:
            expected_cards = current
    except (KeyError, TypeError, ValueError) as error:
        problems.append(f'{base}: не удалось проверить разделение календаря и архива ({error})')
    for page in bodies if render else ():
        count, why = rendered_races(base + page)
        if count is None:
            notes.append(f'{base + page}: отрисовка не проверена — {why}')
        elif why or (expected_cards is not None and count != expected_cards):
            problems.append(f'{base + page}: в браузере показано стартов {count}, ожидалось {expected_cards}' + (f' ({why})' if why else ''))
        else:
            notes.append(f'{base + page}: в браузере показано стартов {count}')
    return problems, notes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('url')
    parser.add_argument('--index-sha')
    parser.add_argument('--races', type=int)
    parser.add_argument('--wait', type=int, default=600, help='сколько секунд ждать, пока выкладка дойдёт')
    args = parser.parse_args()
    problems, notes = check(args.url, index_sha=args.index_sha, races=args.races, wait=args.wait)
    lines = ['## Проверка живого сайта', '']
    lines += [f'- {n}' for n in notes]
    lines += ['', '**Сайт в порядке.**'] if not problems else ['', '**Найдены проблемы:**'] + [f'- {p}' for p in problems]
    text = '\n'.join(lines) + '\n'
    print(text)
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(summary, 'a', encoding='utf-8') as handle:
            handle.write(text)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
