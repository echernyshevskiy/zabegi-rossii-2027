import argparse
import base64
import csv
import hashlib
from html import escape
import json
import math
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from course_data import catalog_distances
from organizer_data import OrganizerRegistry, statistics as organizer_statistics
from distance_data import validate_distances, previous_registry, race_catalog
from mayor_data import load_mayors, race_mayor
from team_config import load_team_config
from web_assets import browser_data, publish_archive, split_details, split_web_assets
from price_data import validate_price_dates
from race_description import check_description
from abroad_data import abroad_fields, check_codes, flag_css, load_countries, load_flag_codes, load_majors
from font_coverage import validate_font
from freshness_data import load_freshness,project_freshness
from cbr_rates import check as check_cbr_rates, moscow_today, reference_rub
from proposal_publications import build_feed as proposal_publications, FILENAME as proposal_publications_filename

WORK = Path(__file__).resolve().parent
OUTPUT = WORK.parent / 'outputs' / 'zabegi-rossii-2027.html'
parser = argparse.ArgumentParser(description='Сборка автономного HTML-календаря и races.json.')
parser.add_argument('--output', type=Path, default=OUTPUT)
parser.add_argument('--previous-ref', help='Коммит предыдущей публикации; локально по умолчанию origin/main или HEAD.')
parser.add_argument('--verified-on', type=date.fromisoformat, help='Дата последней завершённой сверки источников по Москве.')
parser.add_argument('--team-config', type=Path, default=WORK/'team_config.json', help='Необязательный файл публичного адреса хранилища.')
parser.add_argument('--freshness', type=Path, help='Необязательный журнал подтверждений полей из служебной ветки.')
parser.add_argument('--cbr-rates', type=Path, help='Необязательный файл курсов ЦБ (work/cbr_rates.py): справочные цены зарубежных стартов в рублях.')
parser.add_argument('--web-assets', action='store_true', help='Небольшой HTML и ресурсы с хешем содержимого для сайта; без флага — автономный HTML.')
parser.add_argument('--archive-date', type=date.fromisoformat, help='Дата отсечения архива для воспроизводимой сборки.')
args = parser.parse_args()
cbr_rates = check_cbr_rates(json.loads(args.cbr_rates.read_text(encoding='utf-8')), moscow_today()) if args.cbr_rates else None
REGION_NAMES = {
    'RU':'Регион уточняется',
    'AL': 'Республика Алтай', 'ALT': 'Алтайский край',
    'BA': 'Республика Башкортостан', 'BU': 'Республика Бурятия',
    'DA': 'Республика Дагестан', 'KB': 'Кабардино-Балкарская Республика', 'KC': 'Карачаево-Черкесская Республика',
    'KR': 'Республика Карелия', 'KK': 'Республика Хакасия',
    'SA': 'Республика Саха (Якутия)', 'TA': 'Республика Татарстан',
    'UD': 'Удмуртская Республика', 'SIR': 'Федеральная территория Сириус',
    'MOS': 'Москва', 'MOW': 'Московская область', 'SPE': 'Санкт-Петербург',
    'KEM': 'Кемеровская область — Кузбасс', 'CR': 'Крым',
}
# Плоская карта мира в проекции Меркатора, как у Яндекс- и Google-карт.
# Мир разрезан в Беринговом проливе: Чукотка остаётся справа вместе с Россией,
# Аляска — слева. Антарктиды на карте нет.
CENTER_LON = 11
CUT_LON = CENTER_LON - 180
WORLD_LAT = (-56, 84)
HOME_ASPECT = 2.08  # совпадает с aspect-ratio карты в territory.css
HOME_TOP_LAT = 80.5  # верхний край вида России: северные архипелаги у самого края

def unwrap(lon):
    return lon + 360 if lon < CUT_LON else lon

def project(lon, lat, wrap=True):
    lat = max(-85, min(85, lat))
    return (math.radians((unwrap(lon) if wrap else lon) - CENTER_LON),
            -math.log(math.tan(math.pi/4 + math.radians(lat)/2)))

def project_ring(ring):
    """Сдвигает кольцо целиком, чтобы острова у линии разреза не рвались пополам."""
    shift = 360 if sum(lon for lon, _ in ring) / len(ring) < CUT_LON else 0
    return [project(lon + shift, lat, wrap=False) for lon, lat in ring]

def deviation(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    denom = dx*dx + dy*dy
    if not denom:
        return math.dist(point, start)
    t = max(0, min(1, ((point[0]-start[0])*dx + (point[1]-start[1])*dy) / denom))
    return math.dist(point, (start[0]+dx*t, start[1]+dy*t))

def simplify(points, epsilon):
    if len(points) <= 2:
        return points
    distances = [deviation(p, points[0], points[-1]) for p in points[1:-1]]
    furthest = max(distances)
    if furthest <= epsilon:
        return [points[0], points[-1]]
    split = 1 + distances.index(furthest)
    return simplify(points[:split+1], epsilon)[:-1] + simplify(points[split:], epsilon)

def regions():
    raw = json.loads((WORK/'natural-earth-admin1.geojson').read_text(encoding='utf-8'))
    grouped = {}
    for feature in raw['features']:
        p = feature['properties']
        code = p['iso_3166_2']
        if p['adm0_a3'] != 'RUS' or not code or not code.startswith('RU-'):
            continue
        code = code[3:]
        if code == 'X01~':
            code = 'YAN'
        name = REGION_NAMES.get(code) or p['name_ru'] or p['name']
        shape = feature['geometry']
        entry = grouped.setdefault(code, {'name':name, 'rings':[]})
        entry['name'] = name or entry['name']
        polygons = [shape['coordinates']] if shape['type'] == 'Polygon' else shape['coordinates']
        for polygon in polygons:
            for ring in polygon:
                projected = project_ring(ring)
                half = len(projected)//2
                result = simplify(projected[:half+1], 0.00022)[:-1] + simplify(projected[half:], 0.00022)
                if len(result) > 3:
                    entry['rings'].append(result)
    return grouped

def js(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')


def map_position(race_id, lat, lon):
    location = map_locations.get(race_id)
    if location:
        assert not (lat or lon), (race_id, 'Coordinates in both races.txt and map_locations.json')
        assert location['precision'] in ('venue', 'area'), (race_id, location)
        source = urlsplit(location['source'])
        assert source.scheme == 'https' and source.hostname and not source.username, (race_id, location)
        lat, lon = location['lat'], location['lon']
        assert all(type(value) in (int, float) for value in (lat, lon)), (race_id, location)
    elif not (lat or lon):
        return None
    else:
        assert lat and lon, (race_id, 'Incomplete coordinates')
        lat, lon = float(lat), float(lon)
    assert math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180, (race_id, lat, lon)
    return project(lon, lat)


map_locations = json.loads((WORK/'map_locations.json').read_text(encoding='utf-8'))
features=regions()
country_names = load_countries(WORK/'natural-earth-countries.json')
check_codes(country_names, set(REGION_NAMES) | set(features))
points=[p for region in features.values() for ring in region['rings'] for p in ring]
positions = {}
coordinates = {}  # широта и долгота стартов с точкой: по ним ищется мэр рядом
abroad_ids = set()
with (WORK/'races.txt').open(encoding='utf-8-sig', newline='') as source:
    for fields in csv.reader(source, delimiter='|', quoting=csv.QUOTE_NONE):
        if fields and fields[0].isdigit():
            positions[fields[0]] = map_position(fields[0], *fields[4:6])
            if location := map_locations.get(fields[0]):
                coordinates[fields[0]] = (location['lat'], location['lon'])
            elif fields[4]:
                coordinates[fields[0]] = (float(fields[4]), float(fields[5]))
            if fields[3] in country_names:
                abroad_ids.add(fields[0])
assert map_locations.keys() <= positions.keys(), map_locations.keys() - positions.keys()
flag_codes = load_flag_codes(WORK/'natural-earth-countries.json')
world_majors = load_majors(WORK/'world_majors.json', map(int, abroad_ids))
# Вид России при открытии строится только по российским стартам.
points.extend(point for rid, point in positions.items() if point is not None and rid not in abroad_ids)
# Вид при открытии: снизу — южная граница России и самые южные старты, сверху —
# северные архипелаги у края. Чукотка прижата к правому краю (дальше — линия
# разреза мира), лишнее место по ширине уходит на запад, к соседям в Европе.
width = 1110
height = round(width/HOME_ASPECT)
y0 = project(0, HOME_TOP_LAT)[1]
max_x = max(x for x,y in points)
scale = min((width-50)/(max_x-min(x for x,y in points)), (height-50)/(max(y for x,y in points)-y0))
x0 = max_x - (width-50)/scale

def pixel(x,y):
    return [round((x-x0)*scale+25, 1),round((y-y0)*scale+25, 1)]

def number(value):
    text = f'{value:g}'
    return text.replace('0.', '.', 1) if text.startswith(('0.', '-0.')) else text

def relative_path(rings):
    """Контур SVG относительными шагами между округлёнными точками: ошибка не копится, а запись короче вдвое."""
    commands=[]
    for ring in rings:
        points=[pixel(*p) for p in ring]
        if points[0]==points[-1]:
            points.pop()
        steps=''
        for (ax,ay),(bx,by) in zip(points,points[1:]):
            dx,dy=round(bx-ax,1),round(by-ay,1)
            if dx or dy:
                for value in (dx,dy):
                    text=number(value)
                    steps+=text if not steps or text[0]=='-' else ' '+text
        commands.append(f'M{number(points[0][0])} {number(points[0][1])}l{steps}z')
    return ''.join(commands)

def world_countries():
    """Страны мира: точнее у соседей, чтобы граница не расходилась с регионами.
    Россия здесь — только общий контур для масштаба мира, внутри неё рисуются регионы."""
    from_file = json.loads((WORK/'natural-earth-countries.json').read_text(encoding='utf-8'))
    result = []
    for country in from_file['countries']:
        epsilon = 0.0005 if country['near'] and country['code'] != 'RUS' else 0.002
        rings = []
        for ring in country['rings']:
            projected = project_ring(ring + ring[:1])
            half = len(projected)//2
            simple = simplify(projected[:half+1], epsilon)[:-1] + simplify(projected[half:], epsilon)
            if len(simple) > 3:
                rings.append(simple)
        if rings:
            xs = [pixel(*p)[0] for ring in rings for p in ring]
            ys = [pixel(*p)[1] for ring in rings for p in ring]
            home = max(xs) > 0 and min(xs) < width and max(ys) > 0 and min(ys) < height
            result.append([country['code'], country['name'], relative_path(rings), home])
    assert len({row[0] for row in result}) == len(result), 'Duplicate country codes'
    return result

countries = world_countries()
# Страны, которые видны рядом с Россией при открытии, идут в основной файл; остальной мир — при отдалении.
# Контур России нужен только на масштабе мира, поэтому он тоже в отдельном файле.
near_countries = [row[:3] for row in countries if row[3] and row[0] != 'RUS']
far_countries = [row[:3] for row in countries if not row[3] or row[0] == 'RUS']
assert sum(row[0] == 'RUS' for row in far_countries) == 1
world_top = pixel(*project(0, WORLD_LAT[1]))[1]
world_left = pixel(math.radians(CUT_LON - CENTER_LON), 0)[0] - 25
world_right = pixel(math.radians(CUT_LON + 360 - CENTER_LON), 0)[0] + 25
world_bottom = pixel(*project(0, WORLD_LAT[0]))[1]
world_box = [world_left, world_top, round(world_right-world_left, 1), round(world_bottom-world_top, 1)]
assert world_left <= 0 and world_top <= 0 and world_left+world_box[2] >= width and world_top+world_box[3] >= height, world_box

shapes=[]
names={**REGION_NAMES}
for code, region in sorted(features.items()):
    names[code]=region['name']
    shapes.append([code, relative_path(region['rings'])])
assert len(set(names.values())) == len(names), 'Duplicate region names'

grid = []
for lat in [-40, -20, 0, 20, 40, 60, 80]:
    grid.append([pixel(*project(CUT_LON, lat, wrap=False)), pixel(*project(CUT_LON+360, lat, wrap=False))])
for lon in range(-160, 181, 20):
    grid.append([pixel(*project(lon, WORLD_LAT[0])), pixel(*project(lon, WORLD_LAT[1]))])

def data_updated_on():
    files = ['races.txt', 'race_details.json', 'map_locations.json']
    timestamp = max((WORK / name).stat().st_mtime for name in files)
    try:
        committed = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', *files], cwd=WORK).returncode == 0
        if committed:
            last_change = subprocess.check_output(
                ['git', 'log', '-1', '--format=%ct', '--', *files], cwd=WORK, text=True
            ).strip()
            if last_change:
                timestamp = int(last_change)
    except (OSError, subprocess.CalledProcessError):
        pass
    return datetime.fromtimestamp(timestamp, timezone(timedelta(hours=3))).date()


details = json.loads((WORK/'race_details.json').read_text(encoding='utf-8-sig'))
legacy_ids = json.loads((WORK/'legacy_race_ids.json').read_text(encoding='utf-8-sig'))
terrain_kinds = {'plain':'T', 'mountain':'M'}
records=[]
organizer_registry=OrganizerRegistry.load(WORK/'organizers.json')
mayors=load_mayors(WORK/'mayors.json', country_names.values())
with (WORK/'races.txt').open(encoding='utf-8-sig', newline='') as source:
    for fields in csv.reader(source, delimiter='|', quoting=csv.QUOTE_NONE):
        if not fields or fields[0].startswith('#'):
            continue
        assert 14 <= len(fields) <= 15, fields
        race_id, start, end, code, lat, lon, kind, status, name, place, organizer, distances, note, evidence, *site = fields
        assert not distances, (name, 'Move every distance into race_details.json slots with a permanent id')
        assert re.fullmatch(r'[1-9]\d*', race_id), fields
        from_date, through = '2027-'+start, '2027-'+(end or start)
        assert date.fromisoformat(from_date) <= date.fromisoformat(through), fields
        assert (code in names or code in country_names) and kind in ('A','C','T','U') and status in ('C','D','R'), fields
        assert evidence.startswith('https://') and (not site or site[0].startswith('https://')), fields
        detail = details.get(name)
        urls = site or [evidence]
        rules = (detail or {}).get('regulationUrl')
        page = urlsplit(urls[0])
        is_document = page.hostname in {'docs.google.com', 'disk.yandex.ru', 'disk.360.yandex.ru'} or re.search(
            r'\.(?:pdf|docx?)$|polozh|regulation|reglament|/rules|/conditions|/statement',
            unquote(page.path).lower())
        public_site = urls[0] if urls[0] != rules and not is_document else None
        try:
            km = catalog_distances(distances, (detail or {}).get('slots', []))
        except ValueError as error:
            raise ValueError(f'{name}: {error}') from error
        record = {
            'id': int(race_id), 'start':from_date, 'end':through, 'region':code,
            'xy': pixel(*positions[race_id]) if positions[race_id] is not None else None,
            'kind':kind, 'status':status, 'name':name, 'place':place, 'org':organizer,
            'km':[int(k) if k == int(k) else k for k in km], 'note':note,
            'source':evidence, 'site':public_site,
        }
        record.update(abroad_fields(name, code, detail, country_names))
        if code in country_names:
            names[code] = country_names[code]
            if code in flag_codes:  # без флага — Абхазия и Южная Осетия, см. NO_FLAG
                record['flag'] = flag_codes[code]
        if int(race_id) in world_majors:
            record['major'] = True
        if location := map_locations.get(race_id):
            record['mapPrecision'] = location['precision']
            record['mapSource'] = location['source']
        if detail:
            validate_price_dates(detail, name, through)
            assert type(detail.get('supportPoint', False)) is bool, (name, 'supportPoint')
            if 'trailTerrain' in detail:
                terrain = detail['trailTerrain']
                assert kind == 'T' and terrain.get('kind') in terrain_kinds, (name, terrain)
                assert terrain['source'].startswith('https://'), (name, terrain)
                record['kind'] = terrain_kinds[terrain['kind']]
            if 'description' in detail:
                check_description(name, detail)
            else:
                assert 'descriptionSource' not in detail, (name, 'descriptionSource без описания')
            if 'distanceRangeKm' in detail:
                distance_range = detail['distanceRangeKm']
                assert isinstance(distance_range, list) and len(distance_range) == 2, (name, distance_range)
                assert all(type(km) in (int, float) and math.isfinite(km) for km in distance_range), (name, distance_range)
                assert 0 < distance_range[0] < distance_range[1], (name, distance_range)
            assert detail.get('state') in (None,'open','soldout','closed','planned','unknown'), name
            # «Регистрация открыта» не требует regUrl (решение владельца 14.12.2026, pilot/scope_policy.py):
            # на сайте кнопка ведёт на regUrl или сайт старта.
            for field in ('regUrl','regulationUrl','dataUrl','profile'):
                assert field not in detail or detail[field].startswith('https://'), (name,field)
            if check := detail.get('registrationCheck'):
                assert check['state'] in ('open','soldout','closed','planned'), (name,check)
                assert date.fromisoformat(check['on']).isoformat() == check['on'], (name,check)
                assert check['url'].startswith('https://'), (name,check)
            for option in detail.get('slots', []):
                assert type(option.get('supportPoint', False)) is bool, (name, option, 'supportPoint')
                for age in ('minAge','maxAge'):
                    assert age not in option or (type(option[age]) is int and 0 <= option[age] <= 99), (name, option, age)
                assert option.get('minAge',0) <= option.get('maxAge',99), (name, option, 'age range')
                assert 'label' not in option or (isinstance(option['label'], str) and option['label'].strip() and 'name' in option), (name, option, 'label')
                assert 'region' not in option or option['region'] in names, (name,option)
                assert option['km'] > 0 and ('price' not in option or option['price'] >= 0), (name,option)
                assert option.get('audience') in (None,'kids'), (name,option)
                begin = date.fromisoformat(option.get('date',from_date))
                finish = date.fromisoformat(option.get('end',str(begin)))
                assert date.fromisoformat(from_date) <= begin <= finish <= date.fromisoformat(through), (name,option)
            assert not detail.get('deadline') or date.fromisoformat(detail['deadline']) <= date.fromisoformat(through), name
            assert not detail.get('opensOn') or date.fromisoformat(detail['opensOn']) <= date.fromisoformat(from_date), name
            assert not detail.get('opensMonth') or date.fromisoformat(detail['opensMonth']+'-01') <= date.fromisoformat(from_date), name
            record['detail'] = detail
            # Уточнённый организатор из подробностей, кроме имени частного лица: тогда остаётся команда из races.txt.
            if detail.get('organizer') and not organizer_registry.private(detail['organizer']):
                record['org'] = detail['organizer']
            record['detail'] = {k: v for k, v in detail.items() if k != 'organizer'}  # на страницу идёт только итоговое имя
            if detail.get('currency', 'RUB') != 'RUB':  # валюта видна каждой цене дистанции
                record['detail']['slots'] = [{**slot, 'currency': detail['currency']} for slot in detail.get('slots', [])]
                if cbr_rates and any('price' in slot for slot in detail.get('slots', [])):
                    # Справочно: рубли по курсу ЦБ на день сборки; главная цена — в валюте старта.
                    assert detail['currency'] in cbr_rates['rates'], (name, 'нет курса ЦБ', detail['currency'])
                    rate = cbr_rates['rates'][detail['currency']]
                    record['detail']['slots'] = [{**slot, 'priceRub': reference_rub(slot['price'], rate)} if slot.get('price') else slot
                                                 for slot in record['detail']['slots']]
                    record['detail']['fxOn'] = cbr_rates['date']
        organizer_registry.apply(record)
        if mayor := race_mayor(mayors, place, code, country_names.get(code, 'Россия'), record['kind'], coordinates.get(race_id)):
            record['mayor'] = mayor
        records.append(record)
assert details.keys() <= {r['name'] for r in records}, details.keys() - {r['name'] for r in records}
assert len({r['id'] for r in records}) == len(records), 'Duplicate race IDs'
assert len({(r['start'],r['name'],r['region']) for r in records}) == len(records)
records.sort(key=lambda r:(r['start'],r['name']))
project_freshness(records,load_freshness(args.freshness))
registry = json.loads((WORK/'distance_ids.json').read_text(encoding='utf-8'))
validate_distances(records, registry, previous_registry(WORK, args.previous_ref))
records=[r for r in records if not r.get('detail',{}).get('retiredRace')]
catalog = race_catalog(records)
team_config = load_team_config(args.team_config)
text=(WORK/'report.template.html').read_text(encoding='utf-8-sig')

def phone_view():
    """Вид при открытии на телефоне: материковая Россия крупнее. Слева — самый западный
    старт, справа — Чукотка; высота по пропорции карты, поэтому северные острова
    срезаны сверху. Все старты остаются в кадре."""
    starts = [r['xy'] for r in records if r['xy'] and not r.get('abroad')]
    left = min(x for x, _ in starts) - 45  # запас под значок группы у края
    w = width - 20 - left
    h = w * height / width
    top = height - h
    assert all(top + 12 < y < height and left < x < left + w for x, y in starts), (left, top, w)
    return [round(left, 1), round(top, 1), round(w, 1)]


def world_source(data):
    """Контуры стран нужны только при отдалении. На сайте это отдельный файл, который
    страница подключает при первом выходе за вид России; автономный HTML несёт их внутри."""
    if not args.web_assets:
        return data
    content = ('zabegiWorld('+js(data)+');\n').encode('utf-8')
    name = f'world.{hashlib.sha256(content).hexdigest()[:20]}.js'
    folder = args.output.parent/'assets'
    folder.mkdir(parents=True, exist_ok=True)
    (folder/name).write_bytes(content)
    return 'assets/'+name

def map_source(data):
    """Контуры регионов России и соседних стран — почти половина веса страницы, а нужны
    только карте. На сайте это отдельный файл: страница качает его в фоне, когда список
    уже показан, поэтому список не ждёт карту. Автономный HTML несёт контуры внутри."""
    if not args.web_assets:
        return data
    content = ('zabegiMap('+js(data)+');\n').encode('utf-8')
    name = f'map.{hashlib.sha256(content).hexdigest()[:20]}.js'
    folder = args.output.parent/'assets'
    folder.mkdir(parents=True, exist_ok=True)
    (folder/name).write_bytes(content)
    return 'assets/'+name

def race_payload(data):
    """Список стартов и адрес файла подробностей. На сайте описания и другие поля раскрытой
    карточки идут отдельным файлом после списка; имя с хешем содержимого привязывает его к
    этой сборке. Автономный HTML несёт всё внутри и ничего не запрашивает."""
    if not args.web_assets:
        return data, None, ''
    light, extra = split_details(data)
    content = 'zabegiDetails('+js(extra)+');\n'
    name = f'details.{hashlib.sha256(content.encode("utf-8")).hexdigest()[:20]}.js'
    folder = args.output.parent/'assets'
    folder.mkdir(parents=True, exist_ok=True)
    (folder/name).write_bytes(content.encode('utf-8'))
    return light, 'assets/'+name, content

browser_records = browser_data(records)
archive = None
if args.web_assets:
    # Use the last civil date to change worldwide. The browser applies the exact
    # date in the race's location for starts near midnight or after a stale build.
    cutoff = args.archive_date or (datetime.now(timezone.utc) - timedelta(hours=12)).date()
    browser_records, archive = publish_archive(browser_records, cutoff.isoformat(), args.output.parent)
page_records, details_source, details_content = race_payload(browser_records)
browser_regions = {r['region']: r.get('abroad') or 'russia' for r in records}
text = text.replace('__ARCHIVE__', js(archive)).replace('__BROWSER_REGIONS__', js(browser_regions))
for marker, value in {'__RECORDS__':page_records,'__DETAILS_SOURCE__':details_source,'__LEGACY_RACE_IDS__':legacy_ids,'__TEAM_ACTIVITY__':None,'__TEAM_CONFIG__':team_config,'__REGIONS__':names,'__MAP_SOURCE__':map_source({'shapes':shapes,'near':near_countries}),'__GRID__':grid,'__SIZE__':[width,height],'__WORLD_BOX__':world_box,'__PHONE_VIEW__':phone_view(),'__WORLD_SOURCE__':world_source(far_countries)}.items():
    assert text.count(marker)==1, marker
    text=text.replace(marker,js(value))
account = '''<div id="team-account" class="team-account" aria-label="Участник календаря" hidden>
  <div id="team-account-line" class="team-account-line" hidden><p id="team-identity"></p><button id="team-my-link" class="plain-button" type="button" aria-controls="team-personal-link" aria-expanded="false" hidden>Персональная ссылка<svg class="chevron" viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3"/></svg></button></div>
  <p id="team-status" class="team-status" role="status" hidden></p>
  <button id="team-retry" class="plain-button" type="button" hidden>Повторить чтение</button>
  <div id="team-write-status" class="team-write-status" role="status"></div>
  <section id="team-transfer" class="team-transfer" aria-label="Перенос отметок с устройства" hidden></section>
  <div id="team-privacy" class="team-privacy" hidden><p>Ваш ник и отметки видят участники команды со своими ссылками. Посетители без ссылки видят только количество. На устройстве сохраняется последняя копия не старше суток; «Выйти из кабинета» удаляет ники и личные отметки из этой копии. Ссылка — ваш ключ: не пересылайте её. Если потеряли или переслали — попросите новую у владельца.</p><button id="team-privacy-ok" class="plain-button" type="button">Понятно</button></div>
  <p id="team-shortlist-note" class="team-local-note" hidden></p>
__TEAM_JOIN_FORM__
</div>'''
account = account.replace('__TEAM_JOIN_FORM__', (WORK/'team_join_form.html').read_text(encoding='utf-8'))
assert text.count('__TEAM_ACCOUNT_HTML__') == 1
text = text.replace('__TEAM_ACCOUNT_HTML__', account if team_config else '')
feedback_url = escape(team_config.get('feedbackUrl', ''), quote=True) if team_config else ''
contact_row = '<div class="site-footer-contact"><p>Нашли ошибку или есть идея, как улучшить этот ресурс — напишите нам.</p><button id="contact-open" class="plain-button" type="button" aria-controls="contact-panel" aria-expanded="false">Написать нам</button></div>'
assert text.count('__CONTACT_ROW__') == 1
text = text.replace('__CONTACT_ROW__', contact_row if team_config else '')
contact_form=(WORK/'contact_form.html').read_text(encoding='utf-8') if team_config else ''
contact_form=contact_form.replace('__CONTACT_FALLBACK__','<p class="contact-fallback">Если форма недоступна, <a href="'+feedback_url+'" target="_blank" rel="noopener noreferrer">напишите владельцу в Telegram<span class="sr-only"> (новая вкладка)</span></a>.</p>' if feedback_url else '')
text=text.replace('__CONTACT_FORM__',contact_form)
text=text.replace('__PLANNING_CSS__','__PLANNING_CSS__\n'+(WORK/'contact.css').read_text(encoding='utf-8'))
# Флаги — только стран, где есть старты; картинки, потому что эмодзи-флаги Windows не рисует.
text=text.replace('__PLANNING_CSS__','__PLANNING_CSS__\n'+flag_css({r['region'] for r in records if r.get('abroad')}, flag_codes, WORK/'flags'))
guest_hint = '<p id="guest-login-hint" class="cover-login">Уже есть аккаунт? Откройте свою персональную ссылку: это и есть вход. Если что-то не работает, <button type="button" data-contact-type="">напишите нам</button>.</p>'
assert text.count('__GUEST_LOGIN_HINT__') == 1
text = text.replace('__GUEST_LOGIN_HINT__', guest_hint if team_config else '')
proposal_button = '<button id="proposal-open" type="button" class="plain-button" aria-controls="proposal-panel" aria-expanded="false">Предложить</button>'
proposal_fallback = '<a class="catalog-proposal" href="https://github.com/echernyshevskiy/zabegi-rossii-2027/issues/new?template=race.yml" target="_blank" rel="noopener">Предложить<span class="sr-only"> забег через GitHub (новая вкладка)</span></a>'
text = text.replace('__PROPOSAL_BUTTON__', proposal_button if team_config else proposal_fallback)
text = text.replace('__PROPOSAL_FORM__', (WORK/'proposal_form.html').read_text(encoding='utf-8-sig') if team_config else '')
if team_config:
    text = text.replace('class="wrap cover"', 'class="wrap cover team-cover"')
updated = data_updated_on()
if args.verified_on is not None:
    updated = max(updated, args.verified_on)
months = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
text = text.replace('__DATA_DATE__', updated.isoformat()).replace(
    '__DATA_DATE_LABEL__', f'{updated.day} {months[updated.month-1]} {updated.year}'
)
for marker,filename in [('__TERRITORY_CSS__','territory.css'),('__PLANNING_CSS__','planning.css'),
                        ('__SHORTLIST_STORAGE_JS__','shortlist_storage.js'),
                        ('__CATALOG_HELPERS_JS__','catalog_helpers.js'),('__TYPOGRAPHY_JS__','typography.js'),
                        ('__CATALOG_ARCHIVE_JS__','catalog_archive.js'),
                        ('__TEAM_DIAGNOSTICS_JS__','team_diagnostics.js'),
                        ('__TEAM_DIAGNOSTICS_UI_JS__','team_diagnostics_ui.js'),
                        ('__TEAM_ACTIVITY_JS__','team_activity.js'),('__TEAM_WAKE_JS__','team_wake.js'),
                        ('__TEAM_WAKE_UI_JS__','team_wake_ui.js'),('__TEAM_UI_JS__','team_ui.js'),('__TEAM_STARTUP_JS__','team_startup.js'),
                        ('__TEAM_TRANSFER_JS__','team_transfer.js'),('__TEAM_JOIN_UI_JS__','team_join_ui.js'),
                        ('__TEAM_SUPPORT_JS__','team_support.js'),
                        ('__PROPOSAL_UI_JS__','proposal_ui.js'),
                        ('__CONTACT_CLIENT_JS__','contact_client.js'),('__CONTACT_UI_JS__','contact_ui.js'),
                        ('__PLANNING_JS__','planning.js'),('__MONTH_CALENDAR_JS__','month_calendar.js'),
                        ('__INTER_LICENSE__','territory-inter-license.txt')]:
    assert text.count(marker)==1, marker
    text=text.replace(marker,(WORK/filename).read_text(encoding='utf-8-sig'))
validate_font(text+details_content, WORK/'territory-inter.woff2', WORK/'territory-inter-coverage.json')
for marker,filename in [('__INTER_FONT__','territory-inter.woff2')]:
    assert text.count(marker)==1, marker
    text=text.replace(marker,base64.b64encode((WORK/filename).read_bytes()).decode('ascii'))
output = args.output
output.parent.mkdir(parents=True, exist_ok=True)
if args.web_assets:
    text=split_web_assets(text,output.parent)
output.write_text(text,encoding='utf-8')
(output.parent/'races.json').write_text(json.dumps(catalog, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf-8')
# Только для листа «Статистика» владельца (team/STATS.md): месяц, регион и тип трассы каждого старта.
(output.parent/'race-facets.json').write_text(json.dumps({'version': 1, 'races': {r['id']: [int(r['start'][5:7]), names[r['region']], r['kind']] for r in records}}, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf-8')
(output.parent/'organizer-statistics.json').write_text(json.dumps(organizer_statistics(records),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
(output.parent/proposal_publications_filename).write_text(json.dumps(proposal_publications(WORK.parent,{r['id'] for r in records}),ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
print({ 'records': len(records), 'road': sum(r['kind']=='A' for r in records), 'city_trail':sum(r['kind']=='C' for r in records),
        'mountain_trail':sum(r['kind']=='M' for r in records), 'trail':sum(r['kind']=='T' for r in records),
        'regions':len({r['region'] for r in records}), 'map_regions':len(shapes), 'map_countries':[len(near_countries), len(far_countries)], 'mapped':sum(r['xy'] is not None for r in records),
        'mapped_as_area':sum(r.get('mapPrecision') == 'area' for r in records),
        'known_distances':sum(bool(r['km']) for r in records),
        'distance_ids':sum(len(r['distances']) for r in catalog['races']), 'size':output.stat().st_size })

