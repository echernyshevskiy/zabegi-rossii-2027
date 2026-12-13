"""An existing event stays one race across platform aliases and editorial titles."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from pilot import new_races as n
from pilot.autopilot_data import patch as apply
from pilot.new_race_commands import fresh
from pilot.race_additions import verify_structure
from pilot.validate_draft_courses import catalogue
from pilot.tests.test_new_races import NOW,ROUTE,RACES,raw,card,candidate


def existing(url='https://events.run-rus.com/event/Test2027'):
    row=n.rows(RACES)[0]
    row[8]='Другое редакторское название'
    row[9]='Москва, другой формат адреса'
    row[13]=url
    return '|'.join(row)+'\n'


class EventIdentityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_public_hosts_api_case_tracking_and_other_events(self):
        expected=('russiarunning','test2027')
        for url in [ROUTE['url'],'https://events.run-rus.com/event/Test2027',
                    'https://russiarunning.com/event/test2027/',
                    'https://reg.russiarunning.com/event/Test2027?utm_source=calendar']:
            with self.subTest(url=url):self.assertEqual(n.event_identity(url),expected)
        self.assertNotEqual(n.event_identity('https://reg.russiarunning.com/event/Other2027'),expected)
        self.assertIsNone(n.event_identity('https://organizer.example/'))
        self.assertIsNone(n.event_identity('https://reg.russiarunning.com/'))

    def test_source_identity_wins_over_different_title_and_place_but_not_shared_homepage(self):
        c=card()
        for url in ['https://events.run-rus.com/event/Test2027',ROUTE['url']]:
            with self.subTest(url=url):self.assertTrue(n.equivalent(c,n.rows(existing(url))[0]))
        self.assertTrue(n.equivalent(c,n.rows(existing('https://organizer.example/'))[0],dict(regUrl='https://russiarunning.com/event/Test2027')))
        other=dict(c,source_url='https://organizer.example/',regUrl='https://organizer.example/',site='https://organizer.example/')
        self.assertFalse(n.equivalent(other,n.rows(existing('https://organizer.example/'))[0]))
        self.assertFalse(n.equivalent(c,n.rows(existing('https://events.run-rus.com/event/Other2027'))[0]))

    def test_automatic_queue_closes_existing_event_despite_editorial_name(self):
        q=dict(entries={'one':candidate()})
        with patch.object(n,'target',return_value=ROUTE):state,changes=n.update(q,{},existing(),{},fetch=lambda _:raw(),now=NOW)
        self.assertFalse(changes)
        self.assertEqual(state['counts'],dict(closed=1))
        self.assertEqual(q['entries']['one']['status'],'resolved')

    def test_owner_addition_cannot_duplicate_a_different_editorial_title(self):
        files={'work/races.txt':existing(),'work/race_details.json':'{}'}
        entries=[dict(number=4,row=candidate(),revision='r',list_sha='a'*40)]
        with patch.object(n,'target',return_value=ROUTE),self.assertRaisesRegex(ValueError,'уже есть'):
            fresh(entries,files,fetch=lambda _:raw(),now=NOW)

    def test_atomic_patch_rejects_existing_event_and_aliases_inside_one_batch(self):
        first=n.change(card(),2,'2026-12-10',ROUTE,NOW.isoformat())
        registry=dict(version=1,races={'1':[]})
        with self.assertRaisesRegex(ValueError,'уже есть'):
            apply([first],{},existing(),registry)
        c=deepcopy(card());c['name']='Другое имя той же карточки';c['place']='Иной адрес'
        second=n.change(c,3,'2026-12-10',ROUTE,NOW.isoformat())
        with self.assertRaisesRegex(ValueError,'уже есть'):
            apply([first,second],{},RACES,registry)
        self.assertEqual(registry['races'],{'1':[]})

    def test_independent_pr_validation_rejects_the_same_event_before_source_fetch(self):
        new=n.change(card(),2,'2026-12-10',ROUTE,NOW.isoformat())['new']
        old=existing();head=old+new['row']+'\n';details={card()['name']:new['detail']}
        data={('base','work/race_details.json'):'{}',('base','work/races.txt'):old,
              ('head','work/races.txt'):head,('head','work/race_details.json'):json.dumps(details),
              ('head','work/distance_ids.json'):json.dumps(dict(version=1,races={'1':[],'2':[1]})),
              ('head','work/map_locations.json'):'{}'}
        with patch('pilot.race_additions.read',side_effect=lambda ref,path:data[ref,path]),self.assertRaisesRegex(ValueError,'уже есть'):
            verify_structure('base','head',catalogue(old,{}),catalogue(head,details))


if __name__=='__main__':unittest.main()
