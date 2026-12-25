from copy import deepcopy
from datetime import datetime, timezone
import json
from unittest import TestCase
from unittest.mock import patch

from pilot import course_additions as additions, owner_decisions as owner, daily_digest as daily
from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines, make_field, parse_reviewed_regulation
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import update_queue
from pilot.validate_draft_courses import changed_fields, validate


DAY = '2026-12-08'


class CourseAdditionTests(TestCase):
    def setUp(self):
        self.clock = patch.object(additions, 'today', return_value=DAY)
        self.clock.start(); self.addCleanup(self.clock.stop)
        self.baselines = load_baselines()
        for r in self.baselines.values():
            if r['id']==37:
                r['slots']=[s for s in r['slots'] if s['id']!=3]
        self.name, self.race = next((n,r) for n,r in self.baselines.items() if r['id']==37)
        self.race = dict(self.race, name=self.name)
        self.slot, self.document, _ = additions.proposals(37, DAY)[0]
        self.sources = {s.key:s for s in configured_sources(self.baselines)}

    def report(self):
        def result(key, fields, **extra):
            s = self.sources[key]
            return dict(source=key, race=s.race, url=s.url, checked_at=DAY+'T18:00:00Z', fields=fields, **extra)
        field = dict(make_field('course_addition', self.slot, None, 'с.1–2: детский 800 м, 21:30', self.slot['name']),
                     decision='candidate',slot_id=3, slot_km=0.8)
        return dict(day=DAY, sources=[
            result('russiarunning-37', [make_field('regulation_links',[dict(url=self.document['url'])],None,'current')]),
            result('regulation-37', [make_field('regulation_revision',self.document['sha256'],self.document['sha256'],'SHA'),field],
                   sha256=self.document['sha256'],document_edition=self.document['sha256'])])

    def files(self):
        from pathlib import Path
        root=Path(__file__).parents[2]
        files={p:(root/p).read_text(encoding='utf-8-sig') for p in owner.FILES}
        details=json.loads(files[owner.FILES[1]])
        details[self.name]['slots']=[s for s in details[self.name]['slots'] if s['id']!=3]
        files[owner.FILES[1]]=json.dumps(details,ensure_ascii=False,indent=2)+'\n'
        registry=json.loads(files[owner.FILES[3]])
        registry['races']['37']=[i for i in registry['races']['37'] if i!=3]
        files[owner.FILES[3]]=json.dumps(registry,ensure_ascii=False,indent=2)+'\n'
        return files

    def selection(self):
        report=self.report()
        q,_=update_queue(report,self.baselines,{}, {})
        row=q['entries']['37:course_addition:course-3']
        return report,q,row

    def test_exact_reviewed_addition_preserves_all_existing_courses_and_decision_is_atomic(self):
        report,q,row=self.selection()
        self.assertEqual(row['status'],'pending')
        self.assertEqual(additions.confirm(report,self.race,self.slot)[0]['document_edition'],self.document['sha256'])
        files=self.files();before=deepcopy(files)
        output,changes=owner.build_patch([row],'принять',files,self.baselines,'https://github.com/owner/repo/issues/41#issuecomment-1')
        self.assertEqual(files,before)
        old=json.loads(files[owner.FILES[1]])[self.name]['slots']
        new=json.loads(output[owner.FILES[1]])[self.name]['slots']
        self.assertEqual(new[:-1],old)
        self.assertEqual(new[-1],self.slot)
        old_registry=json.loads(files[owner.FILES[3]])
        new_registry=json.loads(output[owner.FILES[3]])
        self.assertEqual(new_registry['races']['37'],old_registry['races']['37']+[3])
        additions.verify_registry(old_registry,new_registry,[dict(field='course_addition',race_id=37,slot_id=3)])
        self.assertEqual(len(changes),1)
        self.assertEqual(json.loads(output[owner.FILES[0]])[row['id']]['outcome'],'approve')

    def test_rejection_does_not_add_any_course(self):
        _,_,row=self.selection();files=self.files()
        output,changes=owner.build_patch([row],'отклонить',files,self.baselines,'https://example.org/decision')
        self.assertEqual(json.loads(output[owner.FILES[1]]),json.loads(files[owner.FILES[1]]))
        self.assertEqual(changes,[])

    def test_tampered_fields_existing_id_or_other_race_are_rejected(self):
        for key,value in [('id',2),('id',True),('name','Other'),('km',0.9),('audience','adult'),
                          ('time','22:30'),('date','2027-06-27'),('price',999),('priceSource','https://example.org'),('extra',True)]:
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                additions.verify_slot(37,dict(self.slot,**{key:value}),self.race,DAY)
        with self.assertRaises(ValueError):additions.verify_slot(37,self.slot,dict(self.race,id=38),DAY)
        with self.assertRaises(ValueError):additions.verify_slot(37,self.slot,dict(self.race,slots=self.race['slots']+[self.slot]),DAY)

    def test_future_tariffs_change_the_exact_proposal_and_expired_periods_stop_it(self):
        self.assertEqual(additions.proposals(37,'2026-12-31')[0][0]['price'],1000)
        self.assertEqual(additions.proposals(37,'2027-01-01')[0][0]['price'],1200)
        self.assertEqual(additions.proposals(37,'2027-04-26')[0][0]['price'],1400)
        self.assertEqual(additions.proposals(37,'2027-06-21'),[])
        with self.assertRaises(ValueError):additions.verify_slot(37,self.slot,self.race,'2027-01-01')

    def test_rails_trail_adds_only_the_running_ticket_and_never_a_platform_clock(self):
        slot, document, _ = additions.proposals(179,'2026-12-13')[0]
        self.assertEqual((slot['id'],slot['name'],slot['km'],slot['date'],slot['minAge']),
                         (9,'Рельсы-шпалы',3,'2027-03-28',12))
        self.assertEqual((slot['price'],slot['priceUntil']),(2000,'2026-12-31'))
        self.assertEqual(additions.proposals(179,'2027-01-01')[0][0]['price'],3000)
        self.assertNotIn('time',slot)
        # Лимиты из положения разрешены (25.12.2026); времени старта и прочих сведений в записи нет.
        self.assertLessEqual({f['field'] for f in document['facts']},{'time_limit_min'})
        self.assertEqual(len(document['additions']),1)

    def test_live_confirmation_requires_fresh_pdf_hash_current_link_and_exact_value(self):
        for kind in ['missing_pdf','download_error','wrong_hash','changed_revision','link_removed','link_changed',
                     'wrong_source_url','wrong_value','stale','duplicate','wrong_slot','wrong_race']:
            r=self.report();pdf=r['sources'][1];api=r['sources'][0]
            if kind=='missing_pdf':r['sources'].pop()
            elif kind=='download_error':pdf['error']='timeout'
            elif kind=='wrong_hash':pdf['sha256']='a'*64
            elif kind=='changed_revision':pdf['fields'][0]['decision']='candidate'
            elif kind=='link_removed':api['fields']=[]
            elif kind=='link_changed':api['fields'][0]['observed'][0]['url']='https://example.org/new.pdf'
            elif kind=='wrong_source_url':pdf['url']='https://example.org/forged.pdf'
            elif kind=='wrong_value':pdf['fields'][1]['observed']=dict(self.slot,time='22:30')
            elif kind=='stale':pdf['checked_at']='2026-12-07T18:00:00Z'
            elif kind=='duplicate':pdf['fields'].append(deepcopy(pdf['fields'][1]))
            elif kind=='wrong_slot':pdf['fields'][1]['slot_id']=4
            else:pdf['race']='Other'
            with self.subTest(kind=kind),self.assertRaises(ValueError):additions.confirm(r,self.race,self.slot)

    def test_ordinary_course_validator_detects_and_verifies_only_this_registered_addition(self):
        before={37:deepcopy(self.race)};after=deepcopy(before)
        after[37]['slots'].append(self.slot)
        changes=changed_fields(before,after)
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0]['field'],'course_addition')
        failures,proof=validate(self.report(),changes,self.baselines)
        self.assertEqual(failures,[]);self.assertEqual(len(proof),1)
        self.assertTrue(validate(dict(day=DAY,sources=[]),changes,self.baselines)[0])
        for change in [dict(changes[0],slot_id=4),dict(changes[0],old=self.slot)]:
            self.assertTrue(validate(self.report(),[change],self.baselines)[0])
        for kind in ['delete','renumber','extra','mutate']:
            changed=deepcopy(after)
            if kind=='delete':changed[37]['slots'].pop(0)
            elif kind=='renumber':changed[37]['slots'][0]['id']=9
            elif kind=='extra':changed[37]['slots'].append(dict(self.slot,id=4))
            else:changed[37]['slots'][-1]['price']=999
            with self.subTest(kind=kind),self.assertRaises(ValueError):changed_fields(before,changed)

    def test_primary_organizer_proof_requires_every_pinned_fragment(self):
        proof = dict(fragments=['Тепло — 4 км', 'Старт в 14:00'])
        page = '<p>Тепло — 4 км</p><p>Старт в 14:00</p>'
        self.assertEqual(additions.read_organizer_proof(page, {}, proof=proof)[0]['decision'], 'unchanged')
        with self.assertRaisesRegex(ValueError, 'изменились факты'):
            additions.read_organizer_proof(page.replace('14:00', '14:30'), {}, proof=proof)

    def test_wrong_pdf_bytes_do_not_emit_an_addition(self):
        fields=parse_reviewed_regulation(b'%PDF unverified bytes',self.race,document=self.document)
        self.assertEqual([f['field'] for f in fields],['regulation_revision'])
        self.assertEqual(fields[0]['decision'],'candidate')

    def test_two_reviewed_additions_can_be_confirmed_from_one_document_without_a_guessed_clock(self):
        first = deepcopy(self.slot)
        second = dict(first, id=4, km=3, name='Личный забег 3 км')
        second.pop('time')
        document = deepcopy(self.document)
        document['additions'] = [
            dict(slot=first, evidence='Проверена первая дистанция'),
            dict(slot=second, evidence='Проверена вторая дистанция'),
        ]
        r = self.report()
        r['sources'][1]['fields'].append(dict(make_field(
            'course_addition', second, None, 'Из положения', second['name']),
            decision='candidate', slot_id=second['id']))
        with patch.dict(SOURCE_REGISTRY, regulations={**SOURCE_REGISTRY['regulations'], '37': document}):
            before = {37: deepcopy(self.race)}
            after = deepcopy(before)
            after[37]['slots'].extend([first, second])
            changes = changed_fields(before, after)
            self.assertEqual(additions.confirm(r, self.race, second)[0]['document_edition'], document['sha256'])
            with patch('pilot.autopilot_validation.selected', return_value={'new': {'id': 4, 'km': 3}}):
                self.assertEqual(validate(r, changes, self.baselines)[0], [])
            after[37]['slots'].remove(first)
            with self.assertRaises(ValueError):
                changed_fields(before, after)

    def test_registry_cannot_delete_reuse_or_modify_unrelated_course_ids(self):
        old=dict(version=1,races={'37':[1,2],'70':[1]})
        expected=dict(version=1,races={'37':[1,2,3],'70':[1]})
        changes=[dict(field='course_addition',race_id=37,slot_id=3)]
        additions.verify_registry(old,expected,changes)
        for wrong in [old,dict(version=1,races={'37':[1,3],'70':[1]}),
                      dict(version=1,races={'37':[1,2,3],'70':[1,2]})]:
            with self.assertRaises(ValueError):additions.verify_registry(old,wrong,changes)
        with self.assertRaises(ValueError):additions.verify_registry(old,expected,[])
        for number in [2,4,True]:
            with self.assertRaises(ValueError):additions.register(deepcopy(old),37,number)

    def test_owner_inbox_shows_a_concrete_addition_and_reconfirmation_blocks_a_new_document(self):
        report,q,row=self.selection();files=self.files()
        state,s=daily.prepare(q,None,DAY,files=files,baselines=self.baselines)
        self.assertEqual(len(s['items']),1)
        for text in ['Добавить подтверждённую дистанцию','Дистанции нет в календаре','0.8 км','21:30','1000 ₽','2026-12-31']:
            self.assertIn(text,s['body'])
        self.assertNotIn("'id':",s['body'])
        self.assertEqual(owner.confirm_revision([row],q,report,self.baselines)[0]['id'],row['id'])
        report['sources'][0]['fields'][0]['observed'][0]['url']='https://example.org/replaced.pdf'
        with self.assertRaises(ValueError):owner.confirm_revision([row],q,report,self.baselines)

    def test_addition_is_outside_automatic_categories_even_with_verified_regulation(self):
        from pilot.auto_apply import reason
        self.assertIsNotNone(reason(dict(field='course_addition',old=None,new=self.slot),
                                   day=datetime(2026,12,8,tzinfo=timezone.utc).date(),blocked=set()))
