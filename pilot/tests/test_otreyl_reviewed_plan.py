from copy import deepcopy
from contextlib import nullcontext
import json
from unittest import TestCase
from unittest.mock import patch

from pilot.autopilot_validation import shared_choices
from pilot.check_sources import COURSE_REVIEWS, SOURCE_REGISTRY, load_baselines, make_field, parse_reviewed_regulation
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.course_matching import catalogue_gaps
from pilot.new_race_sources import parse
from pilot.scope_policy import legacy_scope
from pilot.validate_draft_courses import validate


class OtreylReviewedPlan(TestCase):
    def setUp(self):
        self.name, self.race = next((n, deepcopy(r)) for n, r in load_baselines().items() if r['id'] == 174)
        self.baselines = {self.name: self.race}
        self.day = '2026-12-13'
        self.checked = self.day + 'T11:00:00+03:00'
        self.event_date = '2027-02-20'
        self.document = SOURCE_REGISTRY['regulations']['174']
        self.url = self.race['slots'][0]['sourceBinding']['url']

    def test_live_proofs_use_regulation_lengths_and_times_and_refuse_missing_link(self):
        for slot in self.race['slots']:
            slot['time'] = '08:00'
            if slot['id'] in (2,4):
                slot['km'] = 15
        with patch('pilot.check_sources.hashlib.sha256') as checksum:
            checksum.return_value.hexdigest.return_value = self.document['sha256']
            fields = parse_reviewed_regulation(b'current regulations', self.race, document=self.document)
            checksum.return_value.hexdigest.return_value = '0'*64
            self.assertEqual([f['field'] for f in parse_reviewed_regulation(b'updated',self.race,document=self.document)],
                             ['regulation_revision'])
        self.assertEqual({f['slot_id']: f['observed'] for f in fields if f['field']=='km'}, {2:13,4:13})
        self.assertEqual({f['slot_id']: f['observed'].split()[-1] for f in fields if f['field']=='slot_start'},
                         {1:'12:00',2:'11:30',3:'12:00',4:'11:30'})
        document = dict(source='regulation-174', race=self.name, url=self.document['url'], checked_at=self.checked,
                        sha256=self.document['sha256'], document_edition=self.document['sha256'], fields=fields)
        day = make_field('date_range',self.race['dates'],self.race['dates'],'Даты площадки')
        hours = [dict(make_field('slot_start',self.event_date+' 08:00',None,'Площадка'),
                      slot_id=s['id'],slot_km=s['km']) for s in self.race['slots']]
        links = make_field('regulation_links',[dict(url=self.document['url'])],None,'Актуальное положение')
        platform = dict(source='russiarunning-commerce-174',race=self.name,url=self.url,
                        checked_at=self.checked,fields=[day,links,*hours])
        report = dict(day=self.day,input='live',status='complete',sources=[platform,document],document_facts=[])
        changes = [dict(race_id=174,slot_id=f['slot_id'],field=f['field'],old=f['baseline'],new=f['observed'])
                   for f in fields if f['field'] in ('slot_start','km')]
        with shared_choices(report,self.baselines):
            self.assertEqual(validate(report,changes,self.baselines)[0],[])
        platform['fields'].remove(links)
        with shared_choices(report,self.baselines):
            self.assertEqual(len(validate(report,changes,self.baselines)[0]),6)

    def test_native_inventory_keeps_13_km_after_update_while_tracking_raw_tickets(self):
        cards, races = [], []
        rules = COURSE_REVIEWS['174']
        for slot in self.race['slots']:
            code=slot['sourceBinding']['code']
            value=15 if slot['id'] in (2,4) else 7
            cards.append(dict(code=code,name=slot['name'],km=value,date=self.event_date,audience='adult',time='08:00'))
            name=rules[code]['expected']['variants'][0]['name'] if code in rules else slot['name']
            races.append(dict(code=code,name=name,distance=value,raceDate=self.event_date+'T08:00:00',disciplineCode='run'))
            if code in rules:
                slot['km']=13
        self.race['distances']=[7,13]
        card=dict(dates=self.race['dates'],slots=cards,state='unknown')
        metadata=next(iter(rules.values()))['conditions']
        route=dict(provider='russiarunning',url=self.url)
        for scope, reviewed_lengths, changed_lengths in (
                (nullcontext(), [7], [7]), (legacy_scope(), [7,13], [7,15])):
            with self.subTest(reviewed_lengths=reviewed_lengths), scope, \
                    patch('pilot.candidate_cards.extract',return_value=card), \
                    patch('pilot.check_sources.rr_review_context',return_value=metadata) as context:
                fields=parse(json.dumps({'races':races}),self.race,route=route,identity_version=1)
                self.assertEqual(fields[1]['observed'],reviewed_lengths)
                rows=next(f['observed'] for f in fields if f['field']=='course_inventory')
                self.assertEqual({r['catalog_id']:r['km'] for r in rows if r['code'] in rules},{2:15,4:15})
                self.assertEqual(catalogue_gaps(rows,self.race,'running_courses',[1,2,3,4]),{})
                context.return_value=dict(metadata,regulation_code='new-edition')
                fields=parse(json.dumps({'races':races}),self.race,route=route,identity_version=1)
                self.assertEqual(fields[1]['observed'],changed_lengths)
                rows=next(f['observed'] for f in fields if f['field']=='course_inventory')
                self.assertTrue(all(r['mapping_changed'] for r in rows if r['code'] in rules))
