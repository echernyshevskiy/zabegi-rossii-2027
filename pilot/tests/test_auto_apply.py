from copy import deepcopy
from datetime import date
import gzip
import json
from pathlib import Path
import unittest

from pilot.auto_apply import classify, moscow_day
from pilot.auto_apply_replay import document_verified, explicit_status, normalize, render

ROOT = Path(__file__).resolve().parents[2]


class AutoApplyPolicy(unittest.TestCase):
    def setUp(self):
        self.saved = json.loads((Path(__file__).parent / 'fixtures/auto-apply-policy.json').read_text(encoding='utf-8'))

    def preview(self, change, **kwargs):
        return classify([change], day='2026-12-08', auto_apply=kwargs.pop('auto_apply', 'on'), **kwargs)

    def manual(self, change, contains=None, **kwargs):
        result = self.preview(change, **kwargs)
        self.assertEqual(result['automatic'], [])
        self.assertEqual(len(result['owner']), 1)
        if contains:
            self.assertIn(contains, result['owner'][0]['reason'])

    def set_value(self, change, value):
        change['new'] = value
        for e in change['evidence']:
            e['value'] = value

    def test_each_allowed_category_on_saved_evidence(self):
        for name, change in self.saved.items():
            with self.subTest(name=name):
                result = self.preview(change)
                self.assertEqual(len(result['automatic']), 1)
                self.assertEqual(result['applied'], 0)
                self.assertEqual(result['mode'], 'preview')
        self.assertEqual(self.preview(self.saved['price'])['automatic'][0]['price_until'], '2026-12-31')

    def test_all_explicit_registration_states(self):
        for state in ['open', 'planned', 'soldout', 'closed']:
            c = deepcopy(self.saved['registration'])
            c['old'] = 'unknown'
            self.set_value(c, state)
            c['evidence'][0]['published_close'] = True
            self.assertEqual(len(self.preview(c)['automatic']), 1)

    def test_registration_is_not_a_button_or_slot_count_or_organizer_claim(self):
        for update in [{'explicit': False}, {'role': 'organizer'}, {'value': 'soldout'}]:
            c = deepcopy(self.saved['registration'])
            c['evidence'][0].update(update)
            self.manual(c)
        c = deepcopy(self.saved['registration'])
        self.set_value(c, 'unknown')
        self.manual(c)

    def test_early_closed_needs_published_deadline_and_three_days_is_inclusive(self):
        for start, deadline, expected in [('2026-12-12', False, False), ('2026-12-12', True, True),
                                           ('2026-12-11', False, True), ('2026-12-10', False, True)]:
            c = deepcopy(self.saved['registration'])
            c['start'] = start
            self.set_value(c, 'closed')
            c['evidence'][0]['published_close'] = deadline
            self.assertEqual(bool(self.preview(c)['automatic']), expected)

    def test_all_forbidden_fields(self):
        for field in ['date_range', 'distances_km', 'course_changes', 'name', 'new_event', 'deleted_event',
                      'km', 'ascent_m', 'price_until', 'unexpected']:
            c = deepcopy(self.saved['registration'])
            c['field'] = field
            self.manual(c, 'вне трёх')

    def test_suspicious_changes_and_senior_disagreement(self):
        for name in self.saved:
            c = deepcopy(self.saved[name])
            c['suspicious'] = True
            self.manual(c, 'подозрительной')
            c.pop('suspicious')
            c['evidence'].append(dict(c['evidence'][0], value='conflict'))
            self.manual(c, 'расходятся')

    def test_evidence_must_be_fresh_safe_and_available(self):
        for update in [{'url': 'http://example.org'}, {'url': 'https://user:secret@example.org'},
                       {'checked_at': '2026-12-07T20:00:00Z'}, {'checked_at': '2026-12-08T00:00:00'},
                       {'checked_at': 'bad'}, {'unavailable': True}, {'decision': 'review'}, {'suspicious': True}]:
            c = deepcopy(self.saved['registration'])
            c['evidence'][0].update(update)
            self.manual(c)
        self.assertEqual(moscow_day('2026-12-07T21:00:00Z'), date(2026, 12, 8))

    def test_price_boundary_drop_free_missing_and_more_than_fifty_percent(self):
        for old, new, expected in [(1000, 1500, True), (1000, 1501, False), (1000, 999, False),
                                   (0, 1000, False), (1000, 0, False), (None, 1000, False), (True, 1000, False)]:
            c = deepcopy(self.saved['price'])
            c['old'] = old
            self.set_value(c, new)
            self.assertEqual(bool(self.preview(c)['automatic']), expected)

    def test_price_requires_platform_and_active_tariff_or_known_independence(self):
        c = deepcopy(self.saved['price'])
        for update in [{'valid_from': '2026-12-09'}, {'valid_through': '2026-12-07'},
                       {'valid_through': 'bad'}, {'tariff_verified': False}]:
            bad = deepcopy(c)
            bad['evidence'][1].update(update)
            self.manual(bad)
        c['evidence'] = c['evidence'][:1]
        self.manual(c, 'независимого')
        c['evidence'].append(dict(c['evidence'][0], source='mirror', url='https://mirror.example/price'))
        self.manual(c, 'независимого')
        c['evidence'][0]['independence_group'] = 'operator-one'
        c['evidence'][1]['independence_group'] = 'operator-one'
        self.manual(c)
        c['evidence'][1]['independence_group'] = 'operator-two'
        self.assertEqual(len(self.preview(c)['automatic']), 1)
        c = deepcopy(self.saved['price'])
        c['evidence'].pop(0)
        self.manual(c, 'площадки')

    def test_stable_course_identity_required_for_price_time_and_limit(self):
        for name in ['price', 'start', 'limit']:
            for update in [{'slot_id': None}, {'binding_verified': False}]:
                c = dict(deepcopy(self.saved[name]), **update)
                self.manual(c, 'постоянному')

    def test_nonempty_schedule_never_overwritten_and_document_proof_required(self):
        for name, old in [('start', '2027-05-01 09:00'), ('limit', 90)]:
            c = deepcopy(self.saved[name])
            c['old'] = old
            self.manual(c, 'перезаписывать')
            c['old'] = None
            c['evidence'][0]['document_verified'] = False
            self.manual(c, 'контрольная сумма')

    def test_schedule_platform_conflict_and_service_values(self):
        c = deepcopy(self.saved['start'])
        secondary = dict(c['evidence'][0], role='registration', rank=1, value='2027-05-01 08:00')
        c['evidence'].append(secondary)
        self.manual(c, 'противоречит')
        for value in ['2027-05-01 00:00', '2027-05-01 08:00']:
            secondary.update(value=value, service=True)
            self.assertEqual(len(self.preview(c)['automatic']), 1)
        for value in ['2027-05-01 00:00', '2027-05-02 10:00', '10 часов']:
            bad = deepcopy(self.saved['start'])
            self.set_value(bad, value)
            self.manual(bad)
        for value in [0, -1, 1.5, '2 часа']:
            bad = deepcopy(self.saved['limit'])
            self.set_value(bad, value)
            self.manual(bad)

    def test_switch_is_off_by_default_and_unknown_is_off(self):
        for value in ['off', '', None, 'ON', 'true']:
            self.manual(self.saved['registration'], 'выключен', auto_apply=value)
        self.assertFalse(classify([self.saved['registration']], day='2026-12-08')['automatic'])

    def test_atomic_run_limits_twenty_and_five_including_companion_deadline(self):
        for count, per_race, allowed in [(20, 5, True), (21, 5, False), (5, 5, True), (6, 6, False)]:
            changes = [dict(deepcopy(self.saved['price']), race_id=i // per_race, slot_id=i) for i in range(count)]
            result = classify(changes, day='2026-12-08', auto_apply='on')
            self.assertEqual(len(result['automatic']), count if allowed else 0)
            self.assertEqual(len(result['owner']), 0 if allowed else count)
            if not allowed:
                self.assertIn('Слишком много изменений', result['alerts'][0])

    def test_rollback_veto_until_source_really_publishes_a_different_value(self):
        c = self.saved['price']
        rollback = dict(c, kind='rollback')
        same = dict(c, kind='source_observed')
        self.manual(c, 'откатили', history=[rollback, same])
        different = dict(same, new=1600)
        self.assertTrue(self.preview(c, history=[rollback, different, same])['automatic'])
        self.assertTrue(self.preview(c, history=[dict(rollback, slot_id=99)])['automatic'])

    def test_input_is_never_mutated(self):
        original = deepcopy(self.saved)
        for change in self.saved.values():
            self.preview(change)
        self.assertEqual(self.saved, original)

    def test_unchanged_values_produce_no_proposal(self):
        for c in deepcopy(self.saved).values():
            c['old'] = c['new']
            result = self.preview(c)
            self.assertEqual(result['automatic'] + result['owner'], [])

    def test_disagreeing_price_periods_are_manual(self):
        c = deepcopy(self.saved['price'])
        c['evidence'].append(dict(c['evidence'][1], valid_through='2026-12-30'))
        self.manual(c, 'сроку цены')


class SavedReports(unittest.TestCase):
    def test_discoveries_without_race_name_remain_separate_manual_findings(self):
        report = {'sources': [{'source': 'discovery', 'race': None, 'url': 'https://example.org/calendar',
                              'checked_at': '2026-12-08T01:00:00Z', 'fields': [
            dict(field='race_lead', baseline=None, observed=dict(name=name, date='2027-05-01',
                 link='https://example.org/' + name), decision='observed_only') for name in ['a', 'b']]}]}
        changes, _ = normalize(report, {}, {}, {})
        self.assertEqual({c['race'] for c in changes}, {'a', 'b'})
        self.assertEqual(len(classify(changes, day='2026-12-08', auto_apply='on')['owner']), 2)

    def test_original_saved_responses_registration_schedule_and_atomic_stop(self):
        samples = json.loads(gzip.decompress((Path(__file__).parent /
                            'fixtures/auto-apply-responses.json.gz').read_bytes()))
        results = []
        for sample in samples:
            report = sample['report']
            changes, _ = normalize(report, sample['races'], sample['registry'], sample['documents'])
            day = moscow_day(min(r['checked_at'] for r in report['sources']))
            results.append(classify(changes, day=day, auto_apply='on'))
        self.assertEqual([len(r['automatic']) for r in results], [1, 6, 0])
        self.assertEqual(results[0]['automatic'][0]['new'], 'open')
        self.assertTrue(results[2]['alerts'])
        self.assertTrue(any('Слишком много' in c['reason'] for c in results[2]['owner']))

    def test_a_price_cannot_invent_a_permanent_id_from_kilometres(self):
        sample = json.loads(gzip.decompress((Path(__file__).parent /
                           'fixtures/auto-apply-responses.json.gz').read_bytes()))[0]
        for result in sample['report']['sources']:
            result['fields'] = [f for f in result['fields'] if f['field'] != 'course_inventory']
            for field in result['fields']:
                field.pop('slot_id', None)
                if field['field'] == 'price_rub' and type(field.get('baseline')) is int:
                    field.update(observed=field['baseline'] + 100, decision='candidate')
        changes, _ = normalize(sample['report'], sample['races'], sample['registry'], sample['documents'])
        self.assertTrue(any(c['field'] == 'price_rub' for c in changes))
        self.assertTrue(all(c['slot_id'] is None for c in changes if c['field'] == 'price_rub'))

    def test_replay_is_reproducible_and_real_archives_include_each_day_available(self):
        path = ROOT / 'reviews/autoapply-stage1-2026-12-08'
        bundle = json.loads(gzip.decompress(path.with_suffix('.json.gz').read_bytes()))
        self.assertEqual(len(bundle['runs']), 62)
        self.assertEqual({r['day'] for r in bundle['runs']}, {f'2026-12-{n:02}' for n in range(3, 9)})
        self.assertEqual(render(bundle), path.with_suffix('.md').read_text(encoding='utf-8'))
        for run in bundle['runs']:
            self.assertFalse(classify(run['changes'], day=run['day'], auto_apply='off')['automatic'])

    def test_old_toplist_capacity_without_an_explicit_status_is_not_permission(self):
        result = dict(source='toplist-1')
        field = dict(observed='soldout', course_states=[dict(state='soldout')], evidence='limit count')
        self.assertFalse(explicit_status(result, field))
        self.assertFalse(explicit_status(dict(source='myrace-1'), dict(observed='open', evidence='checkout link')))

    def test_season_name_checksum_and_fresh_document_are_required(self):
        result = dict(source='regulation-schedule-1', document_edition='abc', url='https://example.org/rules',
                      checked_at='2026-12-08T01:00:00Z', extractor_signature='profile')
        doc = dict(url=result['url'], validation='valid', season=2027, sha256='abc', edition='abc',
                   checked_at=result['checked_at'], schedule=dict(document_edition='abc', rule_signature='profile'))
        def verified(d):
            return document_verified(result, {'id': 1}, {}, {'races': {'1': {
                'latest': {'key': d}, 'reference': {'key': {'sha256': 'abc'}}}}})
        self.assertTrue(verified(doc))
        for update in [{'season': 2026}, {'validation': 'identity_unconfirmed'}, {'sha256': 'changed'},
                       {'edition': 'changed'}, {'checked_at': '2026-12-07T01:00:00Z'}, {'schedule': {}}]:
            self.assertFalse(verified(dict(doc, **update)))


if __name__ == '__main__':
    unittest.main()
