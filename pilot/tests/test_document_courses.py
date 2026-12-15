from copy import deepcopy
from datetime import date
import gzip,json
from pathlib import Path
from unittest import TestCase
from pilot.tests.course_baseline import before_approved_facts
from pilot.check_sources import load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_schedule import profiles,extract_schedule,signature
from pilot.document_courses import minutes
from pilot.review_queue import update_queue
from pilot.catalog_patch import apply_field,propose_approved
from pilot.field_freshness import update_freshness
from pilot.field_coverage import build_coverage

class CourseFactsTests(TestCase):
    def setUp(self):
        self.b=before_approved_facts(load_baselines());self.ids={str(r['id']):dict(r,name=n) for n,r in self.b.items()};self.p=profiles()
        self.c={r['race_id']:r for r in json.loads(gzip.decompress((Path(__file__).parent/'fixtures/document-schedules.json.gz').read_bytes()))}
    def parse(self,rid,text=None,profile=None):return extract_schedule(text or self.c[rid]['text'],self.ids[rid],profile or self.p[rid])
    def report(self,rid):
        p=self.p[rid];return dict(sources=[],day='2026-12-08',document_schedules=[dict(source='regulation-schedule-'+rid,
          race=self.ids[rid]['name'],url=p['url'],checked_at='2026-12-08T10:00:00Z',fields=self.parse(rid)['fields'],
          document_edition='a'*64,extractor_signature=signature(p))])
    def test_real_distances_limits_and_bounds(self):
        expected={'26':{1:30,2:45,3:90,4:180},'49':{1:30,2:45,3:90,4:180},'65':{1:120,2:240,3:360,4:480},'86':{1:40,2:120,3:270}}
        for rid,values in expected.items():
            with self.subTest(rid=rid):
                result=self.parse(rid);self.assertEqual(result['issues'],[])
                self.assertEqual({f['slot_id']:f['observed'] for f in result['fields'] if f['field']=='time_limit_min'},values)
        self.assertEqual({f['slot_id']:f['observed'] for f in self.parse('72')['fields'] if f['field']=='km'},{1:3,2:26.3,3:57.1})
        self.assertEqual([f['observed'] for f in self.parse('76')['fields'] if f['field']=='km'],[1,3,13.2,44.5,51.4,64.5,78,158])
        self.assertFalse(any(f['field']=='km' for f in self.parse('65')['fields']))
        self.assertEqual([f['observed']['max'] for f in self.parse('65')['fields'] if f['field']=='distance_bound_km'],[8,15,24,44])
    def test_nominal_label_is_not_a_length_and_new_value_is_not_hardcoded(self):
        text=' '.join(self.c['72']['text'].split()).replace('20К - 26,3 км','20К - 27,4 км')
        result=self.parse('72',text)
        field=next(f for f in result['fields'] if f['field']=='km' and f['slot_id']==2)
        self.assertEqual(field['observed'],27.4);self.assertEqual(field['baseline'],26.3);self.assertEqual(field['decision'],'candidate')
        missing=self.parse('72',text.replace('20К - 27,4 км','20К — длина уточняется'))
        self.assertFalse(any(f['field']=='km' and f['slot_id']==2 for f in missing['fields']))
    def test_duration_units_and_invalid_values(self):
        for value,expected in [('1,5 часа',90),('4.5 часа',270),('2 ч. 15 мин.',135),('40 мин',40)]:self.assertEqual(minutes(value),expected)
        for value in ['17:30','500 человек','без ограничения','0 минут','9999 часов','1-2 часа','до 2 часов']:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):minutes(value)
        text=' '.join(self.c['26']['text'].split()).replace('3 км 30 минут','3 км 500 человек')
        r=self.parse('26',text);self.assertFalse(any(f['field']=='time_limit_min' and f['slot_id']==1 for f in r['fields']))
    def test_clock_cutoff_is_not_a_duration(self):
        self.assertFalse(any(f['field']=='time_limit_min' for f in self.parse('116')['fields']))
        # The published L duration comes from the explicit eight hours, not 17:30 minus its start.
        text=' '.join(self.c['65']['text'].split()).replace('L — 8 ч.','L — время уточняется')
        r=self.parse('65',text);self.assertFalse(any(f['field']=='time_limit_min' and f['slot_id']==4 for f in r['fields']))
    def test_children_cannot_enter_an_adult_lineup(self):
        r=self.parse('67');self.assertEqual(next(f['observed'] for f in r['fields'] if f['field']=='distances_km'),[10,20,30])
        text=' '.join(self.c['67']['text'].split()).replace('3.4. Дистанции: 30 km, 20 km, 10 km.','3.4. Дистанции: 30 km, 20 km, 10 km, детский 1 km.')
        changed=self.parse('67',text);self.assertFalse(any(f['field']=='distances_km' for f in changed['fields']))
        self.assertTrue(any(i['field']=='distances_km' for i in changed['issues']))
        profile=deepcopy(self.p['67']);profile['adult_lineup'].pop('scope')
        self.assertFalse(any(f['field']=='distances_km' for f in self.parse('67',profile=profile)['fields']))
    def test_range_is_informational_and_cannot_be_applied_as_exact_km(self):
        r=self.report('65');q,_=update_queue(r,self.b,{}, {})
        self.assertFalse(any(v['field']=='distance_bound_km' for v in q['entries'].values()))
        fields=self.parse('65')['fields'];bound=next(f for f in fields if f['field']=='distance_bound_km')
        item=dict(field=bound['field'],current=None,proposed=bound['observed'],proposal_evidence=dict(slot_id=1,slot_km=7))
        self.assertFalse(apply_field(item,[],dict(slots=deepcopy(self.ids['65']['slots'])),self.ids['65']))
    def test_limits_enter_queue_and_apply_to_exact_id_without_renumbering(self):
        r=self.report('26');q,fresh=update_queue(r,self.b,{}, {})
        pending=[v for v in q['entries'].values() if v['status']=='pending']
        self.assertEqual(len(pending),4);self.assertTrue(all(v['field']=='time_limit_min' for v in pending))
        details={self.ids['26']['name']:dict(slots=deepcopy(self.ids['26']['slots']))}
        ids=[s['id'] for s in details[self.ids['26']['name']]['slots']]
        for v in pending:v['status']='approved'
        text=Path('work/races.txt').read_text(encoding='utf-8-sig')
        _,changes,blocked=propose_approved(q,fresh,self.b,text,details)
        self.assertEqual(len(changes),4);self.assertFalse(blocked)
        self.assertEqual([s['id'] for s in details[self.ids['26']['name']]['slots']],ids)
        self.assertEqual([s['limit'] for s in details[self.ids['26']['name']]['slots']],[30,45,90,180])
    def test_id_length_patch_preserves_legacy_and_rejects_collisions(self):
        race=self.ids['72'];detail=dict(slots=deepcopy(race['slots']));slot=detail['slots'][1];old=deepcopy(slot)
        item=dict(field='km',current=26.3,proposed=27.4,subject='26.3 км',proposal_evidence=dict(slot_id=2))
        self.assertTrue(apply_field(item,['']*12,detail,race));self.assertEqual(slot['id'],old['id'])
        self.assertEqual(slot.get('legacyKeys'),old.get('legacyKeys'))
        detail['slots'][0]['date']=slot['date']
        item.update(current=27.4,proposed=3)
        self.assertFalse(apply_field(item,['']*12,detail,race))
    def test_freshness_and_coverage_do_not_claim_limits_or_children_without_proof(self):
        r=self.report('65');q,_=update_queue(r,self.b,{},{});f=update_freshness(r,self.b,{}, {})
        records=[v for v in f['fields'].values() if v['source']=='regulation-schedule-65' and v['field']=='time_limit_min']
        self.assertEqual(len(records),4);self.assertEqual(sum(v['last_confirmed'] is not None for v in records),3)
        c=build_coverage(f,self.b,r,q,date(2026,12,8));row=next(v for v in c['races'] if v['id']==65)
        self.assertEqual(row['fields']['limits']['fresh'],3)
        broken=deepcopy(r);broken['document_schedules'][0].update(error='timeout',fields=[],checked_at='2026-12-09T10:00:00Z')
        after=update_freshness(broken,self.b,f,{})
        self.assertEqual(after['fields'],f['fields'])
