"""Города ЗаБег.РФ из официального списка: добавление, повторы, лимит и сбои источников (20.12.2026)."""
from datetime import datetime,timezone
import csv,json,unittest
from unittest.mock import patch
from pilot import new_races as n
from pilot import zabeg_series as z
from pilot.autopilot import classify
from pilot.autopilot_data import patch as apply
from pilot.candidate_cards import extract
from pilot.new_race_sources import definitions,parse

NOW=datetime(2026,12,20,12,tzinfo=timezone.utc)
RACES='1|05-22||UD|||A|R|ЗаБег.РФ · Ижевск|Ижевск|Лига Героев||||https://example.org\n'
CITIES=['Москва','Казань','Тверь','Тула','Уфа','Омск','Пермь','Томск','Курск','Орёл','Псков','Чита','Пенза','Киров','Калуга']


def code(city):return 'zabeg2027_'+str(1000+CITIES.index(city))+'_2205'


def listed(city,external=None,day='2027-05-22'):
    entry=dict(public=True,event_public_id='zabeg2027',public_id=code(city),start_time=day+'T06:00:00',city=dict(name_ru=city,okato='1'))
    if external:entry['external_url']=external
    return entry


def formats(city,rows=None):
    def row(metres,title,age,price):
        return dict(public_id=code(city)+'_'+str(metres),event_city=dict(public_id=code(city)),event_public_id='zabeg2027',
                    start_time='2027-05-22T14:00:00',title=title,enabled=True,hidden=False,registration=True,age_min=age,
                    tickets_left=dict(athlete=5),price=price,currency='RUB',prices=[dict(price=price)],
                    distances=[dict(distance=metres,sport=dict(name='Бег'))])
    if rows is None:rows=[row(1000,'1 км',6,1000.0),row(5000,'ПСБ 5 км',16,1500.0),row(21100,'21.1 км',18,2500.0)]
    entry=dict(listed(city),registration_open='2026-11-30T05:00:00',registration_close='2027-05-21T17:00:00')
    return dict(city=entry,values=rows)


def platform(city,times=('09:00','09:00','09:00')):
    def row(name,km,time,max_age=None):
        item=dict(code=name,name=name,distance=km,disciplineCode='run',raceDate='2027-05-22T'+time+':00',hideRaceDate=False,
                  hideAvailabilityParticipantsCount=True,disableRegistration=False,isParticipantLimitReached=False,
                  registrationOpenDate='2026-12-01T00:00:00+03:00',registrationCloseDate='2027-05-19T00:00:00+03:00')
        if max_age:item['maximumAge']=max_age
        return item
    return dict(code='City2027',title='Городской полумарафон / ЗаБег РФ 2027',place='г. '+city+', набережная',organizerName='ИП Пример',
                disciplineCode='run',beginDate='2027-05-22T00:00:00',endDate='2027-05-22T00:00:00',
                races=[row('21,1 км',21.1,times[0]),row('10 км',10,times[1]),row('500 м детский',0.5,times[2],8)])


RR_PAGE='https://reg.russiarunning.com/event/City2027'
RR_API='https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=City2027'


def web(cities,extra=None):
    pages={z.LIST_URL:dict(values=cities)}
    for entry in cities:pages[z.FORMATS_URL+entry['public_id']]=formats(entry['city']['name_ru'])
    pages.update(extra or {})
    def fetch(url):
        if url not in pages:raise OSError('нет ответа')
        return json.dumps(pages[url]).encode()
    return fetch


def lead(city,source='zabeg-index',name=None,key=None,url=z.LIST_URL):
    name=name or 'ЗаБег.РФ · '+city
    return dict(id=key or source+city,revision='r',category='new',race_id=None,race=name,start='2027-05-22',field='date_range',status='pending',
                discovery_members=[dict(source=source,url=url,name=name,place=city,date='2027-05-22',primary_urls=[])])


class Base(unittest.TestCase):
    def setUp(self):self.enterContext(patch('pilot.race_additions.profiles',return_value={}))

    def run_update(self,leads,fetch,races=RACES,previous=None,details=None):
        queue=dict(entries={x['id']:dict(x,discovery_members=x['discovery_members']) for x in leads})
        return n.update(queue,previous,races,details or {},fetch=fetch,now=NOW)

    def entry(self,state,key):return state['entries'][key]


class Cards(Base):
    def test_hero_city_gets_complete_card_with_permanent_ids(self):
        state,changes=self.run_update([lead('Москва')],web([listed('Москва')]))
        self.assertEqual(len(changes),1,self.entry(state,'zabeg-indexМосква').get('reason'))
        row=changes[0]['new']['row'].split('|');detail=changes[0]['new']['detail']
        self.assertEqual((row[1],row[3],row[8],row[9],row[10]),('05-22','MOS','ЗаБег.РФ · Москва','Москва','Лига Героев'))
        self.assertEqual({(s['name'],s['km'],s['minAge'],s['price']) for s in detail['slots']},
                         {('1 км',1,6,1000),('ПСБ 5 км',5,16,1500),('21.1 км',21.1,18,2500)})
        self.assertFalse(any('time' in s or s.get('audience') for s in detail['slots']))
        self.assertEqual((detail['regUrl'],detail['state']),('https://забег.рф/Москва','open'))
        self.assertEqual(len(classify(changes,day='2026-12-20',auto_apply='on')['automatic']),1)
        self.assertEqual(n.verify(changes[0]['new'],2,fetch=web([listed('Москва')]))['name'],'ЗаБег.РФ · Москва')

    def test_platform_city_takes_series_name_and_marks_kids(self):
        fetch=web([listed('Казань',RR_PAGE)],{RR_API:platform('Казань',('10:00','10:30','09:00'))})
        state,changes=self.run_update([lead('Казань')],fetch)
        self.assertEqual(len(changes),1,self.entry(state,'zabeg-indexКазань').get('reason'))
        row=changes[0]['new']['row'].split('|');slots=changes[0]['new']['detail']['slots']
        self.assertEqual((row[8],row[9],row[10]),('ЗаБег.РФ · Казань','Казань','Лига Героев'))
        self.assertNotIn('ИП',changes[0]['new']['row'])
        self.assertEqual({(s['km'],s.get('audience'),s.get('time')) for s in slots},{(21.1,None,'10:00'),(10,None,'10:30'),(0.5,'kids','09:00')})
        self.assertFalse(any('price' in s for s in slots))

    def test_single_event_time_and_reviewed_organizer_page(self):
        route=dict(provider='zabeg',url=z.LIST_URL,name='ЗаБег.РФ · Казань',place='Казань')
        official=z.listing(json.dumps(dict(values=[listed('Казань','https://organizer.example/zabeg')])))
        link={'https://organizer.example/zabeg':dict(url=RR_PAGE,skip_time=True)}
        found=z.resolve(route,official,link)
        self.assertEqual((found['provider'],found['url']),('russiarunning',RR_API))
        for resolved,times in ((found,('10:00','10:30','09:00')),(dict(found,skip_time=False),('09:00','09:00','09:00'))):
            card=extract(json.dumps(platform('Казань',times)).encode(),resolved,n.rules(),NOW)
            self.assertFalse(any('time' in s for s in card['slots']))
        with self.assertRaisesRegex(ValueError,'не читает'):z.resolve(route,official,{})

    def test_later_checks_read_price_and_registration(self):
        state,changes=self.run_update([lead('Москва')],web([listed('Москва')]))
        detail=changes[0]['new']['detail'];route=detail['newRaceSource']['route']
        baseline=dict(id=2,dates=['2027-05-22']*2,slots=detail['slots'],distances=[21.1,5,1],state='open')
        fields=parse(json.dumps(formats('Москва')).encode(),baseline,route=route,identity_version=2)
        self.assertEqual(sorted(f['observed'] for f in fields if f['field']=='price_rub'),[1000,1500,2500])
        self.assertIn('registration',{f['field'] for f in fields})
        with patch('pathlib.Path.read_text',return_value=json.dumps({'ЗаБег.РФ · Москва':detail},ensure_ascii=False)):
            source=definitions({'ЗаБег.РФ · Москва':baseline})[0]
        self.assertEqual((source.url,source.media_type),(route['url'],'application/json'))
        self.assertLessEqual({'registration','price_rub'},set(source.checks))


class Duplicates(Base):
    def test_city_already_in_calendar_is_closed_without_reading(self):
        def fetch(url):raise AssertionError(url)
        other=lead('Ижевск','probeg-index','Ижевский полумарафон / ЗаБег.РФ',url='https://probeg.org/event/1/')
        state,changes=self.run_update([lead('Ижевск'),other],fetch)
        self.assertEqual(changes,[])
        self.assertEqual({e['disposition'] for e in state['entries'].values()},{'closed'})

    def test_same_city_under_another_name_is_not_added_twice(self):
        fetch=web([listed('Казань',RR_PAGE)],{RR_API:platform('Казань')})
        other=lead('Казань','probeg-index','Казанский полумарафон / ЗаБег.РФ',url=RR_PAGE)
        state,changes=self.run_update([lead('Казань'),other],fetch)
        self.assertEqual([c['race'] for c in changes],['ЗаБег.РФ · Казань'])
        self.assertNotEqual(self.entry(state,'probeg-indexКазань')['disposition'],'automatic')
        out=apply(changes,{},RACES,dict(version=1,races={'1':[],}))
        details=json.loads(out['work/race_details.json'])
        again,second=self.run_update([lead('Казань'),other],fetch,races=out['work/races.txt'],previous=state,details=details)
        self.assertEqual(second,[])
        self.assertEqual({e['disposition'] for e in again['entries'].values()},{'closed'})

    def test_other_start_in_the_same_city_and_day_is_a_different_race(self):
        row=next(csv.reader(['9|05-22||KYA|||A|C|Ночной забег|Красноярск||||https://example.org'],delimiter='|'))
        self.assertFalse(z.same_start(['ЗаБег.РФ · Красноярск'],'Красноярск','2027-05-22',row))
        row[8],row[9]='ЗаБег.РФ · Красноярск','Красноярск, место старта уточняется'
        self.assertTrue(z.same_start(['Красноярский полумарафон / ЗАБЕГ РФ'],'г. Красноярск, остров','2027-05-22',row))
        self.assertFalse(z.same_start(['ЗаБег.РФ · Красноярск'],'Красноярск','2027-05-23',row))

    def test_city_outside_the_official_list_is_not_added(self):
        other=lead('Казань','probeg-index','Городской полумарафон ЗаБег РФ',url=RR_PAGE)
        state,changes=self.run_update([other],web([],{RR_API:platform('Казань')}))
        self.assertEqual(changes,[])
        self.assertEqual(self.entry(state,'probeg-indexКазань')['reason'],z.NOT_OFFICIAL)


class Limits(Base):
    def test_twelve_per_run_and_the_rest_next_time(self):
        fetch=web([listed(city) for city in CITIES]);leads=[lead(city) for city in CITIES]
        state,changes=self.run_update(leads,fetch)
        self.assertEqual(len(changes),12)
        self.assertEqual(len(classify(changes,day='2026-12-20',auto_apply='on')['automatic']),12)
        out=apply(changes,{},RACES,dict(version=1,races={'1':[]}))
        state,second=self.run_update(leads,fetch,races=out['work/races.txt'],previous=state,details=json.loads(out['work/race_details.json']))
        self.assertEqual(len(second),3)
        self.assertFalse({c['race'] for c in changes}&{c['race'] for c in second})


class Failures(Base):
    def reason(self,fetch,city='Москва'):
        state,changes=self.run_update([lead(city)],fetch)
        self.assertEqual(changes,[])
        return self.entry(state,'zabeg-index'+city)['reason']

    def test_series_list_did_not_answer(self):
        def fetch(url):raise OSError('таймаут')
        self.assertIn('список серии не прочитан',self.reason(fetch))

    def test_city_left_the_list(self):
        self.assertIn('нет в официальном списке',self.reason(web([listed('Казань')])))

    def test_no_distances_yet(self):
        fetch=web([listed('Москва')],{z.FORMATS_URL+code('Москва'):formats('Москва',[])})
        self.assertIn('нет опубликованных дистанций',self.reason(fetch))

    def test_city_on_another_date(self):
        cities=[listed('Москва',day='2027-05-23'),listed('Казань'),listed('Тверь')]
        self.assertIn('отличается от даты серии',self.reason(web(cities)))

    def test_changed_format_layout_and_unreadable_platform(self):
        fetch=web([listed('Москва')],{z.FORMATS_URL+code('Москва'):dict(values=[])})
        self.assertIn('изменился',self.reason(fetch))
        self.assertIn('не читает',self.reason(web([listed('Москва','http://clck.example/x')])))

    def test_only_city_format_addresses_are_allowed(self):
        self.assertTrue(z.formats_url(z.FORMATS_URL+code('Москва')))
        for url in (z.FORMATS_URL+'doroga2027',z.FORMATS_URL+code('Москва')+'/../x','https://example.org/'+code('Москва')):
            self.assertFalse(z.formats_url(url))


if __name__=='__main__':unittest.main()
