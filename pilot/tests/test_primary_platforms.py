from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest import TestCase

from pilot.discovery_primary import target, update
from pilot.primary_platforms import route, reviewed_url, racetime, russiarunning


FIXTURES = Path(__file__).parent / 'fixtures/primary_platforms'
NOW = datetime(2026, 12, 10, 1, tzinfo=timezone.utc)


def data(name): return (FIXTURES / (name + '.source')).read_bytes()


def lime_expected():
    return dict(name='Зимний трейл «Лось Трейл»', place='Калуга · Калужская', url='https://racetime.online/Kaluga_beg/losi2027')


def row(key, *, name='Зимний трейл «Лось Трейл»', place='Калуга · Калужская', primary='https://racetime.online/Kaluga_beg/losi2027'):
    return dict(status='pending', category='new', start='2027-01-09', discovery_members=[
        dict(id=key, source='probeg-index', name=name, place=place, date='2027-01-09',
             url='https://probeg.org/event/107148/', primary_urls=[primary])])


class PrimaryPlatformTests(TestCase):
    def test_known_event_routes_not_series_or_tracking_credentials(self):
        found = route('https://reg.russiarunning.com/event/Example2027?utm_source=website')
        self.assertEqual(found['code'], 'Example2027')
        self.assertTrue(reviewed_url(found['url']))
        self.assertEqual(route('https://events.run-rus.com/event/Example2027'), found)
        for url in ('https://reg.russiarunning.com/series/Example', 'https://racetime.online/organizer',
                    'http://racetime.online/a/b', 'https://racetime.online:invalid/a/b',
                    'https://racetime.online.attacker.example/a/b', 'https://user:pass@racetime.online/a/b',
                    'https://racetime.online/a/b?city=other'):
            self.assertIsNone(route(url))
        self.assertFalse(reviewed_url('https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=x&other=y'))

    def test_primary_links_are_used_but_aggregator_is_not_primary(self):
        candidate = row('one')
        self.assertEqual(target(candidate)['provider'], 'racetime')
        self.assertEqual(target(candidate)['url'], lime_expected()['url'])
        candidate['discovery_members'][0]['primary_urls'] = []
        self.assertIsNone(target(candidate))
        candidate['discovery_members'][0]['primary_urls'] = [lime_expected()['url'], 'https://reg.russiarunning.com/event/Other2027']
        self.assertEqual(target(candidate)['provider'], 'ambiguous_links')

    def test_real_limetime_core_confirms_without_publishing_offers_or_service_hours(self):
        facts = racetime(data('racetime'), lime_expected())
        self.assertEqual(facts['dates'], ['2027-01-09']*2)
        self.assertEqual(facts['place'], 'Калуга')
        self.assertEqual(facts['distances_km'], [])
        self.assertNotIn('registration', facts)
        self.assertNotIn('start_time', facts)
        self.assertNotIn('price', facts)

    def test_limetime_scope_year_name_country_cancelled_and_visible_date(self):
        for original, replacement in [(b'2027-01-09', b'2026-01-09'),
                                      (b'EventScheduled', b'EventCancelled'),
                                      (b'OfflineEventAttendanceMode', b'OnlineEventAttendanceMode'),
                                      (b'"RU"', b'"BY"'), (b'losi2027', b'other2027'),
                                      ('9 января 2027'.encode(), '10 января 2027'.encode()),
                                      (b'</html>', b'')]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                racetime(data('racetime').replace(original, replacement), lime_expected())
        with self.assertRaises(ValueError): racetime(data('racetime'), dict(lime_expected(), name='Другой забег Калуга'))
        with self.assertRaises(ValueError): racetime(data('racetime'), dict(lime_expected(), place='Москва'))
        # An unrelated matching date in the footer cannot repair event metadata.
        raw = data('racetime').replace('9 января 2027'.encode(), '10 января 2027'.encode())
        raw = raw.replace(b'</body>', '<footer><p>9 января 2027, Калуга</p></footer></body>'.encode())
        with self.assertRaises(ValueError): racetime(raw, lime_expected())

    def test_direct_aggregator_link_skips_only_the_name_match(self):
        # 18.12.2026: «Оренбургский полумарафон» у агрегатора и «Полумарафон Оренбург 2027» на площадке.
        found = target(row('one'))
        self.assertEqual((found['direct'], found['date']), (True, '2027-01-09'))
        direct = dict(lime_expected(), name='Совсем другое название', direct=True, date='2027-01-09')
        self.assertEqual(racetime(data('racetime'), direct)['dates'], ['2027-01-09'] * 2)
        with self.assertRaises(ValueError):
            racetime(data('racetime'), dict(lime_expected(), name='Совсем другое название'))
        for broken in (dict(direct, place='Москва'),):  # город сверяется и для прямой ссылки
            with self.assertRaises(ValueError):
                racetime(data('racetime'), broken)
        with self.assertRaises(ValueError):  # чужой сезон в названии тоже
            racetime(data('racetime').replace('ЛОСЬ. ТРЕЙЛ'.encode(), 'ЛОСЬ. ТРЕЙЛ 2026'.encode()), direct)
        own = dict(row('two'), discovery_members=[dict(row('two')['discovery_members'][0],
                                                        source='myrace-index', url=lime_expected()['url'], primary_urls=[])])
        self.assertNotIn('direct', target(own))  # находка с самой площадки — обычная сверка названия

    def test_direct_link_with_other_city_spelling_needs_region_and_exact_name(self):
        from pilot.primary_platforms import identity
        def check(name, place, candidate, where):
            return identity(name, place, dict(name=candidate, place=where, direct=True))
        # Тот же регион, другой населённый пункт площадки: место — с площадки, название сверяется строго.
        self.assertEqual(check('Степной Волк 2027', 'Оренбург', 'Трейловый забег «Степной Волк»', 'Андреевка · Оренбургская'), 'Оренбург')
        self.assertEqual(check('Trail "Дикая Коза"', 'Звягинки, Орловская обл', 'Трейл «Дикая Коза»', 'Орел · Орловская'),
                         'Звягинки, Орловская обл')
        # У площадки нет своего города: место — из карточки агрегатора с полным названием региона.
        self.assertEqual(check('Симферопольский полумарафон 2027', 'Парк имени Ю.А. Гагарина', 'Симферопольский полумарафон', 'Симферополь · Крым'),
                         'Симферополь, Республика Крым')
        self.assertEqual(check('ДИГОРИЯ УЛЬТРА ТРЕЙЛ 2027', 'РСО-Алания', 'Трейл-забег «O-Trail. Дигория Ультра Трейл»',
                               'Камата · Северная Осетия-Алания'), 'Камата, Северная Осетия')
        for args in [('Пулково — Пушкин', 'г. Пушкин', 'Пробег «Пулково — Пушкин»', 'Пулково · Санкт-Петербург'),  # другой город
                     ('Trail "Дикая Коза"', 'Тула', 'Трейл «Дикая Коза»', 'Орел · Орловская'),  # другой регион
                     ('Другой забег', 'Звягинки, Орловская обл', 'Трейл «Дикая Коза»', 'Орел · Орловская'),  # другое название
                     ('VII горный трейл «Ромашка»', '', 'VII Трейловый забег «Ромашка»', 'Слюдорудник · Челябинская')]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                check(*args)
        with self.assertRaises(ValueError):  # без прямой ссылки город обязателен
            identity('Степной Волк 2027', 'Оренбург', dict(name='Трейловый забег «Степной Волк»', place='Андреевка · Оренбургская'))

    def test_rr_requires_exact_code_running_explicit_year_name_and_city(self):
        expected = dict(code='ROZhDESTVENSKIYZABEG2027', name='Пробег «А побегать?» — «Рождественский»', place='Москва')
        facts = russiarunning(data('rr-rozhdestvo'), expected)
        self.assertEqual(facts['dates'], ['2027-01-07']*2)
        self.assertTrue(facts['regulation_links'])
        self.assertEqual(facts['distances_km'], [])
        for field, value in [('code', 'wrong'), ('disciplineCode', 'triathlon'), ('beginDate', '2026-01-07T10:00:00'),
                             ('title', 'Совсем другой забег'), ('title', 'РОЖДЕСТВЕНСКИЙ ЗАБЕГ — отменён'), ('place', 'Тула')]:
            payload = json.loads(data('rr-rozhdestvo')); payload[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                russiarunning(json.dumps(payload).encode(), expected)

    def test_reviewed_otrail_brand_alias_does_not_generalize_to_other_brands(self):
        payload = json.loads(data('rr-otrail'))
        expected = dict(code=payload['code'], name='Забег «O-TRAIL. Эстафета поколений»', place='Лермонтов · Ставропольский край')
        self.assertTrue(russiarunning(json.dumps(payload).encode(), expected))
        payload['title'] = 'X-trail ЭСТАФЕТА ПОКОЛЕНИЙ 2027'
        with self.assertRaises(ValueError): russiarunning(json.dumps(payload).encode(), expected)

    def test_budget_rotation_reaches_later_candidates_even_after_cache_expiry(self):
        queue = dict(entries={'a': row('a'), 'b': row('b', primary='https://racetime.online/ti/ChristmasRace2027')})
        calls = []
        def load(url): calls.append(url); return data('racetime')
        first = update(queue, load=load, now=NOW, max_requests=1)
        self.assertEqual(calls, [lime_expected()['url']])
        calls.clear()
        second = update(queue, first, load=load, now=NOW+timedelta(hours=8), max_requests=1)
        self.assertEqual(calls, ['https://racetime.online/ti/ChristmasRace2027'])
        self.assertEqual(second['entries']['a']['latest']['status'], 'deferred')
        self.assertEqual(second['entries']['a']['last_success'], first['entries']['a']['last_success'])

    def test_conflicting_primary_date_is_not_confirmation_and_queue_stays_unchanged(self):
        candidate = row('one'); candidate['start'] = '2027-01-10'
        queue = dict(entries={'one': candidate}); original = deepcopy(queue)
        state = update(queue, load=lambda url: data('racetime'), now=NOW)
        self.assertEqual(state['entries']['one']['latest']['status'], 'date_conflict')
        self.assertNotIn('last_success', state['entries']['one'])
        self.assertEqual(queue, original)
