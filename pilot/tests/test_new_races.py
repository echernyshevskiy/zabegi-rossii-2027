"""Stage 2 admission, queue migration, source replay and explicit weekly consent."""
from copy import deepcopy
from datetime import datetime,timezone
import json,unittest
from pathlib import Path
from unittest.mock import patch
from pilot import new_races as n
from pilot.candidate_cards import extract,length
from pilot.autopilot import classify
from pilot.autopilot_data import patch as apply,value
from pilot.new_race_commands import select,fresh,build
from pilot.new_race_sources import parse
from pilot.review_transport import BOT

NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
ROUTE=dict(provider='russiarunning',code='Test2027',url='https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=Test2027',name='Снежный полумарафон',place='Москва')
RACES='1|05-01||MOS|||A|C|Старый старт|Москва|Org||||https://example.org\n'
def payload():
    return dict(code='Test2027',title='Снежный полумарафон',place='Москва',organizerName='Организатор',disciplineCode='run',beginDate='2027-01-20T00:00:00',endDate='2027-01-20T00:00:00',races=[dict(code='adult',name='10 км',distance=10,disciplineCode='run',raceDate='2027-01-20T10:00:00',hideRaceDate=False,hideAvailabilityParticipantsCount=True,disableRegistration=False,isParticipantLimitReached=False,registrationOpenDate='2026-12-01T00:00:00+03:00',registrationCloseDate='2027-01-19T00:00:00+03:00')])
def raw(p=None):return json.dumps(p or payload()).encode()
def card():return extract(raw(),ROUTE,n.rules(),NOW)
def candidate(key='one',category='new'):
    return dict(id=key,revision='revision1',category=category,race_id=None,race=ROUTE['name'],start='2027-01-20',field='date_range',status='pending',discovery_members=[dict(source='probeg-index',url='https://probeg.org/event/1/',name=ROUTE['name'],place='Москва',date='2027-01-20',primary_urls=[])])

class Admission(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_complete_rr_no_invented_price_and_permanent_ids(self):
        c=card();self.assertEqual(c['slots'][0]['km'],10);self.assertNotIn('price',c['slots'][0]);self.assertEqual(c['state'],'open')
        change=n.change(c,2,'2026-12-10',ROUTE,NOW.isoformat());out=apply([change],{},RACES,dict(version=1,races={'1':[]}))
        detail=json.loads(out['work/race_details.json'])[c['name']]
        self.assertEqual(detail['newUntil'],'2026-12-24');self.assertEqual(detail['slots'][0]['id'],1)
        self.assertEqual(json.loads(out['work/distance_ids.json'])['races']['2'],[1]);self.assertEqual(value({c['name']:detail},change,out['work/races.txt']),change['new'])
        self.assertEqual(len(classify([change],day='2026-12-10',auto_apply='on')['automatic']),1)

    def test_event_time_tariff_twins_and_season_pass_are_not_course_facts(self):
        base=payload()['races'][0]
        p=payload();p['races']=[dict(base,code=c,name=name,distance=km) for c,name,km in [
            ('a','7 км индивидуальное участие ОПТИМУМ',7),('b','7 км индивидуальное участие ЭКОНОМ',7),
            ('c','10 км',10),('d','все этапы',15)]]
        c=extract(raw(p),ROUTE,n.rules(),NOW)
        change=n.change(c,2,'2026-12-10',ROUTE,NOW.isoformat());detail=change['new']['detail']
        self.assertEqual([(s['name'],s.get('label'),s.get('time')) for s in detail['slots']],
                         [('7 км индивидуальное участие ЭКОНОМ','7 км',None),('10 км',None,None)])
        n.verify_card(change['new'],2,c)
        # Ежедневная сверка добавленного старта не возвращает отброшенное.
        baseline=dict(id=2,slots=detail['slots'],distances=[7,10],dates=['2027-01-20']*2)
        fields=parse(raw(p),baseline,route=ROUTE,identity_version=2,added=detail['newRaceSource'])
        self.assertFalse([f for f in fields if f['field']=='slot_start'])
        inventory=next(f for f in fields if f['field']=='course_inventory')
        self.assertEqual(sorted(r['code'] for r in inventory['observed']),['b','c'])

    def test_different_platform_times_are_kept(self):
        p=payload();base=p['races'][0]
        p['races'].append(dict(base,code='half',name='21,1 км',distance=21.1,raceDate='2027-01-20T09:00:00'))
        slots=n.change(extract(raw(p),ROUTE,n.rules(),NOW),2,'2026-12-10',ROUTE,NOW.isoformat())['new']['detail']['slots']
        self.assertEqual(sorted(s['time'] for s in slots),['09:00','10:00'])

    def test_formats_outside_the_project_are_not_distances(self):
        base=payload()['races'][0]
        names=['10 км','Эстафета 5х1 км','Каникросс 5К с собакой','Корпоративный забег (5*5K)',
               'Северная ходьба 5 км','5 км бег и скандинавская ходьба']
        p=payload();p['races']=[dict(base,code=str(i),name=name,distance=5) for i,name in enumerate(names)]
        c=extract(raw(p),ROUTE,n.rules(),NOW)
        self.assertEqual([s['name'] for s in c['slots']],['10 км','Эстафета 5х1 км','5 км бег и скандинавская ходьба'])
        from pilot.scope_policy import composition
        self.assertFalse(composition([dict(name='Скандинавская ходьба 5 км',km=5,audience='adult')]))

    def test_distance_field_wins_over_the_name(self):
        from pilot.new_race_cleanup import course_fields
        self.assertEqual(course_fields('5 К (6,2 км)',6.5)['label'],'5 К · 6,5 км')
        self.assertEqual(course_fields('Детский забег 600 м (Возраст 1-4 года)',0.3,kids=True),
                         dict(label='300 м',minAge=1,maxAge=4))
        # Владелец сверил с сайтом организатора: площадка указывает 25 км вместо 21.
        code='602e7ade-f755-489e-ac53-f4f3a08dfc70'
        route=dict(ROUTE,code='FESTIVALULTRA1002027',url=ROUTE['url'].replace('Test2027','FESTIVALULTRA1002027'))
        p=payload();p['code']=route['code'];p['races'][0].update(code=code,name='ПОЛЫНЬ 21 КМ',distance=25)
        self.assertEqual([s['km'] for s in extract(raw(p),route,n.rules(),NOW)['slots']],[21])

    def test_name_segments_and_day_range(self):
        from pilot.new_race_cleanup import race_name
        self.assertEqual(race_name('МУЛЬТИ СЕРИЯ — ДИСНЕЙ'),'Мульти серия — Дисней')
        self.assertEqual(race_name('Фестиваль «УЛЬТРА100» 14 - 15 августа'),'Фестиваль «УЛЬТРА100»')
        self.assertEqual(race_name('Забег Победы 9 мая'),'Забег Победы 9 мая')

    def test_clean_row_without_template_note(self):
        # Известно — пишем, неизвестно — молчим: без шаблонного примечания, регион по месту, имя без заглавных и года.
        p=payload();p.update(title='СНЕЖНЫЙ ПОЛУМАРАФОН 2027',organizerName='АНО «ЗИМНИЙ БЕГ»')
        c=extract(raw(p),ROUTE,n.rules(),NOW)
        change=n.change(c,2,'2026-12-10',ROUTE,NOW.isoformat());row=change['new']['row'].split('|')
        self.assertEqual((row[3],row[8],row[12]),('MOS','Снежный полумарафон',''))
        self.assertEqual(change['race'],row[8])
        self.assertNotIn('уточня',change['new']['row'])
        self.assertEqual(n.verify_card(change['new'],2,c)['name'],'СНЕЖНЫЙ ПОЛУМАРАФОН 2027')

    def test_explicit_price_only_with_own_currency_and_display_flag(self):
        p=payload();p['races'][0].update(participationPrice=1234,priceCurrency='RUB',showParticipationPrice=True)
        self.assertEqual(extract(raw(p),ROUTE,n.rules(),NOW)['slots'][0]['price'],1234)
        p['races'][0]['showParticipationPrice']=False;self.assertNotIn('price',extract(raw(p),ROUTE,n.rules(),NOW)['slots'][0])

    def test_excluded_kids_virtual_wrong_identity_and_hour_units(self):
        for label,extra in [('Детский 10 км',{}),('10 км',dict(isVirtualRace=True))]:
            p=payload();p['races'][0].update(name=label,**extra)
            with self.subTest(label=label,extra=extra),self.assertRaises(ValueError):extract(raw(p),ROUTE,n.rules(),NOW)
        p=payload();p['eventAddress']='Москва, стадион Лужники'
        with self.assertRaises(ValueError):extract(raw(p),ROUTE,n.rules(),NOW)
        for text in ['1 час','2 часа, 90 минут','бег 6 часов 10 км']:self.assertIsNone(length(text))
        self.assertEqual(length('1500 м'),1.5)
        p=payload();p['place']='Казань'
        with self.assertRaises(ValueError):extract(raw(p),ROUTE,n.rules(),NOW)

    def test_fresh_replay_rejects_changed_card_rules_and_forged_price(self):
        c=n.change(card(),2,'2026-12-10',ROUTE,NOW.isoformat())
        self.assertEqual(n.verify(c['new'],2,fetch=lambda _:raw())['name'],ROUTE['name'])
        changed=deepcopy(c['new']);changed['detail']['slots'][0]['price']=0
        with self.assertRaises(ValueError):n.verify(changed,2,fetch=lambda _:raw())
        changed=deepcopy(c['new']);changed['detail']['newRaceSource']['rules_digest']='other'
        with self.assertRaises(ValueError):n.verify(changed,2,fetch=lambda _:raw())

    def test_rollback_keeps_ids_and_marks_retired(self):
        c=n.change(card(),2,'2026-12-10',ROUTE,NOW.isoformat());out=apply([c],{},RACES,dict(version=1,races={'1':[]}))
        inverse=dict(c,old=c['new'],new=None)
        rolled=apply([inverse],json.loads(out['work/race_details.json']),out['work/races.txt'],json.loads(out['work/distance_ids.json']),rollback=True)
        self.assertTrue(json.loads(rolled['work/race_details.json'])[c['race']]['retiredRace']);self.assertEqual(rolled['work/races.txt'],out['work/races.txt'])
        self.assertIsNone(value(json.loads(rolled['work/race_details.json']),c,rolled['work/races.txt']))
        self.assertNotIn('work/distance_ids.json',rolled)

class Queue(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_aggregate_and_ambiguous_move_out_of_questions_with_stable_numbers(self):
        q=dict(entries={k:candidate(k,cat) for k,cat in [('a','new'),('b','ambiguous')]})
        with patch.object(n,'target',return_value=None):state,changes=n.update(q,{},RACES,{},now=NOW)
        self.assertEqual(state['counts'],dict(weekly=2));self.assertFalse(changes);self.assertTrue(all(r['status']=='resolved' for r in q['entries'].values()))
        with patch.object(n,'target',return_value=None):again,_=n.update(q,state,RACES,{},now=NOW)
        self.assertEqual(again['next_number'],3);self.assertEqual(again['entries']['a']['number'],1)

    def test_owner_excluded_series_is_closed_before_and_after_reading(self):
        # Решение владельца 18.12.2026: «Фестиваль бега» в Косинском парке не добавляется по дням.
        q=dict(entries={'a':dict(candidate('a'),race='Серия забегов «Фестиваль бега 2027» _ 7 день')})
        with patch.object(n,'target',return_value=None):state,changes=n.update(q,{},RACES,{},now=NOW)
        self.assertEqual(state['entries']['a']['disposition'],'closed');self.assertFalse(changes)
        p=payload();p['title']='ФЕСТИВАЛЬ БЕГА _ ВЕРНЁМСЯ В НУЛЕВЫЕ _ 7 день'
        q=dict(entries={'b':candidate('b')})
        with patch.object(n,'target',return_value=dict(ROUTE,direct=True,date='2027-01-20')):state,changes=n.update(q,{},RACES,{},now=NOW,fetch=lambda url:raw(p))
        self.assertEqual(state['entries']['b']['disposition'],'closed');self.assertFalse(changes)
        self.assertIsNone(n.excluded_series('Большой фестиваль бега'))

    def test_later_primary_auto_adds_and_duplicate_source_does_not_duplicate_card(self):
        q=dict(entries={'a':candidate('a'),'b':candidate('b')})
        with patch.object(n,'target',return_value=ROUTE):state,changes=n.update(q,{},RACES,{},fetch=lambda _:raw(),now=NOW)
        self.assertEqual(len(changes),1);self.assertEqual(state['counts'],dict(automatic=1,closed=1))
        out=apply(changes,{},RACES,dict(version=1,races={'1':[]}))
        with patch.object(n,'target',return_value=ROUTE):after,changes=n.update(q,state,out['work/races.txt'],json.loads(out['work/race_details.json']),fetch=lambda _:raw(),now=NOW)
        self.assertFalse(changes);self.assertEqual(after['counts'],dict(closed=2))

    def test_starts_of_an_unmerged_proposal_are_read_again_first(self):
        # 21.12.2026: второй прогон не перечитал семь городов, и их PR остался без слияния.
        first,second=candidate('a'),candidate('b')
        def route(row):return dict(ROUTE,url=ROUTE['url']+'#'+row['id'])
        def run(previous,awaiting,when):
            seen=[]
            def fetch(url):seen.append(url[-1]);return raw()
            with patch.object(n,'target',side_effect=route),patch.object(n,'rules',return_value=dict(n.rules(),max_requests=1)):
                state,changes=n.update(dict(entries={r['id']:deepcopy(r) for r in (first,second)}),previous,RACES,{},fetch=fetch,now=when,awaiting=awaiting)
            return state,[c['race'] for c in changes],seen
        state,names,seen=run({},(),NOW);self.assertEqual((names,seen),([ROUTE['name']],['a']))
        later=datetime(2026,12,10,13,tzinfo=timezone.utc)
        self.assertEqual(run(state,{ROUTE['name']},later)[1:],([ROUTE['name']],['a']))
        self.assertEqual(run(state,(),later)[2],['b'])

    def test_only_the_last_open_proposal_is_awaited(self):
        plan=dict(changes=[dict(field='race_addition',race='Новый'),dict(field='price_rub',race='Старый')])
        self.assertEqual(n.awaiting_merge(dict(current='k'),dict(proposals=dict(k=plan))),{'Новый'})
        for outcome in ('merged','closed'):
            self.assertEqual(n.awaiting_merge(dict(current='k'),dict(proposals=dict(k=dict(plan,outcome=outcome)))),set())
        self.assertEqual(n.awaiting_merge({},{}),set())

    def test_failure_never_uses_old_success(self):
        q=dict(entries={'a':candidate()})
        with patch.object(n,'target',return_value=ROUTE):state,_=n.update(q,{},RACES,{},fetch=lambda _:raw(),now=NOW)
        with patch.object(n,'target',return_value=ROUTE):after,changes=n.update(q,state,RACES,{},fetch=lambda _:(_ for _ in ()).throw(ValueError('404')),now=NOW)
        self.assertFalse(changes);self.assertEqual(after['counts'],dict(weekly=1));self.assertNotIn('card',after['entries']['one'])

    def test_weekly_numbers_require_trusted_published_snapshot_before_comment(self):
        state=dict(entries={'a':dict(number=4,disposition='weekly',row=candidate(),revision='r')})
        posted=[dict(user=dict(login=BOT,type='Bot'),created_at='2026-12-10T10:00:00Z',body='<!-- new-races-list:'+'a'*40+' -->')]
        result=select('добавить 4',posted,NOW.isoformat(),lambda _:state);self.assertEqual(result[0]['number'],4)
        with self.assertRaises(ValueError):select('добавить 7',posted,NOW.isoformat(),lambda _:state)
        with self.assertRaises(ValueError):select('добавить 4',[],NOW.isoformat(),lambda _:state)
        with self.assertRaises(ValueError):select('добавить 4',posted,'2026-12-09T00:00:00Z',lambda _:state)

    def test_owner_addition_is_atomic_reproducible_and_still_requires_adult(self):
        files={'work/races.txt':RACES,'work/race_details.json':'{}\n','work/distance_ids.json':json.dumps(dict(version=1,races={'1':[]})),'pilot/review_decisions.json':'{}\n'}
        entries=[dict(number=4,row=candidate(),revision='r',list_sha='a'*40)]
        with patch('pilot.new_races.target',return_value=ROUTE):selected=fresh(entries,files,fetch=lambda _:raw(),now=NOW)
        output,changes=build(selected,files);self.assertIn('Снежный',output['work/races.txt']);self.assertTrue(changes[0]['new']['detail']['newRaceSource']['owner'])
        with patch('pilot.new_races.target',return_value=ROUTE),self.assertRaises(ValueError):fresh(entries,dict(files,**output),fetch=lambda _:raw(),now=NOW)
        with self.assertRaises(ValueError):n.verify(changes[0]['new'],2,fetch=lambda _:raw())
        n.verify(changes[0]['new'],2,fetch=lambda _:raw(),owner=True)

class SavedPages(unittest.TestCase):
    def test_source_fixtures_do_not_copy_provider_credentials(self):
        import re
        patterns = [rb'AIza[0-9A-Za-z_-]{35}', rb'gh[pousr]_[A-Za-z0-9]{36,255}',
                    rb'github_pat_[A-Za-z0-9_]{70,255}', rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----']
        for path in (Path(__file__).parent/'fixtures').rglob('*.source'):
            data=path.read_bytes()
            for pattern in patterns:
                # Report the file only, never a matched credential.
                self.assertIsNone(re.search(pattern,data),str(path))

    def test_real_complete_cards_and_published_distances(self):
        folder=Path(__file__).parent/'fixtures/new-races'
        for provider in ('russiarunning','racetime','ironstar','probeg'):
            with self.subTest(provider=provider):
                route=json.loads((folder/(provider+'.route.json')).read_text(encoding='utf-8'))
                c=extract((folder/(provider+'.source')).read_bytes(),route,n.rules(),NOW)
                self.assertTrue(any(s['audience']=='adult' for s in c['slots']))
                self.assertTrue(all(0<s['km']<=1000 for s in c['slots']))
                if provider=='russiarunning':
                    self.assertTrue(all('Командный зачет' not in s['name'] for s in c['slots']))
                    self.assertTrue(all('price' not in s for s in c['slots']))
                if provider=='probeg':
                    self.assertEqual(c['source_rank'],2);self.assertEqual(c['dates'],['2027-02-23']*2)
                    self.assertIn(42.2,[s['km'] for s in c['slots']]);self.assertFalse(n.allowed(c,n.rules()))

    def test_racetime_decimal_comma_k_suffix_and_named_half(self):
        # 18.12.2026: «6,4 км» раньше читалось как «6» и «4 км», «15K» и «Полумарафон» терялись.
        folder=Path(__file__).parent/'fixtures/new-races'
        route=json.loads((folder/'racetime.route.json').read_text(encoding='utf-8'))
        data=(folder/'racetime.source').read_bytes()
        self.assertEqual([s['km'] for s in extract(data,route,n.rules(),NOW)['slots']],[6.4,9.6])
        for listed,expected in [('15K, 7К, Детский забег',[15,7]),('11,5 км, Полумарафон',[11.5,21.1])]:
            with self.subTest(listed=listed):
                changed=data.replace('Дистанции: 3,2 км, 6,4 км, 9,6 км.'.encode(),f'Дистанции: {listed}.'.encode())
                self.assertEqual([s['km'] for s in extract(changed,route,n.rules(),NOW)['slots']],expected)

    def test_myrace_own_activity_price_and_no_location_fallback(self):
        route=dict(provider='myrace',url='https://myrace.info/events/999',name='Снежный полумарафон',place='Москва')
        html=('<html><div class="event-header"><div class="heading-huge">Снежный полумарафон</div><a class="text-large">20 января 2027</a><span class="event-location">Москва</span></div>'
              '<div class="event-details__title">Активности</div><div class="block-text"><div class="event-details-amount"><div>10 км</div><div>1500 руб</div></div></div></html>').encode()
        c=extract(html,route,n.rules(),NOW);self.assertEqual(c['slots'][0]['price'],1500)
        with self.assertRaises(ValueError):extract(html.replace('Москва'.encode(),b''),route,n.rules(),NOW)

    def test_new_source_field_checks_bind_exact_code_and_detect_changed_length(self):
        from pilot.new_race_sources import parse
        from pilot.course_matching import validated
        c=n.change(card(),2,'2026-12-10',ROUTE,NOW.isoformat())
        b=dict(id=2,dates=card()['dates'],distances=[10],slots=c['new']['detail']['slots'])
        fields=parse(raw(),b,route=ROUTE);inventory=next(f['observed'] for f in fields if f['field']=='course_inventory')
        self.assertEqual(validated(inventory)[0]['catalog_id'],1)
        p=payload();p['races'][0]['distance']=15
        fields=parse(raw(p),b,route=ROUTE);inventory=next(f['observed'] for f in fields if f['field']=='course_inventory')
        self.assertTrue(inventory[0]['mapping_changed']);self.assertNotIn('catalog_id',inventory[0])

    def test_kids_course_is_not_a_lineup_change(self):
        # Сводка дистанций каталога не включает детские старты; площадка их перечисляет — это не расхождение.
        from pilot.new_race_sources import parse
        p=payload();kids=dict(p['races'][0],code='kids',name='Детский забег 800 метров',distance=0.8)
        p['races'].append(kids)
        c=n.change(extract(raw(p),ROUTE,n.rules(),NOW),2,'2026-12-10',ROUTE,NOW.isoformat())
        b=dict(id=2,dates=card()['dates'],distances=[10],slots=c['new']['detail']['slots'])
        field=next(f for f in parse(raw(p),b,route=ROUTE) if f['field']=='distances_km')
        self.assertEqual(field['observed'],[10]);self.assertEqual(field['decision'],'unchanged')

if __name__=='__main__':unittest.main()
