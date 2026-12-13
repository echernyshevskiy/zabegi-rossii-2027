from copy import deepcopy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.discovery_primary import update
from pilot.race_additions import profiles, prepare, confirm, verify_structure, parse_announcement
from pilot.validate_draft_courses import catalogue


FIXTURES = Path(__file__).parent / 'fixtures/discovery_primary'
NOW = datetime(2026, 12, 9, 23, tzinfo=timezone.utc)


def current():
    # Historical pre-batch catalogue, independent of what has since published.
    previous = profiles()['150']
    return (previous['row'] + '\n', {'ROSA RUN': deepcopy(previous['detail'])},
            dict(version=1, races={'150': []}))


def primary():
    entries = {}
    for rid in ('151', '152', '153'):
        p = profiles()[rid]
        member = dict(id=rid, source='ironstar-index', name=p['primary']['name'], place=p['primary']['place'],
                      date=p['row'].split('|')[1], url=p['url'])
        entries[rid] = dict(status='pending', category='new', start='2027-' + p['row'].split('|')[1], discovery_members=[member])
    return update(dict(entries=entries), load=lambda url: (FIXTURES / (url.rsplit('/', 1)[1] + '.source')).read_bytes(), now=NOW)


class PrimaryRaceAdditionTests(TestCase):
    def setUp(self):
        # Use the profiles available through this historical batch.
        known = {rid: p for rid, p in profiles().items() if int(rid) <= 153}
        self.enterContext(patch('pilot.race_additions.profiles', return_value=known))

    def test_exact_three_reviewed_profiles_prepare_without_mutating_catalogue(self):
        rows, details, registry = current()
        original = deepcopy(details), deepcopy(registry)
        state = primary()
        prepared = prepare(state, rows, details, registry, now=NOW)
        self.assertEqual([r['race_id'] for r in prepared['additions']], [151, 152, 153])
        self.assertEqual(prepared['blocked'], [])
        self.assertEqual((details, registry), original)
        self.assertTrue(all(prepared['details'][r['name']]['state'] == 'unknown' for r in prepared['additions']))
        self.assertTrue(all(prepared['registry']['races'][str(r['race_id'])] == [1] for r in prepared['additions']))
        data = {('base', 'work/race_details.json'): json.dumps(details),
                ('head', 'work/race_details.json'): json.dumps(prepared['details']),
                ('head', 'work/races.txt'): prepared['rows'],
                ('head', 'work/distance_ids.json'): json.dumps(prepared['registry']),
                ('head', 'work/map_locations.json'): '{}'}
        with patch('pilot.race_additions.read', side_effect=lambda ref, path: data[ref, path]):
            additions = verify_structure('base', 'head', catalogue(rows, details), catalogue(prepared['rows'], prepared['details']))
        self.assertEqual(len(additions), 3)
        for addition in additions:
            proof = confirm(addition, lambda url: (FIXTURES / (url.rsplit('/', 1)[1] + '.source')).read_bytes())
            self.assertEqual(proof['facts_sha256'], addition['profile']['facts_sha256'])

    def test_missing_conflicting_stale_or_unavailable_proof_never_prepares_data(self):
        for mode in ('missing', 'conflict', 'stale', 'changed', 'unavailable'):
            state = primary()
            entry = state['entries']['151']
            if mode == 'missing': state['active'].remove('151')
            elif mode == 'conflict': entry['latest']['status'] = 'date_conflict'
            elif mode == 'stale': entry['last_success']['checked_at'] = (NOW - timedelta(hours=7)).isoformat()
            elif mode == 'changed': entry['last_success']['facts']['dates'] = ['2027-06-06'] * 2
            elif mode == 'unavailable': entry['latest'] = dict(status='unavailable')
            result = prepare(state, *current(), now=NOW)
            self.assertEqual(result['additions'], [], mode)
            self.assertTrue(result['blocked'], mode)

    def test_published_profiles_not_added_twice(self):
        first = prepare(primary(), *current(), now=NOW)
        again = prepare(primary(), first['rows'], first['details'], first['registry'], now=NOW)
        self.assertEqual(again['additions'], [])
        collision = first['rows'].replace('|MANSTAR Воронеж|', '|Другой старт|')
        self.assertNotEqual(collision, first['rows'])
        again = prepare(primary(), collision, first['details'], first['registry'], now=NOW)
        self.assertEqual(again['additions'], [])
        self.assertIn('занят', again['blocked'][0]['reason'])

    def test_live_reconfirmation_rejects_changed_page_and_keeps_unknown_registration(self):
        p = profiles()['151']
        content = (FIXTURES / 'manstar-voronezh-2027.source').read_bytes()
        with self.assertRaises(ValueError):
            confirm(dict(race_id=151, profile=p), lambda url: content.replace(b'2027-06-05', b'2027-06-06').replace(b'05.06.2027', b'06.06.2027'))
        fields = parse_announcement(content, dict(dates=['2027-06-05'] * 2, distances=[5]), profile=p)
        self.assertEqual([f['field'] for f in fields], ['date_range', 'distances_km'])
        self.assertTrue(all(f['decision'] == 'unchanged' for f in fields))
        moved = content.replace(b'2027-06-05', b'2027-06-06').replace(b'05.06.2027', b'06.06.2027')
        fields = parse_announcement(moved, dict(dates=['2027-06-05'] * 2, distances=[5]), profile=p)
        self.assertEqual(fields[0]['decision'], 'candidate')

    def test_unreviewed_price_time_course_or_registry_edit_is_rejected(self):
        rows, details, registry = current()
        for mode in ('price', 'time', 'km', 'registry'):
            result = prepare(primary(), rows, details, registry, now=NOW)
            name = result['additions'][0]['name']
            if mode == 'registry': result['registry']['races']['151'] = [2]
            else: result['details'][name]['slots'][0][mode] = 7
            data = {('base', 'work/race_details.json'): json.dumps(details),
                    ('head', 'work/race_details.json'): json.dumps(result['details']),
                    ('head', 'work/races.txt'): result['rows'],
                    ('head', 'work/distance_ids.json'): json.dumps(result['registry']),
                    ('head', 'work/map_locations.json'): '{}'}
            with patch('pilot.race_additions.read', side_effect=lambda ref, path: data[ref, path]):
                with self.assertRaises(ValueError):
                    verify_structure('base', 'head', catalogue(rows, details), catalogue(result['rows'], result['details']))
