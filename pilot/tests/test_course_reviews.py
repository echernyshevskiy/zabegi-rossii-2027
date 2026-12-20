from copy import deepcopy
import json
import gzip
from pathlib import Path
import unittest

from pilot.check_sources import COURSE_REVIEWS, SOURCE_REGISTRY, inventory_field, inventory_fields, load_baselines, parse_russiarunning_api
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.course_matching import apply_reviews, catalogue_gaps, compare
from work.course_data import catalog_distances


class ReviewedCourses(unittest.TestCase):
    def setUp(self):
        self.row=dict(code='same',name='Детский 1 км',km=1,date='2027-05-01',
                      audience='kids',relay=False,variants=[dict(code='same',name='Детский 1 км')])
        self.rule=dict(expected={k:self.row.get(k) for k in
                      ('name','km','raw_km','date','relay','audience','variants')},
                       set={'catalog_id':1},note='Reviewed regulation',url='https://example.org/rules')

    def test_age_options_can_share_existing_id_only_with_explicit_review(self):
        second=dict(self.row,code='other')
        race=dict(slots=[dict(id=1,km=1,audience='kids')])
        self.assertIn('unlisted_courses',catalogue_gaps([self.row,second],race,'running_courses',[1]))
        mapped=apply_reviews([self.row],{'same':self.rule})+[dict(second,catalog_id=1)]
        self.assertEqual(catalogue_gaps(mapped,race,'running_courses',[1]),{})

    def test_every_identity_edit_invalidates_exclusions_and_mappings(self):
        self.rule['set']={'exclude_from_catalogue':True}
        for key,value in [('name','Other'),('km',1.1),('raw_km',1.1),('date','2027-05-02'),
                          ('relay',True),('audience','adult'),('variants',[dict(code='new',name='New')])]:
            changed=dict(self.row,**{key:value})
            result=apply_reviews([changed],{'same':self.rule})[0]
            self.assertTrue(result['mapping_changed'],key)
            self.assertNotIn('exclude_from_catalogue',result,key)
            self.assertIn('unlisted_courses',catalogue_gaps([result],{'slots':[]},'running_courses',[]))

    def test_mapping_does_not_hide_catalogue_length_age_date_or_format_change(self):
        row=apply_reviews([self.row],{'same':self.rule})
        for patch in [dict(km=2),dict(audience='adult'),dict(date='2027-05-02'),dict(disciplineCode='run-relay')]:
            slot=dict(id=1,km=1,audience='kids',date='2027-05-01',**{})
            slot.update(patch)
            self.assertIn('identity_or_length_changed',catalogue_gaps(row,{'slots':[slot]},'running_courses',[1]))

    def test_review_is_not_generic_rounding_and_keeps_original(self):
        rule=deepcopy(self.rule);rule['set']={'catalog_id':1,'km':1.009}
        result=apply_reviews([self.row],{'same':rule})[0]
        self.assertEqual(result['km'],1.009)
        self.assertEqual(result['reviewed_original']['km'],1)
        self.assertEqual(self.row['km'],1)
        changed=dict(self.row,km=1.01)
        self.assertEqual(apply_reviews([changed],{'same':rule})[0]['km'],1.01)

    def test_named_myrace_activity_without_explicit_length_is_not_a_length_change(self):
        row=dict(self.row,km=None,catalog_id=1)
        race=dict(slots=[dict(id=1,km=1,audience='kids')])
        self.assertEqual(catalogue_gaps([row],race,'activities',[1]),{})
        self.assertIn('identity_or_length_changed',catalogue_gaps([row],race,'running_courses',[1]))

    def test_pushkin_championship_code_stays_in_inventory_and_a_public_ticket_reopens_review(self):
        rules=COURSE_REVIEWS['56']
        rule=rules['champ42']
        championship=dict(rule['expected'],code='champ42',**rule['conditions'])
        adult=[dict(rules[code]['expected'],code=code) for code in ('42km','42_elite')]
        event={'id':56,'slots':[dict(id=4,km=42.2),dict(id=5,km=42.2)]}
        observed=apply_reviews([championship,*adult],rules)
        self.assertTrue(observed[0]['exclude_from_catalogue'])
        self.assertEqual(catalogue_gaps(observed,event,'running_courses',[4,5]),{})
        from pilot.course_reconciliation import binding_resolution
        at='2026-12-13T06:51:00Z'
        result=dict(source='russiarunning-56',url='https://example.org/registration',checked_at=at,
                    fields=[inventory_field(observed,tracked_ids=[4,5])])
        proposed=dict(platform_code='champ42',candidate_ids=[4,5],
                      **{key:championship[key] for key in ('name','date','relay','km')})
        item=dict(last_seen=at,proposed=proposed,observations=[dict(source=result['source'],url=result['url'],value=proposed)])
        resolution=binding_resolution(item,result,event,explicit_only=True)
        self.assertEqual(resolution['resolved_by'],'reviewed-registration-option')
        self.assertIsNone(resolution['resolved_course_id'])
        self.assertIsNone(binding_resolution(item,dict(result,reused=True),event,explicit_only=True))
        for change in (dict(registration_disabled={'champ42':False}),
                       dict(regulation_code='new-regulation'),dict(programme_sha256='new-programme')):
            observed=apply_reviews([dict(championship,**change),*adult],rules)
            self.assertEqual(catalogue_gaps(observed,event,'running_courses',[4,5])['unlisted_courses'][0]['code'],'champ42')
            result['fields']=[inventory_field(observed,tracked_ids=[4,5])]
            self.assertIsNone(binding_resolution(item,result,event,explicit_only=True))

    def test_clearing_a_review_guard_is_not_an_organizer_course_change(self):
        self.assertEqual(compare([dict(self.row,mapping_changed=True)],
                                 [dict(self.row,mapping_changed=False)]),{})
        self.assertIn('changed',compare([dict(self.row,mapping_changed=False)],
                                       [dict(self.row,mapping_changed=True)]))

    def test_real_reviewed_batches_and_pending_unknowns(self):
        fixture=json.loads((Path(__file__).parent/'fixtures/course-review-inventory.json').read_text(encoding='utf-8'))
        raw=json.loads(gzip.decompress((Path(__file__).parent/'fixtures/duplicate-course-events.json.gz').read_bytes()))
        baselines={v['id']:v for v in load_baselines().values()}
        closed={10,16,27,38,42,64,89,112,119,123,128,139,95}
        for key,records in fixture.items():
            race=baselines[int(key)]
            field=inventory_fields(inventory_field(records,tracked_ids=[s['id'] for s in race['slots']]),race)[0]
            if key in raw:
                event=SOURCE_REGISTRY['platform_events'][key]
                fields=parse_russiarunning_api(json.dumps(raw[key]),race,code=event['code'],course_map=event.get('course_map'))
                field=next(f for f in fields if f['field']=='course_inventory')
            gap=catalogue_gaps(field['observed'],race,'running_courses',field['tracked_ids'])
            self.assertEqual(not gap,int(key) in closed,key)
        # Kids remain in cards, without contaminating adult distance filters.
        self.assertEqual(baselines[112]['distances'],[6,15])
        self.assertEqual(baselines[95]['distances'],[7.8,13.1,27.2])
        self.assertNotIn(15,baselines[38]['distances'])


if __name__=='__main__':
    unittest.main()
