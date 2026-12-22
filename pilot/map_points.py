"""Ориентиры на карте для стартов без точки: поиск места в OpenStreetMap и сверка с регионом.

Решение владельца 14.12.2026: новые старты не должны оставаться без точки. Для каждого
российского старта без координат (ни в `races.txt`, ни в `work/map_locations.json`) берётся
колонка места, по ней ищется объект в OpenStreetMap (Nominatim, не чаще раза в секунду,
не больше `LIMIT` запросов за прогон). Результат принимается, только если объект годится как
ориентир (`acceptable`: тип, собственное имя, контекст места; 21.12.2026), он однозначен и лежит
в регионе старта по границам Natural Earth или не дальше `TOLERANCE_KM` от его границы
(контуры упрощены). Центр района ориентиром не бывает.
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
CRIMEA = Path(__file__).with_name('crimea_regions.json')
SEARCH = 'https://nominatim.openstreetmap.org/search?'
USER_AGENT = 'zabegi-calendar-map-points/1.0'
LIMIT = 60
TOLERANCE_KM = 30
# Федеральная территория отделена от края позже, чем нарисованы контуры Natural Earth.
REGION_ALIASES = {'SIR': 'KDA'}
# Крым и Севастополь (код календаря CR): в Natural Earth это не российские регионы, а в OSM адрес
# Крыма стоит под кодом страны ua. Для них ограничение страны в поиске снимается, а точка по-прежнему
# обязана лежать в контуре региона (`in_region`, контур — pilot/crimea_regions.json).
NO_COUNTRY_LIMIT = frozenset({'CR'})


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
    # Центр района — не ориентир старта (21.12.2026, Дигория): если в месте назван район,
    # ищутся только объекты внутри него, сам район — нет.
    if not is_district(city):
        result.append(city)
        if region_name and region_name.casefold() not in {part.casefold() for part in parts}:
            result.append(f'{city}, {region_name}')
    return list(dict.fromkeys(result))


def search(query, fetch=None, *, countries='ru'):
    params = {'q': query, 'format': 'jsonv2', 'limit': 3, 'accept-language': 'ru'}
    if countries:
        params['countrycodes'] = countries
    url = SEARCH + urlencode(params)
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
    regions.setdefault('CR', []).extend(json.loads(CRIMEA.read_text(encoding='utf-8'))['rings'])
    NAMES.setdefault('CR', 'Крым')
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


def words(text):
    return re.findall(r'[^\W_]+', (text or '').casefold().replace('ё', 'е'), flags=re.UNICODE)


# Родовые слова места: «село», «парк», «район» — не часть собственного имени объекта.
GENERIC = frozenset(words('село деревня поселок посёлок пгт рп хутор станица аул город г парк сквер площадь '
                          'остров мемориал нацпарк национальный природный заповедник озеро пруд гора '
                          'район городской муниципальный округ федеральная территория'))
# Что может быть ориентиром старта (21.12.2026): населённый пункт и его часть, парк, сквер, остров,
# мемориал, природный объект. Улицы, остановки, аэродромы, здания и районы — нет.
ALLOWED = {
    'place': {'city', 'town', 'village', 'hamlet', 'isolated_dwelling', 'suburb', 'quarter', 'neighbourhood',
              'square', 'island', 'islet'},
    'leisure': {'park', 'garden', 'nature_reserve'},
    'boundary': {'national_park', 'protected_area'},
    'natural': {'peak', 'water', 'wood', 'beach'},
    'water': {'pond', 'lake', 'reservoir'},
    'historic': {'memorial', 'monument'},
}
SETTLEMENT_BOUNDARY = {'city', 'county', 'state'}  # «городской округ Ярославль», Москва как субъект
AMBIGUOUS_KM = 5


def own_words(part):
    return [w for w in words(part) if w not in GENERIC]


def is_district(part):
    """«Муромский район», «Дмитровский муниципальный округ», но не «городской округ Тверь»."""
    found = set(words(part))
    return bool(found & {'район', 'муниципальный'}) or ('округ' in found and 'городской' not in found)


def acceptable(query, hit):
    """Объект годится как ориентир для запроса: допустимый тип, своё имя и контекст места."""
    first, *context = [p.strip() for p in query.split(',')]
    category, kind = hit.get('category'), hit.get('type')
    if category == 'boundary' and kind == 'administrative':
        # Граница города принимается, только если её имя — это и есть запрошенный город.
        if hit.get('addresstype') not in SETTLEMENT_BOUNDARY or context:
            return False
        if own_words(hit.get('name')) != own_words(first) or is_district(first):
            return False
    elif kind not in ALLOWED.get(category, ()):
        return False
    name = set(words(hit.get('name')))
    expected = own_words(first)
    if not expected or not set(expected) <= name:
        return False
    # Контекст («Муромский район», «Пушкин») узнаётся в адресе по началу слова: «Муромский» — «Муром».
    address = words(hit.get('display_name'))
    return all(any(a.startswith(w[:5]) for a in address) for part in context for w in own_words(part))


def matches_query(query, hit):
    """Reject partial Nominatim matches that only happen to lie inside the race region."""
    return acceptable(query, hit)


def candidates(query, hits, code, regions):
    """Допустимые объекты запроса внутри региона; граница города уступает самому городу."""
    found = []
    for hit in hits or []:
        try:
            lat, lon = round(float(hit['lat']), 6), round(float(hit['lon']), 6)
        except (KeyError, TypeError, ValueError):
            continue
        if (hit.get('osm_type') in ('node', 'way', 'relation') and str(hit.get('osm_id', '')).isdigit()
                and acceptable(query, hit) and in_region(lon, lat, code, regions)):
            found.append((hit, lat, lon))
    if any(h.get('category') != 'boundary' for h, _, _ in found):
        found = [item for item in found if item[0].get('category') != 'boundary']
    return found


def spread_km(found):
    return max((math.hypot((a[2] - b[2]) * math.cos(math.radians(a[1])), a[1] - b[1]) * 111.2
                for a in found for b in found), default=0)


def locate(place, code, regions, fetch=None, budget=None):
    """Первая найденная точка в регионе старта или None. budget — список с остатком запросов.

    Несколько подходящих объектов дальше `AMBIGUOUS_KM` друг от друга — неоднозначность: точку
    не ставим, старт ждёт ручной точки.
    """
    for query in queries(place, NAMES.get(REGION_ALIASES.get(code, code), '')):
        if budget is not None:
            if budget[0] <= 0:
                return None
            budget[0] -= 1
        found = candidates(query, search(query, fetch, countries=None if code in NO_COUNTRY_LIMIT else 'ru'), code, regions)
        if not found:
            continue
        if spread_km(found) > AMBIGUOUS_KM:
            return None
        hit, lat, lon = found[0]
        return dict(lat=lat, lon=lon, precision='area', auto=True,
                    source=f"https://www.openstreetmap.org/{hit['osm_type']}/{hit['osm_id']}")
    return None

LOOKUP = 'https://nominatim.openstreetmap.org/lookup?'


def lookup(sources, fetch=None):
    """Объекты OSM по ссылкам точек: {ссылка: ответ Nominatim}. Один запрос на 40 объектов."""
    ids = {}
    for source in sources:
        match = re.fullmatch(r'https://www\.openstreetmap\.org/(node|way|relation)/([1-9]\d*)', source or '')
        if not match:
            raise ValueError(f'Не ссылка на объект OSM: {source}')
        ids[match[1][0].upper() + match[2]] = source
    found, keys = {}, list(ids)
    for start in range(0, len(keys), 40):
        url = LOOKUP + urlencode({'osm_ids': ','.join(keys[start:start + 40]), 'format': 'jsonv2',
                                  'accept-language': 'ru'})
        if fetch:
            answer = fetch(url)
        else:
            time.sleep(1.1)
            with urlopen(Request(url, headers={'User-Agent': USER_AGENT}), timeout=40) as response:
                answer = json.loads(response.read(2_000_000))
        for hit in answer:
            key = str(hit.get('osm_type', ''))[:1].upper() + str(hit.get('osm_id', ''))
            if key in ids:
                found[ids[key]] = hit
    return found


def recheck(place, code, point, hit, regions):
    """Почему автоматическая точка не подтверждается своим объектом OSM; None — подтверждается."""
    if not hit:
        return 'объект OSM не найден'
    try:
        if abs(float(hit['lat']) - point['lat']) > 0.001 or abs(float(hit['lon']) - point['lon']) > 0.001:
            return 'координаты не совпадают с объектом OSM'
    except (KeyError, TypeError, ValueError):
        return 'у объекта OSM нет координат'
    region = NAMES.get(REGION_ALIASES.get(code, code), '')
    if not any(candidates(query, [hit], code, regions) for query in queries(place, region)):
        return f"объект OSM «{hit.get('name') or '?'}» не подходит как ориентир для «{place}»"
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
