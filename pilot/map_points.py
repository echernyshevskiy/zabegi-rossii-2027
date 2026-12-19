"""Ориентиры на карте для стартов без точки: поиск места в OpenStreetMap и сверка с регионом.

Решение владельца 14.12.2026: новые старты не должны оставаться без точки. Для каждого
российского старта без координат (ни в `races.txt`, ни в `work/map_locations.json`) берётся
колонка места, по ней ищется объект в OpenStreetMap (Nominatim, не чаще раза в секунду,
не больше `LIMIT` запросов за прогон). Результат принимается, только если его название
содержит все компоненты поискового запроса и он лежит в регионе старта по границам Natural
Earth или не дальше `TOLERANCE_KM` от его границы (контуры упрощены).
Найденное пишется как `precision: area` («Ориентир») со ссылкой на объект OSM и `auto: true`.
Зарубежные старты пропускаются: их точка задаётся в профиле вручную.
"""
import argparse
import csv
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

WORK = Path('work')
SEARCH = 'https://nominatim.openstreetmap.org/search?'
USER_AGENT = 'zabegi-calendar-map-points/1.0'
LIMIT = 60
TOLERANCE_KM = 30
# Федеральная территория отделена от края позже, чем нарисованы контуры Natural Earth.
REGION_ALIASES = {'SIR': 'KDA'}


def rows(text):
    return [r for r in csv.reader(text.splitlines(), delimiter='|', quoting=csv.QUOTE_NONE)
            if r and r[0].isdigit()]


def missing(races_text, locations, regions):
    """Российские старты без точки: (id, место, код региона)."""
    return [(r[0], r[9], r[3]) for r in rows(races_text)
            if r[0] not in locations and not (r[4] or r[5]) and REGION_ALIASES.get(r[3], r[3]) in regions]


def queries(place, region_name=''):
    """От самого точного к грубому: «парк, район, город» → «район, город» → «город».

    Отдельные части места без контекста не ищутся.
    """
    parts = [re.sub(r'^Федеральная территория\s+', '', p.strip()) for p in re.split(r',|—|–', place)
             if p.strip() and 'уточня' not in p.casefold()]
    if not parts:
        return []
    city, specific = parts[0], parts[1:]
    result = [', '.join([*reversed(specific[:i]), city]) for i in range(len(specific), 0, -1)]
    result.append(city)
    if region_name and region_name.casefold() not in {part.casefold() for part in parts}:
        result.append(f'{city}, {region_name}')
    return list(dict.fromkeys(result))


def matches_query(query, hit):
    """Reject partial Nominatim matches that only happen to lie inside the race region."""
    display_name = hit.get('display_name')
    if not isinstance(display_name, str):
        return False
    expected = set(re.findall(r'[^\W_]+', query.casefold(), flags=re.UNICODE))
    actual = set(re.findall(r'[^\W_]+', display_name.casefold(), flags=re.UNICODE))
    return bool(expected) and expected <= actual


def search(query, fetch=None):
    url = SEARCH + urlencode({'q': query, 'format': 'jsonv2', 'countrycodes': 'ru', 'limit': 3,
                              'accept-language': 'ru'})
    if fetch:
        return fetch(url)
    time.sleep(1.1)  # правило Nominatim: не больше одного запроса в секунду
    request = Request(url, headers={'User-Agent': USER_AGENT})
    for attempt in (1, 2):
        try:
            with urlopen(request, timeout=40) as response:
                return json.loads(response.read(1_000_000))
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5)


def load_regions(path=WORK / 'natural-earth-admin1.geojson'):
    """Кольца регионов России по коду календаря (как в сборке)."""
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    regions = {}
    for feature in raw['features']:
        p = feature['properties']
        code = p.get('iso_3166_2') or ''
        if p.get('adm0_a3') != 'RUS' or not code.startswith('RU-'):
            continue
        code = 'YAN' if code[3:] == 'X01~' else code[3:]
        geometry = feature['geometry']
        polygons = geometry['coordinates'] if geometry['type'] == 'MultiPolygon' else [geometry['coordinates']]
        regions.setdefault(code, []).extend(polygon[0] for polygon in polygons)
        NAMES.setdefault(code, p.get('name_ru') or '')
    return regions


NAMES = {}


def inside(lon, lat, ring):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][:2]
        xj, yj = ring[j][:2]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def distance_km(lon, lat, ring):
    """Расстояние до ближайшей вершины контура (контуры плотные, точности хватает)."""
    k = math.cos(math.radians(lat))
    return min(math.hypot((x - lon) * k, y - lat) for x, y, *_ in ring) * 111.2


def in_region(lon, lat, code, regions):
    rings = regions.get(REGION_ALIASES.get(code, code), [])
    return any(inside(lon, lat, ring) for ring in rings) or any(
        distance_km(lon, lat, ring) <= TOLERANCE_KM for ring in rings)


def locate(place, code, regions, fetch=None, budget=None):
    """Первая найденная точка в регионе старта или None. budget — список с остатком запросов."""
    for query in queries(place, NAMES.get(REGION_ALIASES.get(code, code), '')):
        if budget is not None:
            if budget[0] <= 0:
                return None
            budget[0] -= 1
        for hit in search(query, fetch) or []:
            if not matches_query(query, hit):
                continue
            lat, lon = round(float(hit['lat']), 6), round(float(hit['lon']), 6)
            if hit.get('osm_type') in ('node', 'way', 'relation') and str(hit.get('osm_id', '')).isdigit() \
                    and in_region(lon, lat, code, regions):
                return dict(lat=lat, lon=lon, precision='area', auto=True,
                            source=f"https://www.openstreetmap.org/{hit['osm_type']}/{hit['osm_id']}")
    return None


def update(races_text, locations, regions, fetch=None, limit=LIMIT):
    """Добавляет найденные точки в копию locations; возвращает (новый словарь, отчёт)."""
    result, report, budget = dict(locations), [], [limit]
    for rid, place, code in missing(races_text, locations, regions):
        if budget[0] <= 0:
            report.append(dict(id=rid, place=place, status='deferred'))
            continue
        try:
            point = locate(place, code, regions, fetch, budget)
        except (OSError, ValueError, KeyError) as error:
            report.append(dict(id=rid, place=place, status='error', error=str(error)[:200]))
            continue
        if point:
            result[rid] = point
        report.append(dict(id=rid, place=place, status='found' if point else 'not_found',
                           **({'source': point['source']} if point else {})))
    ordered = dict(sorted(result.items(), key=lambda item: int(item[0])))
    return ordered, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Записать найденные точки в work/map_locations.json')
    parser.add_argument('--limit', type=int, default=LIMIT)
    args = parser.parse_args()
    path = WORK / 'map_locations.json'
    locations = json.loads(path.read_text(encoding='utf-8'))
    updated, report = update((WORK / 'races.txt').read_text(encoding='utf-8-sig'), locations, load_regions(),
                             limit=args.limit)
    labels = {'found': 'точка найдена', 'not_found': 'не найдено в регионе', 'error': 'ошибка поиска',
              'deferred': 'в следующем прогоне'}
    print('## Ориентиры на карте\n')
    print(f'Стартов без точки: {len(report)}; найдено: {sum(r["status"] == "found" for r in report)}.\n')
    for row in report:
        print(f"- №{row['id']} · {row['place']} — {labels[row['status']]}" +
              (f" ([OSM]({row['source']}))" if row.get('source') else ''))
    if args.apply and updated != locations:
        path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
