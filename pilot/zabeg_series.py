"""Города ЗаБег.РФ: карточка строится от официального списка серии (20.12.2026).

В списке (``cities.json`` сайта забег.рф) есть город и дата, но нет дистанций. Если своей площадки у
города нет, продажа идёт через Лигу Героев — читаем форматы города. Если есть, читаем карточку
площадки и приводим название, место и организатора к виду серии. Ничего не угадываем: нет
дистанций или незнакомая площадка — город ждёт с причиной.
"""
from collections import Counter
from datetime import datetime
import json
import re

LIST_URL = 'https://xn--80acghh.xn--p1ai/cities.json'
FORMATS_URL = 'https://heroleague.ru/api/event_format/event/'
EVENT = 'zabeg2027'
CODE = re.compile(r'zabeg2027_\d+(?:_\d+)?')
MARKER = re.compile(r'за\s*бег\s*[.\-]?\s*рф\b', re.I)
ORGANIZER = 'Лига Героев'
NOT_OFFICIAL = 'Серия ЗаБег.РФ добавляется только по официальному списку городов'


def formats_url(url):
    return bool(url.startswith(FORMATS_URL) and CODE.fullmatch(url[len(FORMATS_URL):]))


def city_key(place):
    from pilot.check_sources import location_key
    head = re.split(r'[,·]', place or '', maxsplit=1)[0]
    return re.sub(r'^(?:г|город) ', '', location_key(head))


def same_start(names, place, day, row):
    """Старт серии в том же городе в тот же день, как бы его ни назвал другой источник."""
    return bool(day and MARKER.search(' '.join(names)) and MARKER.search(row[8])
                and row[1] == day[5:] and city_key(place) and city_key(place) == city_key(row[9]))


def listing(data):
    """Официальный список: публичные российские города и общая дата серии."""
    payload = json.loads(data)
    rows = payload.get('values') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError('В официальном списке серии нет городов')
    cities = [r for r in rows if isinstance(r, dict) and r.get('public') is True and r.get('event_public_id') == EVENT
              and isinstance(r.get('city'), dict) and r['city'].get('okato') and isinstance(r['city'].get('name_ru'), str)]
    days = Counter(str(r.get('start_time', '')).split('T')[0] for r in cities)
    if not days:
        raise ValueError('В официальном списке серии нет городов')
    return cities, days.most_common(1)[0][0]


def resolve(route, official, links=None):
    """Маршрут «город из списка» превращается в адрес, где лежит его полная карточка."""
    from pilot.check_sources import SOURCE_REGISTRY, location_key
    from pilot.platform_routes import route as platform_route
    cities, series_day = official
    found = [r for r in cities if location_key(r['city']['name_ru']) == location_key(route['place'])]
    if len(found) != 1:
        raise ValueError('Города нет в официальном списке серии')
    entry = found[0]
    city, code = entry['city']['name_ru'], str(entry.get('public_id', ''))
    day = str(entry.get('start_time', '')).split('T')[0]
    if day != series_day:
        raise ValueError(f'Дата города ({day}) отличается от даты серии ({series_day})')
    if not CODE.fullmatch(code):
        raise ValueError('Код города в официальном списке изменился')
    common = dict(series='zabeg', name='ЗаБег.РФ · ' + city, place=city, direct=True, date=day)
    external = str(entry.get('external_url') or '')
    if not external:
        return dict(common, provider='zabeg', url=FORMATS_URL + code, code=code)
    reviewed = (SOURCE_REGISTRY.get('zabeg_platform_links', {}) if links is None else links).get(external, {})
    platform = platform_route(reviewed.get('url') or external)
    if platform is None:
        raise ValueError('Регистрация города на площадке, которую сборщик не читает')
    if reviewed.get('skip_time'):
        common['skip_time'] = True
    return dict(platform, **common)


def formats_card(data, route, rules, now):
    """Карточка города, где участие продаёт сама Лига Героев."""
    from pilot.registration_status import aggregate, window
    try:
        payload = json.loads(data)
        entry = payload['city']
        city = entry['city']
        if (entry['public_id'] != route['code'] or entry['event_public_id'] != EVENT or entry.get('public') is not True
                or city['name_ru'] != route['place'] or not city.get('okato') or entry.get('external_url')):
            raise ValueError('Город в форматах Лиги Героев не совпал с официальным списком')
        day = datetime.fromisoformat(entry['start_time']).date().isoformat()
        event_window = window(entry['registration_open'], entry['registration_close'], now)
        slots, states = [], []
        for row in payload['values']:
            if (row['event_city']['public_id'] != route['code'] or row['event_public_id'] != EVENT
                    or datetime.fromisoformat(row['start_time']).date().isoformat() != day):
                raise ValueError('Формат Лиги Героев относится к другому старту')
            distances = row['distances']
            if (row.get('enabled') is not True or row.get('hidden') is not False or len(distances) != 1
                    or distances[0]['sport']['name'] != 'Бег'):
                continue
            metres = distances[0]['distance']
            if type(metres) is not int or not 0 < metres <= 1_000_000:
                raise ValueError('Длина формата Лиги Героев не прочитана')
            youngest, oldest = row.get('age_min'), row.get('age_max')
            kids = type(oldest) is int and oldest < 18 or bool(re.search(r'детск|\bдети\b', row['title'], re.I))
            slot = dict(code=row['public_id'], km=metres / 1000 if metres % 1000 else metres // 1000,
                        name=' '.join(row['title'].split()), date=day, audience='kids' if kids else 'adult')
            if type(youngest) is int and youngest > 0:
                slot['minAge'] = youngest
            own_window = window(row.get('registration_open') or entry['registration_open'],
                                row.get('registration_close') or entry['registration_close'], now)
            left = (row.get('tickets_left') or {}).get('athlete')
            state = next((v for v in ('closed', 'planned') if v in (event_window, own_window)), None)
            if event_window == own_window == 'active' and row.get('registration') is True and type(left) is int and left >= 0:
                state = 'open' if left else 'soldout'
            price = row.get('price')
            if (state == 'open' and row.get('currency', 'RUB') == 'RUB' and type(price) in (int, float) and price > 0
                    and float(price).is_integer() and any(price == t.get('price') for t in row.get('prices', []))):
                slot['price'] = int(price)
            slots.append(slot)
            if not kids:
                states.append(dict(state=state))
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('Формат ответа Лиги Героев изменился') from error
    if not slots:
        raise ValueError('У города пока нет опубликованных дистанций')
    public = 'https://забег.рф/' + route['place'].replace(' ', '%20')
    return dict(name=route['name'], dates=[day, day], place=route['place'], organizer=ORGANIZER, regulation_links=[],
                provider='zabeg', source_url=route['url'], source_rank=1, regUrl=public, site=public, kind='U',
                slots=slots, state=aggregate(states) or 'unknown')


def adjust(card, route):
    """Название, место и организатор — как у остальных городов серии; общее время мероприятия не пишем."""
    card = dict(card, name=route['name'], place=route['place'], organizer=ORGANIZER)
    times = [s['time'] for s in card['slots'] if 'time' in s]
    # Одно время у всех дистанций — это начало мероприятия, а не старт дистанции.
    if route.get('skip_time') or len(times) > 1 and len(set(times)) == 1:
        card['slots'] = [{k: v for k, v in s.items() if k != 'time'} for s in card['slots']]
    return card
