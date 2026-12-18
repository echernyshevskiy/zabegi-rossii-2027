import json
import unittest
from datetime import date

from pilot.check_sources import parse_toplist, parse_hard_calendar, parse_season_watch
from pilot.validate_draft_prices import changed_prices


class ToplistChecks(unittest.TestCase):
    url = 'https://toplist.run/race/example-2027'

    def sample(self, current='3000 ₽', notice='С 15.03 — 4000 ₽', year=2027):
        event = {'@type': 'Event', 'name': f'Пример {year}', 'url': self.url,
                 'startDate': f'{year}-04-11', 'endDate': f'{year}-04-11'}
        return (f'<title>Пример {year}</title><script type="application/ld+json">'
                + json.dumps(event) + '</script><div class="race-distance-card">'
                '<div class="race-distance-card__title">7.8 км / +145 м</div>'
                f'<div class="distance-registration-card__price">{current}</div>'
                f'<div class="distance-price-notice__item">{notice}</div></div>')

    def parse(self, day, **kwargs):
        baseline = {'dates': ['2027-04-11']*2, 'slots': [{'id': 1, 'km': 7.8, 'price': 2900}],
                    'prices': {7.8: 2900}}
        return parse_toplist(self.sample(**kwargs), baseline, url=self.url,course_ids={'7.8 км / +145 м':1,'10 км':2}, today=date.fromisoformat(day))

    def test_unpublished_offer_requires_explicit_platform_sentinels(self):
        html = self.sample().split('<div class="distance-registration-card__price"')[0] + '</div>'
        pool = []
        def ref(value):
            pool.append(value)
            return len(pool) - 1
        tariff = ref(dict(type=ref(None), scenarios=ref([])))
        course = dict(id=ref(1), length=ref(7.8), distanceDate=ref('2027-04-11'),
                      isRegistrationOpen=ref(0), slotNumber=ref(0), registrationsCount=ref(None),
                      slotPrice=ref(-1), slotPriceScenario=tariff, isArbitrarySlotPrice=ref(0))
        distances = ref([ref(course)])
        ref(dict(id=ref(1), name=ref('Пример 2027'), slug=ref('example-2027'),
                 beginDate=ref('2027-04-11'), endDate=ref('2027-04-11'),
                 isRegistrationOpen=ref(0), distances=distances))
        baseline = dict(dates=['2027-04-11'] * 2, slots=[dict(id=1, km=7.8)], prices={})
        def read():
            page = html + '<script type="application/json" id="__NUXT_DATA__">' + json.dumps(pool) + '</script>'
            return parse_toplist(page, baseline, url=self.url, today=date(2026, 12, 16))
        self.assertEqual({f['field'] for f in read() if f.get('not_published')}, {'price_rub', 'registration'})
        del course['slotPrice']
        self.assertFalse(any(f.get('not_published') for f in read()))

    def test_current_price_and_next_price_are_not_confused(self):
        field = self.parse('2027-03-14')[1]
        self.assertEqual(field['observed'], 3000)
        self.assertEqual(field['valid_through'], '2027-03-14')
        self.assertEqual(field['decision'], 'candidate')
        self.assertEqual(self.parse('2027-03-15')[1]['decision'], 'review')
        self.assertEqual(self.parse('2027-03-14', notice='цена зависит от числа мест')[1]['decision'], 'review')

    def test_wrong_season_and_wrong_event_are_rejected(self):
        with self.assertRaises(ValueError):
            self.parse('2026-12-07', year=2026)
        with self.assertRaises(ValueError):
            parse_toplist(self.sample(), {}, url='https://toplist.run/race/other-2027')

    def test_minimum_or_invalid_price_preserves_date_and_other_prices(self):
        for amount in ('от 1000 ₽', '1000 EUR', '1000–2000 ₽'):
            html = self.sample(current=amount, notice='')
            html += ('<div class="race-distance-card">'
                     '<div class="race-distance-card__title">10 км</div>'
                     '<div class="distance-registration-card__price">4000 ₽</div></div>')
            baseline = {'dates': ['2027-04-11']*2,
                        'slots': [{'id': 1, 'km': 7.8}, {'id': 2, 'km': 10}], 'prices': {}}
            fields = parse_toplist(html, baseline, url=self.url,course_ids={'7.8 км / +145 м':1,'10 км':2}, today=date(2026, 12, 9))
            self.assertEqual(fields[0]['decision'], 'unchanged')
            prices = [f for f in fields if f['field'] == 'price_rub']
            self.assertEqual(prices[0]['decision'], 'review')
            self.assertEqual(prices[0]['slot_id'], 1)
            self.assertNotIsInstance(prices[0]['observed'], int)
            self.assertEqual(prices[1]['observed'], 4000)
            self.assertFalse(any(f['field'] == 'price_until' for f in fields))

    def test_deadline_is_attached_only_to_the_same_current_price(self):
        fields = self.parse('2027-03-14', current='2900 ₽')
        end = next(f for f in fields if f['field'] == 'price_until')
        self.assertEqual((end['slot_id'], end['price_rub'], end['observed']),
                         (1, 2900, '2027-03-14'))
        self.assertTrue(end['tariff_verified'])
        self.assertFalse(any(f['field'] == 'price_until' for f in self.parse('2027-03-14')))
        self.assertFalse(any(f['field'] == 'price_until' for f in
                             self.parse('2027-03-15', current='2900 ₽')))

    def test_unpadded_tariff_dates_and_year_boundary(self):
        html = self.sample(notice='С 1.01 — 4000 ₽').replace('2027-04-11', '2027-01-30')
        baseline = {'dates': ['2027-01-30']*2, 'slots': [{'id': 1, 'km': 7.8, 'price': 2900}],
                    'prices': {7.8: 2900}}
        field = parse_toplist(html, baseline, url=self.url,course_ids={'7.8 км / +145 м':1,'10 км':2}, today=date(2026, 12, 7))[1]
        self.assertEqual(field['decision'], 'candidate')
        self.assertEqual(field['valid_through'], '2026-12-31')
        self.assertEqual(field['observed'], 3000)
        self.assertEqual(parse_toplist(html, baseline, url=self.url,course_ids={'7.8 км / +145 м':1,'10 км':2}, today=date(2027, 1, 1))[1]['decision'], 'review')
        for notice in ('С 31.02 — 4000 ₽', 'С 1.01.2028 — 4000 ₽', 'С 1.01 — от 4000 ₽',
                       'С 1.01 — 4000 EUR'):
            self.assertEqual(self.parse('2026-12-07', notice=notice)[1]['decision'], 'review')

    def test_hard_calendar_requires_the_date_of_the_exact_card(self):
        baseline = {'dates': ['2027-05-01']*2}
        sample = ('<title>Серия HARD TRAIL 2027</title><div><span>HARD TRAIL | MUD</span>'
                  '<span>1 мая 2027</span></div><div><span>HARD TRAIL | ROCK</span>'
                  '<span>5 июня 2027</span></div>')
        fields = parse_hard_calendar(sample, baseline, title='HARD TRAIL | MUD')
        self.assertEqual(fields[0]['decision'], 'unchanged')
        with self.assertRaises(ValueError):
            parse_hard_calendar(sample, baseline, title='HARD TRAIL | SAND')

    def test_season_watch_does_not_promote_last_year_or_footer_year(self):
        for text in ('<title>Open Band 2026</title><p>Правила 2027</p>',
                     '<title>Open Band 2026</title><h2>Сезон 2027</h2>'):
            field = parse_season_watch(text, {}, title='Open Band', url='https://openband.run/')[0]
            self.assertEqual(field['observed']['announced'], 'Сезон 2027' in text)

    def test_season_watch_allows_series_short_name_before_the_year(self):
        # 18.12.2026 openband.run: «РЕГИСТРАЦИЯ НА СЕЗОН OBT 2027», заголовок сайта ещё «2026».
        for heading, announced in (('РЕГИСТРАЦИЯ НА СЕЗОН OBT 2027 УЖЕ СЕГОДНЯ', True), ('Сезон OBT 2026', False),
                                   ('Забеги до 2027', False), ('Сезон в 2027', False)):
            text = f'<title>Open Band Трейлы 2026</title><h2>{heading}</h2>'
            field = parse_season_watch(text, {}, title='Open Band', url='https://openband.run/')[0]
            self.assertEqual(field['observed']['announced'], announced, heading)

    def test_season_watch_accepts_reviewed_spelling_of_the_same_organizer(self):
        # 17.12.2026 zelrun.com сменил заголовок «ЗЕЛРАН» на «ZELRUN 2027», и источник покраснел.
        from pilot.check_sources import SOURCE_REGISTRY
        event = SOURCE_REGISTRY['season_watches']['zelrun']
        for heading, announced in (('ZELRUN 2027', True), ('ЗЕЛРАН 2027', True), ('ZELRUN', False), ('ЗЕЛРАН 2026', False)):
            field = parse_season_watch(f'<title>{heading}</title>', {}, **event)[0]
            self.assertEqual((field['observed']['organizer'], field['observed']['announced']), ('ЗЕЛРАН', announced))
        with self.assertRaises(ValueError):
            parse_season_watch('<title>Другой сайт 2027</title>', {}, **event)

    def test_price_recheck_uses_permanent_ids_and_rejects_combined_length_changes(self):
        before = {'Race': {'slots': [{'id': 4, 'km': 10, 'price': 4000}]}}
        after = {'Race': {'slots': [{'id': 4, 'km': 10, 'price': 4500}]}}
        self.assertEqual(changed_prices(before, after), [('Race', 4, 10, 4500)])
        after['Race']['slots'][0]['km'] = 11
        with self.assertRaises(ValueError):
            changed_prices(before, after)
