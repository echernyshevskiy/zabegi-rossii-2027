"""PR со списком мэров: открыть после чтения таблицы и слить после обязательных проверок.

`publish` запускается заданием `mayors` в `source-pilot.yml`, `finish` — из `auto-apply.yml`,
тем же путём, что и ориентиры на карте. Сам сливается только PR приложения календаря из ветки
`pilot/mayors-<sha256>`, который меняет один файл `work/mayors.json`; в записях только город,
страна и километры, и пропало не больше 20% городов. PR ждёт, пока не слито автообновление
каталога: оно требует прежней main. Выключатель `AUTO_APPLY=off` действует и здесь.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from pilot.auto_apply_live import PR_FIELDS, command, git, green, view
from pilot.mayors_sync import MAX_LOST, entry_of, known_countries
from work.mayor_data import city_key

FILE = 'work/mayors.json'
BRANCH = re.compile(r'pilot/mayors-[0-9a-f]{64}')
TITLE = 'Мэрство: список из таблицы'


def mayors_pr(pr, slug, branch=None):
    return (bool(re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug or ''))
            and pr['state'] == 'OPEN' and not pr['isDraft'] and not pr['isCrossRepository']
            and pr['baseRefName'] == 'main' and pr['author'].get('is_bot') is True
            and pr['author']['login'] in {slug + '[bot]', 'app/' + slug}
            and BRANCH.fullmatch(pr['headRefName']) is not None
            and (branch is None or pr['headRefName'] == branch))


def open_prs(repo, slug):
    prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--base', 'main',
                             '--limit', '100', '--json', PR_FIELDS))
    return [pr for pr in prs if mayors_pr(pr, slug)]


def main_head():
    return git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]


def refusal(before, after, countries):
    """Почему PR нельзя слить сам; None — можно."""
    places = [data.get('places') if isinstance(data, dict) else None for data in (before, after)]
    if not all(isinstance(rows, list) and rows for rows in places) or set(after) != {'places'}:
        return 'список пуст или неизвестного вида'
    keys = []
    for entry in places[1]:
        if not isinstance(entry, dict) or not set(entry) <= {'place', 'country', 'km'}:
            return 'в записи есть посторонние поля'
        row = dict(city=entry.get('place'), country=entry.get('country'), km=entry.get('km'))
        if entry_of(row, countries)[1] or ('km' in entry and entry['km'] is None):
            return 'неверная запись города'
        keys.append(city_key(entry['place'], entry['country']))
    if len(set(keys)) != len(keys):
        return 'город повторяется'
    previous = {city_key(e['place'], e['country']) for e in places[0]}
    if len(previous - set(keys)) > MAX_LOST * len(previous):
        return 'пропало больше 20% городов'
    return None


def close(repo, pr, comment):
    command('gh', 'pr', 'close', str(pr['number']), '--repo', repo, '--delete-branch', '--comment', comment)


def publish(repo, slug, directory):
    result = json.loads((directory / 'mayors-result.json').read_text(encoding='utf-8'))
    changed = bool(git('status', '--porcelain', '--', FILE))
    if not changed:
        # Таблицу вернули к тому, что уже на сайте: прежнее предложение больше не нужно.
        if result['status'] == 'unchanged':
            for pr in open_prs(repo, slug):
                close(repo, pr, 'Таблица снова совпадает с сайтом.')
        return
    main = main_head()
    if git('rev-parse', 'HEAD') != main:
        print('Main обновилась; список мэров предложит следующий прогон.')
        return
    content = Path(FILE).read_text(encoding='utf-8')
    pending = open_prs(repo, slug)
    for pr in pending:
        git('fetch', '--no-tags', 'origin', pr['headRefOid'])
        if json.loads(git('show', f"{pr['headRefOid']}:{FILE}")) == json.loads(content):
            print(f"Этот список уже ждёт проверок: {pr['url']}")
            return
    branch = 'pilot/mayors-' + hashlib.sha256((main + content).encode()).hexdigest()
    if json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', branch, '--state', 'all',
                          '--json', 'url')):
        print('PR с этим списком от этой main уже был; следующий прогон начнёт заново.')
        return
    # Ветка без PR остаётся после сбоя при его создании: в ней уже тот же список от той же main.
    if not git('ls-remote', '--heads', 'origin', 'refs/heads/' + branch):
        subprocess.run(['git', 'add', '--', FILE], check=True)
        subprocess.run(['git', 'commit', '-m', TITLE], check=True)
        subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/' + branch], check=True)
    body = '\n'.join([
        'Список мэров прочитан из листа «Мэрство»: только города, страны и километры.', '',
        *result['changes'], '',
        'Меняется только `work/mayors.json`. PR сольётся сам после обязательных проверок, если '
        '`AUTO_APPLY` включён.', ''])
    body_file = directory / 'mayors-pr.md'
    body_file.write_text(body[:60_000], encoding='utf-8')
    url = command('gh', 'pr', 'create', '--repo', repo, '--base', 'main', '--head', branch,
                  '--title', TITLE, '--body-file', str(body_file))
    print(f'Создан PR со списком мэров: {url}')
    for pr in pending:
        close(repo, pr, f'Заменён более новым списком: {url}')


def catalog_waiting(repo, state, main):
    """Автообновление каталога от этой main ещё не слито: ему нельзя сдвигать базу."""
    key = (state or {}).get('current')
    plan = (state or {}).get('proposals', {}).get(key) if key else None
    if not plan or plan.get('outcome') or plan.get('base_sha') != main:
        return False
    return bool(json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', 'pilot/auto-' + key,
                                   '--state', 'open', '--json', 'number')))


def finish(repo, slug, enabled, state=None, countries=None):
    if enabled != 'on':
        print('AUTO_APPLY выключен; список мэров ждёт владельца.')
        return
    for initial in open_prs(repo, slug):
        pr = view(repo, initial['number'])
        if not mayors_pr(pr, slug, initial['headRefName']) or not green(pr):
            print(f"Мэрство ждёт обязательных проверок: {pr['url']}")
            continue
        main = main_head()
        if catalog_waiting(repo, state, main):
            print(f"Мэрство ждёт, пока сольётся автообновление каталога: {pr['url']}")
            continue
        head = pr['headRefOid']
        git('fetch', '--no-tags', 'origin', main, head)
        fork = git('merge-base', main, head)
        if git('diff', '--name-only', '--no-renames', fork, head).splitlines() != [FILE]:
            print(f"Мэрство: PR меняет не только {FILE}; ждёт владельца: {pr['url']}")
            continue
        if git('show', f'{main}:{FILE}') != git('show', f'{fork}:{FILE}'):
            print(f"Мэрство: список в main уже изменился; предложит следующий прогон: {pr['url']}")
            continue
        try:
            before, after = (json.loads(git('show', f'{ref}:{FILE}').removeprefix('\ufeff'))
                             for ref in (fork, head))
        except ValueError:
            print(f"Мэрство: список не читается; ждёт владельца: {pr['url']}")
            continue
        if why := refusal(before, after, countries or known_countries()):
            print(f"Мэрство: {why}; ждёт владельца: {pr['url']}")
            continue
        latest = view(repo, pr['number'])
        if not mayors_pr(latest, slug, pr['headRefName']) or not green(latest) or latest['headRefOid'] != head:
            print(f"Мэрство: PR изменился во время проверки: {pr['url']}")
            continue
        command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--auto', '--squash',
                '--match-head-commit', head)
        try:
            completed = view(repo, pr['number'])
        except Exception:
            command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
            raise
        if completed['state'] == 'OPEN':
            if completed.get('autoMergeRequest'):
                command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
            print(f"Мэрство: условия изменились, PR остался открытым: {pr['url']}")
        else:
            print(f"Мэрство: {completed['state']} — {pr['url']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['publish', 'finish'])
    parser.add_argument('--directory', type=Path, default=Path('.pilot'))
    args = parser.parse_args()
    repo, slug = os.environ['GITHUB_REPOSITORY'], os.environ.get('APP_SLUG', '')
    if args.mode == 'publish':
        publish(repo, slug, args.directory)
    else:
        saved = args.directory / 'auto-state.json'
        finish(repo, slug, os.environ.get('AUTO_APPLY', ''),
               json.loads(saved.read_text(encoding='utf-8')) if saved.exists() else None)


if __name__ == '__main__':
    main()
