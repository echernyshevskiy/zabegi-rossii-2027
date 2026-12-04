import json
import unittest
from datetime import date
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from pilot.reliability_history import (
    COMPARE_STEP, PARTIAL_STEP, SKIPPED_STEP, attempt_status, daily_attempts, load_counts, morning_report, render_history,
)


class ReliabilityHistoryChecks(unittest.TestCase):
    def test_compare_result_is_independent_of_draft_and_skipped_backup(self):
        self.assertIsNone(attempt_status([{'name': 'compare', 'conclusion': 'skipped'}]))
        self.assertEqual(attempt_status([{'name': 'compare', 'conclusion': 'failure', 'steps': []}]), 'failure')
        compare = {'name': 'compare', 'conclusion': 'failure',
                   'steps': [{'name': COMPARE_STEP, 'conclusion': 'success'}]}
        self.assertEqual(attempt_status([compare]), 'success')
        compare['steps'].append({'name': PARTIAL_STEP, 'conclusion': 'success'})
        self.assertEqual(attempt_status([compare]), 'partial')
        compare['steps'].append({'name': SKIPPED_STEP, 'conclusion': 'success'})
        self.assertIsNone(attempt_status([compare]))

    def test_backup_uses_a_same_day_morning_report_even_if_another_run_is_newer(self):
        runs = [
            {'id': 4, 'event': 'workflow_dispatch', 'created_at': '2026-12-04T14:00:00Z'},
            {'id': 3, 'event': 'schedule', 'created_at': '2026-12-04T03:30:00Z'},
            {'id': 2, 'event': 'schedule', 'created_at': '2026-12-03T20:59:00Z'},
        ]
        morning = {'input': 'live', 'trigger': 'morning', 'day': '2026-12-04', 'status': 'partial'}
        data = json.dumps({'workflow_runs': runs})
        with (patch('pilot.reliability_history.github', return_value=data) as request,
              patch('pilot.reliability_history.load_report', side_effect=[{'trigger': 'manual'}, morning]) as load):
            self.assertEqual(morning_report('owner/repo', 'main', date(2026, 12, 4)), morning)
            self.assertEqual(request.call_args.kwargs['created'], '>=2026-12-03T21:00:00Z')
            self.assertEqual([call.args[-1] for call in load.call_args_list], [4, 3])
        with patch('pilot.reliability_history.github', side_effect=ValueError('API error')):
            self.assertIsNone(morning_report('owner/repo', 'main', date(2026, 12, 4)))

    def test_moscow_midnight_skipped_backup_and_a_missing_day(self):
        def attempt(run_id, created_at, status):
            return {'id': run_id, 'status': status, 'created_at': created_at,
                    'url': f'https://github.com/owner/repo/actions/runs/{run_id}'}

        attempts = [
            attempt(1, '2026-12-04T03:23:00Z', 'failure'),
            attempt(2, '2026-12-04T16:23:00Z', 'success'),
            attempt(3, '2026-12-04T21:10:00Z', None),
            attempt(4, '2026-12-06T03:23:00Z', 'failure'),
        ]
        days = daily_attempts(attempts, date(2026, 12, 4), date(2026, 12, 6))
        self.assertEqual([day['attempts'] for day in days], [{'failure': 1, 'success': 1}, {}, {'failure': 1}])
        self.assertEqual(days[0]['representative']['id'], 2)
        self.assertIsNone(days[1]['representative'])
        for day in days:
            day['metrics'] = None
        summary = render_history(days)
        self.assertIn('**1 из 2** завершённых дней', summary)
        self.assertIn('**1 из 2** (50%)', summary)
        self.assertIn('2026-12-05 | Нет завершённых', summary)
        self.assertIn('2026-12-06 (сегодня)', summary)

    def test_metrics_are_read_from_live_report_and_old_reports_remain_usable(self):
        archive_list = {'artifacts': [{'id': 99, 'name': 'source-pilot-report', 'expired': False}]}
        for report, expected in [
            ({'input': 'live', 'sources': [{'fields': []}, {'error': 'timeout'}]},
             {'source_status': {'observed': 1, 'error': 1}, 'check_status': None, 'has_source_metrics': False}),
            ({'input': 'live', 'coverage': {'source_status': {'partial': 1}, 'check_status': {'review': 1}}},
             {'source_status': {'partial': 1}, 'check_status': {'review': 1}, 'has_source_metrics': True}),
            ({'input': 'fixtures'}, None),
        ]:
            with self.subTest(report=report):
                buffer = BytesIO()
                with ZipFile(buffer, 'w') as archive:
                    archive.writestr('report.json', json.dumps(report))
                with patch('pilot.reliability_history.github', side_effect=[json.dumps(archive_list), buffer.getvalue()]):
                    self.assertEqual(load_counts('owner/repo', {'id': 42}), expected)
