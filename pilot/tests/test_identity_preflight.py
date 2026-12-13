"""Negative controls for identity, actual diff preflight and automatic rechecks."""
from copy import deepcopy
from pathlib import Path
import json,unittest
from unittest.mock import patch
from pilot.check_sources import load_baselines,configured_sources,SOURCE_REGISTRY
from pilot.course_identity import bind_result
from pilot.autopilot import normalize,classify
from pilot.auto_apply_live import plan_id
from pilot.proposal_validation import partition
from pilot.pr_checks import failed
from pilot.recheck_auto_prs import select
from pilot.daily_digest import prepare
from pilot.new_races import change,verify_card

DAY='2026-12-11'


class IdentityBoundary(unittest.TestCase):
    def test_swapped_explicit_ids_cannot_override_a_reviewed_same_length_selector(self):
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==27)
        source=next(s for s in configured_sources(b) if s.key=='russiarunning-commerce-27')
        from pilot.course_identity import bindings
        rules=bindings()[source.key]['fields']
        label=next(k.split('|',1)[1] for k,v in rules.items() if k.startswith('price_rub|') and v['id']==2)
        result=dict(source=source.key,race=name,url=source.url,checked_at=DAY+'T12:00:00+03:00',fields=[dict(field='price_rub',subject=label,slot_km=1,slot_id=3,observed=900,baseline=None,decision='candidate')])
        bound=bind_result(result,b[name])['fields'][0]
        self.assertEqual(bound['decision'],'review');self.assertIsNone(bound['slot_id'])
        candidates,_=normalize(dict(day=DAY,sources=[result]),b,SOURCE_REGISTRY)
        self.assertFalse(classify(candidates,day=DAY,auto_apply='on')['automatic'])
        result['fields'][0]['slot_id']=2
        self.assertEqual(bind_result(result,b[name])['fields'][0]['slot_id'],2)

    def test_all_frozen_bindings_and_aliases_reference_the_current_permanent_id(self):
        from pilot.course_identity import bindings,key_aliases,slot_by_id,catalogue_matches
        races={r['id']:r for r in load_baselines().values()}
        rules=[(entry['race_id'],rule) for entry in bindings().values() for section in ('fields','inventory') for rule in entry[section].values()]
        rules.extend((rule['race_id'],rule) for rule in key_aliases().values())
        for rid,rule in rules:
            slot=slot_by_id(races[rid],rule['id'])
            self.assertIsNotNone(slot,(rid,rule))
            self.assertTrue(catalogue_matches(slot,rule['catalogue'],races[rid]),(rid,rule))

    def test_adding_explicit_default_day_preserves_reader_inventory_and_alias_ids(self):
        from pilot.course_identity import bindings,key_aliases,reviewed_slot,bind_inventory,canonical_key
        b=load_baselines()
        for rid in (32,37):
            name=next(n for n,r in b.items() if r['id']==rid)
            race=deepcopy(b[name]);entry=bindings()[f'russiarunning-{rid}']
            selector,rule=next((k.split('|',1)[1],v) for k,v in entry['fields'].items() if k.startswith('slot_start|') and v['catalogue']['date'] is None)
            sid=rule['id'];race.update(_binding_source=f'russiarunning-{rid}',_binding_url=entry['url'])
            # Both representations address the same already selected permanent ID.
            for explicit in (False,True):
                with self.subTest(race=rid,explicit=explicit):
                    copy=deepcopy(race)
                    for slot in copy['slots']:
                        if slot.get('date') is None:
                            if explicit:slot['date']=copy['dates'][0]
                            else:slot.pop('date',None)
                    self.assertEqual(reviewed_slot(copy,'slot_start',selector)['id'],sid)
                    result=dict(source=f'russiarunning-{rid}',race=name,url=entry['url'],fields=[dict(field='slot_start',subject=selector,slot_code=selector,slot_km=rule['catalogue']['km'],observed=copy['dates'][0]+' 10:05',baseline=None,decision='candidate')])
                    self.assertEqual(bind_result(result,copy)['fields'][0]['slot_id'],sid)
                    code,native=next((k,v) for k,v in entry['inventory'].items() if v['id']==sid)
                    row=dict(deepcopy(native['observed']),code=code)
                    self.assertEqual(bind_inventory(dict(observed=[row]),copy)['observed'][0]['catalog_id'],sid)
                    alias=next(k for k,v in key_aliases().items() if v['race_id']==rid and v['id']==sid)
                    self.assertEqual(canonical_key(alias,{name:copy}),key_aliases()[alias]['target'])

    def test_default_day_equivalence_does_not_allow_a_different_day_or_metadata(self):
        from pilot.course_identity import catalogue_matches,bindings,reviewed_slot
        from datetime import date,timedelta
        b=load_baselines();race=deepcopy(next(r for r in b.values() if r['id']==32))
        entry=bindings()['russiarunning-32'];selector,rule=next((k.split('|',1)[1],v) for k,v in entry['fields'].items() if k.startswith('slot_start|') and v['catalogue']['date'] is None)
        slot=next(s for s in race['slots'] if s['id']==rule['id'])
        day=race['dates'][0];other=(date.fromisoformat(day)+timedelta(days=1)).isoformat()
        for changes in (dict(date=other),dict(date=''),dict(km=999),dict(name='Other'),dict(audience='kids')):
            with self.subTest(changes=changes):
                altered=dict(slot,**changes)
                self.assertFalse(catalogue_matches(altered,rule['catalogue'],race))
        expected=dict(rule['catalogue'],date=day)
        self.assertTrue(catalogue_matches(dict(slot,date=None),expected,race))
        self.assertFalse(catalogue_matches(dict(slot,date=None),dict(expected,date=other),race))
        slot['date']=other
        race.update(_binding_source='russiarunning-32',_binding_url=entry['url'])
        self.assertIsNone(reviewed_slot(race,'slot_start',selector))

    def test_unknown_selector_cannot_reuse_a_unique_length(self):
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==7)
        source=next(s for s in configured_sources(b) if s.key=='myrace-7')
        result=dict(source=source.key,race=name,url=source.url,fields=[dict(field='price_rub',subject='UNREVIEWED',slot_km=10.3,observed=1,decision='candidate')])
        bound=bind_result(result,b[name])['fields'][0]
        self.assertEqual(bound['decision'],'review');self.assertIsNone(bound['slot_id'])


    def test_purchase_variant_grouping_preserves_distinct_catalogue_ids(self):
        from datetime import datetime
        from pilot.check_sources import russiarunning_course_starts,rr_inventory
        start=datetime.fromisoformat('2027-05-01T10:00:00+03:00')
        rows=[dict(code='adult',name='Бег 1 км',distance=1,catalog_slot_id=1),
              dict(code='child',name='Бег 1 км с футболкой',distance=1,catalog_slot_id=2)]
        slots=[(row,start,1) for row in rows]
        self.assertEqual(len(russiarunning_course_starts(slots)),2)
        course_map={r['code']:dict(id=r['catalog_slot_id'],name=r['name'],reported_km=1) for r in rows}
        inventory=rr_inventory(slots,dict(slots=[dict(id=1),dict(id=2)]),course_map)
        self.assertEqual({r['catalog_id'] for r in inventory['observed']},{1,2})


class ActualDiffPreflight(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_unconfirmed_implicit_expiry_is_removed_without_blocking_a_valid_price(self):
        b=load_baselines();details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'));races=Path('work/races.txt').read_text(encoding='utf-8-sig')
        name=next(n for n,r in b.items() if r['id']==12);slot=b[name]['slots'][0]
        field=dict(field='price_rub',subject='course',slot_id=slot['id'],slot_km=slot['km'],observed=1234,baseline=slot.get('price'),decision='candidate',explicit=True)
        report=dict(day=DAY,input='live',status='complete',sources=[dict(source='official-commerce-contract',race=name,url='https://example.org/event',checked_at=DAY+'T12:00:00+03:00',fields=[field])])
        changes,_=normalize(report,b,SOURCE_REGISTRY);good=next(c for c in changes if c['field']=='price_rub')
        bad=dict(good,price_until='2027-01-31')
        accepted,refused=partition(report,[bad,good],b,details,races)
        self.assertEqual(accepted,[good]);self.assertEqual(len(refused),1)
        self.assertIn('Фактический патч',refused[0]['reason'])

    def batch(self):
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==12);slots=b[name]['slots']
        fields=[dict(field='price_rub',subject='course',slot_id=s['id'],slot_km=s['km'],observed=1234+s['id'],baseline=s.get('price'),decision='candidate',explicit=True) for s in slots]
        report=dict(day=DAY,input='live',status='complete',sources=[dict(source='official-commerce-contract',race=name,url='https://example.org/event',checked_at=DAY+'T12:00:00+03:00',fields=fields)])
        changes,_=normalize(report,b,SOURCE_REGISTRY)
        return b,name,report,[c for c in changes if c['field']=='price_rub']

    def test_one_package_reads_the_report_once_and_decides_as_separate_checks_do(self):
        # 12.12.2026 ночной прогон не уложился в 18 минут: отчёт разбирался заново для каждой пары правок.
        from contextlib import nullcontext
        from pilot import autopilot_validation as validation
        b,name,report,changes=self.batch();self.assertGreater(len(changes),1)
        package=[dict(changes[0],new=1),*changes]
        details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'));races=Path('work/races.txt').read_text(encoding='utf-8-sig')
        with patch.object(validation,'shared_choices',lambda *_:nullcontext()):separate=partition(report,package,b,details,races)
        with patch.object(validation,'normalize',wraps=normalize) as read:shared=partition(report,package,b,details,races)
        self.assertEqual(shared,separate);self.assertEqual(len(shared[1]),1);self.assertEqual(read.call_count,1)

    def test_shared_reading_ends_with_the_package_and_never_serves_another_report(self):
        from pilot.autopilot_validation import confirms,selected,shared_choices
        b,name,report,changes=self.batch();c=changes[0];other=deepcopy(report)
        other['sources'][0]['fields'][0]['observed']+=1
        check=lambda r:confirms(r,b,name,'price_rub',c['new'],sid=c['slot_id'])
        with shared_choices(report,b):
            self.assertTrue(check(report));self.assertFalse(check(other))
            selected(report,b,name,'price_rub',sid=c['slot_id'])['new']=0
            self.assertTrue(check(report))
        report['sources'][0]['fields'][0]['observed']+=1
        self.assertFalse(check(report))

    def test_shared_platform_hour_does_not_replace_the_programme_start(self):
        # Балтийский трейл: площадка ставит всем 20:00 (Пижамный забег), положение — 20:30 и 22:15.
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==38)
        def proposed(value):
            fields=[dict(field='slot_start',subject='course',slot_id=s['id'],slot_km=s['km'],observed=value,baseline=None,decision='candidate',explicit=True) for s in b[name]['slots']]
            report=dict(day=DAY,input='live',status='complete',sources=[dict(source='official-commerce-contract',race=name,url='https://example.org/event',checked_at=DAY+'T12:00:00+03:00',fields=fields)])
            return [c for c in normalize(report,b,SOURCE_REGISTRY,include_confirmed=True)[0] if c['field']=='slot_start']
        self.assertEqual(proposed('2027-06-26 20:00'),[])
        self.assertEqual(len(proposed('2027-06-26 20:40')),len(b[name]['slots']))

    def test_failed_new_card_does_not_leave_a_hole_in_the_next_new_race_id(self):
        from pilot.tests.test_new_races import card,ROUTE,RACES
        first=change(card(),2,DAY,ROUTE,DAY+'T12:00:00+03:00')
        first['new']['detail']['slots'][0]['km']=999
        second=change(card(),3,DAY,ROUTE,DAY+'T12:00:00+03:00')
        b={'Existing':dict(id=1,slots=[],dates=['2027-01-01']*2,links=[],prices={},distances=[],state='planned')}
        accepted,refused=partition(dict(day=DAY,sources=[]),[first,second],b,{},RACES)
        self.assertEqual(len(refused),1);self.assertEqual([c['race_id'] for c in accepted],[2])
        self.assertEqual(accepted[0]['new']['row'].split('|')[0],'2')

    def test_new_card_native_code_order_does_not_reassign_ids_or_hide_changed_values(self):
        from pilot.tests.test_new_races import card,ROUTE
        a=card();a['slots'].append(dict(a['slots'][0],code='second',name='Second adult',price=2000))
        c=change(a,2,DAY,ROUTE,DAY+'T12:00:00+03:00');other=deepcopy(a);other['slots'].reverse()
        self.assertEqual(change(other,2,DAY,ROUTE,DAY+'T12:00:00+03:00')['new'],c['new'])
        verify_card(c['new'],2,other)
        other['slots'][0]['price']=3000
        with self.assertRaises(ValueError):verify_card(c['new'],2,other)


class AutomaticCheckReporting(unittest.TestCase):
    def test_latest_check_result_wins_and_a_current_failure_stays_visible(self):
        old=dict(name='prices',status='COMPLETED',conclusion='FAILURE',completedAt='2026-12-11T10:00:00Z')
        new=dict(old,conclusion='SUCCESS',completedAt='2026-12-11T11:00:00Z')
        self.assertEqual(failed(dict(statusCheckRollup=[new,old])),[])
        self.assertEqual(failed(dict(statusCheckRollup=[old,dict(new,conclusion='TIMED_OUT')])),['prices'])

    def test_failure_alone_creates_attention_without_an_owner_question(self):
        _,snapshot=prepare(dict(entries={},autopilot=dict(policy_version=2)),None,DAY,repo='owner/repo',attention=[dict(url='https://github.com/owner/repo/pull/149',failed_checks=['Current catalogue prices'],automatic_pr=True)])
        self.assertIn('**Требует внимания**',snapshot['body']);self.assertIn('/pull/149',snapshot['body'])
        self.assertNotIn('**Вопросы**',snapshot['body']);self.assertFalse(snapshot['items'])

    def test_only_recorded_open_app_prs_are_selected_for_recheck(self):
        plan=dict(base_sha='a'*40,files={'work/race_details.json':'hash'},changes=[dict(policy_version=2,race_id=1,slot_id=1,field='price_rub',old=1,new=2)])
        key=plan_id(plan);state=dict(proposals={key:plan})
        pr=dict(number=149,state='OPEN',isDraft=False,isCrossRepository=False,baseRefName='main',headRefName='pilot/auto-'+key,author=dict(is_bot=True))
        self.assertEqual(select([pr],state),['149'])
        for changes in (dict(state='CLOSED'),dict(isDraft=True),dict(isCrossRepository=True),dict(baseRefName='other'),dict(author=dict(is_bot=False)),dict(headRefName='pilot/auto-'+'b'*64)):
            self.assertFalse(select([dict(pr,**changes)],state))
        self.assertFalse(select([pr],dict(proposals={})))

    def test_scheduled_recheck_takes_only_unfinished_prs_on_the_current_main(self):
        plan=dict(base_sha='a'*40,files={'work/race_details.json':'hash'},changes=[dict(policy_version=2,race_id=1,slot_id=1,field='price_rub',old=1,new=2)])
        key=plan_id(plan);state=dict(proposals={key:plan})
        names=('build-and-test','Current catalogue prices','Current registration status','Current schedule and course facts')
        green=[dict(context=n,state='SUCCESS') for n in names]
        red=[dict(context=n,state='FAILURE' if n=='Current catalogue prices' else 'SUCCESS') for n in names]
        pr=dict(number=203,state='OPEN',isDraft=False,isCrossRepository=False,baseRefName='main',baseRefOid='a'*40,
                headRefName='pilot/auto-'+key,author=dict(is_bot=True),statusCheckRollup=red)
        self.assertEqual(select([pr],state,main='a'*40),['203'])
        self.assertEqual(select([dict(pr,statusCheckRollup=green)],state,main='a'*40),[])
        self.assertEqual(select([pr],state,main='b'*40),[],'на старой main PR заменит следующий прогон')
        self.assertEqual(select([dict(pr,statusCheckRollup=green)],state),['203'],'после правки main — все')
        workflow=Path('.github/workflows/recheck-auto-prs.yml').read_text(encoding='utf-8')
        self.assertIn("cron: '37 * * * *'",workflow)

    def test_recheck_workflow_reuses_trusted_main_checks_with_pending_statuses(self):
        workflow=Path('.github/workflows/recheck-auto-prs.yml').read_text(encoding='utf-8')
        self.assertIn('branches: [main]',workflow);self.assertIn("- 'pilot/**'",workflow)
        self.assertIn('uses: ./.github/workflows/validate-catalog-pr.yml',workflow)
        self.assertIn('fail-fast: false',workflow);self.assertIn('statuses: write',workflow)
        self.assertNotIn('contents: write',workflow);self.assertIn("needs.list.outputs.prs != '[]'",workflow)
        checked=Path('.github/workflows/validate-catalog-pr.yml').read_text(encoding='utf-8')
        self.assertIn('ref: ${{ github.workflow_sha }}',checked)
        for name in ('prices','registration','courses'):
            block=checked.split('        id: '+name+'\n',1)[1].split('\n      - ',1)[0]
            self.assertIn('GH_TOKEN: ${{ github.token }}',block)
        self.assertIn('PR_STATUS_PHASE=pending',checked)
