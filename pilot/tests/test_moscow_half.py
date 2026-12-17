"""Московский полумарафон: две страницы организатора, кнопка регистрации, цены и старт (17.12.2026)."""
from pathlib import Path
import unittest

from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines
from pilot.official_pages import parse_page

PAGE = (Path(__file__).parent / 'fixtures/moscow-half-2027.html').read_text(encoding='utf-8')
PAGE_5 = (PAGE.replace('Московский полумарафон 21,1 км', 'Московский полумарафон 5 км').replace('4500 рублей', '3500 рублей')
          .replace('Воскресенье, 18', 'Суббота, 17').replace('<strong>09:00', '<strong>10:00')
          .replace('Старт забега на 21,1 км, корпоративной и студенческих эстафет', 'Старт забега на дистанцию 5 км'))


class MoscowHalfTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(id=13, dates=['2027-04-17', '2027-04-18'], state=None,
                         slots=[dict(id=1, km=5), dict(id=2, km=21.1)])

    def parse(self, page=PAGE, key='13', today='2026-12-17'):
        rows = parse_page(page, self.base, event=SOURCE_REGISTRY['official_events'][key], today=today)
        return {row['field']: row for row in rows}

    def test_half_marathon_page_gives_dates_status_price_and_start(self):
        rows = self.parse()
        self.assertEqual(rows['date_range']['observed'], self.base['dates'])
        self.assertEqual((rows['registration']['observed'], rows['registration']['decision']), ('open', 'observed_only'))
        self.assertIn('https://runc.run/race/249/', rows['registration']['evidence'])
        self.assertEqual((rows['price_rub']['slot_id'], rows['price_rub']['observed'], rows['price_rub']['valid_through']),
                         (2, 4500, '2027-01-18'))
        self.assertEqual((rows['slot_start']['slot_id'], rows['slot_start']['observed']), (2, '2027-04-18 09:00'))

    def test_five_kilometre_page_has_its_own_price_and_day(self):
        rows = self.parse(PAGE_5, '13-5km')
        self.assertEqual((rows['price_rub']['slot_id'], rows['price_rub']['observed']), (1, 3500))
        self.assertEqual((rows['slot_start']['slot_id'], rows['slot_start']['observed']), (1, '2027-04-17 10:00'))
        self.assertNotIn('registration', rows)
        with self.assertRaises(ValueError):
            self.parse(PAGE_5)

    def test_full_price_follows_the_published_periods_without_discounts(self):
        for today, price in [('2027-01-18', 4500), ('2027-01-19', 5500), ('2027-03-05', 5500), ('2027-04-17', 6000)]:
            self.assertEqual(self.parse(today=today)['price_rub']['observed'], price, today)

    def test_button_alone_never_opens_registration(self):
        before = self.parse(today='2026-12-16')
        self.assertEqual((before['price_rub']['decision'], before['registration']['decision']), ('review', 'review'))
        for page in (PAGE.replace('https://runc.run/race/249/', '#'), PAGE.replace('https://runc.run/race/249/', 'https://example.org/race/249/'),
                     PAGE.replace('>Зарегистрироваться<', '>Подробнее<'), PAGE.replace('17.12.2026 по 18.01.2027', '17.12.2025 по 18.01.2026')):
            self.assertNotEqual(page, PAGE)
            self.assertEqual(self.parse(page)['registration']['decision'], 'review')

    def test_explicit_closed_status_wins_over_the_button(self):
        page = PAGE.replace('<div class="run-intro__date">', '<div class="run-intro__date">Регистрация закрыта. ')
        self.assertNotEqual(page, PAGE)
        self.assertEqual(self.parse(page)['registration']['observed'], 'closed')

    def test_ambiguous_schedule_gives_no_start(self):
        page = PAGE.replace('Воскресенье, 18', 'Воскресенье, 25')
        self.assertNotEqual(page, PAGE)
        self.assertEqual(self.parse(page)['slot_start']['decision'], 'review')

    def test_both_pages_belong_to_the_same_race(self):
        sources = {s.key: s for s in configured_sources(load_baselines()) if s.key.startswith('official-13')}
        self.assertEqual({key: s.race for key, s in sources.items()},
                         {'official-13': 'Московский полумарафон', 'official-13-5km': 'Московский полумарафон'})
        self.assertIn('registration', sources['official-13'].checks)
        self.assertNotIn('registration', sources['official-13-5km'].checks)


if __name__ == '__main__':
    unittest.main()
