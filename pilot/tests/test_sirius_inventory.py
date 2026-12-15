from copy import deepcopy
from pathlib import Path
import json
from unittest import TestCase

from pilot.check_sources import load_baselines,parse_russiarunning_api
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.course_matching import catalogue_gaps


class SiriusInventoryTests(TestCase):
    def setUp(self):
        self.payload=json.loads((Path(__file__).parent/'fixtures/sirius-registration.json').read_text(encoding='utf-8'))
        self.race=next(deepcopy(r) for r in load_baselines().values() if r['id']==9)
        from pilot.check_sources import SOURCE_REGISTRY
        self.event=SOURCE_REGISTRY['platform_events']['9']

    def fields(self):
        return parse_russiarunning_api(json.dumps(self.payload),self.race,
            code=self.event['code'],course_map=self.event['course_map'])

    def inventory(self):
        return next(f['observed'] for f in self.fields() if f['field']=='course_inventory')

    def test_shared_ticket_covers_existing_age_groups_without_copying_clocks_or_prices(self):
        fields=self.fields();rows=self.inventory()
        self.assertEqual(catalogue_gaps(rows,self.race,'running_courses',list(range(1,9))),{})
        mile=next(r for r in rows if r['code']=='mile_f')
        self.assertEqual([r['id'] for r in mile['catalogue_group']],[6,7,8])
        self.assertEqual(mile['raw_km'],1.2)
        self.assertEqual(len(mile['variants']),2)
        self.assertTrue(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))
        self.assertFalse(any(f['field']=='price_rub' or
                            (f['field']=='slot_start' and f.get('slot_id') in (7,8)) for f in fields))
        self.assertFalse(any(f.get('slot_code') in ('10km_elite','2300m','2_km_f') for f in fields))

    def test_enabling_a_reviewed_inactive_variant_reopens_the_inventory(self):
        for code in ('10km_elite','2300m','2_km_f'):
            for flag in (False,None,1):
                with self.subTest(code=code,flag=flag):
                    original=deepcopy(self.payload)
                    next(r for r in self.payload['races'] if r['code']==code)['disableRegistration']=flag
                    fields=self.fields()
                    self.assertFalse(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))
                    self.assertTrue(any(r.get('mapping_changed') for r in self.inventory()))
                    self.payload=original

    def test_changed_catalogue_age_group_is_not_silently_covered(self):
        for key,value in (('km',0.9),('name','Другая группа'),('date','2027-04-04'),('audience','adult')):
            original=deepcopy(self.race)
            next(s for s in self.race['slots'] if s['id']==7)[key]=value
            self.assertTrue(catalogue_gaps(self.inventory(),self.race,'running_courses',list(range(1,9))))
            self.race=original

    def test_changed_organizer_description_or_regulation_link_reopens_review(self):
        for key,value in (('descriptionHtml','Новая программа'),('termsFileCode','new-document')):
            original=deepcopy(self.payload)
            self.payload[key]=value
            fields=self.fields()
            self.assertFalse(any(f['field']=='distances_km' and f['decision']=='unchanged' for f in fields))
            self.assertTrue(any(r.get('mapping_changed') for r in self.inventory()))
            self.payload=original

    def test_changed_inactive_name_or_new_child_course_is_not_hidden(self):
        original=deepcopy(self.payload)
        next(r for r in self.payload['races'] if r['code']=='10km_elite')['name']='Новый элитный забег'
        self.assertTrue(catalogue_gaps(self.inventory(),self.race,'running_courses',list(range(1,9))))
        self.payload=original
        child=deepcopy(next(r for r in self.payload['races'] if r['code']=='mile_f'))
        child.update(code='new_child',name='Новый детский забег',distance=0.8)
        self.payload['races'].append(child)
        rows=self.inventory()
        self.assertTrue(any(r['code']=='new_child' for r in rows))
        gaps=catalogue_gaps(rows,self.race,'running_courses',list(range(1,9)))
        self.assertTrue(any(r['code']=='new_child' for r in gaps['unlisted_courses']))
