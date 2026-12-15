from copy import deepcopy
import gzip,json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from pilot.tests.course_baseline import before_approved_facts
from pilot.check_sources import load_baselines,configured_sources,Source,make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_schedule import profiles,extract_schedule,signature
from pilot.validate_draft_courses import catalogue,changed_fields,validate,collect

class DraftCourseValidation(TestCase):
    def setUp(self):
        self.b=before_approved_facts(load_baselines());self.r={v['id']:dict(v,name=n) for n,v in self.b.items()}
        self.p=profiles();self.c={int(c['race_id']):c for c in json.loads(gzip.decompress((Path(__file__).parent/'fixtures/document-schedules.json.gz').read_bytes()))}
    def snapshot(self):return {rid:dict(id=rid,name=v['name'],dates=v['dates'],slots=deepcopy(v['slots'])) for rid,v in self.r.items()}
    def report(self,rid):
        p=self.p[str(rid)];return dict(sources=[],document_schedules=[dict(source='regulation-schedule-'+str(rid),race=self.r[rid]['name'],url=p['url'],
            checked_at='2026-12-08T12:00:00Z',document_edition='a'*64,extractor_signature=signature(p),
            fields=extract_schedule(self.c[rid]['text'],self.r[rid],p)['fields'],issues=[])])
    def change(self,rid=26,sid=1,field='time_limit_min',old=None,new=30):return dict(race_id=rid,slot_id=sid,field=field,old=old,new=new)
    def test_actual_six_start_and_twelve_limit_additions_are_detected_and_confirmed(self):
        before=self.snapshot();after=deepcopy(before);report=dict(sources=[],document_schedules=[])
        for rid in [26,49,65,67,86]:
            r=self.report(rid);report['document_schedules']+=r['document_schedules']
            for f in r['document_schedules'][0]['fields']:
                if f['field'] not in ('slot_start','time_limit_min') or f['baseline'] is not None:continue
                s=next(v for v in after[rid]['slots'] if v['id']==f['slot_id'])
                if f['field']=='slot_start':s.update(date=f['observed'][:10],time=f['observed'][11:])
                else:s['limit']=f['observed']
        changes=changed_fields(before,after);self.assertEqual(len(changes),18)
        failures,evidence=validate(report,changes,self.b)
        self.assertEqual(failures,[]);self.assertEqual(len(evidence),18)
        self.assertTrue(all(v['observations'][0]['fragment'] for v in evidence))
    def test_missing_source_wrong_value_and_ambiguity_fail(self):
        for kind in ['missing','timeout','wrong','ambiguous','wrong_url']:
            r=self.report(26)
            if kind=='missing':r['document_schedules']=[]
            elif kind=='timeout':r['document_schedules'][0].update(error='timeout',fields=[])
            elif kind=='wrong':r['document_schedules'][0]['fields'][2]['observed']=31
            elif kind=='ambiguous':r['document_schedules'][0]['issues']=[dict(field='time_limit_min',slot_id=1,reason='two values')]
            else:r['document_schedules'][0]['url']='https://example.org/wrong.pdf'
            self.assertTrue(validate(r,[self.change()],self.b)[0],kind)
    def test_failed_auxiliary_source_does_not_block_a_matching_primary(self):
        race=self.r[26];source=Source('russiarunning-test',race['name'],'https://example.org/api','text/plain',None,('time_limit_min',))
        field=dict(make_field('time_limit_min',30,None,'platform','3 км'),slot_id=1,slot_km=3)
        r=dict(sources=[dict(source=source.key,race=source.race,url=source.url,checked_at='2026-12-08T12:00:00Z',fields=[field])])
        with patch('pilot.validate_draft_courses.configured_sources',return_value=[source]):
            self.assertFalse(validate(r,[self.change()],self.b)[0])
    def test_current_primary_choice_is_not_overridden_by_legacy_document_fallback(self):
        race=self.r[26];source=Source('russiarunning-test',race['name'],'https://example.org/api','text/plain',None,('time_limit_min',))
        r=self.report(26);r['sources']=[dict(source=source.key,race=source.race,url=source.url,checked_at='2026-12-08T12:00:00Z',
          fields=[dict(make_field('time_limit_min',45,None,'platform','3 км'),slot_id=1,slot_km=3)])]
        with patch('pilot.validate_draft_courses.configured_sources',return_value=[source]):
            self.assertTrue(validate(r,[self.change()],self.b)[0])
            self.assertFalse(validate(r,[self.change(new=45)],self.b)[0])
    def test_id_distinguishes_equal_lengths_in_different_days(self):
        r=self.report(116);good=self.change(116,3,'slot_start','2027-02-13 22:30','2027-02-13 22:30')
        self.assertFalse(validate(r,[good],self.b)[0])
        wrong=dict(good,slot_id=2,old='2027-02-14 10:30')
        self.assertTrue(validate(r,[wrong],self.b)[0])
    def test_lengths_and_race_dates_validate_independently(self):
        self.assertFalse(validate(self.report(72),[self.change(72,2,'km',26.3,26.3)],self.b)[0])
        self.assertTrue(validate(self.report(72),[self.change(72,2,'km',26.3,20)],self.b)[0])
        self.assertFalse(validate(self.report(26),[self.change(26,None,'date_range',['2027-05-16']*2,['2027-05-16']*2)],self.b)[0])
        self.assertTrue(validate(self.report(26),[self.change(26,None,'date_range',['2027-05-16']*2,['2027-05-17']*2)],self.b)[0])
    def test_structural_changes_deletion_and_bad_durations_fail_closed(self):
        before=self.snapshot()
        for kind in ['added_id','removed_id','renumber','name','end','remove_limit','bad_limit','bool_limit','remove_race']:
            after=deepcopy(before);slot=after[65]['slots'][0]
            if kind=='added_id':after[65]['slots'].append(dict(id=999,km=9))
            elif kind=='removed_id':after[65]['slots'].pop()
            elif kind=='renumber':slot['id']=999
            elif kind=='name':slot['name']='Other course'
            elif kind=='end':slot['end']='2027-02-01'
            elif kind=='remove_limit':slot.pop('limit')
            elif kind=='bad_limit':slot['limit']=0
            elif kind=='bool_limit':slot['limit']=True
            else:after.pop(65)
            with self.subTest(kind=kind),self.assertRaises(ValueError):changed_fields(before,after)
    def test_price_only_and_no_data_changes_do_not_need_schedule_network(self):
        before=self.snapshot();after=deepcopy(before);after[26]['slots'][0]['price']=999
        self.assertEqual(changed_fields(before,after),[])
        self.assertEqual(validate(dict(sources=[]),[],self.b),([],[]))
    def test_stale_main_value_blocks_even_if_live_value_matches(self):
        self.assertTrue(validate(self.report(26),[self.change(old=20)],self.b)[0])
    def test_wrong_course_binding_or_stale_source_baseline_is_not_confirmation(self):
        for key,value in [('slot_km',5),('baseline',20)]:
            r=self.report(26);f=next(f for f in r['document_schedules'][0]['fields'] if f['field']=='time_limit_min' and f['slot_id']==1)
            f[key]=value
            self.assertTrue(validate(r,[self.change()],self.b)[0])
    def test_platform_midnight_is_not_proof_of_a_start(self):
        race=dict(id=900,dates=['2027-05-01']*2,slots=[dict(id=1,km=5,time='09:00')])
        source=Source('russiarunning-test','Example','https://example.org/api','text/plain',None,('slot_start',))
        f=dict(make_field('slot_start','2027-05-01 00:00','2027-05-01 09:00','platform','5 км'),slot_id=1,slot_km=5)
        r=dict(sources=[dict(source=source.key,race=source.race,url=source.url,checked_at='2026-12-08T12:00:00Z',fields=[f])])
        change=self.change(900,1,'slot_start','2027-05-01 09:00','2027-05-01 00:00')
        with patch('pilot.validate_draft_courses.configured_sources',return_value=[source]):
            self.assertTrue(validate(r,[change],{'Example':race})[0])
    def test_parses_real_rows_and_rejects_duplicate_ids(self):
        text=Path('work/races.txt').read_text(encoding='utf-8-sig');details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8'))
        from pilot.check_sources import load_baselines as live_baselines  # сверка разбора с живыми строками
        self.assertEqual(set(catalogue(text,details)),{v['id'] for v in live_baselines().values()})
        row=next(s for s in text.splitlines() if s and not s.startswith('#'))
        with self.assertRaises(ValueError):catalogue(text+'\n'+row,details)
    def test_live_collection_records_partial_source_failures(self):
        source=Source('fake',self.r[26]['name'],'https://example.org','text/plain',None,('time_limit_min',))
        with patch('pilot.validate_draft_courses.configured_sources',return_value=[source]),\
             patch('pilot.validate_draft_courses.check_group',return_value=[dict(source='fake',error='timeout',status='error')]),\
             patch('pilot.validate_draft_courses.monitor_documents'):
            self.assertEqual(collect([self.change()],self.b)['status'],'partial')
    def test_orgeo_move_does_not_fetch_unrelated_calendar_document(self):
        changes=[self.change(70,None,'date_range',['2027-04-24']*2,['2027-04-18']*2),
                 self.change(70,1,'slot_start','2027-04-24 12:15','2027-04-18 12:15')]
        with patch('pilot.validate_draft_courses.check_group',return_value=[]),\
             patch('pilot.validate_draft_courses.monitor_documents') as monitor:
            report=collect(changes,self.b)
        monitor.assert_not_called()
        self.assertEqual(report['pr_documents'],[])

    def test_combined_owner_pr_keeps_required_addition_document_but_not_orgeo_document(self):
        changes=[self.change(37,3,'course_addition'),self.change(70,None,'date_range')]
        with patch('pilot.validate_draft_courses.check_group',return_value=[]),\
             patch('pilot.validate_draft_courses.monitor_documents',return_value={'races':{}}) as monitor:
            collect(changes,self.b)
        self.assertEqual({r['id'] for r in monitor.call_args.args[1].values()},{37})

    def test_required_profile_document_failure_still_retries_and_blocks(self):
        from pilot.pr_validation import collect_with_retry
        failed={'races':{'26':{'latest':{'pdf':dict(url=self.p['26']['url'],validation='error',error='timeout')}}}}
        with patch('pilot.validate_draft_courses.check_group',return_value=[]),\
             patch('pilot.validate_draft_courses.monitor_documents',return_value=failed) as monitor,\
             patch('pilot.pr_validation.time.sleep') as sleep:
            result=collect_with_retry(lambda:collect([self.change()],self.b))
            self.assertTrue(result['pr_documents'])
        self.assertEqual(monitor.call_count,1)
        self.assertEqual({r['id'] for r in monitor.call_args.args[1].values()},{26})
        sleep.assert_not_called()
    def test_old_browser_marks_cannot_lose_their_keys(self):
        before={1:dict(id=1,dates=['2027-01-01']*2,slots=[dict(id=1,km=5,legacyKeys=[[5,'']])])}
        after=deepcopy(before)
        after[1]['slots'][0]['legacyKeys']=[]
        with self.assertRaises(ValueError):changed_fields(before,after)
