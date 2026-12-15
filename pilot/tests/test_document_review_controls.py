from copy import deepcopy
from concurrent.futures import Future
from functools import partial
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from pilot.check_sources import SOURCE_REGISTRY,Source,load_baselines,make_field,parse_reviewed_regulation,check_source
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_monitor import inspect,update,compact,document_key
from pilot.review_queue import update_queue
from pilot.auto_apply_replay import normalize
from pilot.auto_apply import classify
from pilot.scope_policy import legacy_scope


class VisualReviewTests(TestCase):
    def setUp(self):
        self.rule=deepcopy(SOURCE_REGISTRY['document_visual_reviews'][0])
        self.data=b'%PDF-reviewed-scan';self.rule['sha256']=sha256(self.data).hexdigest()
        self.aliases=[compact('Первый старт')]

    def read(self,*,rule=None,url=None,data=None,pages=4,validation='needs_ocr',aliases=None):
        raw=self.data if data is None else data
        def native(body,*args,**kwargs):
            return dict(format='pdf',sha256=sha256(body).hexdigest(),edition=sha256(body).hexdigest(),pages=pages,
                        validation=validation,reason='Not read',_text='partial OCR',_page_starts=[0])
        with patch.dict(SOURCE_REGISTRY,document_visual_reviews=[rule or self.rule]),patch('pilot.document_monitor.inspect_content',side_effect=native):
            return inspect(url or self.rule['url'],set(),aliases or self.aliases,lambda *a:(raw,'application/pdf'),include_text=True)

    def test_exact_scan_review_is_explicitly_scoped_and_never_emits_full_ocr(self):
        info=self.read()
        self.assertEqual((info['validation'],info['season']),('valid',2027))
        self.assertEqual(info['visual_review']['scope'],'adult-programme-2027')
        self.assertNotIn('_text',info);self.assertNotIn('_page_starts',info);self.assertNotIn('reason',info)

    def test_other_bytes_url_page_count_alias_or_season_does_not_use_visual_review(self):
        for options in [dict(data=self.data+b' changed'),dict(url='https://example.org/another.pdf'),dict(pages=5),
                        dict(aliases=[compact('Other race')]),dict(rule=dict(self.rule,season=2026))]:
            with self.subTest(options=options):self.assertEqual(self.read(**options)['validation'],'needs_ocr')
        self.assertEqual(self.read(validation='wrong_season')['validation'],'wrong_season')


class ExecutorReviewTests(TestCase):
    def setUp(self):
        self.name='Snow Valley';self.url='https://example.org/rules.txt';self.key=document_key(self.url)
        self.source=Source('official-900',self.name,'https://example.org/event','text/html',None,('date_range',))
        self.b={self.name:dict(id=900,name=self.name,dates=['2027-01-01']*2,links=[self.source.url],slots=[dict(id=1,km=5)])}
        self.text='Положение Snow Valley 2027. Дата проведения мероприятия: 1 января 2027 года. '+('Правила соревнования. '*10)
        self.before=dict(version=1,history=[],races={'900':dict(reference={self.key:dict(edition='old')})})

    def report(self):
        return dict(day='2026-12-09',snapshot='test',trigger='manual',status='complete',sources=[dict(
            source=self.source.key,race=self.name,url=self.source.url,checked_at='2026-12-09T13:00:00Z',
            fields=[make_field('regulation_links',[dict(url=self.url)],None,'current')])])

    def run_monitor(self,report=None,previous=None,text=None,rules=None,limit=None):
        with patch('pilot.document_monitor.configured_sources',return_value=[self.source]),\
             patch('pilot.document_monitor.reviewed_regulations',return_value={}),\
             patch.dict(SOURCE_REGISTRY,executor_document_reviews=rules or {}):
            if limit is None:
                return update(report or self.report(),self.b,self.before if previous is None else previous,{},loader=lambda *a:((text or self.text).encode(),'text/plain'))
            with patch('pilot.document_monitor.MAX_DOCUMENTS',limit):
                return update(report or self.report(),self.b,previous,{},loader=lambda *a:(self.text.encode(),'text/plain'))

    def rules(self,state):
        return {'900':[dict(signature=state['races']['900']['observation_signature'],reviewed_on='2026-12-09',report='review.md')]}

    def test_exact_executor_review_advances_reference_and_survives_identical_runs(self):
        pending=self.run_monitor();self.assertTrue(pending['races']['900']['question'])
        rules=self.rules(pending);reviewed=self.run_monitor(rules=rules)
        row=reviewed['races']['900'];self.assertFalse(row['question']);self.assertIsNone(row['dismissed'])
        self.assertEqual(row['reference'][self.key]['edition'],sha256(self.text.encode()).hexdigest())
        same=self.run_monitor(previous=reviewed,rules=rules)
        self.assertFalse(same['races']['900']['question']);self.assertEqual(same['races']['900']['executor_review'],rules['900'][0])

    def test_changed_document_or_link_error_reopens_and_cannot_be_acknowledged(self):
        pending=self.run_monitor();rules=self.rules(pending)
        changed=self.run_monitor(text=self.text+' New programme.',rules=rules)
        self.assertTrue(changed['races']['900']['question']);self.assertNotIn('executor_review',changed['races']['900'])
        broken=self.run_monitor(text=self.text.replace('2027','2026'),rules=rules)
        self.assertTrue(broken['races']['900']['question'])
        self.assertIn('needs_review',broken['races']['900']['changes'])
        still_broken=self.run_monitor(text=self.text.replace('2027','2026'),rules=self.rules(broken))
        self.assertTrue(still_broken['races']['900']['question'])

    def test_deferred_old_snapshot_is_not_a_fresh_executor_acknowledgement(self):
        pending=self.run_monitor();rules=self.rules(pending)
        report=self.report();report['sources'][0]['checked_at']='2026-12-09T14:00:00Z'
        deferred=self.run_monitor(report,previous=pending,rules=rules,limit=0)
        self.assertTrue(deferred['races']['900']['question']);self.assertNotIn('executor_review',deferred['races']['900'])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_document_acknowledgement_keeps_fact_proposals_and_creates_no_owner_decision(self):
        pending=self.run_monitor();report=self.report()
        fact=dict(make_field('slot_start','2027-01-01 09:00',None,'programme','5 км'),decision='candidate',slot_id=1,slot_km=5,slot_code='course-1')
        report['sources'][0]['fields'].append(fact)
        self.run_monitor(report,rules=self.rules(pending))
        with patch('pilot.review_queue.configured_sources',return_value=[self.source]):
            old_report=self.report();old_report['sources'][0]['checked_at']='2026-12-09T12:00:00Z';self.run_monitor(old_report)
            before,_=update_queue(old_report,self.b,{}, {})
            q,_=update_queue(report,self.b,before, {})
        self.assertEqual(q['entries']['900:regulation_changes:event']['status'],'resolved')
        self.assertEqual(q['entries']['900:slot_start:course-1']['status'],'pending')


class ReviewedDocumentRows(TestCase):
    def test_winter_waltz_binds_exact_start_labels_to_catalogue_ids(self):
        from pilot.document_facts import extract

        race = next(race for race in load_baselines().values() if race['id'] == 67)
        programme = ('Дата проведения: 27 февраля 2027 года\n'
                     '11:15 - Старт для участников дистанции 30 km\n'
                     '11:45 Старт для участников дистанции 20 km\n'
                     '12:00 - Старт для участников дистанции 10 km')
        facts = extract(programme, race)
        self.assertEqual(facts['issues'], [])
        self.assertEqual({field['slot_id']: field['observed'][-5:] for field in facts['fields']
                          if field['field'] == 'slot_start'}, {1: '12:00', 2: '11:45', 3: '11:15'})

        altered = programme.replace('дистанции 30 km', 'дистанции 31 km')
        self.assertEqual(len(extract(altered, race)['issues']), 1)

    def test_packed_pickup_heading_does_not_hide_a_real_start_warning(self):
        from pilot.document_facts import extract

        race = next(race for race in load_baselines().values() if race['id'] == 68)
        pickup = '10:00-15:30 ВыдачастартовыхпакетовдляучастниковдистанцииМосковскийдрифт9км'
        self.assertEqual(extract(pickup, race)['issues'], [])
        self.assertEqual(len(extract(pickup + '\n16:00 Старт дистанции 9 км', race)['issues']), 1)


class SiriusProgrammeTests(TestCase):
    def inputs(self):
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==9)
        for s in b[name]['slots']:
            if s['id'] in (1,2,3,4):s.pop('time',None)
        raw=b'complete pinned regulation fixture';doc=deepcopy(SOURCE_REGISTRY['regulations']['9']);doc['sha256']=sha256(raw).hexdigest()
        return b,name,raw,doc

    def test_only_existing_unambiguous_slots_get_empty_time_candidates(self):
        b,name,raw,doc=self.inputs();fields=parse_reviewed_regulation(raw,b[name],document=doc)
        candidates=[f for f in fields if f['decision']=='candidate']
        self.assertEqual({f['slot_id'] for f in candidates},{1,2,3,4})
        self.assertEqual({f['observed'] for f in candidates},{'2027-04-03 12:00','2027-04-04 08:40','2027-04-04 08:00'})
        b[name]['slots']=[s for s in b[name]['slots'] if s['id']!=1]
        fields=parse_reviewed_regulation(raw,b[name],document=doc)
        self.assertNotIn(1,[f.get('slot_id') for f in fields if f['decision']=='candidate'])
        self.assertEqual(len(parse_reviewed_regulation(raw+b' changed',b[name],document=doc)),1)

    def test_four_kids_times_remain_confirmed_and_no_new_distance_is_inferred(self):
        b,name,raw,doc=self.inputs();fields=parse_reviewed_regulation(raw,b[name],document=doc)
        kids=[f for f in fields if f.get('slot_audience')=='kids']
        self.assertEqual({f['slot_id'] for f in kids},{5,6,7,8})
        self.assertTrue(all(f['decision']=='unchanged' for f in kids))
        self.assertEqual({f['slot_km'] for f in kids},{1.2,0.8,0.4})
        self.assertFalse(any(f['field']=='course_addition' for f in fields))

    def test_policy_keeps_three_platform_conflicts_out_of_automatic_path(self):
        b,name,raw,doc=self.inputs();fields=parse_reviewed_regulation(raw,b[name],document=doc)
        definitions=deepcopy(SOURCE_REGISTRY['regulations']);definitions['9']=doc
        report=dict(day='2026-12-09',sources=[dict(source='regulation-9',race=name,url=doc['url'],checked_at='2026-12-09T13:00:00Z',fields=fields)])
        platform=[]
        for sid,km,stamp in [(1,5,'2027-04-03 08:00'),(2,10,'2027-04-04 09:00'),(3,21.1,'2027-04-04 08:00'),(4,42.2,'2027-04-04 01:00')]:
            platform.append(dict(make_field('slot_start',stamp,None,'platform',f'{km:g} км'),slot_id=sid,slot_km=km))
        report['sources'].append(dict(source='russiarunning-9',race=name,url='https://example.org/api',checked_at='2026-12-09T13:00:00Z',fields=platform))
        with patch.dict(SOURCE_REGISTRY,regulations=definitions):
            changes,_=normalize(report,b,SOURCE_REGISTRY,{})
            policy=classify(changes,day=report['day'],auto_apply='on')
        self.assertEqual([c['slot_id'] for c in policy['automatic']],[3])
        self.assertEqual({c['slot_id'] for c in policy['owner'] if 'противоречит' in c['reason']},{1,2,4})

    def test_same_time_from_a_different_complete_document_gets_a_new_revision(self):
        b,name,raw,doc=self.inputs();revisions=[]
        for version in (b'v1',b'v2'):
            current=dict(doc,sha256=sha256(version).hexdigest())
            definitions=deepcopy(SOURCE_REGISTRY['regulations']);definitions['9']=current
            source=Source('regulation-9',name,doc['url'],'application/pdf',partial(parse_reviewed_regulation,document=current),('regulation_revision',))
            future=Future();future.set_result(version)
            with patch.dict(SOURCE_REGISTRY,regulations=definitions):
                row=check_source(source,b[name],None,shared=future)
                self.assertEqual(row['document_edition'],current['sha256'])
                report=dict(day='2026-12-09',sources=[row])
                q,_=update_queue(report,b,{}, {})
            revisions.append(q['entries']['9:slot_start:course-2']['revision'])
        self.assertNotEqual(*revisions)
