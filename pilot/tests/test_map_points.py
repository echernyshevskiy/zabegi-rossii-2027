import unittest
from urllib.parse import parse_qs, urlsplit

from pilot.map_points import in_region, load_regions, locate, missing, queries, update

ROWS = '\n'.join([
    '# id|from|through|region|lat|lon|...',
    '1|01-01||MOS|55.7|37.5|A|R|С точкой|Москва|Орг||||',
    '2|01-02||MOS|||A|R|Парк|Москва, парк Сосенки|Орг||||',
    '3|01-03||KDA|||T|R|Без города|Карельский перешеек, точка старта уточняется|Орг||||',
    '4|01-04||JPN|||A|R|Токио|Токио, Япония|Орг||||',
    '5|01-05||SIR|||A|R|Сириус|Федеральная территория Сириус|Орг||||',
    '6|01-06||MOS|||A|R|Уже есть|Москва|Орг||||',
])
REGIONS = load_regions()


def fake(answers):
    calls = []

    def fetch(url):
        query = parse_qs(urlsplit(url).query)['q'][0]
        calls.append(query)
        return answers.get(query, [])
    return fetch, calls


def hit(lat, lon, osm_type='way', osm_id=1, display_name='', category='place', kind='city', name=None,
        addresstype=None):
    """Ответ Nominatim; имя объекта по умолчанию — первая часть адреса."""
    return dict(lat=str(lat), lon=str(lon), osm_type=osm_type, osm_id=osm_id, display_name=display_name,
                category=category, type=kind, addresstype=addresstype or kind,
                name=display_name.split(',')[0] if name is None else name)


class MapPointsTests(unittest.TestCase):
    def test_only_russian_races_without_any_point(self):
        found = missing(ROWS, {'6': {}}, REGIONS)
        self.assertEqual([r[0] for r in found], ['2', '3', '5'])

    def test_query_order_and_unknown_start_point(self):
        self.assertEqual(queries('Москва, парк Сосенки'), ['парк Сосенки, Москва', 'Москва'])
        self.assertEqual(queries('Москва, Зеленоград, Панфиловский парк'),
                         ['Панфиловский парк, Зеленоград, Москва', 'Зеленоград, Москва', 'Москва'])
        self.assertEqual(queries('Карельский перешеек, точка старта уточняется', 'Ленинградская область'),
                         ['Карельский перешеек', 'Карельский перешеек, Ленинградская область'])
        self.assertEqual(queries('Федеральная территория Сириус'), ['Сириус'])

    def test_point_outside_the_region_is_rejected_and_next_query_is_tried(self):
        fetch, calls = fake({'парк Сосенки, Москва': [
                                 hit(59.9, 30.3, display_name='Парк Сосенки, Москва')],
                             'Москва': [hit(55.7558, 37.6173, 'relation', 2555133,
                                            display_name='Москва')]})
        result, report = update(ROWS, {'6': {}}, REGIONS, fetch)
        self.assertEqual(result['2'], dict(lat=55.7558, lon=37.6173, precision='area', auto=True,
                                           source='https://www.openstreetmap.org/relation/2555133'))
        self.assertEqual(calls[:2], ['парк Сосенки, Москва', 'Москва'])
        self.assertEqual({r['id']: r['status'] for r in report}, {'2': 'found', '3': 'not_found', '5': 'not_found'})

    def test_partial_match_inside_region_is_rejected(self):
        place = 'Дмитровский район, Ильинское, X Landpark'
        wrong_location = hit(55.889929, 37.525615, 'relation', 445278,
                             display_name='Ильинское, Московская область')
        self.assertTrue(in_region(37.525615, 55.889929, 'MOW', REGIONS))
        fetch, calls = fake({
            'X Landpark, Ильинское, Дмитровский район': [wrong_location],
            'Ильинское, Дмитровский район': [wrong_location],
            'Дмитровский район': [wrong_location],
            'Дмитровский район, Московская область': [wrong_location],
        })
        self.assertIsNone(locate(place, 'MOW', REGIONS, fetch))
        self.assertNotIn('Ильинское', calls)
        self.assertNotIn('X Landpark', calls)

    def test_sirius_is_checked_against_krasnodar_krai(self):
        fetch, _ = fake({'Сириус': [hit(43.41, 39.95, 'relation', 7,
                                        display_name='Сириус, Краснодарский край')]})
        result, _ = update(ROWS, {'6': {}, '2': {}, '3': {}}, REGIONS, fetch)
        self.assertEqual(result['5']['source'], 'https://www.openstreetmap.org/relation/7')

    def test_request_budget_defers_the_rest(self):
        fetch, calls = fake({})
        _, report = update(ROWS, {'6': {}}, REGIONS, fetch, limit=2)
        self.assertEqual(len(calls), 2)
        self.assertIn('deferred', {r['status'] for r in report})

    def test_existing_points_are_kept_and_order_is_numeric(self):
        fetch, _ = fake({'Москва': [hit(55.7558, 37.6173, display_name='Москва')]})
        result, _ = update(ROWS, {'10': {'lat': 1}, '6': {}}, REGIONS, fetch)
        self.assertEqual(list(result), ['2', '6', '10'])
        self.assertEqual(result['10'], {'lat': 1})

class LandmarkRulesTests(unittest.TestCase):
    """Случаи 21.12.2026: точка не должна уехать от названного места."""

    def test_street_with_a_similar_word_is_not_the_district_village(self):
        # Муромский трейл: «1-й Муромский переулок» во Владимире вместо села Татарово.
        street = hit(56.126195, 40.404321, 'way', 166320074, '1-й Муромский переулок, Октябрьский район, Владимир',
                     category='highway', kind='residential')
        village = hit(55.8906, 42.1399, 'node', 5, 'Татарово, городской округ Муром, Владимирская область',
                      kind='village')
        fetch, calls = fake({'село Татарово, Муромский район': [street, village], 'Муромский район': [street]})
        point = locate('Муромский район, село Татарово', 'VLA', REGIONS, fetch)
        self.assertEqual((point['lat'], point['source']), (55.8906, 'https://www.openstreetmap.org/node/5'))
        self.assertNotIn('Муромский район', calls)

    def test_district_centre_is_never_a_landmark(self):
        # Дигория: село не найдено — центр Ирафского района не подставляется.
        district = hit(43.039781, 43.728667, 'relation', 1060631, 'Ирафский район, Северная Осетия — Алания',
                       category='boundary', kind='administrative', addresstype='county')
        fetch, calls = fake({'Ирафский район': [district], 'село Камата, Ирафский район': [district]})
        self.assertIsNone(locate('Ирафский район, село Камата', 'SE', REGIONS, fetch))
        self.assertEqual(calls, ['село Камата, Ирафский район'])
        self.assertEqual(queries('Муромский район'), [])

    def test_airfield_and_bus_stop_are_not_landmarks(self):
        airfield = hit(59.6878, 30.3407, 'way', 1, 'Пушкин, Старогатчинское шоссе, Пушкин, Санкт-Петербург',
                       category='aeroway', kind='aerodrome')
        stop = hit(55.8663, 37.6828, 'node', 2, 'Бабушкинский парк, улица Коминтерна, Москва',
                   category='highway', kind='bus_stop')
        fetch, _ = fake({'Пушкин': [airfield], 'Пушкин, Санкт-Петербург': [airfield]})
        self.assertIsNone(locate('Пушкин', 'SPE', REGIONS, fetch))
        fetch, _ = fake({'Бабушкинский парк, Москва': [stop]})
        self.assertIsNone(locate('Москва, Бабушкинский парк', 'MOS', REGIONS, fetch))

    def test_memorial_park_and_island_are_accepted(self):
        for place, code, answer in (
                ('Пушкин, мемориал «Ополченцы»', 'SPE', hit(59.7452, 30.3897, 'node', 3,
                 'Ополченцы, Петербургское шоссе, Пушкин, Санкт-Петербург', category='historic', kind='memorial')),
                ('Москва, парк Сосенки', 'MOS', hit(55.669, 37.5965, 'way', 4, 'Парк Сосенки, район Котловка, Москва',
                 category='leisure', kind='park')),
                ('Красноярск, остров Отдыха', 'KYA', hit(55.9968, 92.8735, 'relation', 5,
                 'Остров Отдыха, Центральный район, Красноярск', kind='island'))):
            with self.subTest(place):
                fetch, _ = fake({queries(place)[0]: [answer]})
                self.assertIsNotNone(locate(place, code, REGIONS, fetch))

    def test_city_boundary_gives_way_to_the_city_itself(self):
        boundary = hit(55.6255, 37.6063, 'relation', 102269, 'Москва, Центральный федеральный округ',
                       category='boundary', kind='administrative', addresstype='state')
        city = hit(55.7505, 37.6174, 'node', 6, 'Москва, Центральный федеральный округ')
        fetch, _ = fake({'Москва': [boundary, city]})
        self.assertEqual(locate('Москва', 'MOS', REGIONS, fetch)['lat'], 55.7505)
        town = hit(47.4106, 40.1019, 'relation', 7, 'городской округ Новочеркасск, Ростовская область',
                   category='boundary', kind='administrative', addresstype='city')
        fetch, _ = fake({'Новочеркасск': [town]})
        self.assertEqual(locate('Новочеркасск', 'ROS', REGIONS, fetch)['lat'], 47.4106)

    def test_two_far_apart_matches_are_ambiguous(self):
        one = hit(55.89, 42.14, 'node', 8, 'Татарово, городской округ Муром', kind='village')
        two = hit(56.30, 40.60, 'node', 9, 'Татарово, Суздальский район', kind='village')
        fetch, _ = fake({'Татарово': [one, two]})
        self.assertIsNone(locate('Татарово', 'VLA', REGIONS, fetch))


    def test_crimea_is_searched_without_the_country_limit_but_stays_inside_its_outline(self):
        """22.12.2026: в OSM Крым под кодом страны ua, а в Natural Earth его нет среди российских регионов."""
        urls = []

        def fetch(url):
            urls.append(url)
            return [hit(44.9521, 34.1025, 'relation', 3030295, 'Симферополь, Республика Крым')]
        point = locate('Симферополь', 'CR', REGIONS, fetch)
        self.assertEqual(point, dict(lat=44.9521, lon=34.1025, precision='area', auto=True,
                                     source='https://www.openstreetmap.org/relation/3030295'))
        self.assertNotIn('countrycodes', parse_qs(urlsplit(urls[0]).query))
        urls.clear()
        locate('Москва', 'MOS', REGIONS, lambda url: urls.append(url) or [])
        self.assertEqual(parse_qs(urlsplit(urls[0]).query)['countrycodes'], ['ru'])
        # Контур по-прежнему проверяется: одноимённый объект вне Крыма не принимается.
        far = hit(55.7, 37.6, 'relation', 5, 'Симферополь, Москва')
        self.assertIsNone(locate('Симферополь', 'CR', REGIONS, lambda url: [far]))
        for lat, lon in ((44.9521, 34.1025), (44.5121, 33.5990), (44.4988, 34.1689)):
            self.assertTrue(in_region(lon, lat, 'CR', REGIONS))
        self.assertFalse(in_region(30.0, 50.0, 'CR', REGIONS))
        self.assertEqual([r[0] for r in missing('1|03-21||CR|||U|C|Полумарафон|Симферополь|||||\n', {}, REGIONS)], ['1'])


if __name__ == '__main__':
    unittest.main()
