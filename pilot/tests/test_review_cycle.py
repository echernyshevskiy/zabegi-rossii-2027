"""Replay the owner command through the real queue, patch and PR validator."""

from copy import deepcopy
import gzip
import json
from pathlib import Path
from unittest import TestCase

from pilot.check_sources import load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_schedule import extract_schedule, profiles, signature
from pilot.review_commands import apply_comment
from pilot.review_queue import update_queue
from pilot.catalog_patch import propose_approved
from pilot.tests.course_baseline import before_approved_facts
from pilot.validate_draft_courses import changed_fields, validate


class ReviewCycleTests(TestCase):
    def test_six_lake_facts_require_owner_and_fresh_evidence_then_resolve(self):
        baseline = before_approved_facts(load_baselines())
        name, race = next((n, r) for n, r in baseline.items() if r['id'] == 86)
        profile = profiles()['86']
        cases = json.loads(gzip.decompress(
            (Path(__file__).parent / 'fixtures/document-schedules.json.gz').read_bytes()))
        document = next(c['text'] for c in cases if c['race_id'] == '86')
        extracted = extract_schedule(document, dict(race, name=name), profile)
        report = dict(sources=[], day='2026-12-08', document_schedules=[dict(
            source='regulation-schedule-86', race=name, url=profile['url'],
            checked_at='2026-12-08T10:00:00Z', fields=extracted['fields'],
            document_edition='a' * 64, extractor_signature=signature(profile))])
        queue, fresh = update_queue(report, baseline, {}, {})
        details = {n: dict(slots=deepcopy(r['slots'])) for n, r in baseline.items()}
        rows = Path('work/races.txt').read_text(encoding='utf-8-sig')
        self.assertEqual(propose_approved(queue, fresh, baseline, rows, deepcopy(details))[1], [])

        decisions, selected = apply_comment(queue, {}, 'принять 86:regulation-schedule-86',
                                            'https://github.com/owner/repo/issues/1#comment')
        self.assertEqual(len(selected), 6)
        self.assertTrue(all(decisions[k]['revision'] == queue['entries'][k]['revision']
                            for k in selected))
        self.assertEqual(apply_comment(queue, decisions, 'принять 86:regulation-schedule-86',
                                      'https://github.com/owner/repo/issues/1#repeat'), (decisions, []))
        approved, fresh = update_queue(report, baseline, queue, decisions)
        before = {86: dict(race, name=name)}
        _, changes, blocked = propose_approved(approved, fresh, baseline, rows, details)
        self.assertEqual(len(changes), 6)
        self.assertEqual(blocked, [])
        after = {86: dict(race, name=name, slots=details[name]['slots'])}
        changes = changed_fields(before, after)
        errors, evidence = validate(report, changes, baseline)
        self.assertEqual(errors, [])
        self.assertEqual(len(evidence), 6)
        self.assertEqual([s['id'] for s in after[86]['slots']], [s['id'] for s in race['slots']])
        self.assertEqual([s.get('legacyKeys') for s in after[86]['slots']],
                         [s.get('legacyKeys') for s in race['slots']])

        # Another edition cannot reuse the decision, even with identical values.
        changed = deepcopy(report)
        changed['document_schedules'][0]['document_edition'] = 'b' * 64
        stale, current = update_queue(changed, baseline, approved, decisions)
        self.assertTrue(all(stale['entries'][k]['status'] == 'pending' for k in selected))
        self.assertEqual(propose_approved(stale, current, baseline, rows, deepcopy(details))[1], [])

        # After the data merge, the same observations no longer propose a patch.
        merged = deepcopy(baseline)
        merged[name]['slots'] = deepcopy(after[86]['slots'])
        failed = deepcopy(report)
        failed['document_schedules'][0].update(error='timeout', fields=[])
        held, current = update_queue(failed, merged, queue, {})
        self.assertFalse(current)
        for key in selected:
            self.assertEqual(held['entries'][key]['status'], 'resolved')
            self.assertEqual(held['entries'][key]['last_seen'], queue['entries'][key]['last_seen'])
        self.assertEqual(propose_approved(held, current, merged, rows, details)[1], [])
        for mismatch in ('km', 'id', 'time'):
            different = deepcopy(merged)
            different[name]['slots'][0][mismatch] = dict(km=999, id=999, time='19:00')[mismatch]
            unchanged, current = update_queue(failed, different, queue, {})
            self.assertEqual(unchanged['entries']['86:slot_start:course-1']['status'], 'pending')
            self.assertFalse(current)
        same = deepcopy(report)
        same['document_schedules'][0]['fields'] = extract_schedule(
            document, dict(merged[name], name=name), profile)['fields']
        resolved, current = update_queue(same, merged, approved, decisions)
        self.assertFalse(any(v['status'] == 'pending' for v in resolved['entries'].values()
                             if v['race_id'] == 86))
        self.assertEqual(propose_approved(resolved, current, merged, rows, details)[1], [])
