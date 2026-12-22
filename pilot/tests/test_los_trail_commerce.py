from pathlib import Path
import unittest

from pilot.commercial import definitions


class LosTrailCommerce(unittest.TestCase):
    """«Лось. Трейл» (№275): цены страницы Limetime привязаны к постоянным номерам дистанций (22.12.2026)."""

    NAME = 'Лось. Трейл'
    BASELINE = {
        'id': 275,
        'dates': ['2027-01-09'] * 2,
        'state': 'open',
        'slots': [
            {'id': 1, 'km': 15.0, 'name': '15K'},
            {'id': 2, 'km': 7.0, 'name': '7К'},
        ],
    }

    def source(self):
        return next(s for s in definitions({self.NAME: self.BASELINE}) if s.key == 'limetime-commerce-275')

    def test_registration_rows_are_bound_to_permanent_ids(self):
        page = (Path(__file__).parent / 'fixtures/commercial/limetime-275.html').read_text(encoding='utf8')
        fields = self.source().parse(page, self.BASELINE)
        self.assertEqual({f['slot_id']: f['observed'] for f in fields if f['field'] == 'price_rub'},
                         {1: 3190, 2: 3190})
        self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), 'open')

    def test_changed_row_label_is_not_guessed(self):
        page = (Path(__file__).parent / 'fixtures/commercial/limetime-275.html').read_text(encoding='utf8')
        changed = page.replace('15K — 3190', '16K — 3190')
        fields = self.source().parse(changed, self.BASELINE)
        self.assertEqual({f['slot_id'] for f in fields if f['field'] == 'price_rub' and f.get('slot_id')}, {2})


if __name__ == '__main__':
    unittest.main()
