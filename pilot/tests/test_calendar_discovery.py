import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.calendar_discovery import URLS, collect, dated, parse
from pilot.check_sources import configured_sources, fetch, load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import classified_discoveries


FIXTURES = Path(__file__).parent / 'fixtures/calendar_discovery'


def sample(key):
    return (FIXTURES / (key + '.source')).read_bytes()


class CalendarDiscoveryTests(TestCase):
    def test_same_city_in_different_names_does_not_suggest_a_duplicate(self):
        key = 'firstbegovoy-index'
        for city in ('Воронеж', 'Нижний Новгород', 'Петропавловск-Камчатский'):
            baseline = {f'MANSTAR {city} 2027': dict(id=999, dates=['2027-06-05']*2, place=city, links=[])}
            html = ('<html><body><select name="sport"><option value="run" selected>Бег</option></select>'
                    '<li><div>22 мая 2027</div><h2>ЗаБег.РФ '+city+'</h2>'
                    '<div class="text-sm text-muted-foreground">'+city+'</div>'
                    '<a href="/events/new-race">Подробнее</a></li></body></html>').encode()
            row = self.leads(key, html, baseline)[0]
            self.assertEqual((row['category'], row['race_id'], row['possible_matches']), ('new', None, []))

    def test_ironstar_child_event_is_distinct_from_published_adult_events_in_same_city(self):
        baselines = {brand+' Воронеж 2027': dict(id=i, dates=['2027-06-05']*2, place='Воронеж',
                     links=['https://iron-star.com/event/'+brand.lower()+'-voronezh-2027'])
                     for i, brand in enumerate(('MANSTAR', 'IRONLADY'), 900)}
        rows = self.leads('ironstar-index', baselines=baselines)
        self.assertEqual([r['name'] for r in rows], ['STARKIDS ВОРОНЕЖ 2027'])
        self.assertEqual((rows[0]['category'], rows[0]['possible_matches']), ('new', []))

    def test_combined_brand_announcement_still_requires_identity_review(self):
        baselines = {brand+' Воронеж 2027': dict(id=i, dates=['2027-06-05']*2, place='Воронеж', links=[])
                     for i, brand in enumerate(('MANSTAR', 'IRONLADY'), 900)}
        html = ('<html><body><select name="sport"><option value="run" selected>Бег</option></select>'
                '<li><div>5 июня 2027</div><h2>Ironlady и Manstar Voronezh 2027</h2>'
                '<div class="text-sm text-muted-foreground">Воронеж</div>'
                '<a href="/events/combined">Подробнее</a></li></body></html>').encode()
        row = self.leads('firstbegovoy-index', html, baselines)[0]
        self.assertEqual(row['category'], 'ambiguous')
        self.assertEqual(set(row['possible_matches']), set(baselines))

    def leads(self, key, data=None, baselines=None):
        return [f['observed'] for f in parse(data if data is not None else sample(key),
                                           baselines or {}, key=key)]

    def test_real_structural_excerpts_of_all_six_sources(self):
        for key in URLS:
            with self.subTest(key=key):
                rows = self.leads(key)
                self.assertTrue(rows)
                self.assertTrue(all(r['date'].startswith('2027-') for r in rows))
                self.assertTrue(all(r['link'].startswith('https://') for r in rows))
                self.assertTrue(all(r['category'] == 'new' for r in rows))

    def test_explicit_card_date_not_title_slug_or_page_heading(self):
        key = 'firstbegovoy-index'
        rows = self.leads(key)
        self.assertEqual(rows[0]['date'], '2027-01-07')
        # The real source uses a 2026 URL for this explicitly 2027 event.
        data = sample(key).replace(b'2027</div>', b'2026</div>')
        self.assertEqual(self.leads(key, data), [])
        for value in ('2027', 'январь 2027', '7 января', '~7 января 2027', '31.02.2027'):
            self.assertIsNone(dated(value))
        self.assertEqual(dated('13–14 февраля 2027, 10:00'), '2027-02-13')

    def test_ironstar_only_standalone_running_and_reviewed_russian_venues(self):
        key = 'ironstar-index'
        rows = self.leads(key)
        self.assertEqual(len(rows), 3)  # Egypt's three running cards excluded.
        self.assertTrue(all(r['place'] == 'Воронеж' for r in rows))
        for brand in (b'SWIMSTAR', b'IRONSTAR', b'INDOOR', b'UNKNOWN'):
            data = sample(key).replace(b'IRONLADY', brand).replace(b'MANSTAR', brand).replace(b'STARKIDS', brand)
            with self.assertRaisesRegex(ValueError, 'no explicitly dated'):
                self.leads(key, data)

    def test_known_date_conflict_and_ambiguous_identity_are_not_new(self):
        key = 'firstbegovoy-index'
        baseline = {'Рождественский забег': {'id': 999, 'dates': ['2027-01-08'] * 2,
                                            'links': [], 'place': 'Ростов-на-Дону'}}
        rows = self.leads(key, baselines=baseline)
        self.assertEqual((rows[0]['category'], rows[0]['race_id']), ('date_conflict', 999))
        baseline['Рождественский забег']['dates'] = ['2027-01-07'] * 2
        self.assertNotIn('2027-01-07', [r['date'] for r in self.leads(key, baselines=baseline)])
        baseline['Рождественский забег']['place'] = 'Тула'
        self.assertEqual(self.leads(key, baselines=baseline)[0]['category'], 'ambiguous')

    def test_old_title_year_and_similar_name_need_editor_not_a_new_race(self):
        key = 'firstbegovoy-index'
        baseline = {'Рождественский забег': {'id': 999, 'dates': ['2027-01-07'] * 2,
                                            'links': [], 'place': 'Ростов-на-Дону'}}
        data = sample(key).replace('Рождественский забег-2027'.encode(), 'Рождественский забег-2026'.encode())
        self.assertEqual(self.leads(key, data, baseline)[0]['category'], 'ambiguous')
        baseline['Рождественский марафон'] = baseline.pop('Рождественский забег')
        self.assertEqual(self.leads(key, baselines=baseline)[0]['category'], 'ambiguous')

    def test_foreign_and_nonrunning_cards_do_not_become_running_leads(self):
        key = 'firstbegovoy-index'
        for original, replacement in [('Ростов-на-Дону', 'Беларусь, Минск'),
                                      ('Рождественский забег-2027', 'Триатлон-2027'),
                                      ('Рождественский забег-2027', 'Скандинавская ходьба-2027')]:
            data = sample(key).replace(original.encode(), replacement.encode())
            self.assertNotIn('2027-01-07', [r['date'] for r in self.leads(key, data)])

    def test_runc_does_not_invent_venue_or_collapse_shared_homepage(self):
        key = 'runc-index'
        rows = self.leads(key)
        self.assertEqual(rows[0]['place'], 'Локация уточняется')
        # Two independent anchored events must survive event_url_key stripping fragments.
        rows.append(dict(rows[0], name='Другой старт', provider_event_id='another', link='https://runc.run/#marathonItem999'))
        report = {'sources': [{'source': key, 'checked_at': '2026-12-09',
                              'fields': [dict(field='race_lead', observed=r) for r in rows]}]}
        ids = [key for key, _ in classified_discoveries(report, {})]
        self.assertEqual(len(ids), len(set(ids)))
        known = self.leads(key, baselines=load_baselines())
        self.assertEqual([r['name'] for r in known], ['Соревнования «Скорость»'])

    def test_hero_city_ids_with_and_without_suffix_and_no_service_hours(self):
        key = 'zabeg-index'
        data = json.loads(sample(key))
        data['values'][0]['public'] = False
        data['values'][1]['event_public_id'] = 'zabeg2026'
        rows = self.leads(key, json.dumps(data).encode())
        self.assertEqual(len(rows), 3)
        self.assertTrue(any(r['provider_event_id'].count('_') == 1 for r in rows))
        fields = parse(sample(key), {}, key=key)
        self.assertEqual({f['field'] for f in fields}, {'race_lead'})
        self.assertNotIn('slot_start', str(fields))

    def test_scope_structure_truncation_and_placeholder_fail_closed(self):
        for key in URLS:
            with self.subTest(key=key), self.assertRaises((ValueError, TypeError)):
                parse(b'<html>maintenance</html>', {}, key=key)
        for key in ('probeg-index', 'firstbegovoy-index'):
            for data in (sample(key)[:-12], sample(key).replace(b' selected', b'')):
                with self.assertRaises(ValueError):
                    parse(data, {}, key=key)
        key = 'getrun-index'
        with self.assertRaisesRegex(ValueError, 'dates disagree'):
            self.leads(key, sample(key).replace(b'23.01.2027', b'24.01.2027'))
        with self.assertRaisesRegex(ValueError, 'dates disagree'):
            self.leads(key, sample(key).replace(b'23.01.2027', b'23.01.2028'))
        with self.assertRaisesRegex(ValueError, 'does not match the calendar counter'):
            self.leads(key, sample(key).replace(b'rc-seg__cnt">6<', b'rc-seg__cnt">7<'))
        for payload in ([], {'values': [None]}, {'values': [dict(public=True, event_public_id='zabeg2027',
                                                              public_id='zabeg2027_1', city=None)]}):
            with self.assertRaises(ValueError):
                self.leads('zabeg-index', json.dumps(payload).encode())

    def test_getrun_rows_keep_kind_place_and_distances(self):
        rows = {r['name']: r for r in self.leads('getrun-index')}
        self.assertNotIn('DAB Vertical Winter Night', rows)  # Забег по лестнице: ни городской, ни трейловый.
        ice = rows['Lake Ice Race']
        self.assertEqual((ice['date'], ice['place'], ice['categories']), ('2027-01-23', 'Миасс', ['trejl']))
        self.assertEqual(ice['distances'], '500 м, 1 км, 3 км, 10 км, 20 км')
        self.assertEqual(ice['link'], 'https://get.run/races/europe/russia/chelyabinskaya/miass/lake-ice-race/')
        self.assertEqual(rows['Солонешное трейл']['categories'], ['trejl'])  # Без типа — по названию.
        self.assertEqual(rows['Зимний полумарафон «Европа-Азия»']['categories'], ['shosse'])

    def test_shared_series_link_is_not_proof_of_same_event(self):
        key = 'firstbegovoy-index'
        lead = self.leads(key)[0]
        baseline = {'Совсем другой забег': {'id': 999, 'dates': ['2027-02-01'] * 2,
                                           'links': [lead['link']], 'place': lead['place']}}
        row = self.leads(key, baselines=baseline)[0]
        self.assertEqual((row['category'], row['race_id']), ('ambiguous', None))

    def test_winter_edition_never_moves_spring_edition_on_shared_series_site(self):
        key = 'probeg-index'
        data = sample(key).replace('Ladoga Winter Trail'.encode(), 'Забег Бештаугорский Крест — Зимний'.encode())
        # Both editions can reference the same organiser page; season beats that link.
        rows = self.leads(key, data)
        winter = next(r for r in rows if 'Бештау' in r['name'])
        baseline = {'Бештаугорский Крест': {'id': 10, 'dates': ['2027-04-03'] * 2,
                                          'links': [winter['link']], 'place': winter['place']}}
        result = next(r for r in self.leads(key, data, baseline) if 'Бештау' in r['name'])
        self.assertEqual((result['category'], result['race_id']), ('ambiguous', None))

    def test_bounded_pagination_preserves_filters_and_rejects_partial_scan(self):
        for key, href in [('firstbegovoy-index', '/events?sport=run&page=2'),
                          ('probeg-index', '?date_region=2&hide_parkruns=1&page=2')]:
            label = 'Следующая →' if key.startswith('first') else '→'
            first = sample(key).replace(b'</body>', f'<a href="{href}">{label}</a></body>'.encode())
            calls = []
            def load(url):
                calls.append(url)
                return sample(key)
            data = collect(key, first, load)
            self.assertEqual(len(calls), 1)
            self.assertTrue(data.endswith(b'</html>'))
            self.assertEqual(len(self.leads(key, data)), len(self.leads(key)))
            with self.assertRaises(TimeoutError):
                collect(key, first, lambda url: (_ for _ in ()).throw(TimeoutError()))
            with self.assertRaises(ValueError):
                collect(key, first, load, max_pages=1)
            with self.assertRaises(ValueError):
                collect(key, first, load, max_bytes=1)
            with self.assertRaisesRegex(ValueError, 'next control'):
                collect(key, first.replace(label.encode(), b'2'), load)
            for bad in ('https://bad.example/?page=2', '?page=2', href.replace('page=2', 'page=1'),
                        href + '&extra=1'):
                with self.assertRaises(ValueError):
                    collect(key, first.replace(href.encode(), bad.encode()), load)

    def test_sources_are_scheduled_and_fetch_collects_pages(self):
        sources = {s.key: s for s in configured_sources(load_baselines())}
        self.assertTrue(set(URLS) <= sources.keys())
        source = sources['firstbegovoy-index']
        with patch('pilot.check_sources.fetch_remote', return_value=sample(source.key)) as remote:
            self.assertEqual(fetch(source, None, None), sample(source.key))
            remote.assert_called_once()
        # No price/registration/distance facts get fabricated from calendar buttons.
        for key in URLS:
            self.assertEqual(sources[key].checks, ())
