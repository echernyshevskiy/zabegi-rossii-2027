"""Мэрство: проверка списка городов и сопоставление со стартами."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from abroad_data import load_countries  # noqa: E402
from mayor_data import distance_km, load_cities, load_mayors, race_mayor  # noqa: E402

WORK = Path(__file__).resolve().parents[1]
COUNTRIES = load_countries(WORK/'natural-earth-countries.json')


def city(place, country='Россия', km=10, lat=None, lon=None):
    entry = {'place': place, 'country': country, 'km': km}
    if km is None:
        del entry['km']
    if lat is not None:
        entry.update(large=True, lat=lat, lon=lon)
    return entry


class MatchTests(unittest.TestCase):
    PLACES = [city('Зеленоградск'), city('Кемер', 'Турция'), city('Калининград', lat=54.71, lon=20.51),
              city('Великий Новгород'), city('Порту', 'Португалия'), city('Сергиев Посад', km=21.3),
              city('Переславль-Залесский', km=21), city('Орёл', lat=52.97, lon=36.07),
              city('Москва', km=None, lat=55.76, lon=37.62), city('Санкт-Петербург', km=84.7, lat=59.94, lon=30.31),
              city('Сочи'), city('Выборг')]

    def match(self, place, country='Россия', kind='A', point=None, region='XX'):
        return race_mayor(self.PLACES, place, region, country, kind, point)

    def test_whole_words_only(self):
        for place in ('Зеленоград, Центральная площадь', 'Кемерово', 'Калининградская область, посёлок',
                      'Ростов Великий', 'Вила-ду-Порту', 'Сергиев скит', 'Выборгский район'):
            self.assertIsNone(self.match(place), place)
        self.assertEqual(self.match('Кемер', 'Турция')['city'], 'Кемер')
        self.assertIsNone(self.match('Кемер'), 'другая страна')

    def test_exact_match_any_surface(self):
        self.assertEqual(self.match('Пушкин — Санкт-Петербург'), {'city': 'Санкт-Петербург', 'km': 84.7})
        self.assertEqual(self.match('Роза Хутор, Эстосадок, Сочи', kind='T')['city'], 'Сочи')
        self.assertEqual(self.match('ОРЕЛ, парк')['city'], 'Орёл', 'регистр и «ё» не важны')
        self.assertEqual(self.match('Москва, парк Кузьминки'), {'city': 'Москва'})

    def test_federal_city_region_is_an_exact_match(self):
        self.assertEqual(self.match('Зеленоград, Центральная площадь', region='MOS'), {'city': 'Москва'})
        self.assertEqual(self.match('Зеленоградск', region='KGD'), {'city': 'Зеленоградск', 'km': 10})
        self.assertEqual(self.match('Пушкин, мемориал', region='SPE')['city'], 'Санкт-Петербург')
        # Регион проверяется раньше правила «рядом», а город из поля места — раньше региона.
        self.assertEqual(self.match('Сестрорецк, пляж', region='SPE', kind='T', point=(60.09, 29.95)),
                         {'city': 'Санкт-Петербург', 'km': 84.7})
        self.assertEqual(self.match('Сочи', region='MOS')['city'], 'Сочи')
        for region in ('MOW', 'LEN'):
            self.assertIsNone(self.match('Деревня', region=region), region)

    def test_first_city_of_the_place_wins(self):
        self.assertEqual(self.match('Переславль-Залесский — Сергиев Посад')['city'], 'Переславль-Залесский')

    def test_near_is_for_large_cities_and_trails_only(self):
        toksovo = (60.15, 30.52)
        for kind in ('T', 'M', 'C'):
            self.assertEqual(self.match('Токсово', kind=kind, point=toksovo),
                             {'city': 'Санкт-Петербург', 'km': 84.7, 'near': True}, kind)
        self.assertIsNone(self.match('Токсово', kind='A', point=toksovo))
        self.assertIsNone(self.match('Токсово', kind='U', point=toksovo))
        self.assertIsNone(self.match('Токсово', kind='T'), 'без точки старта')
        self.assertIsNone(self.match('Токсово', 'Белоруссия', 'T', toksovo), 'другая страна')
        self.assertIsNone(self.match('Лес', kind='T', point=(60.71, 28.75)), 'маленький город не считается')
        self.assertIsNone(self.match('Далеко', kind='T', point=(60.5, 31.0)), 'дальше 35 км')
        self.assertEqual(self.match('Лыткарино', kind='T', point=(55.59, 37.90)), {'city': 'Москва', 'near': True})

    def test_distance(self):
        self.assertAlmostEqual(distance_km((55.76, 37.62), (59.94, 30.31)), 634, delta=5)
        self.assertEqual(distance_km((43.91, 42.72), (43.91, 42.72)), 0)


class DataTests(unittest.TestCase):
    def load(self, places):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'mayors.json'
            path.write_text(json.dumps({'places': places}, ensure_ascii=False), encoding='utf-8')
            return load_mayors(path, COUNTRIES.values())

    def test_published_list_is_valid(self):
        # Список приходит из таблицы и меняется без участия разработчика: проверяется только то,
        # что верно при любом списке. От пустого и резко укоротившегося списка защищает сборщик.
        places = load_mayors(WORK/'mayors.json', COUNTRIES.values())
        self.assertTrue(places)
        self.assertTrue(load_cities(WORK/'mayor_cities.json'))

    def test_coordinates_live_apart_from_the_list(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'mayors.json'
            path.write_text(json.dumps({'places': [city('Казань'), city('Новый Город')]}), encoding='utf-8')
            (Path(directory)/'mayor_cities.json').write_text(json.dumps({'cities': [
                dict(place='Казань', country='Россия', lat=55.79, lon=49.11),
                dict(place='Скрытый Город', country='Россия', lat=1, lon=2)]}), encoding='utf-8')
            self.assertEqual(load_mayors(path, COUNTRIES.values()),
                             [city('Казань', lat=55.79, lon=49.11), city('Новый Город')])

    def test_errors_name_the_entry_and_the_reason(self):
        good = city('Казань', km=61.3, lat=55.79, lon=49.11)
        self.assertEqual(self.load([good]), [good])
        for bad, message in (
                (city(' Казань'), 'название'), (city(''), 'название'),
                (city('Казань', 'Росия'), 'страна'), (city('Казань', km=0), 'km'),
                (city('Казань', km='61,3'), 'km'), ({**city('Казань'), 'nick': 'x'}, 'лишние поля'),
                ({**city('Казань'), 'large': True}, 'lat и lon'),
                ({**city('Казань'), 'lat': 55.0, 'lon': 49.0}, 'lat и lon')):
            with self.assertRaisesRegex(ValueError, 'запись 1.*' + message, msg=str(bad)):
                self.load([bad])
        with self.assertRaisesRegex(ValueError, 'запись 2.*повторяется'):
            self.load([city('Орёл'), city('орел')])
        with self.assertRaisesRegex(ValueError, 'places'):
            self.load([])


if __name__ == '__main__':
    unittest.main()
