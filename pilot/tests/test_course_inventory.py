from copy import deepcopy
import unittest
from unittest.mock import patch

from pilot.check_sources import Source,make_field,rr_inventory,inventory_fields,myrace_inventory
from pilot.course_inventory import update_inventory,compare,catalogue_gaps,matched_by_length
from pilot.review_queue import classify_field,fingerprint
from bs4 import BeautifulSoup
from datetime import datetime
from pilot.scope_policy import legacy_scope


def course(code,km,name=None,**extra):
    return dict(code=code,name=name or code,km=km,date='2027-05-01',relay=False,audience='adult',
                catalog_id=None,variants=[{'code':code,'name':name or code}],**extra)


class LengthMatching(unittest.TestCase):
    """Подписи площадки «Гулар 45 км» и календаря «45 км» — одна дистанция, если длина и день единственные."""
    def ids(self,rows,slots):
        return [r['catalog_id'] for r in matched_by_length(rows,slots)]

    def slot(self,sid,km,name='',date='2027-05-01'):
        return dict(id=sid,km=km,name=name,date=date)

    def test_unique_length_and_day(self):
        rows=[course('a',45,'Гулар 45 км'),course('b',7,'Тауита 7 км')]
        self.assertEqual(self.ids(rows,[self.slot(1,7,'7 км'),self.slot(3,45,'45 км')]),[3,1])
        self.assertIsNone(rows[0]['catalog_id'])  # пара не сохраняется в снимке

    def test_real_differences_remain_questions(self):
        cases=[('Тез-Баир',55,self.slot(1,53,'Тез-Баир · 53 км')),          # другая длина
               ('Ляжги 4',4,self.slot(1,4,'4 км','2027-05-02')),             # другой день
               ('5 км',5,dict(id=1,km=5,name='5 км')),                       # день в календаре не указан
               ('Гулар 45 км',45,self.slot(1,45,'Орцахуа 45 км')),           # другое название
               ('Скандинавская ходьба 5 км',5,self.slot(1,5,'5 км')),
               ('5 км / Онлайн-забег',5,self.slot(1,5,'5 км'))]
        for name,km,slot in cases:
            with self.subTest(name):self.assertEqual(self.ids([course('a',km,name)],[slot]),[None])

    def test_ambiguity_on_either_side(self):
        ages=[course('a',5,'5 км 14-59 лет'),course('b',5,'5 км 60-69 лет')]
        self.assertEqual(self.ids(ages,[self.slot(1,5,'5 км')]),[None,None])
        self.assertEqual(self.ids(ages[:1],[self.slot(1,5),self.slot(2,5)]),[None])
        bound=dict(course('c',5,'5 км'),catalog_id=1)
        self.assertEqual(self.ids([bound,ages[0]],[self.slot(1,5)]),[1,None])


class InventoryChecks(unittest.TestCase):
    def setUp(self):
        self.race=dict(id=900,dates=['2027-05-01']*2,distances=[5,10],
                       slots=[{'id':1,'km':5,'name':'Short'},{'id':2,'km':10,'name':'Long'}])
        self.rows=[dict(course('short',5,'Short'),catalog_id=1),dict(course('long',10,'Long'),catalog_id=2)]
        self.source=Source('test','Example','https://example.org/race','application/json',None,('course_inventory',))

    def run_update(self,rows,previous=None,decisions=None,day=7,error=None,schema=1):
        result=dict(source=self.source.key,race='Example',url=self.source.url,checked_at=f'2026-12-{day:02d}T09:00:00Z',
                    fields=[dict(make_field('course_inventory',rows,None,'inventory'),scope='running_courses',tracked_ids=[1,2],schema=schema)])
        if error:result['error']=error
        with patch('pilot.course_inventory.configured_sources',return_value=[self.source]):
            state=update_inventory({'sources':[result]},{'Example':self.race},previous or {},decisions or {})
        return state,[f for f in result['fields'] if f['field']=='course_changes']

    def test_initial_complete_snapshot_has_no_queue_noise(self):
        state,changes=self.run_update(self.rows)
        self.assertFalse(changes)
        self.assertEqual(len(state['sources']['test']['latest']),2)

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_shirt_options_and_other_disciplines_are_not_missing_running_distances(self):
        key='russiarunning-commerce-900'
        self.source=Source(key,'Example',self.source.url,'application/json',None,('course_inventory',))
        rows=self.rows+[
            course('individual',4,'Индивидуальная гонка 4 км'),
            course('individual-shirt',4,'Индивидуальная гонка 4 км + футболка'),
            dict(course('relay',None,'Эстафета 3 человека'),relay=True),
            dict(course('relay-shirts',None,'Эстафета 3 человек + 3 футболки'),relay=True),
            course('other-date',4,'Индивидуальная гонка 4 км + футболка') | {'date':'2027-05-02'},
            course('unmatched-shirt',7,'Индивидуальная гонка 7 км + футболка'),
            course('canicross',3,'Каникросс'),course('rogaine',1,'Рогейн'),
            course('orienteering',1,'Ориентирование'),course('mixed',3,'Трейл с ориентированием'),
            course('kids',1,'Детский забег') | {'audience':'kids'},
        ]
        state,questions=self.run_update(rows)
        unlisted=questions[0]['observed']['catalogue_gaps']['unlisted_courses']
        self.assertEqual({r['code'] for r in unlisted},
                         {'individual','relay','other-date','unmatched-shirt','mixed','kids'})
        self.assertEqual(len(state['sources'][key]['latest']),len(rows))

    def test_admitted_native_codes_resolve_inventory_without_hiding_new_courses(self):
        key = 'russiarunning-commerce-900'
        self.source = Source(key, 'Example', 'https://example.org/race', 'application/json',
                             None, ('course_inventory',))
        rows = [dict(course('short', 5, 'Short'), audience='unknown'),
                dict(course('long', 10, 'Long'), audience='unknown')]
        previous, questions = self.run_update(rows)
        self.assertTrue(questions)
        for slot, row in zip(self.race['slots'], rows):
            slot['sourceBinding'] = dict(source='new-race-900', url=self.source.url, code=row['code'])

        state, questions = self.run_update(rows, previous, day=8)
        self.assertEqual(questions[0]['observed'], {})
        self.assertEqual(questions[0]['subject'], f"inventory:{key}:{fingerprint(previous['sources'][key]['reference'])[:12]}")
        self.assertEqual(state['sources'][key]['reference'], previous['sources'][key]['reference'])

        new_course = course('new-code', 5, 'Short')
        _, questions = self.run_update(rows + [new_course], state, day=9)
        self.assertEqual(questions[0]['observed']['catalogue_gaps']['unlisted_courses'], [new_course])

        self.race['slots'][0]['sourceBinding']['url'] = 'https://example.org/another-race'
        _, questions = self.run_update(rows, previous, day=9)
        self.assertEqual(questions[0]['observed']['catalogue_gaps']['unlisted_courses'], [rows[0]])

    def test_course_added_by_hand_is_recognised_under_its_own_source(self):
        key = 'russiarunning-commerce-900'
        self.source = Source(key, 'Example', 'https://example.org/race', 'application/json',
                             None, ('course_inventory',))
        rows = [dict(course('short', 5, 'Short'), audience='unknown'),
                dict(course('long', 10, 'Long'), audience='unknown')]
        previous, questions = self.run_update(rows)
        self.assertTrue(questions)
        for slot, row in zip(self.race['slots'], rows):
            slot['sourceBinding'] = dict(source=key, url=self.source.url, code=row['code'])
        _, questions = self.run_update(rows, previous, day=8)
        self.assertEqual(questions[0]['observed'], {})

        for wrong in (dict(source='russiarunning-commerce-901'), dict(code='other'),
                      dict(url='https://example.org/another-race')):
            slot = self.race['slots'][0]
            with self.subTest(wrong), patch.dict(slot['sourceBinding'], wrong):
                _, questions = self.run_update(rows, previous, day=8)
                self.assertEqual(questions[0]['observed']['catalogue_gaps']['unlisted_courses'], [rows[0]])

    def test_added_course_already_in_the_calendar_is_accepted_and_still_watched(self):
        self.source = Source('new-race-900', 'Example', self.source.url, 'application/json',
                             None, ('course_inventory',))
        before, _ = self.run_update(self.rows)
        new = course('new', 15, 'New')
        pending, questions = self.run_update(self.rows + [new], before, day=8)
        self.assertEqual([r['code'] for r in questions[0]['observed']['added']], ['new'])
        self.race['slots'].append(dict(id=3, km=15, name='New', sourceBinding=dict(
            source='new-race-900', url=self.source.url, code='new')))

        accepted, closed = self.run_update(self.rows + [new], pending, day=9)
        self.assertEqual((closed[0]['observed'], closed[0]['subject']), ({}, questions[0]['subject']))
        self.assertEqual(accepted['sources']['new-race-900']['accepted_additions'], ['new'])
        _, quiet = self.run_update(self.rows + [new], accepted, day=10)
        self.assertFalse(quiet)
        _, lost = self.run_update(self.rows, accepted, day=10)
        self.assertEqual([r['code'] for r in lost[0]['observed']['removed']], ['new'])

        # Другой вопрос остаётся открытым, и точка отсчёта не сдвигается.
        other = course('second', 20, 'Second')
        mixed, left = self.run_update(self.rows + [new, other], pending, day=9)
        self.assertEqual([r['code'] for r in left[0]['observed']['added']], ['second'])
        self.assertEqual(mixed['sources']['new-race-900']['reference'],
                         pending['sources']['new-race-900']['reference'])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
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

    def test_kids_courses_are_informational_and_create_no_questions(self):
        first,_=self.run_update(self.rows)
        kids=course('kids',1,'Детский забег') | {'audience':'kids'}
        second,fields=self.run_update(self.rows+[kids],first,day=8)
        self.assertFalse(fields)
        self.assertIn(kids,second['sources']['test']['latest'])  # состав площадки сохраняется целиком
        self.race['slots'].append({'id':3,'km':0.5,'name':'Детский','audience':'kids'})
        _,fields=self.run_update(self.rows,first,day=9)
        self.assertFalse(fields)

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

    def test_pinned_interpretation_reconciles_only_the_same_raw_snapshot(self):
        from pilot.course_inventory import compare_reviewed_reference
        from pilot.course_matching import REVIEW_IDENTITY, apply_reviews

        raw = dict(course('marathon', 42.2, '42,2 км'), raw_km=42.2,
                   regulation_code='published-regulation')
        rule = dict(expected={k: raw[k] for k in REVIEW_IDENTITY},
                    conditions={'regulation_code': 'published-regulation'},
                    set={'catalog_id': 12, 'km': 42.195},
                    note='Точная длина из положения', url='https://example.org/rules.pdf')
        reviewed = apply_reviews([raw], {'marathon': rule})
        self.assertEqual(compare(compare_reviewed_reference([raw], reviewed), reviewed), {})
        self.assertEqual(raw['km'], 42.2)
        self.assertIsNone(raw['catalog_id'])
        unconditional = apply_reviews([raw], {'marathon': {k: v for k, v in rule.items() if k != 'conditions'}})
        self.assertEqual(compare(compare_reviewed_reference([raw], unconditional), unconditional), {})
        renamed = dict(raw, name='Марафон')
        self.assertTrue(compare(compare_reviewed_reference([renamed], unconditional), unconditional))

        other_edition = dict(raw, regulation_code='previous-regulation')
        changed = compare(compare_reviewed_reference([other_edition], reviewed), reviewed)
        self.assertEqual(changed['changed'][0]['fields']['km'], {'before': 42.2, 'after': 42.195})

    def test_pinned_open_audience_reconciles_only_the_same_raw_snapshot(self):
        from pilot.course_inventory import compare_reviewed_reference
        from pilot.course_matching import REVIEW_IDENTITY, apply_reviews

        raw = dict(course('short', 2, '2 км'), raw_km=2, audience='unknown',
                   regulation_code='published-regulation')
        rule = dict(expected={k: raw[k] for k in REVIEW_IDENTITY},
                    conditions={'regulation_code': 'published-regulation'},
                    set={'audience': 'adult'},
                    note='Дистанция открыта для взрослых', url='https://example.org/rules.pdf')
        reviewed = apply_reviews([raw], {'short': rule})
        self.assertEqual(compare(compare_reviewed_reference([raw], reviewed), reviewed), {})
        self.assertEqual(raw['audience'], 'unknown')
        for different in (dict(raw, regulation_code='other-regulation'), dict(raw, audience='kids'),
                          dict(raw, date='2027-03-15'), dict(raw, mapping_changed=True)):
            with self.subTest(reference=different):
                reference = compare_reviewed_reference([different], reviewed)
                self.assertEqual(reference, [different])
                self.assertTrue(compare(reference, reviewed))
        kids = apply_reviews([raw], {'short': dict(rule, set={'audience': 'kids'})})
        self.assertEqual(compare(compare_reviewed_reference([raw], kids), kids), {})
        known_adult = dict(raw, audience='adult')
        self.assertEqual(compare_reviewed_reference([known_adult], kids), [known_adult])

    def test_reviewed_distance_with_disputed_day_keeps_the_unlisted_course(self):
        from pilot.course_inventory import compare_reviewed_reference
        from pilot.course_matching import REVIEW_IDENTITY, apply_reviews

        raw = course('costume', 1.3, 'Костюмированный забег', raw_km=1.3)
        rule = dict(expected={key: raw.get(key) for key in REVIEW_IDENTITY},
                    set={'km': 0.65, 'date': None},
                    note='Длина подтверждена, день расходится', url='https://example.org/rules')
        reviewed = apply_reviews([raw], {'costume': rule})
        self.assertEqual(compare(compare_reviewed_reference([raw], reviewed), reviewed), {})
        gaps = catalogue_gaps(reviewed, {'slots': []}, 'running_courses', [])
        [unlisted] = gaps['unlisted_courses']
        self.assertEqual((unlisted['km'], unlisted['raw_km'], unlisted['date']), (0.65, 1.3, None))
        self.assertTrue(apply_reviews([dict(raw, date='2027-05-02')], {'costume': rule})[0]['mapping_changed'])
        with self.assertRaises(ValueError):
            apply_reviews([raw], {'costume': dict(rule, set={'date': '2027-05-02'})})

    def test_reviewed_rename_only_covers_the_same_course_and_single_ticket(self):
        from pilot.course_inventory import compare_reviewed_reference

        code = 'distance:10.0'
        old = dict(course(code, 10, '10 км · старое название'), catalog_id=2)
        current = dict(course(code, 10, '10 км'), catalog_id=2)
        rule = dict(id=2, previous_observed_name=old['name'],
                    observed={key: current[key] for key in ('name', 'date', 'km', 'audience', 'relay', 'variants')})

        def difference(previous, observed):
            reference = compare_reviewed_reference([previous], [observed], {code: rule})
            return compare(reference, [observed])

        self.assertEqual(difference(old, current), {})
        self.assertEqual(old['name'], '10 км · старое название')
        self.assertTrue(difference(dict(old, catalog_id=3), current))
        self.assertTrue(difference(old, dict(current, date='2027-08-15')))
        self.assertTrue(difference(old, dict(current, variants=current['variants'] + [dict(code='kit', name='10 км + футболка')])))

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
