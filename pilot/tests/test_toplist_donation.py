from copy import deepcopy
from datetime import date
import json
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup

from pilot.check_sources import SOURCE_REGISTRY,parse_toplist
from pilot.toplist_payload import read_event


class ReviewedDonationChecks(TestCase):
    url='https://toplist.run/race/blagotvoritelnyi-zabeg-serdtse-gornostaya-2027'

    def setUp(self):
        self.event=dict(id=14760,name='Благотворительный забег Сердце Горностая 2027',
            slug=self.url.rsplit('/',1)[-1],beginDate='2027-01-10',endDate='2027-01-10',
            isRegistrationOpen=1,distances=[
                dict(id=46918,length=0,distanceDate='2027-01-10',description='не бегу, но помогу',
                     slug='0-km',climb=0,isArbitrarySlotPrice=1,isRegistrationOpen=1,
                     slotNumber=100,registrationsCount=None),
                dict(id=46919,length=4.6,distanceDate='2027-01-10',isRegistrationOpen=1,slotNumber=100,registrationsCount=8),
                dict(id=46920,length=9.3,distanceDate='2027-01-10',isRegistrationOpen=1,slotNumber=100,registrationsCount=27)])
        self.labels=['0 км / не бегу, но помогу','4.6 км / +245 м / одно сердце','9.3 км / +470 м / два сердца']
        self.baseline=dict(id=114,dates=['2027-01-10']*2,state='open',distances=[4.6,9.3],prices={},
                           slots=[dict(id=1,km=4.6),dict(id=2,km=9.3)])

    def html(self):
        pool=[]
        def encode(value):
            n=len(pool);pool.append(None)
            pool[n]={k:encode(v) for k,v in value.items()} if isinstance(value,dict) else [encode(v) for v in value] if isinstance(value,list) else value
            return n
        encode(self.event)
        ld=dict(name=self.event['name'],url=self.url,startDate=self.event['beginDate'],endDate=self.event['endDate'])
        ld['@type']='Event'
        return ('<title>'+self.event['name']+'</title><script type="application/ld+json">'+json.dumps(ld)+
                '</script><script id="__NUXT_DATA__" type="application/json">'+json.dumps(pool)+'</script>'+''.join(
                '<div class="race-distance-card"><div class="race-distance-card__title">'+label+
                '</div><div class="distance-registration-card__price">от 1000 ₽</div></div>' for label in self.labels))

    def fields(self):
        return parse_toplist(self.html(),self.baseline,url=self.url,course_ids={'46919':1,'46920':2,self.labels[1] if len(self.labels)>1 else 'missing':1,self.labels[2] if len(self.labels)>2 else 'missing2':2},today=date(2026,12,10))

    def test_only_the_reviewed_donation_is_excluded_from_running_courses_and_counts(self):
        fields=self.fields();inventory=next(f for f in fields if f['field']=='course_inventory')
        self.assertEqual([r['km'] for r in inventory['observed']],[4.6,9.3])
        self.assertEqual(inventory['excluded_nonrunning'],[dict(code='46918',name=self.labels[0],reason='donation_without_participation')])
        registration=next(f for f in fields if f['field']=='registration')
        self.assertEqual(registration['observed'],'open')
        self.assertEqual([r['code'] for r in registration['course_states']],['46919','46920'])
        self.assertTrue(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))
        prices=[f for f in fields if f['field']=='price_rub']
        self.assertEqual({f['slot_id'] for f in prices},{1,2})
        self.assertTrue(all(f['decision']=='review' and not isinstance(f['observed'],int) for f in prices))

    def test_open_donation_does_not_make_sold_out_running_courses_open(self):
        for course in self.event['distances'][1:]:course['registrationsCount']=course['slotNumber']
        self.assertEqual(next(f['observed'] for f in self.fields() if f['field']=='registration'),'soldout')
        self.event['distances']=self.event['distances'][:1];self.labels=self.labels[:1]
        self.assertFalse(any(f['field']=='registration' and f['observed']=='open' for f in self.fields()))

    def test_unknown_zero_or_changed_review_never_silently_becomes_a_running_course(self):
        original=deepcopy(self.event);labels=self.labels[:]
        for changes in [dict(id=46921),dict(length=1),dict(description='бегу'),dict(slug='new'),
                        dict(climb=1),dict(isArbitrarySlotPrice=0),dict(distanceDate='2027-01-09')]:
            with self.subTest(changes=changes):
                self.event=deepcopy(original);self.event['distances'][0].update(changes)
                fields=self.fields()
                self.assertFalse(any(f['field']=='course_inventory' for f in fields))
                self.assertTrue(any(f['field']=='registration' and f['decision']=='review' for f in fields))
        self.event=deepcopy(original);self.event['id']=14761
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
        self.event=deepcopy(original);self.labels[0]='0 км / другой вариант'
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
        self.labels=labels
        extra=deepcopy(original['distances'][0]);extra['id']=46921
        self.event['distances'].append(extra);self.labels.append(labels[0])
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))

    def test_another_event_or_missing_review_does_not_inherit_the_exception(self):
        self.baseline['id']=999
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
        self.baseline['id']=114
        with patch.dict(SOURCE_REGISTRY,toplist_nonrunning_options={}):
            self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
        page=BeautifulSoup(self.html(),'html.parser');ld=dict(name=self.event['name'],startDate='2027-01-10',endDate='2027-01-10')
        with self.assertRaises(ValueError):read_event(page,self.url,ld)

    def test_changed_card_order_and_duplicate_course_ids_are_not_hidden(self):
        self.labels[0],self.labels[1]=self.labels[1],self.labels[0]
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
        self.labels[0],self.labels[1]=self.labels[1],self.labels[0]
        self.event['distances'][1]['id']=46918
        self.assertFalse(any(f['field']=='course_inventory' for f in self.fields()))
