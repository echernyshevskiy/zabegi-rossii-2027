from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from pilot.check_sources import Source, make_field
from pilot.course_inventory import update_inventory
from pilot.course_matching import compare
from pilot.course_reconciliation import accepted_measurements, binding_resolution
from pilot.review_queue import update_queue


class CourseReconciliation(TestCase):
    def setUp(self):
        self.race = dict(id=900, dates=['2027-01-07'] * 2,
                         slots=[dict(id=1, km=11.5, name='Short', date='2027-01-07')])
        self.row = dict(code='fixed', name='Short', km=11.5, raw_km=11.5,
                        date='2027-01-07', relay=False, audience='adult', catalog_id=1,
                        variants=[dict(code='fixed', name='Short')])
        self.reference = [dict(deepcopy(self.row), km=12, raw_km=12, catalog_id=1)]
        self.decisions = {'900:km:course-1': dict(outcome='approve', value=11.5, revision='owner-revision')}
        self.source = Source('russiarunning-test', 'Example', 'https://example.org/race',
                             'application/json', None, ('course_inventory',))
        self.field = dict(make_field('course_inventory', [self.row], None, 'inventory'),
                          scope='running_courses', tracked_ids=[1], schema=2)
        self.result = dict(source=self.source.key, race='Example', url=self.source.url,
                           checked_at='2026-12-10T11:00:00Z', fields=[self.field])
        proposed = dict(platform_code='fixed', name=' Short ', km=11.5,
                        date='2027-01-07', relay=False, candidate_ids=[])
        self.item = dict(field='course_binding', category='change', current=None, revision='old',
                         status='pending', race='Example', race_id=900,
                         last_seen='2026-12-10T10:00:00Z', proposed=proposed,
                         observations=[dict(source=self.source.key, url=self.source.url, value=proposed)])

    def covered(self, rows=None, reference=None, decisions=None):
        rows = [self.row] if rows is None else rows
        reference = self.reference if reference is None else reference
        return accepted_measurements(compare(reference, rows), reference, rows, self.race,
                                     self.decisions if decisions is None else decisions)

    def test_merged_explicit_and_derived_lengths_keep_original_history(self):
        for derived in (False, True):
            with self.subTest(derived=derived):
                reference = deepcopy(self.reference)
                row = deepcopy(self.row)
                if derived:
                    reference[0].update(raw_km=None, catalog_id=1)
                    row['raw_km'] = None
                self.assertTrue(self.covered([row], reference))
        self.assertEqual(self.reference[0]['km'], 12)
        self.assertEqual(self.decisions['900:km:course-1']['outcome'], 'approve')

    def test_missing_dismissed_other_value_or_other_id_is_not_approval(self):
        for decisions in ({}, {'900:km:course-2': self.decisions['900:km:course-1']},
                          {'900:km:course-1': dict(outcome='dismiss', value=11.5, revision='r')},
                          {'900:km:course-1': dict(outcome='approve', value=12, revision='r')},
                          {'900:km:course-1': dict(outcome='approve', value=11.5)}):
            with self.subTest(decisions=decisions):
                self.assertFalse(self.covered(decisions=decisions))

    def test_new_drift_or_identity_change_stays_visible(self):
        for key, value in [('km', 11.6), ('raw_km', 12), ('raw_km', None),
                           ('name', 'Another course'), ('date', '2027-01-08'),
                           ('relay', True), ('audience', 'kids'), ('mapping_changed', True),
                           ('catalog_id', 2), ('exclude_from_catalogue', True),
                           ('variants', [dict(code='new', name='Short')])]:
            row = dict(deepcopy(self.row), **{key: value})
            with self.subTest(key=key, value=value):
                self.assertFalse(self.covered([row]))
        self.assertFalse(self.covered([self.row, dict(self.row, code='added')]))
        self.assertFalse(self.covered([]))
        for sid in (None,2):
            old = [dict(self.reference[0], catalog_id=sid)]
            self.assertFalse(self.covered(reference=old))

    def test_inventory_emits_empty_resolution_once_without_resetting_reference(self):
        old = dict(race_id=900, race='Example', url=self.source.url, scope='running_courses',
                   schema=2, reference=self.reference, latest=self.reference,
                   changes=compare(self.reference, [self.row]), first_seen='2026-12-09T10:00:00Z',
                   last_seen='2026-12-10T10:00:00Z')
        previous = dict(version=1, sources={self.source.key: old})
        with patch('pilot.course_inventory.configured_sources', return_value=[self.source]):
            result = deepcopy(self.result)
            state = update_inventory(dict(sources=[result]), {'Example': self.race}, previous, self.decisions)
            entry = state['sources'][self.source.key]
            self.assertEqual(entry['changes'], {})
            self.assertEqual(entry['reference'], self.reference)
            self.assertEqual(entry['catalogue_confirmed_changes'], old['changes'])
            self.assertEqual(result['fields'][-1]['observed'], {})
            repeated = deepcopy(self.result)
            again = update_inventory(dict(sources=[repeated]), {'Example': self.race}, state, self.decisions)
            self.assertEqual(len(repeated['fields']), 1)
            self.assertEqual(again['sources'][self.source.key]['catalogue_confirmed_changes'], old['changes'])
            failed = dict(deepcopy(self.result), error='timeout')
            retained = update_inventory(dict(sources=[failed]), {'Example': self.race}, previous, self.decisions)
            self.assertEqual(retained['sources'][self.source.key]['changes'], old['changes'])

    def test_unapproved_gap_prevents_inventory_history_closure(self):
        self.race['slots'].append(dict(id=2, km=15, name='Missing'))
        old = dict(race_id=900, race='Example', url=self.source.url, schema=2,
                   reference=self.reference, changes=compare(self.reference, [self.row]),
                   first_seen='2026-12-09T10:00:00Z', last_seen='2026-12-10T10:00:00Z')
        result = deepcopy(self.result)
        result['fields'][0]['tracked_ids'] = [1, 2]
        with patch('pilot.course_inventory.configured_sources', return_value=[self.source]):
            state = update_inventory(dict(sources=[result]), {'Example': self.race},
                                     dict(version=1, sources={self.source.key: old}), self.decisions)
        self.assertIn('catalogue_gaps', state['sources'][self.source.key]['changes'])

    def test_fresh_complete_explicit_binding_preserves_old_evidence(self):
        old = deepcopy(self.item)
        resolution = binding_resolution(self.item, self.result, self.race)
        self.assertEqual(resolution['resolved_course_id'], 1)
        self.assertEqual(resolution['resolution_evidence']['course'], self.row)
        self.assertEqual(self.item, old)

    def test_admitted_shirt_ticket_uses_its_native_code_among_equal_lengths(self):
        result = deepcopy(self.result)
        result['source'] = 'russiarunning-commerce-900'
        item = deepcopy(self.item)
        item['observations'][0]['source'] = result['source']
        item['proposed'].update(platform_code='shirt', name='Short + футболка', candidate_ids=[1, 2])
        plain = self.race['slots'][0]
        shirt = dict(plain, id=2, name='Short + футболка',
                     sourceBinding=dict(source='new-race-900', code='shirt', url=result['url']))
        self.race['slots'].append(shirt)
        field = result['fields'][0]
        field['tracked_ids'].append(2)
        row = field['observed'][0]
        row.update(catalog_id=None)
        row['variants'].append(dict(code='shirt', name='Short + футболка'))
        field['observed'].append(dict(row, code='other', variants=[dict(code='other', name='Other')]))
        resolution = binding_resolution(item, result, self.race, explicit_only=True)
        self.assertEqual(resolution['resolved_course_id'], 2)
        self.assertEqual(resolution['resolved_by'], 'admitted-course-code')
        shirt['sourceBinding']['source'] = result['source']  # добавлена вручную
        self.assertEqual(binding_resolution(item, result, self.race, explicit_only=True)['resolved_course_id'], 2)
        shirt['sourceBinding']['source'] = 'new-race-901'
        self.assertIsNone(binding_resolution(item, result, self.race, explicit_only=True))
        shirt['sourceBinding']['source'] = 'new-race-900'

        row['variants'][1]['name'] = 'Short without shirt'
        self.assertIsNone(binding_resolution(item, result, self.race, explicit_only=True))
        row['variants'][1]['name'] = shirt['name']
        shirt['sourceBinding']['url'] = 'https://example.org/other'
        self.assertIsNone(binding_resolution(item, result, self.race, explicit_only=True))

    def test_reviewed_length_closes_only_when_both_sources_confirm_the_same_ticket(self):
        result = deepcopy(self.result)
        row = result['fields'][0]['observed'][0]
        row['raw_km'] = 12
        original = {k: row[k] for k in ('name', 'raw_km', 'date', 'relay', 'audience', 'variants')}
        original['km'] = 12
        rule = dict(url='https://example.org/document.pdf', expected=original, set={'catalog_id': 1, 'km': 11.5})
        row.update(review_url=rule['url'], reviewed_original=original)
        alternate = Source('russiarunning-alternate', 'Example', self.source.url,
                           'application/json', None, ('course_inventory',))
        second = dict(deepcopy(result), source=alternate.key)
        item = deepcopy(self.item)
        item['proposed']['km'] = 12
        item['observations'].append(dict(item['observations'][0], source=alternate.key))
        key = '900:course_binding:fixed'
        previous = dict(version=1, entries={key: item})
        with patch('pilot.review_queue.configured_sources', return_value=[self.source, alternate]), \
                patch('pilot.document_schedule.definitions', return_value=[]), \
                patch('pilot.check_sources.COURSE_REVIEWS', {'900': {'fixed': rule}}):
            after, _ = update_queue(dict(sources=[result, second]), {'Example': self.race}, previous, {})
            self.assertEqual(after['entries'][key]['resolved_course_id'], 1)
            self.assertEqual(after['entries'][key]['resolved_by'], 'reviewed-course-code')
            second['fields'][0]['observed'][0]['reviewed_original'] = {}
            incomplete, _ = update_queue(dict(sources=[result, second]), {'Example': self.race}, previous, {})
            self.assertEqual(incomplete['entries'][key]['status'], 'pending')

    def test_absence_error_stale_or_partial_inventory_does_not_close_binding(self):
        for update in (dict(fields=[]), dict(error='timeout'), dict(url='https://example.org/other'),
                       dict(source='another'), dict(checked_at='2026-12-10T09:00:00Z')):
            with self.subTest(update=update):
                self.assertIsNone(binding_resolution(self.item, dict(self.result, **update), self.race))
        for changes in (dict(observed=[]), dict(scope='activities'), dict(tracked_ids=[]),
                        dict(decision='review')):
            field = dict(deepcopy(self.field), **changes)
            self.assertIsNone(binding_resolution(self.item, dict(self.result, fields=[field]), self.race))
        self.assertIsNone(binding_resolution(self.item, dict(self.result, fields=[self.field, self.field]), self.race))

    def test_binding_requires_exact_source_identity_and_one_catalogue_id(self):
        for key, value in [('code', 'another'), ('name', 'Another'), ('km', 12),
                           ('raw_km', None), ('raw_km', 12), ('date', '2027-01-08'),
                           ('relay', True), ('catalog_id', None), ('catalog_id', 2),
                           ('mapping_changed', True), ('exclude_from_catalogue', True)]:
            row = dict(deepcopy(self.row), **{key: value})
            field = dict(self.field, observed=[row])
            with self.subTest(key=key):
                self.assertIsNone(binding_resolution(self.item, dict(self.result, fields=[field]), self.race))
        duplicate = dict(self.field, observed=[self.row, dict(self.row, code='duplicate')])
        self.assertIsNone(binding_resolution(self.item, dict(self.result, fields=[duplicate]), self.race))

    def test_queue_checks_configured_source_and_preserves_pending_on_failure(self):
        key = '900:course_binding:fixed'
        previous = dict(version=1, entries={key: self.item})
        with patch('pilot.review_queue.configured_sources', return_value=[self.source]), \
                patch('pilot.document_schedule.definitions', return_value=[]):
            queue, fresh = update_queue(dict(sources=[self.result]), {'Example': self.race}, previous, {})
            self.assertEqual(queue['entries'][key]['status'], 'resolved')
            self.assertIn(key, fresh)
            for changes in (dict(race='Other'), dict(url='https://example.org/other'), dict(error='timeout')):
                queue, fresh = update_queue(dict(sources=[dict(self.result, **changes)]),
                                            {'Example': self.race}, previous, {})
                self.assertEqual(queue['entries'][key]['status'], 'pending')
                self.assertNotIn(key, fresh)
        self.assertEqual(previous['entries'][key]['status'], 'pending')
