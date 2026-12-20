from copy import deepcopy
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup

from pilot.check_sources import (
    SOURCE_REGISTRY, configured_sources, load_baselines, parse_reviewed_regulation,
    parse_russiarunning_api, reviewed_regulations, russiarunning_slots, russiarunning_start_times,
    source_checks, invalidate_superseded_documents,
    myrace_inventory,
)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.field_freshness import update_freshness
from pilot.course_matching import catalogue_gaps
from pilot.review_queue import service_time_reason, update_queue


class DuplicateCourseBindings(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()
        cls.races = {r['id']: dict(r, name=n) for n, r in cls.baselines.items()}
        fixtures = Path(__file__).parent / 'fixtures'
        cls.cases = json.loads(gzip.decompress((fixtures / 'duplicate-course-events.json.gz').read_bytes()))
        cls.pdf = gzip.decompress((fixtures / 'petersburg-regulation.pdf.gz').read_bytes())

    def without_registered_hour(self):
        # Isolate the general shared-hour rule from race 56's own registered service hour.
        hours = {rid: rule for rid, rule in SOURCE_REGISTRY['service_times'].items() if rid != '56'}
        replaced = patch.dict(SOURCE_REGISTRY, service_times=hours)
        replaced.start()
        self.addCleanup(replaced.stop)

    def fields(self, rid=56, payload=None):
        event = SOURCE_REGISTRY['platform_events'][str(rid)]
        return parse_russiarunning_api(json.dumps(payload or self.cases[str(rid)]), self.races[rid],
            code=event['code'], course_map=event.get('course_map'),
            now=datetime(2026, 12, 8, tzinfo=timezone.utc))

    def report(self, fields, document=None):
        definitions = {s.key: s for s in configured_sources(self.baselines)}
        def result(key, values):
            s = definitions[key]
            return dict(source=key, race=s.race, url=s.url, fields=values,
                        checked_at='2026-12-08T10:00:00Z')
        sources = [result('russiarunning-56', fields)]
        if document is not None:
            sources.append(result('regulation-56', document))
        return dict(sources=sources)

    def test_saved_petersburg_maps_mass_and_elite_to_their_permanent_ids(self):
        starts = {f['slot_code']: f for f in self.fields() if f['field'] == 'slot_start'}
        self.assertEqual((starts['42km']['slot_id'], starts['42km']['baseline']),
                         (4, '2027-09-05 09:00'))
        self.assertEqual((starts['42_elite']['slot_id'], starts['42_elite']['baseline']),
                         (5, '2027-09-05 08:40'))
        self.assertEqual(starts['42km']['shared_start_ids'], [4, 5])
        # No evidence assigns the championship option to either cluster.
        unknown = next(f for f in self.fields() if f.get('slot_code') == 'champ42')
        self.assertEqual(unknown['field'], 'course_binding')
        self.assertIsNone(unknown['baseline'])
        # The Perm marathon has no day/time in the catalogue yet; its explicit
        # ID is still valid on the second day of the event.
        perm = next(f for f in self.fields(128) if f.get('slot_code') == '42km')
        self.assertEqual((perm['field'], perm['slot_id'], perm['baseline']), ('slot_start', 6, None))

    def test_verified_pdf_prevents_time_questions_and_false_platform_confirmations(self):
        document = parse_reviewed_regulation(self.pdf, self.races[56], document=reviewed_regulations()['56'])
        self.assertEqual(document[0]['decision'], 'unchanged')
        report = self.report(self.fields(), document)
        queue, _ = update_queue(report, self.baselines, {}, {})
        self.assertFalse(any(v['status'] == 'pending' and v['field'] == 'slot_start'
                             for v in queue['entries'].values()))
        fresh = update_freshness(report, self.baselines, {}, queue['document_revisions'])
        self.assertFalse(any(v['field'] == 'slot_start' and v['source'] == 'russiarunning-56'
                             and v.get('slot_id') in (4, 5) for v in fresh['fields'].values()))
        confirmed = [v for v in fresh['fields'].values() if v['source'] == 'regulation-56'
                     and v['field'] == 'slot_start' and v['last_confirmed']]
        self.assertEqual({v['slot_id'] for v in confirmed}, {4, 5})

    def test_shared_time_rule_also_covers_only_one_length_group(self):
        self.without_registered_hour()
        payload = deepcopy(self.cases['56'])
        next(r for r in payload['races'] if r['code'] == '5km')['raceDate'] = '2027-09-05T13:00:00'
        next(r for r in payload['races'] if r['code'] == 'champ42')['raceDate'] = '2027-09-05T09:30:00'
        fields = self.fields(payload=payload)
        group = [f for f in fields if f.get('slot_id') in (4, 5)]
        self.assertEqual(len(group), 2)
        for field in group:
            self.assertTrue(service_time_reason(field, 'russiarunning-56', 56, {56}))
            self.assertIsNone(service_time_reason(field, 'russiarunning-56', 56, set()))
        changed = deepcopy(payload)
        next(r for r in changed['races'] if r['code'] == '42_elite')['raceDate'] = '2027-09-05T08:41:00'
        self.assertFalse(any(f.get('shared_start_ids') for f in self.fields(payload=changed)))

    def test_changed_document_does_not_suppress_a_platform_disagreement(self):
        self.without_registered_hour()
        document = parse_reviewed_regulation(b'changed edition', self.races[56], document=reviewed_regulations()['56'])
        report = self.report(self.fields(), document)
        queue, _ = update_queue(report, self.baselines, {}, {})
        self.assertEqual(queue['entries']['56:slot_start:course-4']['status'], 'pending')
        self.assertEqual(queue['entries']['56:slot_start:course-5']['status'], 'pending')

    def test_changed_document_link_does_not_reuse_the_old_pdf(self):
        self.without_registered_hour()
        document = parse_reviewed_regulation(self.pdf, self.races[56], document=reviewed_regulations()['56'])
        payload = deepcopy(self.cases['56'])
        payload['termsFileCode'] = '00000000-0000-0000-0000-000000000001'
        report = self.report(self.fields(payload=payload), document)
        invalidate_superseded_documents(report['sources'], self.baselines, configured_sources(self.baselines))
        queue, _ = update_queue(report, self.baselines, {}, {})
        self.assertEqual(queue['entries']['56:slot_start:course-4']['status'], 'pending')

    def test_binding_question_replaces_the_old_guessed_time_without_refreshing_it(self):
        self.without_registered_hour()
        first = self.report(self.fields())
        old, _ = update_queue(first, self.baselines, {}, {})
        payload = self.cases['56']
        from unittest.mock import patch
        with patch('pilot.course_identity.bindings',return_value={}),patch('pilot.check_sources.COURSE_REVIEWS',{}):
            fields = parse_russiarunning_api(json.dumps(payload), self.races[56], code=payload['code'])
        report = self.report(fields)
        after, fresh = update_queue(report, self.baselines, old, {})
        for code,sid in [('42km',4),('42_elite',5)]:
            key = f'56:slot_start:course-{sid}'
            self.assertEqual(after['entries'][key]['status'], 'resolved')
            self.assertEqual(after['entries'][key]['resolved_by'], f'56:course_binding:{code}')
            self.assertNotIn(key, fresh)
        source = next(s for s in configured_sources(self.baselines) if s.key == 'russiarunning-56')
        self.assertEqual(source_checks(source, report['sources'][0])['slot_start'], 'review')

    def test_repeated_length_requires_a_binding_even_with_distinct_days_or_disciplines(self):
        for other in (dict(date='2027-05-02'), dict(name='Эстафета', disciplineCode='run-relay')):
            race = dict(dates=['2027-05-01', '2027-05-02'], slots=[
                dict(id=1, km=5, date='2027-05-01', time='09:00'),
                dict(id=2, km=5, time='10:00', **other)])
            row = dict(code='unmapped', name='5 km', distance=5, disciplineCode='run', raceDate='2027-05-01T09:00:00')
            fields = russiarunning_start_times(russiarunning_slots(dict(races=[row]), race['dates']), race)
            self.assertEqual([f['field'] for f in fields], ['course_binding'])
            self.assertIsNone(fields[0]['baseline'])
            record = dict(code='unmapped', name='5 km', km=5, date='2027-05-01',
                          relay=False, audience='adult', variants=[dict(code='unmapped', name='5 km')])
            gaps = catalogue_gaps([record], race, 'running_courses', [1, 2])
            self.assertEqual(len(gaps['unlisted_courses']), 1)
            self.assertEqual(len(gaps['not_found_in_source']), 2)

    def test_changed_name_length_id_and_day_fail_closed(self):
        event = SOURCE_REGISTRY['platform_events']['56']
        mapping = deepcopy(event['course_map'])
        original = deepcopy(self.cases['56'])
        for key, value in [('name', 'Another marathon'), ('distance', 43)]:
            payload = deepcopy(original)
            next(r for r in payload['races'] if r['code'] == '42km')[key] = value
            with self.assertRaises(ValueError):
                russiarunning_slots(payload, self.races[56]['dates'], mapping)
        for sid, day in [(999, '2027-09-05'), (4, '2027-09-06')]:
            mapping = deepcopy(event['course_map'])
            mapping['42km']['id'] = sid
            baseline = deepcopy(self.races[56])
            if sid == 4:
                next(s for s in baseline['slots'] if s['id'] == 4)['date'] = day
            fields = russiarunning_start_times(russiarunning_slots(original, baseline['dates'], mapping), baseline)
            field = next(f for f in fields if f.get('slot_code') == '42km')
            self.assertEqual(field['field'], 'course_binding')

    def test_conflicting_purchase_variants_for_one_id_are_not_confirmations(self):
        payload = deepcopy(self.cases['56'])
        row = deepcopy(next(r for r in payload['races'] if r['code'] == '42km'))
        row.update(code='shirt', name='42,2 км с футболкой', raceDate='2027-09-05T09:05:00')
        payload['races'].append(row)
        mapping = deepcopy(SOURCE_REGISTRY['platform_events']['56']['course_map'])
        mapping['shirt'] = dict(id=4, name=row['name'], reported_km=42.2)
        fields = russiarunning_start_times(russiarunning_slots(payload, self.races[56]['dates'], mapping), self.races[56])
        self.assertEqual({f['decision'] for f in fields if f.get('slot_id') == 4}, {'review'})

    def test_changing_the_bound_id_invalidates_an_approval_even_when_values_match(self):
        self.without_registered_hour()
        baselines = deepcopy(self.baselines)
        name = self.races[56]['name']
        race = baselines[name]
        next(s for s in race['slots'] if s['id'] == 5)['time'] = '09:00'
        event = SOURCE_REGISTRY['platform_events']['56']
        mapping = deepcopy(event['course_map'])
        def report():
            fields = parse_russiarunning_api(json.dumps(self.cases['56']), race,
                code=event['code'], course_map=mapping)
            return self.report(fields)
        first, _ = update_queue(report(), baselines, {}, {})
        key = '56:slot_start:course-4'
        decisions = {key: dict(revision=first['entries'][key]['revision'], outcome='approve')}
        approved, _ = update_queue(report(), baselines, first, decisions)
        self.assertEqual(approved['entries'][key]['status'], 'approved')
        mapping['42km']['id'] = 5
        again, _ = update_queue(report(), baselines, approved, decisions)
        self.assertEqual(again['entries'][key]['status'], 'pending')
        self.assertNotEqual(again['entries'][key]['revision'], first['entries'][key]['revision'])

    def test_saved_responses_cover_all_fourteen_connected_duplicate_events(self):
        expected = {str(rid) for rid, r in self.races.items()
                    if len(r['slots']) != len({s['km'] for s in r['slots']})
                    and str(rid) in SOURCE_REGISTRY['platform_events']}
        self.assertEqual(set(self.cases), expected)
        for rid in expected:
            race = self.races[int(rid)]
            for field in self.fields(int(rid)):
                if field['field'] == 'slot_start' and sum(s['km'] == field.get('slot_km') for s in race['slots']) > 1:
                    with self.subTest(rid=rid, code=field['slot_code']):
                        sid = SOURCE_REGISTRY['platform_events'][rid]['course_map'][field['slot_code']]['id']
                        self.assertEqual(field['slot_id'], sid)
                        slot = next(s for s in race['slots'] if s['id'] == sid)
                        self.assertEqual(field['baseline'],
                            f"{slot.get('date', race['dates'][0])} {slot['time']}" if slot.get('time') else None)

    def test_myrace_does_not_guess_a_repeated_length_from_an_exact_label(self):
        page = BeautifulSoup('<div class="event-details__title">Activities</div><div class="block-text">'
            '<div class="event-details-amount"><div>5 км Night</div><div>800 руб</div></div></div>', 'html.parser')
        race = dict(slots=[dict(id=1, km=5, name='5 км Day'), dict(id=2, km=5, name='5 км Night')])
        field = myrace_inventory(page, race, {})
        self.assertIsNone(field['observed'][0]['catalog_id'])

    def test_authorised_poma_dismissal_survives_and_a_new_value_reopens_it(self):
        definitions = {s.key: s for s in configured_sources(self.baselines)}
        source = definitions['russiarunning-poma']
        decisions = json.loads(Path('pilot/review_decisions.json').read_text(encoding='utf-8'))
        payload = deepcopy(self.cases['120'])
        def report():
            return dict(sources=[dict(source=source.key, race=source.race, url=source.url,
                checked_at='2026-12-08T10:00:00Z', fields=self.fields(120, payload))])
        queue, _ = update_queue(report(), self.baselines, {}, decisions)
        key = '120:slot_start:course-3'
        # Отклонённое владельцем 10:00 теперь занесено в service_times и вопроса не создаёт.
        self.assertNotIn(key, queue['entries'])
        next(r for r in payload['races'] if r['code'].startswith('2571f733'))['raceDate'] = '2027-07-18T10:05:00'
        changed, _ = update_queue(report(), self.baselines, queue, decisions)
        self.assertEqual(changed['entries'][key]['status'], 'pending')
        self.assertEqual(changed['entries'][key]['observations'][0]['slot_id'], 3)
