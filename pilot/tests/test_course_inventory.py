from copy import deepcopy
import unittest
from unittest.mock import patch

from pilot.check_sources import Source,make_field,rr_inventory,inventory_fields,myrace_inventory
from pilot.course_inventory import update_inventory,compare,catalogue_gaps
from pilot.review_queue import classify_field,fingerprint
from bs4 import BeautifulSoup
from datetime import datetime


def course(code,km,name=None,**extra):
    return dict(code=code,name=name or code,km=km,date='2027-05-01',relay=False,audience='adult',
                catalog_id=None,variants=[{'code':code,'name':name or code}],**extra)


class InventoryChecks(unittest.TestCase):
    def setUp(self):
        self.race=dict(id=900,dates=['2027-05-01']*2,distances=[5,10],
                       slots=[{'id':1,'km':5,'name':'Short'},{'id':2,'km':10,'name':'Long'}])
        self.rows=[dict(course('short',5,'Short'),catalog_id=1),dict(course('long',10,'Long'),catalog_id=2)]
        self.source=Source('test','Example','https://example.org/race','application/json',None,('course_inventory',))

    def run_update(self,rows,previous=None,decisions=None,day=7,error=None,schema=1):
        result=dict(source='test',race='Example',url=self.source.url,checked_at=f'2026-12-{day:02d}T09:00:00Z',
                    fields=[dict(make_field('course_inventory',rows,None,'inventory'),scope='running_courses',tracked_ids=[1,2],schema=schema)])
        if error:result['error']=error
        with patch('pilot.course_inventory.configured_sources',return_value=[self.source]):
            state=update_inventory({'sources':[result]},{'Example':self.race},previous or {},decisions or {})
        return state,[f for f in result['fields'] if f['field']=='course_changes']

    def test_initial_complete_snapshot_has_no_queue_noise(self):
        state,changes=self.run_update(self.rows)
        self.assertFalse(changes)
        self.assertEqual(len(state['sources']['test']['latest']),2)

    def test_add_remove_length_and_child_changes_are_one_persistent_batch(self):
        first,_=self.run_update(self.rows)
        changed=[course('short',6,'Short'),course('kids',1,'Kids',)]
        changed[1]['audience']='kids'
        second,fields=self.run_update(changed,first,day=8)
        self.assertEqual(len(fields),1)
        delta=fields[0]['observed']
        self.assertEqual(delta['added'][0]['audience'],'kids')
        self.assertEqual(delta['removed'][0]['code'],'long')
        self.assertEqual(delta['changed'][0]['fields']['km'],{'before':5,'after':6})
        third,repeated=self.run_update(changed,second,day=9)
        self.assertEqual(repeated[0]['observed'],delta)
        self.assertEqual(first['sources']['test']['reference'],third['sources']['test']['reference'])

    def test_empty_invalid_or_failed_response_never_erases_a_snapshot(self):
        first,_=self.run_update(self.rows)
        for rows,error in [([],None),([{'name':'broken'}],None),(self.rows,'timeout')]:
            state,_=self.run_update(rows,first,day=8,error=error)
            self.assertEqual(state['sources']['test']['latest'],first['sources']['test']['latest'])
            self.assertEqual(state['sources']['test']['last_seen'],first['sources']['test']['last_seen'])
            self.assertTrue(state['sources']['test']['last_error'])

    def test_review_dismissal_is_revision_specific_and_survives_price_changes(self):
        first,_=self.run_update(self.rows)
        rows=self.rows+[course('new',15)]
        state,fields=self.run_update(rows,first,day=8)
        field=fields[0];key=classify_field(field,900)[0]
        revision=fingerprint([{},[fingerprint(field['observed'])]])
        decision={key:{'outcome':'dismiss','revision':revision}}
        accepted,_=self.run_update(rows,state,decision,day=9)
        self.race['slots'][0]['price']=2000
        again,fields=self.run_update(rows,accepted,decision,day=10)
        self.assertEqual(again['sources']['test']['changes'],{})
        self.assertFalse(fields)
        newer,fields=self.run_update(rows+[course('newer',20)],again,decision,day=11)
        self.assertTrue(fields)

    def test_purchase_variant_disappearance_does_not_delete_the_course(self):
        a=course('plain',5,'Short');a['variants'].append({'code':'shirt','name':'Short с футболкой'})
        b=course('shirt',5,'Short');b['variants']=[{'code':'shirt','name':'Short с футболкой'}]
        delta=compare([a],[b])
        self.assertNotIn('removed',delta)
        self.assertNotIn('added',delta)
        self.assertIn('purchase_variants',delta['changed'][0]['fields'])

    def test_child_and_adult_same_length_are_not_interchangeable(self):
        race=deepcopy(self.race);race['slots']=[{'id':1,'km':1},{'id':2,'km':1,'audience':'kids'}]
        adult=course('adult',1);child=course('child',1);child['audience']='kids'
        ambiguous=catalogue_gaps([adult,child],race,'running_courses',[1,2])
        self.assertEqual(len(ambiguous['unlisted_courses']),2)
        adult['catalog_id']=1;child['catalog_id']=2
        self.assertEqual(catalogue_gaps([adult,child],race,'running_courses',[1,2]),{})
        gaps=catalogue_gaps([adult],race,'running_courses',[1,2])
        self.assertEqual(gaps['not_found_in_source'][0]['id'],2)

    def test_reviewed_nominal_length_map_is_preserved(self):
        row=dict(code='cross',name='Крест',distance=17,disciplineCode='trail')
        baseline=dict(slots=[{'id':1,'km':16.5}],distances=[16.5])
        field=rr_inventory([(row,datetime(2027,1,8,9),17)],baseline,
                           {'cross':{'id':1,'name':'Крест','reported_km':17,'km':16.5}})
        self.assertEqual(field['observed'][0]['km'],16.5)
        self.assertEqual(field['observed'][0]['raw_km'],17)

    def test_myrace_gender_and_clothing_options_keep_original_variants(self):
        labels=['К5 - Женщины','К5 - мужчины 18 лет и старше']
        html='<div class="event-details__title">Activities</div><div class="block-text">'+''.join(
            f'<div class="event-details-amount"><div>{s}</div><div>800 руб</div></div>' for s in labels)+'</div>'
        field=myrace_inventory(BeautifulSoup(html,'html.parser'),{'slots':[{'id':1,'km':5,'name':'К5'}]}, {})
        self.assertEqual(len(field['observed']),1)
        self.assertEqual(len(field['observed'][0]['variants']),2)
        self.assertIsNone(field['observed'][0]['km'])

    def test_case_only_edits_do_not_create_course_changes(self):
        before=course('fixed',5,'Short')
        after=course('fixed',5,'SHORT')
        self.assertEqual(compare([before],[after]),{})

    def test_reindex_after_parser_change_does_not_pretend_an_organizer_removed_a_course(self):
        original,_=self.run_update(self.rows+[course('service',1)])
        updated,fields=self.run_update(self.rows,original,day=8,schema=2)
        self.assertEqual(updated['sources']['test']['changes'],{})
        self.assertEqual(fields[0]['observed'],{})
        self.assertIn('previous_schema_reference',updated['sources']['test'])

    def test_clothing_variants_with_different_service_clocks_are_not_new_distances(self):
        first=dict(code='plain',name='5 км - 9 октября',distance=5,disciplineCode='run')
        second=dict(first,code='shirt',name=' 5 км с футболкой')
        slots=[(first,datetime(2027,10,9,9),5),(second,datetime(2027,10,9,10),5)]
        field=rr_inventory(slots,{'slots':[{'id':1,'km':5}]},{})
        self.assertEqual(len(field['observed']),1)
        self.assertEqual(len(field['observed'][0]['variants']),2)
