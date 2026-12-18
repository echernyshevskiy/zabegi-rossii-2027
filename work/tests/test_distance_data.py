import copy
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import run

from work.distance_data import validate_distances, race_catalog, previous_registry
from pilot.catalog_patch import apply_field

ROOT = Path(__file__).resolve().parents[2]


class DistanceChecks(unittest.TestCase):
    def setUp(self):
        self.records = [{'id': 1, 'name': 'Старт', 'detail': {'slots': [
            {'id': 1, 'km': 10, 'legacyKeys': [[10, '']]},
            {'id': 2, 'km': 1, 'audience': 'kids', 'name': 'Дети', 'legacyKeys': [[1, 'Дети']]}
        ]}}]
        self.registry = {'version': 1, 'races': {'1': [1, 2]}}

    def test_every_course_including_children_has_catalog_id_and_name(self):
        validate_distances(self.records, self.registry)
        self.assertEqual(race_catalog(self.records), {'version': 1, 'races': [
            {'id': 1, 'name': 'Старт', 'distances': [{'id': 1, 'name': '10 км'}, {'id': 2, 'name': 'Дети'}]}
        ]})

    def test_length_name_and_order_change_keep_ids_valid(self):
        slots = self.records[0]['detail']['slots']
        slots[0].update(km=10.6, name='Новое название')
        slots.reverse()
        validate_distances(self.records, self.registry, self.registry)

    def test_missing_invalid_and_duplicate_ids_fail(self):
        for value in [None, True, '1', 0, -1, 2, 2**53]:
            with self.subTest(value=value):
                records = copy.deepcopy(self.records)
                records[0]['detail']['slots'][0]['id'] = value
                with self.assertRaises(ValueError):
                    validate_distances(records, self.registry)

    def test_duplicate_ids_are_allowed_in_different_races(self):
        self.records.append({'id': 2, 'name': 'Второй', 'detail': {'slots': [
            {'id': 1, 'km': 5, 'legacyKeys': [[5, '']]}
        ]}})
        self.registry['races']['2'] = [1]
        validate_distances(self.records, self.registry)

    def test_silent_deletion_and_unregistered_addition_fail(self):
        self.records[0]['detail']['slots'].pop()
        with self.assertRaisesRegex(ValueError, 'disappeared'):
            validate_distances(self.records, self.registry)
        with self.assertRaisesRegex(ValueError, 'previous published'):
            validate_distances(self.records, {'version': 1, 'races': {'1': [1]}}, self.registry)

    def test_explicit_replacement_or_cancellation_retains_old_id(self):
        old = self.records[0]['detail']['slots'].pop()
        for replacement in [1, None]:
            old.update(replacedBy=replacement, reason='Замена или отмена организатором')
            self.records[0]['detail']['retiredSlots'] = [old]
            validate_distances(self.records, self.registry, self.registry)
        old['replacedBy'] = 99
        with self.assertRaisesRegex(ValueError, 'retirement'):
            validate_distances(self.records, self.registry)

    def test_missing_or_ambiguous_migration_alias_fails(self):
        slots = self.records[0]['detail']['slots']
        slots[0]['legacyKeys'] = []
        with self.assertRaisesRegex(ValueError, 'legacyKeys'):
            validate_distances(self.records, self.registry)
        slots[0]['legacyKeys'] = [[1, 'Дети']]
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            validate_distances(self.records, self.registry)

    def test_previous_publication_ref_must_resolve(self):
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            previous_registry(ROOT / 'work', 'missing-stage2-ref-123456')

    def test_previous_registry_is_read_from_commit_even_when_current_file_was_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'work'
            work.mkdir()
            path = work / 'distance_ids.json'
            path.write_text(json.dumps(self.registry), encoding='utf-8')
            for command in [['git', 'init'], ['git', 'add', 'work/distance_ids.json'],
                            ['git', '-c', 'user.name=Tests', '-c', 'user.email=tests@example.invalid', 'commit', '-m', 'Baseline']]:
                result = run(command, cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            path.write_text('{"version":1,"races":{"1":[1]}}', encoding='utf-8')
            previous = previous_registry(work, 'HEAD')
            self.assertEqual(previous, self.registry)
            self.records[0]['detail']['slots'].pop()
            with self.assertRaisesRegex(ValueError, 'previous published'):
                validate_distances(self.records, json.loads(path.read_text(encoding='utf-8')), previous)

    def test_automatic_distance_list_patch_cannot_remove_permanent_ids(self):
        columns = ['1', '04-10', '', '', '', '', '', '', '', '', '', '']
        detail = copy.deepcopy(self.records[0]['detail'])
        original = copy.deepcopy(detail)
        item = {'field': 'distances_km', 'current': [10], 'proposed': [5, 10], 'proposal_evidence': {}}
        self.assertFalse(apply_field(item, columns, detail, {'dates': ['2027-04-10'] * 2}))
        self.assertEqual(detail, original)
        self.assertEqual(columns[11], '')

    def test_build_writes_catalog_next_to_arbitrary_html_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'nested' / 'calendar.html'
            result = run(['python', 'work/build_report.py', '--output', str(output)], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(output.with_name('races.json').read_text(encoding='utf-8'))
            self.assertEqual(catalog['version'], 1)
            registry = json.loads((ROOT / 'work/distance_ids.json').read_text(encoding='utf-8'))
            self.assertEqual(len(catalog['races']), len(registry['races']))
            details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8'))
            active_registry = {}
            for race in catalog['races']:
                retired = {slot['id'] for slot in details.get(race['name'], {}).get('retiredSlots', [])}
                active_registry[str(race['id'])] = [number for number in registry['races'][str(race['id'])]
                                                   if number not in retired]
            self.assertEqual({str(r['id']): [s['id'] for s in r['distances']] for r in catalog['races']}, active_registry)
            facets = json.loads(output.with_name('race-facets.json').read_text(encoding='utf-8'))
            self.assertEqual(facets['version'], 1)
            self.assertEqual(set(facets['races']), {str(r['id']) for r in catalog['races']})
            for month, region, kind in facets['races'].values():
                self.assertIn(month, range(1, 13))
                self.assertTrue(region)
                self.assertIn(kind, 'ACMTU')
            self.assertIn('ShortlistStorage', output.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
