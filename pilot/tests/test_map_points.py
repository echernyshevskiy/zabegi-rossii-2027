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


def hit(lat, lon, osm_type='way', osm_id=1, display_name=''):
    return dict(lat=str(lat), lon=str(lon), osm_type=osm_type, osm_id=osm_id,
                display_name=display_name)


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


if __name__ == '__main__':
    unittest.main()
