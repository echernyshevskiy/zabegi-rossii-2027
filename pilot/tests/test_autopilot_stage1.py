"""Current policy and exact inverses, independent of historical v1 replay fixtures."""
from copy import deepcopy
from datetime import date
import json
import unittest
from unittest.mock import patch

from pilot import autopilot as p
from pilot.autopilot_data import patch as patch_data,value
from pilot.auto_apply import rollback_blocks,value_key,digest
from pilot.auto_apply_live import source_history,load_state
from pilot.rollback import build as rollback_build,select as rollback_select
from pilot.scope_policy import legacy_scope

DAY='2026-12-10'
NAME='Проверочный старт'
RACES='1|05-01||MOS||||R|'+NAME+'|Москва|Org||||\n'


def change(field='price_rub',old=1000,new=3000,rank=1,**extra):
    return dict(policy_version=2,race=NAME,race_id=1,field=field,old=old,new=new,slot_id=1,
                binding_verified=True,subject='10 км',start='2027-05-01',end='2027-05-01',
                evidence=[dict(source='myrace-1',url='https://myrace.info/events/1',rank=rank,
                               checked_at=DAY+'T10:00:00+03:00',value=new,explicit=True)],**extra)


def data():return {NAME:dict(state='open',regUrl='https://myrace.info/events/1',slots=[dict(id=1,km=10,price=1000,time='09:00',limit=90,legacyKeys=[[10,'']])])}


class PolicyTests(unittest.TestCase):
    def run_change(self,c,**kw):return p.classify([c],day=DAY,auto_apply='on',**kw)

    def test_moving_a_course_to_another_programme_day_needs_review(self):
        # Пермь, 15.12.2026: время старта на второй день программы меняло день дистанции в привязке.
        two_days=dict(start='2027-09-04',end='2027-09-05')
        moved=dict(change('slot_start',None,'2027-09-05 09:00'),**two_days,slot_day='2027-09-04')
        self.assertEqual(p.reason(moved,day=DAY,blocked=set()),'Смена дня дистанции — через проверку')
        self.assertEqual(self.run_change(moved)['automatic'],[])
        same_day=dict(moved,slot_day='2027-09-05')
        self.assertEqual(len(self.run_change(same_day)['automatic']),1)

    def test_ranks_toplist_is_aggregator_and_documents_auxiliary(self):
        self.assertEqual(p.source_rank('toplist-1','https://toplist.run/race/1',{}),2)
        self.assertEqual(p.source_rank('myrace-1','https://myrace.info/events/1',{}),1)
        self.assertEqual(p.source_rank('regulation-1','https://example.org/rules.pdf',{}),3)

    def test_single_primary_can_lower_double_or_zero_price_and_replace_schedule(self):
        for field,old,new in [('price_rub',1000,0),('price_rub',1000,900),('price_rub',None,3000),
                              ('slot_start','2027-05-01 09:00','2027-05-01 10:00'),('time_limit_min',90,120),
                              ('registration','open','closed'),('date_range',['2027-04-30']*2,['2027-05-01']*2)]:
            with self.subTest(field=field,new=new):self.assertEqual(len(self.run_change(change(field,old,new))['automatic']),1)
        self.assertTrue(self.run_change(change(new=0))['automatic'][0]['sharp_price'])
        self.assertTrue(self.run_change(change(new=3000))['automatic'][0]['sharp_price'])

    def test_primary_wins_aggregator_and_unavailable_document_does_not_veto(self):
        c=change();c['evidence'] += [dict(c['evidence'][0],source='toplist-1',rank=2,value=2000),dict(c['evidence'][0],source='regulation-1',rank=3,value=0,unavailable=True)]
        self.assertEqual(len(self.run_change(c)['automatic']),1)
        self.assertEqual(self.run_change(c)['owner'],[])

    def test_primary_disagreement_has_no_selected_proof(self):
        c=change();c['evidence'].append(dict(c['evidence'][0],source='official-1',value=4000,checked_at=DAY+'T11:00:00+03:00'))
        self.assertEqual(p.choose(c['evidence']), (None, True))
        preview = self.run_change(c)
        self.assertFalse(preview['automatic'])
        self.assertTrue(preview['executor'][0]['conflict'])

    def test_no_deletion_and_cancellation_requires_explicit_primary(self):
        for c in [change('deleted_event',True,None),change('cancellation',False,True,rank=2)]:self.assertFalse(self.run_change(c)['automatic'])
        self.assertTrue(self.run_change(change('cancellation',False,True))['automatic'])

    def test_unbound_stale_unsafe_or_suspicious_facts_do_not_apply(self):
        for key,value in [('binding_verified',False),('slot_id',None)]:
            c=change();c[key]=value;self.assertFalse(self.run_change(c)['automatic'])
        for update in [dict(checked_at='2026-12-09T10:00:00Z'),dict(url='https://user:secret@example.org'),dict(suspicious=True)]:
            c=change();c['evidence'][0].update(update);self.assertFalse(self.run_change(c)['automatic'])

    def test_document_only_does_not_publish_or_create_owner_question(self):
        result=self.run_change(change(rank=3));self.assertFalse(result['automatic']);self.assertFalse(result['owner']);self.assertTrue(result['executor'])

    def test_exact_fourteen_day_boundary_for_course_addition(self):
        for start,expected in [('2026-12-24',False),('2026-12-25',True)]:
            c=change('course_addition',None,dict(id=1,km=10));c['start']=start
            self.assertEqual(bool(self.run_change(c)['automatic']),expected)

    def test_limits_sixty_per_run_fifteen_per_race_switch_and_no_owner_spam(self):
        for count,per,expected in [(60,15,True),(61,15,True),(15,15,True),(16,16,False)]:
            changes=[]
            for i in range(count):
                c=change();c.update(race_id=i//per,slot_id=i);changes.append(c)
            r=p.classify(changes,day=DAY,auto_apply='on');self.assertEqual(bool(r['automatic']),expected);self.assertLessEqual(len(r['automatic']),60);self.assertFalse(r['owner'])
        self.assertFalse(p.classify([change()],day=DAY,auto_apply='off')['automatic'])

    def test_notes_use_only_capacity_left_after_facts_including_facts_for_the_same_race(self):
        earlier = dict(change(), race_id=1, tier_a=True)
        later = dict(change(), race_id=2)
        early_note = dict(change('source_notes', {}, {'note': 1}), race_id=1, slot_id=None, tier_a=True)
        late_note = dict(change('source_notes', {}, {'note': 2}), race_id=3, slot_id=None)
        changes = [late_note, early_note, later, earlier]
        for limit, expected, deferred in [
            (2, [('price_rub', 1), ('price_rub', 2)], [1, 3]),
            (3, [('price_rub', 1), ('price_rub', 2), ('source_notes', 1)], [3]),
        ]:
            with self.subTest(limit=limit), patch.object(p, 'MAX_RUN', limit):
                result = p.classify(changes, day=DAY, auto_apply='on')
                self.assertEqual([(c['field'], c['race_id']) for c in result['automatic']], expected)
                self.assertEqual([(c['field'], c['race_id']) for c in result['executor']],
                                 [('source_notes', rid) for rid in deferred])
                self.assertTrue(all(f'лимит {limit}' in c['reason'] for c in result['executor']))

    def test_tariff_fields_stay_together_when_its_race_also_has_a_note(self):
        changes = [
            change('source_notes', {}, {'note': 1}),
            change('price_rub', 1000, 3000),
            change('price_until', None, '2027-04-30'),
            change('tariff_schedule', [], [{'price': 3000, 'through': '2027-04-30'}]),
        ]
        facts = ['price_rub', 'price_until', 'tariff_schedule']
        with patch.object(p, 'MAX_RACE', 1):
            with patch.object(p, 'MAX_RUN', 3):
                result = p.classify(changes, day=DAY, auto_apply='on')
                self.assertEqual([c['field'] for c in result['automatic']], facts)
                self.assertEqual([c['field'] for c in result['executor']], ['source_notes'])
            with patch.object(p, 'MAX_RUN', 2):
                result = p.classify(changes, day=DAY, auto_apply='on')
                self.assertEqual([c['field'] for c in result['automatic']], ['source_notes'])
                self.assertEqual([c['field'] for c in result['executor']], facts)

    def test_race_limit_grows_with_the_number_of_adult_courses(self):
        # ROSA RUN, 15.12.2026: 5 дистанций × (цена, время, лимит) + регистрация = 16 фактов.
        def rosa(courses):
            group=[]
            for sid in range(1,6):
                for field,old,new in (('price_rub',None,7000),('slot_start',None,'2027-05-01 09:00'),('time_limit_min',None,120)):
                    group.append(dict(change(field,old,new),slot_id=sid,**({'race_courses':courses} if courses else {})))
            group.append(dict(change('registration','planned','open'),slot_id=None,**({'race_courses':courses} if courses else {})))
            return group
        self.assertEqual(p.race_limit(rosa(5)),16)
        self.assertEqual(len(p.classify(rosa(5),day=DAY,auto_apply='on')['automatic']),16)
        blocked=p.classify(rosa(None),day=DAY,auto_apply='on')
        self.assertEqual(blocked['automatic'],[])
        self.assertIn('Превышен лимит 15 фактов на один старт',blocked['alerts'])
        # Маленький старт сохраняет прежнюю страховку; ключ в правке пишется только у крупных.
        self.assertIsNone(p.adult_courses(dict(slots=[dict(id=i) for i in range(4)])))
        self.assertEqual(p.adult_courses(dict(slots=[dict(id=i) for i in range(5)]+[dict(id=9,audience='kids')])),5)
        self.assertEqual(p.race_limit([dict(race_courses=13)]),40)

    def test_final_package_reconsiders_notes_when_new_start_leaves_room(self):
        from pilot.new_races import package_candidates
        from pilot.tests.test_new_races import NOW, ROUTE, card
        from pilot.new_races import change as new_race

        facts = [dict(change(), slot_id=sid) for sid in range(1, 4)]
        note = change('source_notes', {}, {'note': 1})
        review = dict(change('source_notes', {}, {'note': 2}), race_id=7, reason='Требует разбора')
        addition = new_race(card(), 2, DAY, ROUTE, NOW.isoformat())
        with patch.object(p, 'MAX_RUN', 3):
            first = p.classify([*facts, note], day=DAY, auto_apply='on')
            self.assertEqual([c['field'] for c in first['automatic']], ['price_rub'] * 3)
            candidates, pending = package_candidates(first['automatic'], [addition], [*first['executor'], review])
            final = p.classify(candidates, day=DAY, auto_apply='on')
        self.assertEqual([c['field'] for c in final['automatic']], ['race_addition', 'source_notes'])
        self.assertNotIn('deferred_by_run_limit', final['automatic'][1])
        self.assertEqual(pending, [review])
        self.assertEqual([c['field'] for c in final['executor']], ['price_rub'] * 3)

    def test_rollback_value_is_vetoed_until_source_value_really_changes(self):
        c=change();state=load_state();state['history']=[dict(c,kind='rollback')]
        self.assertFalse(self.run_change(c,history=state['history'])['automatic'])
        state=source_history(state,[c],DAY);self.assertTrue(rollback_blocks(state['history']))
        different=deepcopy(c);different['new']=4000;different['evidence'][0]['value']=4000
        state=source_history(state,[different],DAY);self.assertFalse(rollback_blocks(state['history']))

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_future_price_is_scheduled_and_not_applied_early(self):
        c=change();c['evidence'][0]['valid_from']='2026-12-20'
        self.assertFalse(self.run_change(c)['automatic'])
        race=dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])
        f=dict(field='price_rub',observed=3000,baseline=1000,slot_id=1,slot_km=10,decision='candidate',valid_from='2026-12-20',valid_through='2027-04-30')
        report=dict(day=DAY,sources=[dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',checked_at=DAY+'T10:00:00+03:00',fields=[f])])
        changes,_=p.normalize(report,{NAME:race},{},include_confirmed=True)
        self.assertEqual([c['field'] for c in changes],['tariff_schedule'])
        result=p.classify(changes,day=DAY,auto_apply='on');self.assertEqual(len(result['automatic']),1)

    def test_normalizer_does_not_rebind_a_changed_explicit_course_id_by_length(self):
        race=dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])
        f=dict(field='price_rub',observed=3000,baseline=1000,slot_id=99,slot_km=10,decision='candidate')
        report=dict(day=DAY,sources=[dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',checked_at=DAY+'T10:00:00+03:00',fields=[f])])
        changes,_=p.normalize(report,{NAME:race},{},include_confirmed=True)
        self.assertIsNone(changes[0]['slot_id']);self.assertFalse(p.classify(changes,day=DAY,auto_apply='on')['automatic'])

    def test_normalizer_selects_primary_over_aggregator_without_a_question(self):
        race=dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])
        field=dict(field='price_rub',observed=3000,baseline=1000,slot_id=1,slot_km=10,decision='candidate')
        result=dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',checked_at=DAY+'T10:00:00+03:00',fields=[field])
        other=dict(result,source='toplist-1',url='https://toplist.run/race/1',fields=[dict(field,observed=5000)])
        changes,_=p.normalize(dict(day=DAY,sources=[other,result]),{NAME:race},{})
        self.assertEqual(len(changes),1);self.assertEqual(changes[0]['new'],3000);self.assertFalse(changes[0]['conflict'])
        self.assertFalse(p.classify(changes,day=DAY,auto_apply='on')['owner'])

    def test_new_course_is_bound_to_primary_code_registered_and_validated_again(self):
        from pilot.autopilot_validation import confirms
        race=dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])
        entry=dict(code='half',name='21 км',km=21.1,date='2027-05-01',audience='adult',relay=False,variants=[dict(code='half',name='21 км')])
        report=dict(day=DAY,sources=[dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',checked_at=DAY+'T10:00:00+03:00',fields=[dict(field='course_inventory',observed=[entry],decision='observed_only')])])
        changes,_=p.normalize(report,{NAME:race},{})
        c=changes[0];self.assertEqual(c['new']['sourceBinding']['code'],'half')
        self.assertTrue(confirms(report,{NAME:race},NAME,'course_addition',c['new'],sid=2))
        modified=deepcopy(c['new']);modified['km']=22
        self.assertFalse(confirms(report,{NAME:race},NAME,'course_addition',modified,sid=2))


class NotesTests(unittest.TestCase):
    def context(self):return {NAME:dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])}

    def test_conflict_escalates_only_after_seven_days_for_tier_a_and_resolves(self):
        c=change();c['evidence'].append(dict(c['evidence'][0],source='official-1',value=4000));state={}
        _,questions=p.annotate([c],{'sources':[]},self.context(),state,'2026-12-01',{1});self.assertFalse(questions)
        _,questions=p.annotate([c],{'sources':[]},self.context(),state,'2026-12-08',{1});self.assertFalse(questions)
        changes,questions=p.annotate([c],{'sources':[]},self.context(),state,DAY,{1});self.assertEqual(len(questions),1)
        self.assertEqual(changes[-1]['new']['price_rub:1']['kind'],'conflict')
        c=change();p.annotate([c],{'sources':[]},self.context(),state,DAY,{1});self.assertFalse(state['conflicts'])

    def test_aggregator_only_has_visible_mark_no_owner_question(self):
        changes,questions=p.annotate([change(rank=2)],{'sources':[]},self.context(),{},DAY)
        self.assertFalse(questions);self.assertEqual(changes[-1]['new']['price_rub:1']['kind'],'aggregator')

    def test_404_is_a_reversible_mark_not_cancellation_and_timeout_is_not_missing(self):
        context=self.context();result=dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',error='HTTP 404')
        changes,_=p.annotate([],dict(sources=[result]),context,{},DAY)
        self.assertEqual(changes[0]['new']['missing:event']['kind'],'missing')
        self.assertNotEqual(changes[0]['field'],'cancellation')
        context[NAME]['autopilotNotes']=changes[0]['new'];result.pop('error');result['fields']=[]
        changes,_=p.annotate([],dict(sources=[result]),context,{},DAY);self.assertEqual(changes[0]['new'],{})
        result['error']='Timeout';self.assertEqual(p.annotate([],dict(sources=[result]),self.context(),{},DAY)[0],[])


class PatchTests(unittest.TestCase):
    def test_replace_price_time_limit_and_move_all_course_days_atomically(self):
        d=data();changes=[change(),change('slot_start','2027-05-01 09:00','2027-05-01 10:00'),change('time_limit_min',90,120)]
        out=patch_data(changes,d,RACES);s=json.loads(out['work/race_details.json'])[NAME]['slots'][0]
        self.assertEqual((s['price'],s['time'],s['limit']),(3000,'10:00',120));self.assertEqual(d,data())
        c=change('date_range',['2027-05-01']*2,['2027-05-02']*2)
        out=patch_data([c],d,RACES);self.assertIn('|05-02|',out['work/races.txt'])

    def test_addition_registers_id_then_owner_rollback_retires_without_reusing_id(self):
        slot=dict(id=2,km=21.1,date='2027-05-01',name='Полумарафон',legacyKeys=[[21.1,'Полумарафон']])
        c=change('course_addition',None,slot);c['slot_id']=2;registry=dict(version=1,races={'1':[1]})
        output=patch_data([c],data(),RACES,registry)
        self.assertEqual(json.loads(output['work/distance_ids.json'])['races']['1'],[1,2])
        inverse=dict(c,old=slot,new=None)
        out=patch_data([inverse],json.loads(output['work/race_details.json']),RACES,json.loads(output['work/distance_ids.json']),rollback=True)
        d=json.loads(out['work/race_details.json'])[NAME]
        self.assertEqual([s['id'] for s in d['slots']],[1]);self.assertEqual(d['retiredSlots'][0]['id'],2)
        self.assertIsNone(d['retiredSlots'][0]['replacedBy'])

    def test_inverse_restores_previous_price_and_tariff_and_rejects_changed_current(self):
        c=change();c['old_tariff']=dict(priceUntil='2026-12-31',priceSource='https://example.org/old')
        d=data();d[NAME]['slots'][0]['price']=3000
        files={'work/race_details.json':json.dumps(d),'work/races.txt':RACES,'work/distance_ids.json':json.dumps(dict(version=1,races={'1':[1]})),'pilot/review_decisions.json':'{}'}
        row=dict(c,id='rollback:1',source_change=c)
        out,_=rollback_build([row],files,{})
        slot=json.loads(out['work/race_details.json'])[NAME]['slots'][0]
        self.assertEqual(slot['price'],1000);self.assertEqual(slot['priceUntil'],'2026-12-31')
        d[NAME]['slots'][0]['price']=4000;files['work/race_details.json']=json.dumps(d)
        with self.assertRaises(ValueError):rollback_build([row],files,{})

    def test_number_requires_exact_published_bot_snapshot_and_matching_original_plan(self):
        c=change();key='a'*64;item=dict(c,auto_key=key,change_digest=digest(c))
        state=dict(days={'2026-12-10':dict(body='Published',automatic_items={'3':item})})
        post=dict(body='Published',created_at=DAY+'T09:00:00Z',user=dict(login='github-actions[bot]',type='Bot'))
        auto=dict(proposals={key:dict(changes=[c])})
        with patch('pilot.review_transport.trusted_comment',return_value=True):
            action,rows=rollback_select('откатить 3',state,[post],DAY+'T10:00:00Z',auto)
            self.assertEqual(action,'откатить');self.assertEqual(rows[0]['source_change']['new'],3000)
            from pilot.owner_decisions import make_plan,verify_consent_shape,render_body,verify_plan
            d=data();d[NAME]['slots'][0]['price']=3000
            files={'work/race_details.json':json.dumps(d),'work/races.txt':RACES,'work/distance_ids.json':'{"version":1,"races":{"1":[1]}}','pilot/review_decisions.json':'{}'}
            comment=dict(id=123,body='откатить 3',html_url='https://github.com/owner/repo/issues/41#issuecomment-123')
            key,plan,output=make_plan(rows,action,files,{},comment,'a'*40,'policy')
            verify_consent_shape(key,plan);verify_plan(plan,files,{},output)
            self.assertIn('3000 → 1000',render_body(plan))
            self.assertNotIn('Источники перепроверены после ответа',render_body(plan))
            post['body']='Edited'
            with self.assertRaises(ValueError):rollback_select('откатить 3',state,[post],DAY+'T10:00:00Z',auto)


class DigestAndRollbackTests(unittest.TestCase):
    def test_automatic_changes_get_unique_numbers_and_exact_saved_inverses(self):
        from pilot.daily_digest import prepare
        c=change();row=dict(c,origin='automatic',url='https://github.com/owner/repo/pull/1',auto_key='a'*64,change_digest=digest(c))
        queue=dict(entries={},autopilot=dict(policy_version=2,owner_conflicts=[],conflict_questions=[]))
        state,snapshot=prepare(queue,None,DAY,applied=[row])
        self.assertIn('1',snapshot['automatic_items']);self.assertIn('откатить 3, 5',snapshot['body'])
        self.assertNotIn('**Ждёт вашего решения**',snapshot['body'])
        again,repeat=prepare(queue,state,DAY,applied=[row]);self.assertEqual(repeat,snapshot)
        self.assertEqual(again['next_number'],2)

    def test_inverse_registration_does_not_claim_old_value_was_freshly_verified(self):
        c=change('registration','unknown','open');c['slot_id']=None
        d=data();d[NAME]['registrationCheck']=dict(on=DAY,state='open',url='https://myrace.info/events/1')
        files={'work/race_details.json':json.dumps(d),'work/races.txt':RACES,'work/distance_ids.json':'{"version":1,"races":{"1":[1]}}','pilot/review_decisions.json':'{}'}
        result,_=rollback_build([dict(id='rollback:1',source_change=c)],files,{})
        restored=json.loads(result['work/race_details.json'])[NAME]
        self.assertEqual(restored['state'],'unknown');self.assertNotIn('registrationCheck',restored)

    def test_missing_document_never_marks_the_event_missing(self):
        context={NAME:dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])}
        result=dict(source='regulation-1',race=NAME,url='https://example.org/rules.pdf',error='HTTP 404')
        changes,_=p.annotate([],dict(sources=[result]),context,{},DAY)
        self.assertEqual(changes,[])

    def test_successful_primary_overrides_aggregator_404_for_event_presence(self):
        context={NAME:dict(id=1,dates=['2027-05-01']*2,slots=data()[NAME]['slots'])}
        missing=dict(source='toplist-1',race=NAME,url='https://toplist.run/race/1',error='HTTP 404')
        primary=dict(source='myrace-1',race=NAME,url='https://myrace.info/events/1',fields=[])
        self.assertEqual(p.annotate([],dict(sources=[primary,missing]),context,{},DAY)[0],[])


if __name__=='__main__':unittest.main()
