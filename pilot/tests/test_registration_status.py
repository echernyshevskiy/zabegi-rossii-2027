import json
import unittest
from datetime import date,datetime,timezone

from pilot.registration_status import rr_course,window,aggregate
from pilot.check_sources import parse_myrace,parse_toplist,parse_russiarunning_api
from pilot.toplist_payload import read_event
from bs4 import BeautifulSoup


class RegistrationChecks(unittest.TestCase):
    now=datetime(2026,12,7,9,tzinfo=timezone.utc)

    def test_window_flags_and_hidden_places_are_jointly_required(self):
        row=dict(registrationOpenDate='2026-12-01T09:00:00',registrationCloseDate='2027-01-01T09:00:00',
                 disableRegistration=False,isParticipantLimitReached=False,hideAvailabilityParticipantsCount=True,
                 availableRegistrationsCount=None)
        self.assertEqual(rr_course(row,self.now)[0],'open')
        for edit,state in [({'registrationOpenDate':'2026-12-08T09:00:00'},'planned'),
                           ({'registrationCloseDate':'2026-12-05T09:00:00'},'closed'),
                           ({'disableRegistration':True},'closed'),
                           ({'isParticipantLimitReached':True},'soldout'),
                           ({'isParticipantLimitReached':True,'availableRegistrationsCount':5},None),
                           ({'registrationOpenDate':'bad'},None),
                           ({'registrationOpenDate':'2026-12-07T09:00:00'},None),
                           ({'hideAvailabilityParticipantsCount':False,'availableRegistrationsCount':0},None)]:
            with self.subTest(edit=edit):self.assertEqual(rr_course(dict(row,**edit),self.now)[0],state)

    def test_explicit_offset_can_resolve_the_exact_deadline(self):
        self.assertEqual(window('2026-12-01T09:00:00+03:00','2026-12-07T12:00:00+03:00',self.now),'closed')
        self.assertIsNone(window('2026-12-01T09:00:00','2026-12-07T12:00:00',self.now))

    def test_one_open_course_does_not_mean_every_course_is_open(self):
        self.assertEqual(aggregate([{'state':'soldout'},{'state':'open'}]),'open')
        self.assertEqual(aggregate([{'state':'soldout'},{'state':'closed'}]),'closed')
        self.assertIsNone(aggregate([{'state':'soldout'},{'state':None}]))

    def test_a_transfer_marked_as_a_run_cannot_keep_registration_open(self):
        row=dict(code='run',name='5 км',distance=5,disciplineCode='run',raceDate='2027-05-01T09:00:00',
                 registrationOpenDate='2026-12-01T09:00:00',registrationCloseDate='2027-04-30T09:00:00',
                 disableRegistration=False,isParticipantLimitReached=True,availableRegistrationsCount=0)
        transfer=dict(row,code='bus',name='Трансфер обратно',distance=1,isParticipantLimitReached=False,availableRegistrationsCount=20)
        event=dict(code='Test2027',beginDate='2027-05-01T09:00:00',endDate='2027-05-01T18:00:00',races=[row,transfer])
        baseline=dict(id=1,state='open',dates=['2027-05-01']*2,distances=[5],slots=[{'id':1,'km':5}])
        fields=parse_russiarunning_api(json.dumps(event),baseline,code='Test2027',now=self.now)
        self.assertEqual(next(f['observed'] for f in fields if f['field']=='registration'),'soldout')
        self.assertEqual(len(next(f['observed'] for f in fields if f['field']=='course_inventory')),1)

    def page(self,badge,extra=''):
        return (f'<a class="push-right">{badge}</a><div class="event-header">'
                '<div class="heading-huge">Example</div><a class="text-large">1 May 2027</a>'
                '<a href="/checkout/start/1">Registration</a></div>'+extra)

    def test_myrace_explicit_status_is_separate_from_link_and_conditional_text(self):
        baseline={'dates':['2027-05-01']*2,'slots':[],'state':'unknown'}
        def parse(page):return parse_myrace(page,baseline,event={'id':1,'title':'Example'},today=date(2026,12,7))
        fields=parse(self.page('Registration is open'))
        self.assertEqual(next(f['observed'] for f in fields if f['field']=='registration'),'open')
        for extra in ['<p>При достижении лимита регистрация закрывается</p>',
                      '<span class="push-right" hidden>Registration is closed</span>']:
            fields=parse(self.page('Регистрация',extra))
            self.assertFalse(any(f['field']=='registration' for f in fields))
            self.assertTrue(any(f['field']=='registration_signal' for f in fields))
        fields=parse(self.page('Registration is open','<span class="push-right">Registration is closed</span>'))
        self.assertEqual(next(f['decision'] for f in fields if f['field']=='registration'),'review')


class ToplistPayloadChecks(unittest.TestCase):
    url='https://toplist.run/race/example-2027'
    event={'@type':'Event','name':'Example 2027','url':url,'startDate':'2027-05-01','endDate':'2027-05-01'}

    def sample(self,global_flag=1,course_flag=1,count=2,limit=10,**changes):
        obj=dict(id=1,name='Example 2027',slug='example-2027',beginDate='2027-05-01',endDate='2027-05-01',
                 isRegistrationOpen=global_flag,distances=[dict(id=5,length=5,distanceDate='2027-05-01',
                 isRegistrationOpen=course_flag,slotNumber=limit,registrationsCount=count)])
        obj.update(changes);pool=[]
        def encode(value):
            index=len(pool);pool.append(None)
            pool[index]={k:encode(v) for k,v in value.items()} if isinstance(value,dict) else [encode(v) for v in value] if isinstance(value,list) else value
            return index
        encode(obj)
        return ('<title>Example 2027</title><script type="application/ld+json">'+json.dumps(self.event)+'</script>'
                '<script id="__NUXT_DATA__" type="application/json">'+json.dumps(pool)+'</script>'
                '<div class="race-distance-card"><div class="race-distance-card__title">5 км</div>'
                '<div class="distance-registration-card__price">3000 ₽</div></div>')

    def test_current_capacity_and_explicit_flag_are_not_just_checkout_links(self):
        baseline={'id':1,'dates':['2027-05-01']*2,'slots':[{'id':1,'km':5,'price':3000}],'prices':{5:3000},'state':'open','distances':[5]}
        for kwargs,expected in [({},'open'),({'count':10},'soldout'),({'global_flag':0},'Данные не подтверждены')]:
            fields=parse_toplist(self.sample(**kwargs),baseline,url=self.url,course_ids={'5':1,'5 км':1},today=date(2026,12,7))
            self.assertEqual(next(f['observed'] for f in fields if f['field']=='registration'),expected)
        self.assertTrue(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))

    def test_wrong_hydrated_event_is_rejected(self):
        page=BeautifulSoup(self.sample(name='Another event'),'html.parser')
        with self.assertRaises(ValueError):read_event(page,self.url,self.event)
        page=BeautifulSoup(self.sample(distances=[]),'html.parser')
        with self.assertRaises(ValueError):read_event(page,self.url,self.event)

    def test_donation_minimum_preserves_registration_and_inventory(self):
        baseline={'id':1,'dates':['2027-05-01']*2,'slots':[{'id':1,'km':5}],
                  'prices':{},'state':'open','distances':[5]}
        fields=parse_toplist(self.sample().replace('3000 ₽','от 1000 ₽'),baseline,
                             url=self.url,course_ids={'5':1,'5 км':1},today=date(2026,12,9))
        self.assertTrue(any(f['field']=='registration' and f['observed']=='open' for f in fields))
        self.assertTrue(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))
        self.assertTrue(any(f['field']=='price_rub' and f['decision']=='review' for f in fields))
