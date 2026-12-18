"""Автоподключение страниц Бегового сообщества: от «Скоро» до цен и статуса."""
from pathlib import Path
import unittest
from unittest.mock import patch

from pilot import check_sources
from pilot.autopilot import classify, normalize, source_rank
from pilot.check_sources import (SOURCE_REGISTRY, Source, SourceError, check_source, configured_sources,
                                load_baselines)
from pilot.review_queue import role_rank
from pilot.runc_pages import event_link, follow, other_day_link, page_url, parse, slot_for

FIXTURES = Path(__file__).parent / 'fixtures'
CALENDAR = (FIXTURES / 'runc-calendar-2027.html').read_text(encoding='utf-8')
PAGE = (FIXTURES / 'moscow-half-2027.html').read_text(encoding='utf-8')
HALF = dict(titles=('Московский полумарафон',), occurrence=None)
APRIL = dict(titles=('Забег «Апрель»',), occurrence=None)
TILES = ('<div class="day-tiles-list"><a class="day-tiles-item" href="https://moscowhalf5km.runc.run">17</a>'
         '<a class="day-tiles-item day-tiles-item--active">18</a></div>')


def half(**changes):
    return dict(dict(id=13, dates=['2027-04-17', '2027-04-18'], state=None, links=[],
                     slots=[dict(id=1, km=5), dict(id=2, km=21.1)]), **changes)


def read(page=PAGE, base=None, today='2026-12-17', **options):
    rows = parse(CALENDAR, base or half(), companion=page, today=today, **HALF, **options)
    return {row['field']: row for row in rows}


class RuncPagesTests(unittest.TestCase):
    def test_soon_is_a_signal_and_never_a_question(self):
        self.assertIsNone(event_link(CALENDAR, **APRIL))
        rows = parse(CALENDAR, half(), companion=None, **APRIL)
        price = next(r for r in rows if r['field'] == 'price_rub')
        self.assertTrue(price['not_published'])
        self.assertEqual([(r['field'], r['observed']) for r in rows if r is not price],
                         [('registration_signal', 'Скоро'), ('regulation_links', [])])

    def test_published_event_is_found_by_its_calendar_panel(self):
        self.assertEqual(event_link(CALENDAR, **HALF), 'https://moscowhalf.runc.run/')
        for target in ('https://example.org/', 'http://moscowhalf.runc.run/',
                       'https://runc.run.example.org/', 'https://moscowhalf.runc.run/admin/'):
            self.assertIsNone(page_url(target), target)
            with self.assertRaises(SourceError):
                event_link(CALENDAR.replace('https://moscowhalf.runc.run/', target), **HALF)

    def test_page_gives_status_full_price_and_start_for_the_catalogue_distance(self):
        rows = read()
        self.assertEqual((rows['registration']['observed'], rows['registration']['explicit']), ('open', True))
        self.assertEqual((rows['price_rub']['slot_id'], rows['price_rub']['observed'],
                          rows['price_rub']['valid_through']), (2, 4500, '2027-01-18'))
        self.assertEqual((rows['slot_start']['slot_id'], rows['slot_start']['observed']),
                         (2, '2027-04-18 09:00'))
        self.assertNotIn('date_range', rows)
        self.assertNotIn('registration', read(registration=False))

    def test_current_price_update_does_not_restore_retired_price_expiry(self):
        baseline = half(slots=[dict(id=1, km=5, price=3000), dict(id=2, km=21.1, price=4000)])
        report = dict(day='2026-12-17', sources=[dict(
            source='runningcommunity-page-13', race='Московский полумарафон', url='https://runc.run/',
            companion_url='https://moscowhalf.runc.run/', checked_at='2026-12-17T12:00:00+03:00',
            fields=list(read(base=baseline).values()))])
        changes, _ = normalize(report, {'Московский полумарафон': baseline}, SOURCE_REGISTRY)
        price = next(change for change in changes if change['field'] == 'price_rub')
        result = classify([price], day='2026-12-17', auto_apply='on')
        self.assertEqual(len(result['automatic']), 1)
        self.assertNotIn('price_until', result['automatic'][0])

    def test_each_distance_tab_keeps_its_own_price(self):
        fee = PAGE[PAGE.index('<div class="info-content" id="fee21">'):
                   PAGE.index('<div class="info-content" id="card-3670">')]
        tabs = ('<ul><li data-run-page-tab-item="1"><span>21,1 км</span></li>'
                '<li data-run-page-tab-item="2"><span>5 км</span></li></ul>'
                f'<div data-run-page-tab-content="1">{fee}</div>'
                f'<div data-run-page-tab-content="2">{fee.replace("4500 рублей", "3500 рублей")}</div>')
        page = PAGE.replace(fee, tabs).replace('run-intro-distances__item">21,1 км',
                                               'run-intro-distances__item">21,1 км • 5 км')
        rows = parse(CALENDAR, half(), companion=page, today='2026-12-17', **HALF)
        self.assertEqual({r['slot_id']: r['observed'] for r in rows if r['field'] == 'price_rub'},
                         {2: 4500, 1: 3500})

    def test_unknown_distance_wrong_day_and_other_event_never_change_the_card(self):
        strange = read(base=half(slots=[dict(id=1, km=5)]))
        self.assertEqual((strange['price_rub']['decision'], strange['registration']['decision']),
                         ('review', 'review'))
        moved = read(PAGE.replace('17 апреля - 18 апреля 2027', '24 апреля - 25 апреля 2027'))
        self.assertEqual(moved['registration']['decision'], 'review')
        self.assertEqual(moved['price_rub']['decision'], 'review')
        self.assertNotIn('not_published', moved['price_rub'])
        with self.assertRaises(SourceError):
            read(PAGE.replace('Московский полумарафон 21,1 км', 'Ночной забег'))
        with self.assertRaises(SourceError):
            read(PAGE.replace('17 апреля - 18 апреля 2027', '25 апреля - 26 апреля 2026')
                 .replace('Московский полумарафон 21,1 км', ''))

    def test_absent_price_block_differs_from_unreadable_price(self):
        absent = read(PAGE.replace('>Стоимость<', '>Информация<'))['price_rub']
        self.assertTrue(absent['not_published'])
        malformed = read(PAGE.replace('4500 рублей', 'по запросу'))['price_rub']
        self.assertEqual(malformed['decision'], 'review')
        self.assertNotIn('not_published', malformed)

    def test_relay_and_rounded_marathon_lengths(self):
        base = half(slots=[dict(id=1, km=42), dict(id=2, km=10, name='Эстафета', disciplineCode='run-relay'),
                           dict(id=3, km=10)])
        self.assertEqual([(slot_for(label, base) or {}).get('id')
                          for label in ('42,2 км', '10 км', '21,1 км', 'эстафета')], [1, 3, None, None])

    def test_second_day_page_is_followed_from_the_first_one(self):
        self.assertEqual(other_day_link(PAGE + TILES), 'https://moscowhalf5km.runc.run/')
        self.assertIsNone(other_day_link(PAGE))
        first = PAGE + TILES
        second = PAGE.replace('21,1 км', '5 км').replace('4500 рублей', '3500 рублей')
        pages = {'https://runc.run/': CALENDAR, 'https://moscowhalf.runc.run/': first,
                 'https://moscowhalf5km.runc.run/': second}

        def page(companion=None):
            return lambda url: Source('x-event', None, url, 'text/html', None, (), companion=companion)

        source = Source('runningcommunity-page-13-day2', 'Московский полумарафон', 'https://runc.run/',
                        'text/html',
                        lambda data, base, *, companion: parse(data, base, companion=companion,
                                                               registration=False, today='2026-12-17', **HALF),
                        (), companion=follow(page(follow(page(), other_day_link)),
                                             lambda data: event_link(data, **HALF)))
        with patch.object(check_sources, 'fetch', side_effect=lambda source, *_: pages[source.url].encode()):
            result = check_source(source, half(), None)
            self.assertNotIn('error', result)
            self.assertEqual(result['companion_url'], 'https://moscowhalf5km.runc.run/')
            self.assertEqual([f['observed'] for f in result['fields'] if f['field'] == 'price_rub'], [3500])
            pages['https://moscowhalf.runc.run/'] = PAGE
            alone = check_source(source, half(), None)
            self.assertNotIn('companion_url', alone)
            self.assertEqual([f['field'] for f in alone['fields']],
                             ['registration_signal', 'price_rub', 'regulation_links'])
            self.assertTrue(next(f for f in alone['fields'] if f['field'] == 'price_rub')['not_published'])

    def test_every_community_race_without_a_manual_entry_is_connected(self):
        races = load_baselines()
        sources = {s.key: s for s in configured_sources(races) if s.key.startswith('runningcommunity-page-')}
        manual = {key.split('-')[0] for key in SOURCE_REGISTRY['official_events']}
        for race_id in SOURCE_REGISTRY['community_events']:
            self.assertEqual(f'runningcommunity-page-{race_id}' in sources, race_id not in manual, race_id)
        self.assertLessEqual({'runningcommunity-page-59', 'runningcommunity-page-59-day2'}, sources.keys())
        for source in sources.values():
            self.assertIn('price_rub', source.checks)
        self.assertEqual(source_rank('runningcommunity-page-40', 'https://runc.run/', SOURCE_REGISTRY), 1)
        self.assertEqual(role_rank('price_rub', 'runningcommunity-page-40'), 2)


if __name__ == '__main__':
    unittest.main()
