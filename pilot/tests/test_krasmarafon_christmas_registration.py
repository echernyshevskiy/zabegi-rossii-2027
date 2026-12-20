from datetime import date
from pathlib import Path
import unittest

from pilot.commercial import definitions


class KrasmarafonChristmasRegistration(unittest.TestCase):
    def test_current_event_header_is_the_only_soldout_evidence(self):
        fixture = Path(__file__).parent / 'fixtures/commercial/krasmarafon-289.html'
        baseline = {'id': 289, 'dates': ['2027-01-07'] * 2, 'state': 'closed', 'slots': []}
        name = 'Рождественский полумарафон в Красноярске'
        source = next(s for s in definitions({name: baseline}) if s.key == 'official-commerce-289')
        self.assertIsNone(source.companion)
        self.assertEqual(source.checks, ('registration',))
        page = fixture.read_text(encoding='utf8')
        fields = source.parse(page, baseline, today=date(2026, 12, 21))
        self.assertEqual([(f['field'], f['observed'], f['explicit']) for f in fields],
                         [('registration', 'soldout', True)])

        for content, today in (
            (page, date(2027, 1, 7)),
            (page.replace('МЕСТ НЕТ :(', 'Регистрация') + '<p>МЕСТ НЕТ</p>', date(2026, 12, 21)),
            (page.replace('class="t-btn ', 'hidden class="t-btn '), date(2026, 12, 21)),
        ):
            with self.subTest(today=today, content=content):
                result = source.parse(content, baseline, today=today)
                self.assertEqual(result[0]['decision'], 'review')
        with self.assertRaises(ValueError):
            source.parse(page.replace('2027', '2026'), baseline, today=date(2026, 12, 21))
