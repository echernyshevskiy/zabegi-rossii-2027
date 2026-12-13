from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.discovery_primary import fingerprint
from pilot.race_additions import profiles, confirm, verify_structure, prepare, parse_announcement
from pilot.reviewed_additions import inspect, observed
from pilot.validate_draft_courses import catalogue


FIXTURES = Path(__file__).parent / 'fixtures/reviewed_additions'
PAIRS = [('154', '0'), ('155', '2'), ('156', '4'), ('157', '6'), ('158', '7')]
NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def sample(rid, filename):
    profile = deepcopy(profiles()[rid])
    raw = (FIXTURES / (filename + '.source')).read_bytes()
    facts, proof, _ = inspect(raw, profile)
    profile['facts_sha256'], profile['review_sha256'] = fingerprint(facts), fingerprint(proof)
    for document in profile['documents']:
        document['sha256'] = hashlib.sha256(b'reviewed document').hexdigest()
    return profile, raw


class ReviewedAdditionTests(TestCase):
    def setUp(self):
        # Use the profiles available through this historical batch.
        known = {rid: p for rid, p in profiles().items() if int(rid) <= 158}
        self.enterContext(patch('pilot.race_additions.profiles', return_value=known))

    def test_five_reviewed_cards_and_regulations_require_fresh_proof(self):
        for rid, filename in PAIRS:
            with self.subTest(rid=rid):
                profile, raw = sample(rid, filename)
                proof = confirm(dict(race_id=int(rid), profile=profile),
                                lambda url: raw if url == profile['url'] else b'reviewed document')
                self.assertEqual(proof['state'], profile['detail']['state'])
                if profile['documents']:
                    with self.assertRaisesRegex(ValueError, 'regulation changed'):
                        confirm(dict(race_id=int(rid), profile=profile), lambda url: raw if url == profile['url'] else b'changed document')

    def test_changed_date_course_programme_and_extra_ticket_need_new_review(self):
        profile, raw = sample('155', '2')
        for change in ('date', 'distance', 'name', 'programme', 'extra', 'virtual'):
            payload = json.loads(raw)
            if change == 'date': payload['beginDate'] = '2027-01-08T10:00:00'
            elif change == 'distance': payload['races'][0]['distance'] = 2
            elif change == 'name': payload['races'][0]['name'] = 'Другой билет'
            elif change == 'programme': payload['programHtml'] += ' Перенос старта'
            elif change == 'extra': payload['races'].append(dict(payload['races'][0], code='new-ticket'))
            else: payload['races'][0]['isVirtualRace'] = True
            with self.subTest(change=change), self.assertRaises(ValueError):
                observed(json.dumps(payload).encode(), profile, now=NOW)

    def test_registration_changes_are_observed_but_block_old_addition(self):
        profile, raw = sample('155', '2')
        payload = json.loads(raw)
        for row in payload['races']: row['disableRegistration'] = True
        changed = json.dumps(payload).encode()
        self.assertEqual(observed(changed, profile, now=NOW)[1], 'closed')
        with self.assertRaisesRegex(ValueError, 'registration differs'):
            confirm(dict(race_id=155, profile=profile), lambda url: changed)
        facts, state = observed(raw, profile, now=datetime(2027, 1, 8, tzinfo=timezone.utc))
        self.assertEqual(state, 'closed')

    def test_online_service_and_time_format_are_not_false_kilometres(self):
        for rid, _ in PAIRS:
            p = profiles()[rid]
            names = ' '.join(s['name'] for s in p['detail']['slots'])
            self.assertNotIn('Online', names)
            self.assertNotIn('Передача', names)
            if rid in ('154', '156'):
                self.assertNotIn(6, [s['km'] for s in p['detail']['slots']])
                self.assertIn('шестичасовой', p['row'])
            self.assertTrue(all(s.get('audience') != 'kids' for s in p['detail']['slots']))

    def test_exact_data_batch_keeps_old_ids_and_rejects_unreviewed_changes(self):
        previous = {rid: profiles()[rid] for rid in ('150','151','152','153')}
        rows = '\n'.join(p['row'] for p in previous.values()) + '\n'
        details = {p['row'].split('|')[8]: deepcopy(p['detail']) for p in previous.values()}
        registry = dict(version=1, races={rid: p.get('distance_ids', []) for rid,p in previous.items()})
        entries = {}
        for rid, filename in PAIRS:
            p = profiles()[rid]
            # Core proofs select exact trusted editorial profiles; live confirm
            # separately rechecks full reviewed content and regulations.
            proof = dict(status='confirmed_core', url=p['url'], checked_at=NOW.isoformat(),
                         candidate_signature='reviewed', facts_sha256=p['facts_sha256'])
            # Reproduce the verified core facts from the fixture (prose omitted).
            _, raw = sample(rid, filename)
            facts, _, _ = inspect(raw, p)
            self.assertEqual(fingerprint(facts), p['facts_sha256'])
            proof['facts'] = facts
            entries[rid] = dict(last_success=proof, latest=proof)
        state = dict(active=list(entries), entries=entries)
        result = prepare(state, rows, details, registry, now=NOW)
        self.assertEqual([a['race_id'] for a in result['additions']], list(range(154, 159)))
        data = {('base','work/race_details.json'): json.dumps(details),
                ('head','work/race_details.json'): json.dumps(result['details']),
                ('head','work/races.txt'): result['rows'],
                ('head','work/distance_ids.json'): json.dumps(result['registry']),
                ('head','work/map_locations.json'): '{}'}
        before, after = catalogue(rows, details), catalogue(result['rows'], result['details'])
        with patch('pilot.race_additions.read', side_effect=lambda ref,path: data[ref,path]):
            self.assertEqual(len(verify_structure('base','head',before,after)), 5)
            changed = deepcopy(result['details']);changed[profiles()['155']['row'].split('|')[8]]['slots'][0]['price'] = 1
            data['head','work/race_details.json'] = json.dumps(changed)
            with self.assertRaises(ValueError): verify_structure('base','head',before,after)

    def test_source_monitor_compares_registration_and_reviewed_courses(self):
        for rid, filename in PAIRS:
            profile, raw = sample(rid, filename)
            baseline = dict(dates=['2027-'+profile['row'].split('|')[1]]*2,
                            distances=sorted(s['km'] for s in profile['detail']['slots']), state=profile['detail']['state'])
            fields = parse_announcement(raw, baseline, profile=profile)
            self.assertIn('registration', [f['field'] for f in fields])
