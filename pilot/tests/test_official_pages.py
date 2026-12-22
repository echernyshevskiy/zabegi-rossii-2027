from copy import deepcopy
from datetime import datetime, timezone
from email.message import Message
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock

from pilot.check_sources import (SOURCE_REGISTRY, SourceError, configured_sources,
                                fetch, fetch_remote, load_baselines, parse_reviewed_regulation, MAX_BYTES, MAX_DOCUMENT_BYTES)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.official_pages import parse_page, parse_hero_city, parse_hero_formats
from pilot.review_queue import role_rank
from pilot.field_freshness import report_facts

FIXTURES=Path(__file__).parent/'fixtures'
VOLYN_FIXTURE = FIXTURES / 'commercial' / 'volyn-292.html'
VOLYN_BASELINE = {
    'id': 292, 'dates': ['2027-01-23'] * 2, 'links': ['https://edge-ultra.ru/frost'],
    'slots': [{'id': 1, 'km': 60}, {'id': 2, 'km': 30}, {'id': 3, 'km': 15}],
}


class HeroLeagueFormats(unittest.TestCase):
    def test_public_running_tariffs_exclude_walking_and_preserve_permanent_ids(self):
        now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
        base = {r['id']: r for r in load_baselines().values()}
        sources = {s.key: s for s in configured_sources(load_baselines())}
        for rid in (28, 88):
            with self.subTest(rid=rid):
                raw = (FIXTURES / f'hero-formats-{rid}.json').read_bytes()
                event = SOURCE_REGISTRY['heroleague_formats'][str(rid)]
                source = sources[f'heroleague-formats-{rid}']
                fields = parse_hero_formats(raw, base[rid], event=event, now=now)
                self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), 'open')
                prices = {f['slot_id']: f['observed'] for f in fields if f['field'] == 'price_rub' and f.get('slot_id') is not None}
                self.assertEqual(prices, {1: 2400, 2: 3600, 3: 4440, 4: 5400} if rid == 88 else {})
                self.assertIn('price_rub', source.checks)

    def test_zelenogradsk_requires_the_reviewed_ticket_and_its_admission_age(self):
        from pilot.course_additions import proposals

        now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
        base = deepcopy(next(r for r in load_baselines().values() if r['id'] == 28))
        event = SOURCE_REGISTRY['heroleague_formats']['28']
        payload = json.loads((FIXTURES / 'hero-formats-28.json').read_bytes())
        base['slots'] = [slot for slot, _, _ in proposals(28, '2026-12-20')]
        fields = parse_hero_formats(json.dumps(payload), base, event=event, now=now)
        inventory = next(f['observed'] for f in fields if f['field'] == 'course_inventory')
        self.assertEqual([(r['catalog_id'], r['km']) for r in inventory], [(1, 1), (2, 5), (3, 10), (4, 21.1)])
        self.assertEqual([s['minAge'] for s in base['slots']], [6, 16, 18, 18])
        self.assertTrue(all(s.get('audience', 'adult') == 'adult' for s in base['slots']))
        links = next(f['observed'] for f in fields if f['field'] == 'regulation_links')
        self.assertEqual(links[0]['url'], SOURCE_REGISTRY['regulations']['28']['url'])
        self.assertEqual({f['slot_id'] for f in fields if f['field'] == 'price_rub'}, {1, 2, 3, 4})

        payload['values'][0]['age_max'] = 17
        payload['values'][1]['age_min'] = 18
        base['slots'][2]['sourceBinding']['code'] = 'other-ticket'
        fields = parse_hero_formats(json.dumps(payload), base, event=event, now=now)
        inventory = next(f['observed'] for f in fields if f['field'] == 'course_inventory')
        self.assertEqual([(r.get('catalog_id'), r['km']) for r in inventory], [(None, 10), (4, 21.1)])
        self.assertEqual({f['slot_id'] for f in fields if f['field'] == 'price_rub'}, {4})

    def test_price_requires_same_event_exact_course_and_available_athlete_slot(self):
        now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
        base = next(r for r in load_baselines().values() if r['id'] == 88)
        event = SOURCE_REGISTRY['heroleague_formats']['88']
        payload = json.loads((FIXTURES / 'hero-formats-88.json').read_bytes())
        row = next(r for r in payload['values'] if r['public_id'] == 'doroga2027_5')
        row['tickets_left']['athlete'] = 0
        fields = parse_hero_formats(json.dumps(payload), base, event=event, now=now)
        self.assertNotIn(2, {f.get('slot_id') for f in fields if f['field'] == 'price_rub'})
        row['tickets_left']['athlete'] = 5
        row['distances'][0]['distance'] = 5100
        fields = parse_hero_formats(json.dumps(payload), base, event=event, now=now)
        self.assertNotIn(2, {f.get('slot_id') for f in fields if f['field'] == 'price_rub'})
        row['event_city']['public_id'] = 'other-city'
        with self.assertRaises(SourceError):
            parse_hero_formats(json.dumps(payload), base, event=event, now=now)


class OfficialPages(unittest.TestCase):
    def setUp(self):
        self.base=dict(id=999,dates=['2027-04-10']*2,state='open',slots=[])
        self.event=dict(identity=dict(selector='h1',pattern='Example 2027'),
                        date=dict(selector='#event-date',pattern=r'^(?P<date>.+)$'),
                        registration=dict(selector='#registration'))
        self.html='<h1>Example 2027</h1><p id="event-date">10 апреля 2027</p><p id="registration">Регистрация открыта</p>'

    def parse(self,html):
        return parse_page(html,self.base,event=self.event)

    def test_all_real_html_layouts_and_explicit_limits(self):
        fixtures=json.loads(gzip.decompress((FIXTURES/'official-pages.json.gz').read_bytes()))
        fixtures['68']=(FIXTURES/'commercial'/'golden-68.html').read_text(encoding='utf-8')
        fixtures['292'] = VOLYN_FIXTURE.read_text(encoding='utf-8')
        fixtures['98'] = (FIXTURES/'official_edge_ultra_alol.html').read_text(encoding='utf-8')
        baselines={v['id']:v for v in load_baselines().values()}
        baselines[292] = VOLYN_BASELINE
        for key,event in SOURCE_REGISTRY['official_events'].items():
            if key in ('13','13-5km'):continue  # своя копия страницы: test_moscow_half.py
            fields=parse_page(fixtures[key],baselines[int(key)],event=event)
            if key=='98':  # без даты события: у каждой карточки дистанции своя дата, см. test_times_2026_12_22.py
                self.assertEqual({f['slot_id'] for f in fields if f['field']=='slot_start' and f['decision']!='review'},
                                 {r['id'] for r in event['starts']})
                continue
            if 'date' not in event:
                self.assertEqual(key,'65')
                self.assertEqual([f['field'] for f in fields],['regulation_links'])
                self.assertEqual(fields[0]['observed'][0]['url'],
                                 'https://taigatrail.run/upload/uf/3f3/Reglament_Belyy_2027.pdf')
                continue
            dates=next(f for f in fields if f['field']=='date_range')
            if key=='14':self.assertEqual(dates['decision'],'review')
            elif key=='122':
                self.assertEqual(dates['decision'],'review')
                self.assertIsInstance(dates['observed'],list)
                source=next(s for s in configured_sources(load_baselines()) if s.key=='official-122')
                report={'sources':[dict(source=source.key,race=source.race,url=source.url,
                                        checked_at='2026-12-07T20:00:00Z',fields=fields)]}
                self.assertFalse(list(report_facts(report,load_baselines(),{})))
            else:self.assertEqual(dates['observed'],baselines[int(key)]['dates'],key)
            # Volyn validates the season for prices. Its date still comes from the reviewed profile.
            self.assertEqual(role_rank('date_range','official-'+key)>0,key not in ('122','292'))
            if key in ('22','72','76'):
                self.assertEqual(next(f for f in fields if f['field']=='registration')['observed'],'soldout')

    def test_volyn_checkout_price_excludes_crossed_out_tariff(self):
        source = next(s for s in configured_sources({"Volyn' Ultra Trail": VOLYN_BASELINE})
                      if s.key == 'official-292')
        page = VOLYN_FIXTURE.read_text(encoding='utf-8')

        def amounts(html):
            fields = source.parse(html, VOLYN_BASELINE, today='2026-12-21')
            return {f['slot_id']: f['observed'] for f in fields
                    if f['field'] == 'price_rub' and f['decision'] != 'review'}

        self.assertEqual(amounts(page), {1: 7000, 2: 4700, 3: 3900})
        self.assertEqual(amounts(page.replace("15K VOLYN' LIGHT", 'Новый маршрут 5 км')), {1: 7000, 2: 4700})
        self.assertEqual(amounts(page.replace('href="#order"', 'href="#"')), {})

    def test_identity_year_invalid_date_and_wrong_pages_fail_closed(self):
        for html in [self.html.replace('Example 2027','Another 2027'),
                     self.html.replace('10 апреля 2027','10 апреля 2026'),
                     self.html.replace('10 апреля 2027','31 апреля 2027'),'<h1>Error 503</h1>']:
            with self.assertRaises(SourceError):self.parse(html)

    def test_garden_ring_uses_open_team_tariff_and_exact_registration_button(self):
        raw = json.loads(gzip.decompress((FIXTURES/'official-pages.json.gz').read_bytes()))['24']
        base = next(r for r in load_baselines().values() if r['id'] == 24)
        event = SOURCE_REGISTRY['official_events']['24']
        fields = parse_page(raw, base, event=event, today='2026-12-18')
        self.assertEqual({f['slot_id']: f['observed'] for f in fields if f['field'] == 'price_rub'},
                         {1: 3500, 2: 30000})
        self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), 'open')

        fields = parse_page(raw, base, event=event, today='2027-01-19')
        self.assertEqual(next(f['observed'] for f in fields if f.get('slot_id') == 2), 35000)
        fields = parse_page(raw.replace('/race/247/', '/race/999/'), base, event=event, today='2026-12-18')
        self.assertEqual(next(f['decision'] for f in fields if f['field'] == 'registration'), 'review')

    def test_tariff_dates_are_not_event_dates(self):
        fields=self.parse(self.html+'<p>Цена до 20 апреля 2027, затем дороже с 21 апреля 2027</p>')
        self.assertEqual(fields[0]['observed'],self.base['dates'])

    def test_conflicting_event_dates_or_registration_status_do_not_choose_first(self):
        fields=self.parse(self.html+'<p id="event-date">11 апреля 2027</p>')
        self.assertTrue(all(f['decision']=='review' for f in fields))
        fields=self.parse(self.html+'<p id="registration">Регистрация закрыта</p>')
        self.assertEqual(fields[-1]['decision'],'review')

    def test_missing_date_cannot_confirm_registration_in_an_unknown_season(self):
        fields=self.parse(self.html.replace('id="event-date"','id="old-date"'))
        self.assertTrue(all(f['decision']=='review' for f in fields))

    def test_checkout_button_is_not_open_registration(self):
        fields=self.parse(self.html.replace('Регистрация открыта','<a href="/checkout">Зарегистрироваться</a>'))
        self.assertEqual(fields[-1]['decision'],'review')

    def test_programme_header_does_not_shorten_a_multiday_event(self):
        self.event['date_scope']='programme_header'
        self.base['dates']=['2027-04-09','2027-04-10']
        self.assertEqual(self.parse(self.html)[0]['decision'],'review')

    def test_hero_api_identity_season_and_hidden_clock(self):
        event=SOURCE_REGISTRY['hero_api_events']['88']
        raw=json.loads((FIXTURES/'hero-doroga.json').read_text(encoding='utf-8'))
        fields=parse_hero_city(json.dumps(raw),dict(dates=['2027-01-31']*2),event=event)
        self.assertEqual([f['field'] for f in fields],['date_range'])
        for update in [dict(public_id='doroga2026'),dict(start_time='2026-01-31T06:00:00'),dict(public=False)]:
            changed=deepcopy(raw);changed['values'][0].update(update)
            with self.assertRaises(SourceError):parse_hero_city(json.dumps(changed),self.base,event=event)

    def test_changed_document_no_longer_confirms_reviewed_dates(self):
        document=SOURCE_REGISTRY['regulations']['68']
        fields=parse_reviewed_regulation(b'changed document',self.base,document=document)
        self.assertEqual([f['field'] for f in fields],['regulation_revision'])
        self.assertEqual(fields[0]['decision'],'candidate')

    def test_all_149_races_have_a_source_but_not_necessarily_all_fields(self):
        baselines=load_baselines();sources=configured_sources(baselines)
        names={s.race for s in sources if s.race}
        self.assertEqual(set(baselines)-names,set())
        caldera=[s for s in sources if s.key=='regulation-50'][0]
        self.assertEqual(caldera.checks,('regulation_revision',))
        self.assertNotIn('price_rub',next(s for s in sources if s.key=='official-93').checks)

    def test_gzip_api_is_bounded_and_corruption_is_an_error(self):
        source=next(s for s in configured_sources(load_baselines()) if s.key=='heroleague-api-88')
        def read(data):
            response=MagicMock();response.status=200;response.read.return_value=data
            headers=Message();headers['Content-Type']='application/json';headers['Content-Encoding']='gzip'
            headers['Content-Length']=str(len(data));response.headers=headers
            opener=MagicMock();opener.open.return_value.__enter__.return_value=response
            return fetch_remote(source,opener)
        self.assertEqual(read(gzip.compress(b'{"values":[]}')),b'{"values":[]}')
        self.assertEqual(len(read(gzip.compress(b'x'*(MAX_BYTES+100)))),MAX_BYTES+1)
        with self.assertRaises(SourceError):read(b'bad gzip')

    def test_only_a_regulation_may_exceed_the_page_size_limit(self):
        sources={s.key:s for s in configured_sources(load_baselines())}
        def read(key,size):
            data=b'%PDF-'+b'x'*(size-5);source=sources[key]
            response=MagicMock();response.status=200;response.read.side_effect=lambda n:data[:n]
            headers=Message();headers['Content-Type']=source.media_type;headers['Content-Length']=str(size)
            response.headers=headers
            opener=MagicMock();opener.open.return_value.__enter__.return_value=response
            return len(fetch(source,opener,None))
        self.assertEqual(read('regulation-9',MAX_BYTES+100),MAX_BYTES+100)
        self.assertEqual(read('regulation-9',MAX_DOCUMENT_BYTES),MAX_DOCUMENT_BYTES)
        with self.assertRaises(SourceError):read('regulation-9',MAX_DOCUMENT_BYTES+1)
        with self.assertRaises(SourceError):read('heroleague-api-88',MAX_BYTES+1)


if __name__=='__main__':unittest.main()
