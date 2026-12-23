"""Площадка grom.place: список событий, карточка, повторы и цены (23.12.2026).

Образцы в fixtures/grom — только нужные куски настоящих страниц (карточки списка, шапка,
таблица дистанций, блок «Стоимость», срок регистрации), без контактов и списков участников.
"""
import copy
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.calendar_discovery import parse
from pilot.candidate_cards import extract
from pilot.catalogue_snapshot import load_baselines
from pilot.commercial import parse_grom
from pilot.grom import current_price, read
from pilot.new_races import card_problems, materialize, rules, update
from pilot.platform_routes import route
from pilot.primary_platforms import reviewed_url
from work.course_data import is_relay_course

FIX = Path(__file__).parent / 'fixtures' / 'grom'
NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
SPRING = 'https://grom.place/competitions/vesennij-grom-2027'
AUTUMN = 'https://grom.place/competitions/osennij-grom-2027'
NEW_YEAR = 'Новогодний забег «Первый старт»'
PLACE = 'г. Москва, Новомещерский проезд, д. 15'


def page(name):
    if name == 'home':  # тот же образец списка, что в общих тестах календарей
        return (FIX.parent / 'calendar_discovery' / 'grom-index.source').read_bytes()
    return (FIX / (name + '.html')).read_bytes()


def changed(name, old, new, count=-1):
    text = page(name).decode()
    assert old in text, old
    return text.replace(old, new, count).encode()


def card(name='spring', url=SPRING, title='Весенний гром 2027'):
    return extract(page(name), dict(route(url), name=title, place=PLACE), rules(), NOW)


def finding(key, source, url, day, name='Весенний гром 2027'):
    return dict(id=key, revision='r', category='new', field='date_range', status='pending', race=name, start=day,
                discovery_members=[dict(source=source, url=url, name=name, place=PLACE, date=day)])


def run_update(rows, profiles):
    queue = dict(entries={row['id']: copy.deepcopy(row) for row in rows})
    catalogue = '1|01-01||MOS|||A|R|Другой старт|Казань|||x|https://example.test/|https://example.test/\n'
    pages = {SPRING: page('spring'), AUTUMN: page('autumn')}
    with patch('pilot.race_additions.profiles', return_value=profiles):
        return update(queue, None, catalogue, {}, fetch=pages.__getitem__, now=NOW)


class GromRouteTests(TestCase):
    def test_event_and_registration_addresses_only(self):
        self.assertEqual(route(SPRING), dict(provider='grom', url=SPRING))
        self.assertEqual(route('https://grom.place/competition/registration/244-vesennij-grom-2027')['url'], SPRING)
        for bad in (SPRING + '/members', SPRING + '?tab=1', 'https://grom.place/', 'http://grom.place/competitions/a',
                    'https://grom.place/competition/registration/244-a?disciplineIds%5B0%5D=497'):
            with self.subTest(bad=bad):
                self.assertIsNone(route(bad))
        self.assertTrue(reviewed_url(SPRING))
        self.assertFalse(reviewed_url(SPRING + '/members'))


class GromCalendarTests(TestCase):
    def names(self, data):
        return [f['observed']['name'] for f in parse(data, load_baselines(), key='grom-index')]

    def test_only_new_running_events(self):
        """Лыжи и триатлон пропущены, уже имеющийся №1 не повторяется."""
        baselines = {k: v for k, v in load_baselines().items() if 'гром' not in k.casefold()}
        leads = parse(page('home'), baselines, key='grom-index')
        self.assertEqual([(f['observed']['name'], f['observed']['date']) for f in leads],
                         [('Весенний гром 2027', '2027-04-24'), ('Осенний гром 2027', '2027-10-16')])
        self.assertIn(NEW_YEAR, baselines)

    def test_new_year_event_is_recognised_by_its_address(self):
        baselines = {NEW_YEAR: load_baselines()[NEW_YEAR]}
        self.assertNotIn('Новогодний забег. 2027', [f['observed']['name'] for f in
                         parse(page('home'), baselines, key='grom-index')])

    def test_season_without_runs_is_not_a_failure(self):
        self.assertEqual(self.names(changed('home', 'data-category="run">', 'data-category="skis">')
                                    .replace('Бег'.encode(), 'Лыжи'.encode())), [])

    def test_changed_layout_is_reported(self):
        for old, new in (('data-category="run"', 'data-kind="run"'), ('24 апреля 2027', 'весной 2027'),
                         ('competitions__title', 'competitions__name'), ('data-category="skis"', 'data-category="run"')):
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, 'Grom'):
                self.names(changed('home', old, new))

    def test_unknown_sport_is_reported(self):
        with self.assertRaisesRegex(ValueError, 'Grom'):
            self.names(changed('home', 'Триатлон', 'Ориентирование'))


class GromCardTests(TestCase):
    def test_complete_card(self):
        value = card()
        self.assertEqual(card_problems(value), [])
        self.assertEqual((value['dates'], value['state'], value['kind']), (['2027-04-24', '2027-04-24'], 'open', 'U'))
        self.assertEqual(value['regUrl'], 'https://grom.place/competition/registration/244-vesennij-grom-2027')
        self.assertEqual([(s['name'], s['km'], s['time'], s['price'], s['audience']) for s in value['slots']], [
            ('21 км', 21, '11:00', 2500, 'adult'), ('10 км', 10, '11:00', 1800, 'adult'),
            ('5 км (girls)', 5, '10:00', 1200, 'adult'), ('1 км (kids)', 1, '09:00', 750, 'kids'),
            ('Эстафета (7км+5км+9км)', 21, '11:00', 9000, 'adult')])

    def test_women_kids_and_relay_stay_what_they_are(self):
        detail = materialize(card(), 335, '2026-12-23', dict(route(SPRING)))['detail']
        slots = {s['name']: s for s in detail['slots']}
        self.assertEqual(slots['5 км (girls)']['label'], '5 км, женский старт')
        self.assertEqual(slots['1 км (kids)']['audience'], 'kids')
        self.assertTrue(is_relay_course(slots['Эстафета (7км+5км+9км)']))
        self.assertFalse(is_relay_course(slots['21 км']))

    def test_price_is_taken_only_when_the_page_is_unambiguous(self):
        """Осенью таблицы полумарафона расходятся: продано 416 из 1200 или 16 из 800."""
        value = card('autumn', AUTUMN, 'Осенний гром 2027')
        prices = {s['name']: s.get('price') for s in value['slots']}
        self.assertIsNone(prices['21 км'])
        self.assertEqual((prices['10 км'], prices['Эстафета (6км+7км+8км)']), (2500, 10000))
        table = [(100, 1000), (300, 2000)]
        self.assertEqual(current_price([table], 250), 1000)
        self.assertEqual(current_price([table], 200), 2000)
        self.assertIsNone(current_price([table], None))
        self.assertIsNone(current_price([table, [(200, 1000), (300, 2000)]], 150))
        self.assertEqual(current_price([[(None, 750)], [(500, 750)]], None), 750)

    def test_changed_layout_is_an_error_not_wrong_data(self):
        cases = (('<th>Возраст</th>', '<th>Категория</th>'), ('с 18 лет', 'взрослые'), ('21000м', 'полумарафон'),
                 ('осталось', 'свободно'), ('24 апреля 2027', '24 апреля'), ('disciplineIds', 'ids'),
                 ('от 2500', 'скидка 2500'), ('content="' + SPRING, 'content="' + AUTUMN))
        for old, new in cases:
            data = changed('spring', old, new)
            if old == 'осталось':  # без остатка ступень неизвестна: цена пустая, а не первая из списка
                self.assertNotIn(2500, [c['price'] for c in read(data, SPRING)['courses']])
                continue
            with self.subTest(old=old), self.assertRaises(ValueError):
                read(data, SPRING)
        with self.assertRaisesRegex(ValueError, 'не полностью'):
            read(page('spring')[:-200], SPRING)

    def test_other_sport_is_refused(self):
        data = changed('spring', 'data-category="run"', 'data-category="skis"')
        with self.assertRaisesRegex(ValueError, 'не бег'):
            read(data, SPRING)


class GromAdditionTests(TestCase):
    def test_date_comes_from_the_organizer_not_the_aggregator(self):
        rows = [finding('a', 'probeg-index', 'https://probeg.org/event/1/', '2027-04-17'),
                finding('g', 'grom-index', SPRING, '2027-04-24')]
        state, changes = run_update(rows, {})
        self.assertEqual([(c['start'], c['race']) for c in changes], [('2027-04-24', 'Весенний гром')])
        self.assertEqual(state['entries']['a']['disposition'], 'weekly')

    def test_start_waiting_for_its_reviewed_profile_is_not_added_twice(self):
        profile = dict(provider='reviewed_pages', url=SPRING, detail={}, row='335|04-24||MOS|||U|C|Весенний гром|Москва|Гром|||'
                       + SPRING + '|' + SPRING)
        state, changes = run_update([finding('g', 'grom-index', SPRING, '2027-04-24')], {'335': profile})
        self.assertEqual(changes, [])
        self.assertEqual(state['entries']['g']['disposition'], 'closed')
        self.assertIn('№335', state['entries']['g']['reason'])


    def test_published_start_is_not_offered_again_because_of_the_aggregator_date(self):
        row = finding('a', 'probeg-index', 'https://probeg.org/event/1/', '2027-04-17')
        row['discovery_members'][0]['primary_urls'] = [SPRING]
        catalogue = f'335|04-24||MOS|||U|C|Весенний гром|Москва|Гром|||{SPRING}|{SPRING}\n'
        state, changes = update(dict(entries=dict(a=row)), None, catalogue, {}, fetch=self.fail, now=NOW)
        self.assertEqual((changes, state['entries']['a']['reason']), ([], 'Старт уже есть в календаре'))


class GromDailyCheckTests(TestCase):
    def baseline(self):
        detail = materialize(card(), 335, '2026-12-23', dict(route(SPRING)))['detail']
        return dict(id=335, dates=['2027-04-24', '2027-04-24'], state='open', slots=detail['slots'],
                    links=[SPRING], distances=[], prices={})

    def test_registration_and_prices_of_a_connected_start(self):
        event = dict(provider='grom', url=SPRING, title='Весенний гром', auto=True, prices=True)
        fields = parse_grom(page('spring'), self.baseline(), event=event, today=date(2026, 12, 23))
        self.assertEqual(fields[0]['observed'], 'open')
        self.assertEqual(sorted(f['observed'] for f in fields[1:]), [1200, 1800, 2500, 9000])
        relay = next(s for s in self.baseline()['slots'] if s['km'] == 21 and is_relay_course(s))
        self.assertEqual([f['slot_id'] for f in fields[1:] if f['observed'] == 9000], [relay['id']])
        closed = parse_grom(page('spring'), self.baseline(), event=event, today=date(2027, 4, 22))
        self.assertEqual([f['field'] for f in closed], ['registration'])
        self.assertEqual(closed[0]['decision'], 'review')

    def test_sources_appear_without_another_code_change(self):
        from pilot.commercial import definitions
        sources = {s.key: s for s in definitions({'Весенний гром': self.baseline()})}
        self.assertEqual(sources['official-commerce-335'].checks, ('registration', 'price_rub'))
