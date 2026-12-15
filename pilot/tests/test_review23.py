"""Regressions from the owner's 23 real editorial findings, without network."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import unittest

from pilot.check_sources import (
    SOURCE_REGISTRY, configured_sources, load_baselines, make_field,
    parse_myrace, parse_russiarunning_api, russiarunning_course_starts,
    russiarunning_lineup_change, russiarunning_slots, reviewed_regulations,
)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import service_time_reason, update_queue
from pilot.scope_policy import legacy_scope


class Review23Tests(unittest.TestCase):
    def setUp(self):
        self.baselines = load_baselines()
        self.byid = {r['id']: (n, r) for n, r in self.baselines.items()}
        self.saved = json.loads(gzip.decompress(
            (Path(__file__).parent/'fixtures/duplicate-course-events.json.gz').read_bytes()))

    def api(self, rid, payload):
        event = SOURCE_REGISTRY['platform_events'][str(rid)]
        return parse_russiarunning_api(json.dumps(payload), self.byid[rid][1],
                                      code=event['code'], course_map=event.get('course_map'))

    def test_complete_reviewed_inventory_overrides_false_raw_lineup_counts(self):
        for rid in (89, 123):
            with self.subTest(rid=rid):
                payload = self.saved[str(rid)]
                race = self.byid[rid][1]
                raw = russiarunning_course_starts(russiarunning_slots(payload, race['dates']))
                self.assertTrue(russiarunning_lineup_change(raw, race['slots'], race['distances']))
                fields = self.api(rid, payload)
                self.assertTrue(any(f['field'] == 'distances_km' and f['decision'] == 'unchanged' for f in fields))
                self.assertEqual(next(f for f in fields if f['field'] == 'lineup')['decision'], 'unchanged')

    def test_missing_or_changed_course_cannot_be_hidden_by_inventory_reconciliation(self):
        missing = deepcopy(self.saved['123'])
        missing['races'] = [r for r in missing['races'] if r['code'] != 'karnaval']
        changed = deepcopy(self.saved['123'])
        next(r for r in changed['races'] if r['code'] == 'karnaval')['name'] += ' новое название'
        for payload in (missing, changed):
            fields = self.api(123, payload)
            self.assertFalse(any(f['field'] == 'distances_km' and f['decision'] == 'unchanged' for f in fields))
            self.assertTrue(any(f['decision'] == 'review' and 'Среди слотов отсутствуют' in f['evidence'] for f in fields))

    def test_myrace_header_cannot_override_a_conflicting_explicit_event_date(self):
        race = self.byid[70][1]
        event = SOURCE_REGISTRY['myrace_events']['70']
        sample = ('<div class="event-header"><a class="text-large">18 April 2027</a>'
                  '<div class="heading-huge">Шоколадный трейл</div></div>'
                  '<div class="event-about">Встреча состоится 24 апреля 2027 года.</div>')
        field = parse_myrace(sample, race, event=event)[0]
        self.assertEqual(field['decision'], 'review')
        self.assertEqual(field['header_dates'], ['2027-04-18']*2)
        self.assertEqual(field['description_dates'], [['2027-04-24']*2])
        for text in (sample.replace('18 April', '24 April'), sample.replace('24 апреля', '18 апреля')):
            self.assertNotEqual(parse_myrace(text, race, event=event)[0]['decision'], 'review')
        self.assertEqual(parse_myrace(sample.replace('24 апреля 2027', '24 апреля 2026'), race, event=event)[0]['decision'], 'review')

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_service_time_exclusion_requires_the_exact_verified_document_and_value(self):
        sources = {s.key: s for s in configured_sources(self.baselines)}
        for rid, code, km, old, observed in [
            (16, 'maystormkids800m', 0.8, '2027-04-25 11:30', '2027-04-25 09:00'),
            (42, 'trailkids', 0.8, '2027-07-11 12:00', '2027-07-11 09:30'),
        ]:
            lower = dict(make_field('slot_start', observed, old, code+': raceDate='+observed, 'Детский забег'),
                         slot_code=code, slot_id=3, slot_km=km)
            self.assertTrue(service_time_reason(lower, 'russiarunning-'+str(rid), rid, {rid}))
            self.assertIsNone(service_time_reason(lower, 'russiarunning-'+str(rid), rid, set()))
            self.assertIsNone(service_time_reason(dict(lower, observed=observed[:-2]+'01'),
                                                 'russiarunning-'+str(rid), rid, {rid}))
            doc = reviewed_regulations()[str(rid)]
            name = self.byid[rid][0]
            def result(key, fields):
                return dict(source=key, race=name, url=sources[key].url,
                            checked_at='2026-12-08T18:00:00Z', fields=fields)
            platform = result('russiarunning-'+str(rid), [lower])
            before, _ = update_queue(dict(sources=[platform]), self.baselines, {}, {})
            key = f'{rid}:slot_start:course-3'
            self.assertEqual(before['entries'][key]['status'], 'pending')
            revision = make_field('regulation_revision', doc['sha256'], doc['sha256'], 'SHA-256 положения')
            upper = dict(make_field('slot_start', old, old, 'Программа положения 2027', '0.8 км'),
                         slot_code=code, slot_id=3, slot_km=km)
            regulation = result('regulation-'+str(rid), [revision, upper])
            after, _ = update_queue(dict(sources=[platform, regulation]), self.baselines, before, {})
            self.assertEqual(after['entries'][key]['status'], 'resolved')
            changed = result('regulation-'+str(rid), [dict(revision, observed='a'*64, decision='candidate')])
            after, _ = update_queue(dict(sources=[platform, changed]), self.baselines, before, {})
            self.assertEqual(after['entries'][key]['status'], 'pending')

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_four_original_questions_resolve_on_saved_fresh_observations_without_owner_decisions(self):
        fixture = json.loads(gzip.decompress(
            (Path(__file__).parent/'fixtures/review23-replay.json.gz').read_bytes()))
        before = deepcopy(fixture['before'])
        state, fresh = update_queue(fixture['report'], self.baselines, before, {})
        self.assertEqual(before, fixture['before'])
        for key, expected in fixture['expected'].items():
            from pilot.course_identity import canonical_key
            key=canonical_key(key,self.baselines)
            self.assertIn(key, fresh)
            self.assertEqual(state['entries'][key]['status'], expected)
            self.assertEqual(state['entries'][key]['decision_note'], '')


if __name__ == '__main__':
    unittest.main()
