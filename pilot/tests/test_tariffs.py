import unittest
from datetime import date

from pilot.check_sources import SOURCE_REGISTRY, SourceError, load_baselines, parse_tariff_schedule
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.prepare_draft import tariff_allows_price


class TariffChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()
        cls.event = SOURCE_REGISTRY['myrace_events']['35']
        cls.race = 'Altai Ultra-Trail'

    def sample(self, second='до конца 2026 г.'):
        labels = list(self.event['price_slots']) + ['kids']
        rows = [['', *labels],
                ['льготная стартовая стоимость: до 06/12 включительно', 4500, 6500, 8500, 11000, 13000, 15500, 1650],
                [second, 5000, 7000, 9500, 12000, 14000, 16500, 1750],
                ['январь-апрель 2027 г.', 5500, 7500, 10500, 13000, 15000, 17500, 1850],
                ['май 2027 г.', 6000, 8000, 11500, 14000, 16000, 18500, 1950],
                ['июнь 2027 г. (до 20.06)', 7000, 9000, 12500, 15000, 17500, 20000, 2500]]
        return '<p>Altai Ultra-Trail 2027</p><table>' + ''.join(
            '<tr>' + ''.join(f'<td>{value}</td>' for value in row) + '</tr>' for row in rows) + '</table>'

    def fields(self, day, html=None):
        return parse_tariff_schedule(html or self.sample(), self.baselines[self.race],
                                     event=self.event, today=date.fromisoformat(day))

    def test_inclusive_boundary_and_year_change(self):
        for day, amount in [('2026-12-06', 4500), ('2026-12-07', 5000), ('2026-12-31', 5000),
                            ('2027-01-01', 5500), ('2027-04-30', 5500), ('2027-05-01', 6000),
                            ('2027-06-20', 7000)]:
            with self.subTest(day=day):
                self.assertEqual(self.fields(day)[0]['observed'], amount)
        with self.assertRaises(SourceError):
            self.fields('2027-06-21')

    def test_changed_format_overlap_empty_and_truncated_prices_require_review(self):
        for html in [self.sample('цены скоро изменятся'), self.sample('декабрь 2026 г.'),
                     self.sample().replace('<td>7000</td>', '<td></td>'),
                     self.sample().replace('<td>7000</td>', '')]:
            with self.subTest(html=html[:80]), self.assertRaises(SourceError):
                self.fields('2026-12-07', html)

    def test_future_tariff_and_failed_source_cannot_prepare_price_patch(self):
        source = dict(source='tariffs-35', race=self.race, url=SOURCE_REGISTRY['tariff_sources']['35'],
                      checked_at='2026-12-06T10:00:00Z', fields=self.fields('2026-12-06'))
        report = {'day': '2026-12-06', 'sources': [source]}
        self.assertFalse(tariff_allows_price(report, self.race, 1, 5000, self.baselines))
        source['fields'] = self.fields('2026-12-07')
        self.assertFalse(tariff_allows_price(report, self.race, 1, 5000, self.baselines))
        report['day'] = '2026-12-07'
        self.assertTrue(tariff_allows_price(report, self.race, 1, 5000, self.baselines))
        source['error'] = 'timeout'
        self.assertFalse(tariff_allows_price(report, self.race, 1, 5000, self.baselines))
        report['sources'] = []
        self.assertFalse(tariff_allows_price(report, self.race, 1, 5000, self.baselines))
