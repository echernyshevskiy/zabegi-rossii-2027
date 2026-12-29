"""Мэрство Power of Running: список городов с мэром и сопоставление со стартами.

Данные — work/mayors.json (без ников, имён и дат пробежек: репозиторий публичный).
Запись: place, country (название страны как на сайте), km (набег мэра, может не быть).
Список сборщик берёт из листа «Мэрство» (pilot/mayors_sync.py), поэтому координаты городов
от 100 тыс. жителей лежат отдельно, в work/mayor_cities.json, и не теряются при обновлении:
по ним ищется «мэр рядом».
Правила сопоставления — DEVELOPMENT.md, «Мэрство».
"""
import json
import math
import re
from pathlib import Path

FIELDS = frozenset({'place', 'country', 'km', 'large', 'lat', 'lon'})
# Страны, которых нет в контурах карты, но где мэр есть.
EXTRA_COUNTRIES = frozenset({'Антарктида'})
# Города федерального значения: регион каталога и есть город, сайт приписывает его к месту старта.
FEDERAL_CITIES = {'MOS': 'Москва', 'SPE': 'Санкт-Петербург'}
TRAIL_KINDS = frozenset({'T', 'M', 'C'})
NEAR_KM = 35


def words(text):
    """Слова без учёта регистра и «ё»; дефис — часть слова («Вила-ду-Порту» — не «Порту»)."""
    return re.findall(r'[^\W\d_]+(?:-[^\W\d_]+)*', text.lower().replace('ё', 'е'))


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def city_key(place, country):
    return ' '.join(words(place)), country


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except ValueError as error:
        raise ValueError(f'{path.name}: не читается как JSON ({error})') from error


def load_cities(path):
    """Координаты крупных городов: {(название, страна): (широта, долгота)}."""
    path = Path(path)
    if not path.exists():
        return {}
    data = read_json(path)
    cities = data.get('cities') if isinstance(data, dict) else None
    if not isinstance(cities, list):
        raise ValueError(f'{path.name}: нужен список cities')
    found = {}
    for entry in cities:
        if not (isinstance(entry, dict) and set(entry) == {'place', 'country', 'lat', 'lon'}
                and isinstance(entry['place'], str) and words(entry['place']) and isinstance(entry['country'], str)
                and number(entry['lat']) and number(entry['lon'])
                and -90 <= entry['lat'] <= 90 and -180 <= entry['lon'] <= 180):
            raise ValueError(f'{path.name}: неверная запись {json.dumps(entry, ensure_ascii=False)}')
        key = city_key(entry['place'], entry['country'])
        if key in found:
            raise ValueError(f'{path.name}: город повторяется — {entry["place"]}')
        found[key] = (entry['lat'], entry['lon'])
    return found


def load_mayors(path, countries, cities=None):
    """Читает и проверяет список и добавляет крупным городам координаты; ошибка называет запись и поле."""
    path = Path(path)
    data = read_json(path)
    places = data.get('places') if isinstance(data, dict) else None
    if not isinstance(places, list) or not places:
        raise ValueError(f'{path.name}: нужен непустой список places')
    known = {'Россия', *countries, *EXTRA_COUNTRIES}
    seen = set()
    for position, entry in enumerate(places, 1):
        def check(condition, message):
            if not condition:
                raise ValueError(f'{path.name}, запись {position} {json.dumps(entry, ensure_ascii=False)}: {message}')
        check(isinstance(entry, dict), 'ожидается объект')
        check(set(entry) <= FIELDS, f'лишние поля {sorted(set(entry) - FIELDS)}')
        place = entry.get('place')
        check(isinstance(place, str) and place == place.strip() and words(place), 'пустое или неаккуратное название')
        check(entry.get('country') in known, 'неизвестная страна: пишите так, как на сайте')
        if 'km' in entry:
            check(number(entry['km']) and 0 < entry['km'] < 2000, 'km — число километров больше нуля')
        if {'large', 'lat', 'lon'} & set(entry):
            check(entry.get('large') is True and number(entry.get('lat')) and number(entry.get('lon'))
                  and -90 <= entry['lat'] <= 90 and -180 <= entry['lon'] <= 180,
                  'у крупного города нужны вместе large: true, lat и lon')
        key = city_key(place, entry['country'])
        check(key not in seen, 'город повторяется')
        seen.add(key)
    points = load_cities(path.with_name('mayor_cities.json') if cities is None else cities)
    for entry in places:
        if point := points.get(city_key(entry['place'], entry['country'])):
            entry.update(large=True, lat=point[0], lon=point[1])
    return places


def distance_km(first, second):
    (lat1, lon1), (lat2, lon2) = (map(math.radians, point) for point in (first, second))
    half = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(half))


def exact_mayor(places, place, region, country):
    """Город мэра, названный в месте старта целыми словами; из нескольких — первый по тексту.

    Если в поле места такого города нет, а регион старта — Москва или Санкт-Петербург, это тоже
    точное совпадение: Зеленоград и Сестрорецк показаны на сайте вместе с городом. Остальные
    регионы, включая Московскую и Ленинградскую области, не учитываются.
    """
    text = words(place)
    found = []
    for entry in places:
        if entry['country'] != country:
            continue
        name = words(entry['place'])
        for start in range(len(text) - len(name) + 1):
            if text[start:start + len(name)] == name:
                found.append((start, -len(name), entry['place'], entry))
                break
    if found:
        return min(found, key=lambda item: item[:3])[3]
    city = FEDERAL_CITIES.get(region)
    return next((e for e in places if city and e['country'] == country and e['place'] == city), None)


def near_mayor(places, point, country):
    """Ближайший крупный город с мэром той же страны не дальше NEAR_KM и расстояние до него."""
    found = [(distance_km(point, (e['lat'], e['lon'])), e['place'], e)
             for e in places if e.get('large') and e['country'] == country]
    best = min(found, key=lambda item: item[:2], default=None)
    return (best[2], best[0]) if best and best[0] <= NEAR_KM else None


def race_mayor(places, place, region, country, kind, point):
    """Что показывать у старта: {'city', 'km'?, 'near'?} или None."""
    entry, near = exact_mayor(places, place, region, country), False
    if entry is None and kind in TRAIL_KINDS and point:
        if result := near_mayor(places, point, country):
            entry, near = result[0], True
    if entry is None:
        return None
    mayor = {'city': entry['place']}
    if 'km' in entry:
        mayor['km'] = entry['km']
    if near:
        mayor['near'] = True
    return mayor
