from pathlib import Path
import unittest

from pilot.commercial import definitions


class RostovSotkaCommerce(unittest.TestCase):
    def test_registration_tickets_are_bound_to_permanent_adult_ids(self):
        fixture = Path(__file__).parent / 'fixtures/commercial/limetime-271.html'
        baseline = {
            'id': 271,
            'dates': ['2027-10-17'] * 2,
            'state': 'open',
            'slots': [
                {'id': 1, 'km': 10, 'name': '10 км'},
                {'id': 2, 'km': 100, 'name': '100 км'},
                {'id': 3, 'km': 2, 'name': '2 км (женщины)'},
                {'id': 4, 'km': 3, 'name': '3 км (мужчины)'},
                {'id': 5, 'km': 50, 'name': '50 км'},
            ],
        }
        name = 'X Ростовская сотка-Открытый чемпионат г. Ростова-на-Дону по бегу на 100 км'
        source = next(s for s in definitions({name: baseline}) if s.key == 'limetime-commerce-271')
        page = fixture.read_text(encoding='utf8')
        for content, expected in (
            (page, {1: 1300, 2: 2200, 3: 650, 4: 650, 5: 1800}),
            (page.replace('10 км — 1300 ₽', 'Любая дистанция — 1300 ₽'),
             {2: 2200, 3: 650, 4: 650, 5: 1800}),
        ):
            with self.subTest(expected=expected):
                fields = source.parse(content, baseline)
                self.assertEqual({f['slot_id']: f['observed'] for f in fields if f['field'] == 'price_rub'},
                                 expected)
                self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), 'open')
