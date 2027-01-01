"""Documents never block primary facts; bounded work survives collector runs."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import gzip,json
from pathlib import Path
import unittest
from unittest.mock import patch

from pilot import executor_review as work
from pilot import autopilot, check_sources
from pilot.auto_apply import digest
from pilot.autopilot_data import patch as patch_data
from pilot.check_sources import Source,make_field,load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_facts import extract
from pilot.document_monitor import update
from pilot.scope_policy import legacy_scope

NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
NAME='Ясный старт'
URL='https://myrace.info/static/event900/rules.txt'
TEXT='''ПОЛОЖЕНИЕ о соревновании «Ясный старт» 2027.
Дата проведения соревнования: 1 мая 2027 года.
Старт дистанции 10 км — 10:15.
Дистанция 10 км. Лимит времени: 2 часа 30 минут
Регистрация заканчивается 30 апреля 2027 года в 23:59.
Участники допускаются по медицинским справкам; организатор отвечает за безопасность.
'''


def base():
    return {NAME:dict(id=900,name=NAME,dates=['2027-05-01']*2,links=['https://myrace.info/events/900'],
        documentCourseBindings=[dict(slot_id=1,scope_ids=[1],pattern=r'дистанци[ия]\s+10\s+км',identity=dict(km=10,audience='adult'))],regulation_url=URL,state='planned',regUrl='https://myrace.info/events/900',slots=[dict(id=1,km=10,time='09:00',limit=120)])}


def sources():
    return [Source('myrace-900',NAME,'https://myrace.info/events/900','text/html',None,('date_range','registration'))]


def report():
    fields=[make_field('date_range',['2027-05-01']*2,['2027-05-01']*2,'Явная дата события'),
        make_field('regulation_links',[dict(url=URL,label='Положение')],None,'Явная ссылка'),
        dict(make_field('registration','open','planned','Регистрация открыта'),explicit=True)]
    return dict(input='live',day='2026-12-10',document_checked_at=NOW.isoformat(),status='complete',snapshot='stage4',trigger='morning',
        sources=[dict(source='myrace-900',race=NAME,url=sources()[0].url,checked_at=NOW.isoformat(),fields=fields)])


def monitor(r,previous=None,raw=TEXT):
    def loader(url,hosts):
        if isinstance(raw,Exception):raise raw
        return raw.encode(),'text/plain'
    with patch('pilot.document_monitor.configured_sources',return_value=sources()),patch('pilot.document_monitor.reviewed_regulations',return_value={}):
        return update(r,base(),previous or {},{},loader=loader)


class PastRacePolling(unittest.TestCase):
    def test_end_date_in_local_time_controls_event_polling_and_keeps_discovery(self):
        baselines = {
            'ended': dict(id=101, dates=['2027-01-01']*2, utc_offset='+03:00'),
            'still_today': dict(id=102, dates=['2027-01-01']*2, utc_offset='+02:00'),
            'multi_day': dict(id=103, dates=['2027-01-01', '2027-01-03'], utc_offset='+03:00'),
        }
        sources = [Source(name, name, f'https://example.test/{name}', 'text/html', None, ())
                   for name in baselines]
        sources.append(Source('discovery', None, 'https://example.test/calendar', 'text/html', None, ()))

        def probe(group, full_catalogue, _):
            self.assertEqual(full_catalogue, baselines)
            return [dict(source=source.key, race=source.race, status='observed', checks={}, fields=[])
                    for source in group]

        with (patch.object(check_sources, 'load_baselines', return_value=baselines),
              patch.object(check_sources, 'configured_sources', return_value=sources),
              patch.object(check_sources, 'check_group', side_effect=probe),
              patch('pilot.tier_monitor.prioritize', return_value=sources)):
            result = check_sources.run(Path('fixtures'), now=datetime(2027,1,1,21,30,tzinfo=timezone.utc))
        self.assertEqual(result['archived_race_ids'], [101])
        self.assertEqual(result['attempted_sources'], ['still_today', 'multi_day', 'discovery'])


class ExplicitFacts(unittest.TestCase):
    def test_named_course_time_limit_and_date_use_an_explicit_id_binding(self):
        fields=extract(TEXT,base()[NAME])['fields']
        self.assertEqual({f['field']:f['observed'] for f in fields},dict(date_range=['2027-05-01']*2,km=10,slot_start='2027-05-01 10:15',time_limit_min=150))

    def test_duration_sentence_is_not_cut_short_and_approximate_length_is_not_exact(self):
        result=extract(TEXT.replace('2 часа 30 минут','2 часа 30 минут.'),base()[NAME])
        self.assertEqual(next(f['observed'] for f in result['fields'] if f['field']=='time_limit_min'),150)
        for replacement in ('около 10 км','до 10 км','10 км 200 м'):
            result=extract(TEXT.replace('10 км',replacement),base()[NAME])
            self.assertFalse(any(f['field'] in ('km','slot_start','time_limit_min') for f in result['fields']))

    def test_multiple_waves_or_duplicate_kilometres_do_not_choose_a_time(self):
        b=base()[NAME];b['slots'].append(dict(id=2,km=10,name='Другой билет'))
        self.assertFalse(any(f['field']=='slot_start' for f in extract(TEXT,b)['fields']))
        text=TEXT.replace('10:15.','10:15 и 10:30.')
        self.assertFalse(any(f['field']=='slot_start' for f in extract(text,base()[NAME])['fields']))
        text=TEXT.replace('Старт дистанции','Выдача стартовых пакетов дистанции')
        self.assertFalse(any(f['field']=='slot_start' for f in extract(text,base()[NAME])['fields']))

    def test_registration_date_and_child_or_relay_ticket_do_not_supply_adult_start(self):
        text=TEXT.replace('Дата проведения соревнования:','Регистрация до:')
        self.assertFalse(any(f['field']=='date_range' for f in extract(text,base()[NAME])['fields']))
        for title in ('Старт детского забега','Старт эстафеты'):
            fields=extract(TEXT.replace('Старт дистанции',title),base()[NAME])['fields']
            self.assertFalse(any(f['field']=='slot_start' for f in fields))

    def test_numeric_two_day_range_is_read_whole(self):
        # «Дата проведения: 09.10.2027-10.10.2027» раньше читалась как один день 9 октября.
        b=base()[NAME]
        for text,expected in (('Дата проведения: 09.10.2027-10.10.2027;',['2027-10-09','2027-10-10']),
                              ('Дата проведения: 09.10.2027 – 10.10.2027.',['2027-10-09','2027-10-10']),
                              ('Дата проведения: 09.10.2027.',['2027-10-09']*2)):
            self.assertEqual(next(f['observed'] for f in extract(text,b)['fields'] if f['field']=='date_range'),expected)
        self.assertFalse(any(f['field']=='date_range' for f in extract('Дата проведения: 10.10.2027-09.10.2027.',b)['fields']))

    def test_conflicting_time_is_ignored_while_independent_limit_survives(self):
        result=extract(TEXT+'\nСтарт дистанции 10 км — 11:00.',base()[NAME])
        self.assertFalse(any(f['field']=='slot_start' for f in result['fields']))
        self.assertTrue(any(f['field']=='time_limit_min' for f in result['fields']))
        self.assertTrue(result['issues'])

    def test_saved_real_regulations_remain_observations_and_old_season_is_not_relabelled(self):
        root=Path(__file__).parent/'fixtures';b=load_baselines();byid={r['id']:r for r in b.values()}
        cases=json.loads(gzip.decompress((root/'document-schedules.json.gz').read_bytes()))
        for case in cases:
            result=extract(case['text'],byid[int(case['race_id'])])
            self.assertTrue(all(f.get('slot_id') in {s['id'] for s in byid[int(case['race_id'])]['slots']} for f in result['fields'] if f['field'] in ('slot_start','time_limit_min','km')))
        norilsk=(root/'norilsk-regulation-2027.txt').read_text(encoding='utf-8')
        race=next(r for n,r in b.items() if 'Норильск' in n)
        result=extract(norilsk,race)
        self.assertEqual(next(f['observed'] for f in result['fields'] if f['field']=='date_range'),['2027-08-21']*2)


class Publication(unittest.TestCase):
    def normalize(self,r):
        with patch('pilot.check_sources.configured_sources',return_value=sources()):
            return autopilot.normalize(r,base(),{},include_confirmed=True)[0]

    def test_platform_placeholder_does_not_disqualify_a_verified_document_time(self):
        r = report()
        monitor(r)
        value = '2027-05-01 10:15'
        r['sources'][0]['fields'].append(dict(
            make_field('slot_start', value, '2027-05-01 09:00', 'Общие часы площадки'),
            slot_id=1, slot_km=10))
        registry = {'service_times': {'900': {'values': [value], 'platform_only': True}}}
        with patch('pilot.check_sources.configured_sources', return_value=sources()):
            changes, _ = autopilot.normalize(r, base(), registry, include_confirmed=True)
        start = next(change for change in changes if change['field'] == 'slot_start')
        self.assertEqual(start['new'], value)
        self.assertEqual(start['selected']['rank'], 3)
        self.assertTrue(next(e for e in start['evidence'] if e['source'] == 'myrace-900')['service'])
        registry['service_times']['900'].pop('platform_only')
        with patch('pilot.check_sources.configured_sources', return_value=sources()):
            changes, _ = autopilot.normalize(r, base(), registry, include_confirmed=True)
        self.assertFalse(any(change['field'] == 'slot_start' for change in changes))

    def test_current_primary_link_and_matching_date_allow_auxiliary_time_and_limit(self):
        r=report();monitor(r)
        changes=self.normalize(r);preview=autopilot.classify(changes,day=r['day'],auto_apply='on')
        self.assertEqual({c['field'] for c in preview['automatic']},{'registration','slot_start','time_limit_min'})
        self.assertFalse(preview['owner'])
        fields={c['field']:c for c in preview['automatic']}
        self.assertEqual(fields['slot_start']['selected']['rank'],3)
        rows='900|05-01||MOS||||R|'+NAME+'|Москва|Org|10|||\n'
        patched=patch_data(preview['automatic'],base(),rows)
        detail=json.loads(patched['work/race_details.json'])[NAME]
        self.assertEqual(detail['slots'][0]['time'],'10:15');self.assertEqual(detail['slots'][0]['limit'],150)

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_primary_disagreement_wins_and_document_is_executor_work_not_owner_question(self):
        r=report();r['sources'][0]['fields'].append(dict(make_field('slot_start','2027-05-01 11:00','2027-05-01 09:00','Площадка', '10 км'),slot_id=1,slot_km=10))
        monitor(r);preview=autopilot.classify(self.normalize(r),day=r['day'],auto_apply='on')
        self.assertEqual(next(c['new'] for c in preview['automatic'] if c['field']=='slot_start'),'2027-05-01 11:00')
        self.assertTrue(r['executor_documents']);self.assertFalse(preview['owner'])

    def test_missing_link_reused_source_or_different_date_never_promote_document(self):
        for kind in ('no-link','reused','date'):
            r=report();monitor(r)
            if kind=='no-link':r['sources'][0]['fields']=[f for f in r['sources'][0]['fields'] if f['field']!='regulation_links']
            elif kind=='reused':r['sources'][0]['reused']=True
            else:r['sources'][0]['fields'][0]['observed']=['2027-05-02']*2
            with self.subTest(kind=kind):self.assertFalse(any(c['field']=='slot_start' for c in self.normalize(r)))

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_unreadable_document_preserves_previous_good_and_primary_updates(self):
        r=report();before=monitor(r);r=report();r['document_checked_at']=(NOW+timedelta(hours=1)).isoformat()
        state=monitor(r,before,ValueError('Unreadable document'))
        self.assertEqual(state['races']['900']['last_good'],before['races']['900']['last_good'])
        self.assertTrue(r['executor_documents'])
        changes=self.normalize(r);preview=autopilot.classify(changes,day=r['day'],auto_apply='on')
        self.assertEqual([c['field'] for c in preview['automatic']],['registration'])

    def test_two_auxiliary_documents_that_disagree_never_select_an_arbitrary_time(self):
        r=report();monitor(r)
        other=deepcopy(r['document_facts'][0]);other['source']+='-other'
        for f in other['fields']:
            if f['field']=='slot_start':f['observed']='2027-05-01 11:00'
        r['document_facts'].append(other)
        conflicts = [c for c in self.normalize(r) if c['field'] == 'slot_start']
        self.assertTrue(conflicts)
        self.assertTrue(all(c['conflict'] and c['selected'] is None for c in conflicts))
        preview = autopilot.classify(conflicts, day=r['day'], auto_apply='on')
        self.assertFalse(preview['automatic'])
        self.assertEqual(len(preview['executor']), len(conflicts))

    def test_publication_context_can_omit_links_without_crashing_source_validation(self):
        r=report();monitor(r);b=base();b[NAME].pop('links')
        with patch('pilot.check_sources.configured_sources',return_value=sources()):
            changes=autopilot.normalize(r,b,{},include_confirmed=True)[0]
        self.assertTrue(any(c['field']=='slot_start' for c in changes))

    def test_pr_validation_rechecks_the_primary_and_does_not_fall_back_to_old_document_priority(self):
        from pilot.validate_draft_courses import validate
        r=report();monitor(r)
        c=dict(race_id=900,slot_id=1,field='slot_start',old='2027-05-01 09:00',new='2027-05-01 10:15')
        with patch('pilot.check_sources.configured_sources',return_value=sources()):
            self.assertFalse(validate(r,[c],base())[0])
        r['sources'][0]['fields'].append(dict(make_field('slot_start','2027-05-01 11:00',c['old'],'Изменённый первоисточник'),slot_id=1,slot_km=10))
        with patch('pilot.check_sources.configured_sources',return_value=sources()):
            self.assertTrue(validate(r,[c],base())[0])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_wrong_season_never_supplies_facts(self):
        r=report();monitor(r,raw=TEXT.replace('2027','2026'))
        self.assertFalse(r['document_facts']);self.assertTrue(r['executor_documents'])


class WorkBudget(unittest.TestCase):
    def test_exact_deadline_defers_for_seven_days_and_does_not_restart_early(self):
        entry=dict(spent_seconds=800,started_at=NOW.isoformat(),unresolved=True)
        self.assertFalse(work.due(entry,NOW+timedelta(seconds=100)))
        self.assertEqual(entry['spent_seconds'],900)
        self.assertEqual(work.stamp(entry['review_after']),NOW+timedelta(seconds=100,days=7))
        work.new_cycle(entry,NOW+timedelta(days=6));self.assertEqual(entry['spent_seconds'],900)
        work.new_cycle(entry,NOW+timedelta(days=8));self.assertEqual(entry['spent_seconds'],0)

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_deferred_document_does_not_download_but_primary_is_not_skipped(self):
        r=report();state=monitor(r,raw=ValueError('Unreadable'))
        work.charge(state['races']['900']['executor'],900,NOW)
        r=report()
        with patch('pilot.document_monitor.configured_sources',return_value=sources()),patch('pilot.document_monitor.reviewed_regulations',return_value={}),patch('pilot.document_monitor.download') as download:
            after=update(r,base(),state,{},loader=download)
        download.assert_not_called();self.assertFalse(r['document_facts'])
        self.assertEqual(len(r['sources']),1);self.assertFalse(r['executor_documents'][0]['due'])

    def test_manual_budget_stops_additional_documents_in_the_same_race(self):
        from types import SimpleNamespace
        from pilot.document_monitor import document_key
        r=report();r['sources'][0]['fields'][1]['observed'].append(dict(url=URL+'?second=1',label='Второй документ'))
        clock=[0];calls=[]
        def loader(url,hosts):calls.append(url);clock[0]+=20;return TEXT.encode(),'text/plain'
        old=dict(version=1,races={'900':dict(executor=dict(spent_seconds=890,unresolved=True),latest={},last_good={})},history=[])
        with patch('pilot.document_monitor.configured_sources',return_value=sources()),patch('pilot.document_monitor.reviewed_regulations',return_value={}),patch('pilot.document_monitor.time',SimpleNamespace(monotonic=lambda:clock[0])):
            state=update(r,base(),old,{},loader=loader)
        self.assertEqual(len(calls),1)
        self.assertEqual(state['races']['900']['executor']['spent_seconds'],900)
        self.assertTrue(state['races']['900']['executor'].get('review_after'))

    def test_owner_queue_moves_old_evidence_to_executor_and_keeps_it_on_no_observation(self):
        row=dict(status='pending',field='schedule_review',race_id=900,race=NAME,observations=[dict(source='regulation-900',url=URL)])
        q=dict(entries={'stable-id':row})
        self.assertEqual(work.route_queue(q,{}),1);self.assertEqual(row['status'],'resolved')
        self.assertIn('stable-id',q['entries']);self.assertEqual(len(q['executor_documents']),1)
        work.route_queue(q,{});self.assertEqual(len(q['executor_documents']),1)
        work.route_queue(q,dict(executor_documents_checked=[900],executor_documents=[]));self.assertFalse(q['executor_documents'])

    def test_new_distance_from_regulation_stays_a_queue_question(self):
        proof=[dict(source='regulation-900',url=URL)]
        rows={field:dict(status='pending',field=field,race_id=900,race=NAME,observations=proof)
              for field in ('course_addition','slot_start')}
        q=dict(entries=deepcopy(rows))
        self.assertEqual(work.route_queue(q,{}),1)
        self.assertEqual(q['entries']['course_addition'],rows['course_addition'])
        self.assertEqual(q['entries']['slot_start']['resolved_by'],'executor-documents-stage4')

    def test_deferred_note_is_published_and_only_fresh_resolution_clears_it(self):
        r=report();r.update(executor_documents=[dict(race_id=900,subject='15 минут',urls=[URL])],executor_documents_checked=[])
        changes,_=autopilot.annotate([],r,base(),{},r['day'])
        note=changes[0]['new'];self.assertEqual(note['executor:document']['kind'],'review')
        b=base();b[NAME]['autopilotNotes']=note
        self.assertFalse(autopilot.annotate([],report(),b,{},r['day'])[0])
        fresh=report();fresh['executor_documents_checked']=[900]
        self.assertEqual(autopilot.annotate([],fresh,b,{},r['day'])[0][0]['new'],{})


if __name__=='__main__':unittest.main()
