import unittest

from pilot.official_pages import parse_page

RACE = {'id': 97, 'dates': ['2027-05-10', '2027-05-10'],
        'slots': [{'id': 1, 'km': 5}, {'id': 2, 'km': 10, 'price': 1400}, {'id': 3, 'km': 21.1}]}
TABLE = b'''<html><body><h1>Medovy 2027</h1><div class="date">10.05.2027 09:00:00</div>
<p>Sroki oplaty 5 km 10 km 21 km 01.10.2026 do 31.12.2026 1100 1400 1500
01.01.2027 do 14.03.2027 1400 1700 2000 15.03.2026 do 25.04.2027 1700 2000 2500 Na meste 2000 2200 3000</p></body></html>'''
EVENT = {'url': 'https://example.test/', 'identity': {'selector': 'h1', 'pattern': 'Medovy 2027'},
         'date': {'selector': '.date', 'pattern': r'^(?P<date>\d{2}\.\d{2}\.20\d{2})\s+\d{2}:\d{2}:\d{2}$'},
         'prices': [{'selector': 'body', 'start': 'Sroki oplaty', 'end': 'Na meste',
                     'row': r'(?P<from>\d{2}\.\d{2}\.\d{4})\s+do\s+(?P<through>\d{2}\.\d{2}\.\d{4})\s+(?P<p5>\d+)\s+(?P<p10>\d+)\s+(?P<p21>\d+)',
                     'columns': {'p5': 1, 'p10': 2, 'p21': 3}}]}


def prices(today, data=TABLE, event=EVENT):
    return {f['slot_id']: f for f in parse_page(data, RACE, event=event, today=today) if f['field'] == 'price_rub'}


class OfficialPagePrices(unittest.TestCase):
    def test_current_period_gives_one_price_per_course(self):
        got = prices('2026-12-14')
        self.assertEqual({sid: f['observed'] for sid, f in got.items()}, {1: 1100, 2: 1400, 3: 1500})
        self.assertEqual((got[1]['valid_from'], got[1]['valid_through']), ('2026-10-01', '2026-12-31'))
        self.assertEqual((got[1]['decision'], got[2]['decision']), ('observed_only', 'unchanged'))
        self.assertEqual(got[3]['slot_km'], 21.1)

    def test_latest_started_period_wins_over_organiser_year_typo(self):
        # Третья строка начинается «15.03.2026» и накрывает первые две; действует начавшаяся последней.
        self.assertEqual({sid: f['observed'] for sid, f in prices('2027-02-01').items()}, {1: 1400, 2: 1700, 3: 2000})
        self.assertEqual(prices('2027-03-20')[1]['observed'], 1700)

    def test_no_period_today_is_a_question(self):
        got = prices('2027-05-09')
        self.assertTrue(all(f['decision'] == 'review' for f in got.values()))

    def test_two_prices_for_the_same_period_are_a_question(self):
        data = TABLE.replace(b'Na meste', b'01.10.2026 do 31.12.2026 1200 1400 1500 Na meste')
        got = prices('2026-12-14', data)
        self.assertEqual(got[1]['decision'], 'review')
        self.assertEqual(got[2]['observed'], 1400)

    def test_prices_need_the_current_season_first(self):
        data = TABLE.replace(b'10.05.2027', b'10.05.2026')
        with self.assertRaises(Exception):
            prices('2026-12-14', data)


if __name__ == '__main__':
    unittest.main()
