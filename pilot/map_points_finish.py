"""Слить PR сценария «Ориентиры на карте» после обязательных проверок (21.12.2026).

Сценарий `map-points.yml` открывает PR только с `work/map_locations.json`. Этот модуль
запускается из `auto-apply.yml` после проверок и сливает такой PR, только если:
- автор — приложение календаря, ветка `pilot/map-points-<sha256>`, PR не черновик;
- все четыре обязательные проверки зелёные, голова PR не менялась;
- PR меняет один файл и только добавляет точки: прежние записи те же, у `main` файл
  с момента ответвления не менялся;
- каждая новая точка — `precision: area`, `auto: true`, ссылка на объект OpenStreetMap,
  для российского старта без точки и внутри его региона;
- объект OSM по ссылке перечитан заново и годится как ориентир по правилам поиска
  (`pilot/map_points.py`: тип объекта, его имя и контекст места, без центров районов).
Иначе PR остаётся открытым для владельца. Выключатель `AUTO_APPLY=off` действует и здесь.
"""
import argparse
import json
import math
import os
import re

from pilot.auto_apply_live import PR_FIELDS, command, git, green, view
from pilot.map_points import in_region, load_regions, lookup, missing, recheck, rows

FILE = 'work/map_locations.json'
BRANCH = re.compile(r'pilot/map-points-[0-9a-f]{64}')
OSM = re.compile(r'https://www\.openstreetmap\.org/(?:node|way|relation)/[1-9]\d*')


def points_pr(pr, slug, branch=None):
    return (bool(re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug or ''))
            and pr['state'] == 'OPEN' and not pr['isDraft'] and not pr['isCrossRepository']
            and pr['baseRefName'] == 'main' and pr['author'].get('is_bot') is True
            and pr['author']['login'] in {slug + '[bot]', 'app/' + slug}
            and BRANCH.fullmatch(pr['headRefName']) is not None
            and (branch is None or pr['headRefName'] == branch))


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def refusal(before, after, races_text, regions):
    """Почему PR нельзя слить сам; None — можно."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return 'Файл точек не словарь'
    if any(after.get(key) != value for key, value in before.items()):
        return 'PR меняет или удаляет прежние точки'
    added = {key: value for key, value in after.items() if key not in before}
    if not added:
        return 'PR не добавляет точек'
    waiting = {rid: code for rid, _, code in missing(races_text, before, regions)}
    for key, point in added.items():
        if key not in waiting:
            return f'№{key}: старт не ждёт точки'
        if not isinstance(point, dict) or set(point) != {'lat', 'lon', 'precision', 'auto', 'source'}:
            return f'№{key}: неожиданные поля точки'
        if point['precision'] != 'area' or point['auto'] is not True:
            return f'№{key}: точка не помечена как автоматический ориентир'
        if not isinstance(point['source'], str) or not OSM.fullmatch(point['source']):
            return f'№{key}: нет ссылки на объект OpenStreetMap'
        if not (number(point['lat']) and number(point['lon']) and -90 <= point['lat'] <= 90
                and -180 <= point['lon'] <= 180):
            return f'№{key}: неверные координаты'
        if not in_region(point['lon'], point['lat'], waiting[key], regions):
            return f'№{key}: точка вне региона старта'
    return None


def osm_refusal(before, after, races_text, regions, fetch=None):
    """Перечитать объекты OSM новых точек; None — все подтверждены."""
    added = {key: value for key, value in after.items() if key not in before}
    places = {r[0]: (r[9], r[3]) for r in rows(races_text)}
    try:
        objects = lookup([point['source'] for point in added.values()], fetch)
    except (OSError, ValueError) as error:
        return f'не удалось перепроверить объекты OSM ({str(error)[:120]})'
    for key, point in added.items():
        place, code = places[key]
        if why := recheck(place, code, point, objects.get(point['source']), regions):
            return f'№{key}: {why}'
    return None


def show(ref, path):
    return git('show', f'{ref}:{path}')


def finish(repo, slug, enabled, regions=None, fetch=None):
    if enabled != 'on':
        print('AUTO_APPLY выключен; ориентиры ждут владельца.')
        return
    prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--base', 'main',
                             '--limit', '100', '--json', PR_FIELDS))
    for initial in prs:
        if not points_pr(initial, slug):
            continue
        pr = view(repo, initial['number'])
        if not points_pr(pr, slug, initial['headRefName']) or not green(pr):
            print(f"Ориентиры ждут обязательных проверок: {pr['url']}")
            continue
        main = git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]
        head = pr['headRefOid']
        git('fetch', '--no-tags', 'origin', main, head)
        fork = git('merge-base', main, head)
        files = git('diff', '--name-only', fork, head).splitlines()
        if files != [FILE]:
            print(f"Ориентиры: PR меняет не только {FILE}; ждёт владельца: {pr['url']}")
            continue
        if show(main, FILE) != show(fork, FILE):
            print(f"Ориентиры: файл точек в main уже изменился; ждёт владельца: {pr['url']}")
            continue
        try:
            before, after = json.loads(show(fork, FILE)), json.loads(show(head, FILE))
        except ValueError:
            print(f"Ориентиры: файл точек не читается; ждёт владельца: {pr['url']}")
            continue
        regions = regions if regions is not None else load_regions()
        races_text = show(main, 'work/races.txt').removeprefix('\ufeff')
        why = refusal(before, after, races_text, regions) or osm_refusal(before, after, races_text, regions, fetch)
        if why:
            print(f"Ориентиры: {why}; ждёт владельца: {pr['url']}")
            continue
        latest = view(repo, pr['number'])
        if not points_pr(latest, slug, pr['headRefName']) or not green(latest) or latest['headRefOid'] != head:
            print(f"Ориентиры: PR изменился во время проверки: {pr['url']}")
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
            print(f"Ориентиры: условия изменились, PR остался открытым: {pr['url']}")
        else:
            print(f"Ориентиры: {completed['state']} — {pr['url']} (точек: {len(after) - len(before)})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    finish(os.environ['GITHUB_REPOSITORY'], os.environ.get('APP_SLUG', ''), os.environ.get('AUTO_APPLY', ''))


if __name__ == '__main__':
    main()
