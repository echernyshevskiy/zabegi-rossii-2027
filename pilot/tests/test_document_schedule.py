from copy import deepcopy
from datetime import date
import gzip,json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from pilot.tests.course_baseline import before_approved_facts
from pilot.check_sources import load_baselines,Source,make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_schedule import profiles,extract_schedule,attach,signature
from pilot.review_queue import update_queue
from pilot.catalog_patch import apply_field
from pilot.field_freshness import update_freshness
from pilot.document_monitor import update,document_key

class ScheduleTests(TestCase):
    def setUp(self):
        self.baselines=before_approved_facts(load_baselines());self.byid={str(v['id']):dict(v,name=n) for n,v in self.baselines.items()}
        self.profiles=profiles();self.cases={c['race_id']:c for c in json.loads(gzip.decompress((Path(__file__).parent/'fixtures/document-schedules.json.gz').read_bytes()))}

    def parse(self,rid='67',text=None,race=None,profile=None):
        return extract_schedule(text or self.cases[rid]['text'],race or self.byid[rid],profile or self.profiles[rid])

    def test_real_documents_expected_dates_starts_and_conflicting_programme_year(self):
        self.assertEqual(len(self.cases),8)
        for rid,case in self.cases.items():
            with self.subTest(rid=rid):
                result=self.parse(rid)
                self.assertEqual(result['fields'][0]['observed'],case['dates'])
                times={str(f['slot_id']):f['observed'] for f in result['fields'] if f['field']=='slot_start'}
                self.assertEqual(times,case['times'])
                self.assertEqual(len(result['issues']),case['issues'])
        self.assertEqual(self.parse('65')['issues'],[])

    def test_observed_date_and_time_are_read_from_text_not_known_constants(self):
        result=self.parse(text=self.cases['67']['text'].replace('27 февраля 2027','28 февраля 2027').replace('12:00','12:17'))
        self.assertEqual(result['fields'][0]['observed'],['2027-02-28']*2)
        self.assertEqual(next(f for f in result['fields'] if f.get('slot_id')==1)['observed'],'2027-02-28 12:17')

    def test_tariffs_laws_opening_and_registration_are_not_start_times(self):
        self.assertFalse(any(f['field']=='slot_start' for f in self.parse('26')['fields']))
        text=' '.join(self.cases['67']['text'].split()).replace('12:00 - Старт для участников дистанции 10 km','12:00 - Выдача стартовых пакетов 10 km')
        result=self.parse(text=text)
        self.assertNotIn(1,[f.get('slot_id') for f in result['fields']])
        self.assertTrue(any(i.get('slot_id')==1 for i in result['issues']))

    def test_conflicting_times_waves_midnight_and_changed_slot_identity_fail_closed(self):
        for extra in ['12:01 - Старт для участников дистанции 10 km']:
            result=self.parse(text=self.cases['67']['text']+' '+extra)
            self.assertNotIn(1,[f.get('slot_id') for f in result['fields']])
        for value in ['00:00','24:00','25:00','12:61']:
            result=self.parse(text=self.cases['67']['text'].replace('12:00',value))
            self.assertNotIn(1,[f.get('slot_id') for f in result['fields']])
        race=deepcopy(self.byid['67']);race['slots'][0]['km']=11
        self.assertNotIn(1,[f.get('slot_id') for f in self.parse(race=race)['fields']])

    def report(self,rid='67'):
        p=self.profiles[rid];race=self.byid[rid];at='2026-12-08T08:00:00Z'
        fields=self.parse(rid)['fields']
        derived=dict(source='regulation-schedule-'+rid,race=race['name'],url=p['url'],checked_at=at,fields=fields,document_edition='a'*64,extractor_signature=signature(p))
        return dict(sources=[],document_schedules=[derived],day='2026-12-08')

    def test_new_start_enters_queue_with_evidence_but_needs_explicit_approval(self):
        report=self.report();q,fresh=update_queue(report,self.baselines,{}, {})
        item=q['entries']['67:slot_start:course-1']
        self.assertEqual(item['status'],'pending');self.assertIsNone(item['current'])
        self.assertIn('Старт',item['proposal_evidence']['fragment'])
        self.assertEqual(item['proposal_evidence']['slot_id'],1)
        self.assertEqual(item['proposal_evidence']['document_edition'],'a'*64)

    def test_approval_is_scoped_to_document_edition_and_extractor_version(self):
        r=self.report();q,_=update_queue(r,self.baselines,{},{});key='67:slot_start:course-1'
        decisions={key:dict(revision=q['entries'][key]['revision'],outcome='approve')}
        approved,_=update_queue(r,self.baselines,q,decisions);self.assertEqual(approved['entries'][key]['status'],'approved')
        for name in ['document_edition','extractor_signature']:
            changed=deepcopy(r);changed['document_schedules'][0][name]='b'*64
            again,_=update_queue(changed,self.baselines,approved,decisions)
            self.assertEqual(again['entries'][key]['status'],'pending')

    def test_stronger_unchanged_document_suppresses_platform_placeholder(self):
        r=self.report('116');race=self.byid['116']
        source=Source('russiarunning-test',race['name'],'https://example.org/event','text/plain',None,('slot_start',))
        old='2027-02-14 10:30'
        field=dict(make_field('slot_start','2027-02-14 10:00',old,'platform','21К'),slot_km=21,slot_code='21km',slot_id=4)
        r['sources']=[dict(source=source.key,race=source.race,url=source.url,fields=[field],checked_at='2026-12-08T08:00:00Z')]
        with patch('pilot.review_queue.configured_sources',return_value=[source]):q,_=update_queue(r,self.baselines,{}, {})
        self.assertEqual(q['entries']['116:slot_start:course-4']['status'],'resolved')

    def test_read_failure_keeps_previous_question_and_cannot_apply_an_old_approval(self):
        r=self.report();q,_=update_queue(r,self.baselines,{},{});key='67:slot_start:course-1'
        broken=deepcopy(r);broken['document_schedules'][0].update(error='timeout',fields=[])
        after,fresh=update_queue(broken,self.baselines,q,{})
        self.assertEqual(after['entries'][key]['revision'],q['entries'][key]['revision']);self.assertNotIn(key,fresh)

    def test_slot_id_disambiguates_two_equal_distances_when_applying_approved_start(self):
        race=self.byid['116'];detail=dict(slots=deepcopy(race['slots']))
        for slot in detail['slots']:slot.pop('time',None)
        item=dict(field='slot_start',current=None,proposed='2027-02-13 22:45',proposal_evidence=dict(slot_km=15,slot_id=3))
        self.assertTrue(apply_field(item,[],detail,race))
        self.assertEqual(next(s for s in detail['slots'] if s['id']==3)['time'],'22:45')
        self.assertNotIn('time',next(s for s in detail['slots'] if s['id']==2))

    def test_real_document_flows_through_monitor_and_queue_without_a_second_download(self):
        from pilot.check_sources import configured_sources
        p=self.profiles['67'];race=self.byid['67']
        source=next(s for s in configured_sources(self.baselines) if s.key==p['source'])
        at='2026-12-08T08:00:00Z'
        report=dict(sources=[dict(source=source.key,race=source.race,url=source.url,checked_at=at,
            fields=[make_field('regulation_links',[dict(url=p['url'],label='Положение')],None,'link')])],
            day='2026-12-08',snapshot='test',status='complete',trigger='morning')
        calls=[]
        def loader(url,hosts):calls.append(url);return self.cases['67']['text'].encode(),'text/plain'
        with patch('pilot.document_schedule.profiles',return_value={'67':p}),patch('pilot.document_monitor.configured_sources',return_value=[source]):
            state=update(report,{race['name']:race},{},{},loader=loader)
        self.assertEqual(calls,[p['url']]);self.assertEqual(len(report['sources']),1)
        self.assertEqual(report['schedule_summary']['starts'],3)
        info=state['races']['67']['latest'][document_key(p['url'])]
        self.assertNotIn('_text',info);self.assertNotIn('_page_starts',info)
        q,_=update_queue(report,self.baselines,{}, {})
        self.assertEqual(q['entries']['67:slot_start:course-1']['status'],'pending')
        # A failed source does not recycle extracted facts as a new successful check.
        broken=deepcopy(report);broken['sources'][0].pop('fields');broken['sources'][0]['error']='503'
        with patch('pilot.document_schedule.profiles',return_value={'67':p}):
            attach(broken,state,{race['name']:race},{('67',document_key(p['url']))})
        self.assertIn('error',broken['document_schedules'][0]);self.assertEqual(broken['document_schedules'][0]['fields'],[])
        for failure in ['missing_link','wrong_source_url','wrong_season','changed_edition','deferred','changed_rule']:
            with self.subTest(failure=failure):
                current=deepcopy(report);saved=deepcopy(state);key=document_key(p['url']);verified={('67',key)}
                info=saved['races']['67']['latest'][key]
                if failure=='missing_link':current['sources'][0]['fields'][0]['observed']=[]
                if failure=='wrong_source_url':current['sources'][0]['url']='https://example.org/another'
                if failure=='wrong_season':info['validation']='wrong_season'
                if failure=='changed_edition':info['edition']='b'*64
                if failure=='deferred':verified=set()
                if failure=='changed_rule':info['schedule']['rule_signature']='b'*64
                with patch('pilot.document_schedule.profiles',return_value={'67':p}):
                    attach(current,saved,{race['name']:race},verified)
                self.assertIn('error',current['document_schedules'][0])

    def test_programme_year_conflict_creates_one_editorial_question_not_four_time_guesses(self):
        r=self.report('65');derived=r['document_schedules'][0]
        text=' '.join(self.cases['65']['text'].split()).replace('Воскресенье 31 января 2027','Воскресенье 31 января 2026')
        result=self.parse('65',text=text);issues=result['issues']
        self.assertEqual(len(issues),4)
        self.assertTrue(all('2026' in i['fragment'] for i in issues))
        derived['fields']=result['fields']
        derived['fields'].append(make_field('schedule_review',{'needs_review':issues},{},'В программе 31.01.2026'))
        q,_=update_queue(r,self.baselines,{}, {})
        pending=[v for v in q['entries'].values() if v['status']=='pending']
        self.assertEqual(sum(v['field']=='schedule_review' for v in pending),1)
        self.assertFalse(any(v['field']=='slot_start' for v in pending))

    def test_pdf_page_evidence_survives_whitespace_normalization(self):
        text=self.cases['67']['text'];start=text.index('3.1.')
        result=extract_schedule(text,self.byid['67'],self.profiles['67'],[0,start])
        self.assertTrue(all(f['page']==2 for f in result['fields']))

    def test_structural_change_with_no_date_does_not_confirm_any_times(self):
        result=self.parse(text=self.cases['67']['text'].replace('Дата проведения','День мероприятия'))
        self.assertEqual(result['fields'],[]);self.assertEqual(result['issues'][0]['field'],'date_range')

    def test_failed_extract_does_not_refresh_a_previous_confirmation(self):
        r=self.report('116');first=update_freshness(r,self.baselines,{}, {})
        key=next(k for k,v in first['fields'].items() if v['source']=='regulation-schedule-116' and v['target']=='116:slot_start:course-4')
        broken=deepcopy(r);broken['document_schedules'][0].update(error='unreadable',fields=[],checked_at='2026-12-09T08:00:00Z')
        again=update_freshness(broken,self.baselines,first,{})
        self.assertEqual(again['fields'][key],first['fields'][key])
