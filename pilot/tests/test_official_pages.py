from copy import deepcopy
from email.message import Message
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock

from pilot.check_sources import (SOURCE_REGISTRY, SourceError, configured_sources,
                                fetch_remote, load_baselines, parse_reviewed_regulation, MAX_BYTES)
from pilot.official_pages import parse_page, parse_hero_city
from pilot.review_queue import role_rank
from pilot.field_freshness import report_facts

FIXTURES=Path(__file__).parent/'fixtures'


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
        baselines={v['id']:v for v in load_baselines().values()}
        for key,event in SOURCE_REGISTRY['official_events'].items():
            fields=parse_page(fixtures[key],baselines[int(key)],event=event)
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
            self.assertEqual(role_rank('date_range','official-'+key)>0,key!='122')
            if key in ('22','72','76'):
                self.assertEqual(next(f for f in fields if f['field']=='registration')['observed'],'soldout')

    def test_identity_year_invalid_date_and_wrong_pages_fail_closed(self):
        for html in [self.html.replace('Example 2027','Another 2027'),
                     self.html.replace('10 апреля 2027','10 апреля 2026'),
                     self.html.replace('10 апреля 2027','31 апреля 2027'),'<h1>Error 503</h1>']:
            with self.assertRaises(SourceError):self.parse(html)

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
        # Зарубежные старты (код страны «W-…») робот пока не читает: страницы не на русском, цены не в рублях.
        # Их сверяют вручную по официальным сайтам; см. AGENTS.md, раздел о зарубежных стартах.
        rows=(Path(__file__).parents[2]/'work/races.txt').read_text(encoding='utf-8-sig').splitlines()
        abroad={row.split('|')[8] for row in rows if row[:1].isdigit() and row.split('|')[3].startswith('W-')}
        self.assertEqual(set(baselines)-names-abroad,set())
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


if __name__=='__main__':unittest.main()
