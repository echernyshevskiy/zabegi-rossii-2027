import unittest
from copy import deepcopy

from pilot.quality_history import render_history, update_history


class QualityHistoryChecks(unittest.TestCase):
    def test_repeated_run_does_not_duplicate_and_closed_questions_are_counted(self):
        report = {'input': 'live', 'day': '2026-12-07', 'status': 'partial', 'trigger': 'manual',
                  'coverage': {'monitored_races': 1, 'catalog_races': 2},
                  'sources': [{'source': 'a', 'status': 'error', 'checked_at': '2026-12-07T11:00:00Z'}]}
        previous_queue = {'entries': {'a': {'status': 'pending'}}}
        queue = {'entries': {'a': {'status': 'resolved'},
                             'b': {'status': 'pending', 'field': 'date_range', 'first_seen': '2026-12-05T12:00:00Z'}}}
        first = update_history({}, report, queue, previous_queue, 'https://github.com/example/actions/runs/1')
        second = update_history(first, report, queue, previous_queue, 'https://github.com/example/actions/runs/1')
        self.assertEqual(first, second)
        self.assertEqual(len(second['runs']), 1)
        row = second['runs'][0]
        self.assertEqual((row['new_pending'], row['resolved'], row['oldest_pending_days']), (1, 1, 2))
        rendered = render_history(second)
        self.assertIn('| a | 1 | 1 |', rendered)
        self.assertIn('| date_range | 1 |', rendered)
        fixture = dict(report, input='fixtures')
        self.assertEqual(update_history(second, fixture, queue, queue), second)

    def test_unknown_queue_is_not_reported_as_zero_and_old_rows_expire(self):
        report = {'input': 'live', 'day': '2026-01-01', 'status': 'complete', 'sources': []}
        first = update_history({}, report, {}, {}, 'old')
        self.assertFalse(first['runs'][0]['queue_known'])
        next_report = dict(report, day='2026-12-07')
        second = update_history(first, next_report, {}, {}, 'new')
        self.assertEqual([row['id'] for row in second['runs']], ['new'])
