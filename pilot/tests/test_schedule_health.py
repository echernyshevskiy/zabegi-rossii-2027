from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from pilot.schedule_health import assess, expected_slot, main, render, timestamp


def run(number, at, *, event='schedule', branch='main'):
    return dict(id=number, created_at=at, run_started_at=at, event=event,
                head_branch=branch, html_url=f'https://github.com/owner/repo/actions/runs/{number}')


class ScheduleHealthTests(TestCase):
    def test_manual_run_does_not_hide_a_long_scheduled_gap(self):
        now = timestamp('2026-12-08T13:00:00Z')
        health = assess([run(1, '2026-12-07T01:00:00Z'), run(2, '2026-12-08T12:59:00Z', event='workflow_dispatch')], now)
        self.assertEqual(health['previous_scheduled_run']['id'], 1)
        self.assertEqual(health['hours_since_previous_start'], 36)
        self.assertTrue(health['gap_over_30_hours'])
        self.assertIn('30 часов', render(health))

    def test_current_start_does_not_erase_the_gap_before_it(self):
        now = timestamp('2026-12-08T13:00:00Z')
        health = assess([run(1, '2026-12-07T01:00:00Z'), run(2, '2026-12-08T13:00:00Z')], now,
                        current_id='2', cron='41 9 * * *')
        self.assertEqual(health['current_run']['id'], 2)
        self.assertTrue(health['gap_over_30_hours'])
        self.assertEqual(health['inferred_scheduled_for'], '2026-12-08T09:41:00+00:00')

    def test_exact_threshold_is_not_overdue_and_future_or_other_branch_is_ignored(self):
        now = timestamp('2026-12-08T07:00:00Z')
        health = assess([run(1, '2026-12-07T01:00:00Z'), run(2, '2026-12-09T01:00:00Z'),
                         run(3, '2026-12-08T06:00:00Z', branch='test')], now)
        self.assertEqual(health['hours_since_previous_start'], 30)
        self.assertFalse(health['gap_over_30_hours'])

    def test_no_history_is_unknown_rather_than_a_fabricated_gap(self):
        health = assess([], datetime.now(timezone.utc))
        self.assertIsNone(health['hours_since_previous_start'])
        self.assertIn('давность подтвердить нельзя', render(health))

    def test_slot_uses_utc_across_midnight_and_unknown_cron_is_not_guessed(self):
        self.assertEqual(expected_slot('13 17 * * *', timestamp('2026-12-09T01:00:00Z')),
                         timestamp('2026-12-08T17:13:00Z'))
        self.assertIsNone(expected_slot('unknown', timestamp('2026-12-09T01:00:00Z')))
        with self.assertRaises(ValueError):
            timestamp('2026-12-08T01:00:00')

    def test_cli_only_reads_github_and_writes_local_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'health.json'
            with patch('sys.argv', ['schedule_health', '--repo', 'owner/repo', '--output', str(output)]), \
                 patch.dict(os.environ, {}, clear=True), \
                 patch('subprocess.check_output', return_value=json.dumps({'workflow_runs': []}).encode()) as api:
                main()
            self.assertEqual(api.call_args.args[0][:4], ['gh', 'api', '--method', 'GET'])
            self.assertIsNone(json.loads(output.read_text(encoding='utf-8'))['previous_scheduled_run'])
