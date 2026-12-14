import json
import unittest
from copy import deepcopy

from pilot.scope_policy import RESOLVED_BY, entry_out_of_scope, field_out_of_scope, legacy_scope


BASELINES = {'Example': {'id': 16, 'slots': [{'id': 1, 'km': 5}, {'id': 3, 'km': 0.8, 'audience': 'kids'}]}}


def item(field, *slot_ids):
    return dict(field=field, race_id=16, revision='r1', current=None, proposed=None, category='change',
                last_seen='2026-12-13T09:00:00+00:00',
                observations=[dict(slot_id=sid, decision='candidate', rank=1, checked_at='2026-12-13T09:00:00+00:00')
                              for sid in slot_ids])


class ScopePolicyTests(unittest.TestCase):
    def test_document_and_price_ladder_questions_are_retired(self):
        for field in ('regulation_link', 'regulation_revision', 'regulation_changes', 'price_until', 'tariff_schedule'):
            self.assertTrue(entry_out_of_scope(item(field, 1), BASELINES), field)
            self.assertTrue(field_out_of_scope(field), field)

    def test_kids_courses_are_not_checked_but_adult_and_event_fields_are(self):
        self.assertTrue(entry_out_of_scope(item('price_rub', 3), BASELINES))
        self.assertTrue(entry_out_of_scope(item('slot_start', 3), BASELINES))
        self.assertFalse(entry_out_of_scope(item('slot_start', 1), BASELINES))
        self.assertFalse(entry_out_of_scope(item('slot_start', 1, 3), BASELINES))
        self.assertFalse(entry_out_of_scope(item('registration'), BASELINES))
        self.assertFalse(entry_out_of_scope(item('date_range'), BASELINES))
        self.assertTrue(field_out_of_scope('time_limit_min', {'audience': 'kids'}))
        self.assertFalse(field_out_of_scope('time_limit_min', {'audience': 'adult'}))

    def test_legacy_scope_restores_the_full_check(self):
        with legacy_scope():
            self.assertFalse(entry_out_of_scope(item('regulation_changes', 1), BASELINES))
            self.assertFalse(entry_out_of_scope(item('price_rub', 3), BASELINES))

    def test_pending_retired_questions_are_closed_once(self):
        from unittest.mock import patch
        from pilot import review_queue
        previous = {'version': 1, 'entries': {
            'doc': dict(item('regulation_changes'), status='pending', race='Example'),
            'kids': dict(item('price_rub', 3), status='pending', race='Example'),
            'adult': dict(item('price_rub', 1), status='pending', race='Example'),
            'decided': dict(item('regulation_link'), status='pending', race='Example'),
        }}
        with patch.object(review_queue, 'configured_sources', return_value=[]), \
                patch.object(review_queue, 'review_entries', return_value={}), \
                patch.object(review_queue, 'document_revisions', return_value={}), \
                patch('pilot.document_schedule.definitions', return_value=[]), \
                patch('pilot.document_schedule.observations', return_value=[]), \
                patch('pilot.document_facts.definitions', return_value=[]):
            queue, _ = review_queue.update_queue({'sources': [], 'day': '2026-12-14'}, BASELINES,
                                                 deepcopy(previous), {'decided': {'outcome': 'dismiss', 'revision': 'old'}})
        entries = queue['entries']
        self.assertEqual(entries['doc']['resolved_by'], RESOLVED_BY)
        self.assertEqual(entries['kids']['resolved_by'], RESOLVED_BY)
        self.assertEqual(entries['adult']['status'], 'pending')
        self.assertNotEqual(entries['decided'].get('resolved_by'), RESOLVED_BY)


class RegistrationLinkTests(unittest.TestCase):
    def test_open_registration_no_longer_needs_a_checkout_link(self):
        from pilot.catalog_patch import apply_field
        detail = {'state': 'planned', 'slots': []}
        change = dict(field='registration', current='planned', proposed='open',
                      proposal_evidence={'checked_at': '2026-12-14T09:00:00Z', 'url': 'https://example.org/'})
        self.assertTrue(apply_field(change, [], detail, {'dates': ['2027-05-01', '2027-05-01']}))
        self.assertEqual(detail['state'], 'open')


if __name__ == '__main__':
    unittest.main()
