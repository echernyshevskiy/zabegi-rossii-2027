import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from pilot.schedule_gap_issue import MARKER, TITLE, main, notify
from pilot.schedule_health import assess, timestamp


def health(hours):
    now = timestamp('2026-12-08T13:00:00Z')
    from datetime import timedelta
    at = (now - timedelta(hours=hours)).isoformat()
    return assess([dict(id=1, event='schedule', head_branch='main', created_at=at,
                        run_started_at=at, html_url='https://github.com/owner/repo/actions/runs/1')], now)


def issue(*, state='open', marker=True, title='An alert'):
    return dict(state=state, body=MARKER if marker else '', title=title,
                html_url='https://github.com/owner/repo/issues/1')


class ScheduleGapIssueTests(TestCase):
    def test_exactly_30_hours_and_unknown_history_never_create_an_issue(self):
        runner = Mock()
        notify('owner/repo', health(30), runner=runner)
        self.assertIn('не подтверждено', notify('owner/repo', assess([], timestamp('2026-12-08T13:00:00Z')), runner=runner))
        runner.assert_not_called()

    def test_overdue_creates_clear_issue_after_checking_all_open_pages(self):
        runner = Mock(side_effect=[SimpleNamespace(stdout='[[], []]'),
                                  SimpleNamespace(stdout='{"html_url":"https://github.com/owner/repo/issues/2"}')])
        self.assertIn('/issues/2', notify('owner/repo', health(31), runner=runner))
        commands = [call.args[0] for call in runner.call_args_list]
        self.assertIn('--paginate', commands[0])
        self.assertIn('state=open', commands[0][-1])
        self.assertEqual(commands[1][:4], ['gh', 'api', '--method', 'POST'])
        payload = json.loads(runner.call_args.kwargs['input'])
        self.assertEqual(payload['title'], TITLE)
        self.assertIn(MARKER, payload['body'])
        self.assertIn('31.0 ч', payload['body'])
        self.assertIn('actions/runs/1', payload['body'])

    def test_existing_open_marker_or_title_prevents_duplicates_on_later_pages(self):
        for previous in (issue(), issue(marker=False, title=TITLE)):
            runner = Mock(return_value=SimpleNamespace(stdout=json.dumps([[], [previous]])))
            self.assertIn('уже открыто', notify('owner/repo', health(31), runner=runner))
            self.assertEqual(runner.call_count, 1)

    def test_closed_issue_does_not_block_a_new_notification(self):
        runner = Mock(side_effect=[SimpleNamespace(stdout=json.dumps([[issue(state='closed')]])),
                                  SimpleNamespace(stdout='{"html_url":"https://github.com/owner/repo/issues/2"}')])
        self.assertIn('Создано', notify('owner/repo', health(31), runner=runner))

    def test_matching_pr_does_not_suppress_the_issue(self):
        previous = dict(issue(), pull_request={'url': 'https://github.com/owner/repo/pull/1'})
        runner = Mock(side_effect=[SimpleNamespace(stdout=json.dumps([[previous]])),
                                  SimpleNamespace(stdout='{"html_url":"https://github.com/owner/repo/issues/2"}')])
        self.assertIn('Создано', notify('owner/repo', health(31), runner=runner))

    def test_failed_open_issue_lookup_cannot_create_a_duplicate(self):
        runner = Mock(side_effect=subprocess.CalledProcessError(1, 'gh'))
        with self.assertRaises(subprocess.CalledProcessError):
            notify('owner/repo', health(31), runner=runner)
        self.assertEqual(runner.call_count, 1)

    def test_resumed_scheduled_scan_suppresses_an_obsolete_alert(self):
        now = timestamp('2026-12-08T13:00:00Z')
        runs = [dict(id=2, event='schedule', head_branch='main', created_at=now.isoformat(),
                     run_started_at=now.isoformat(), html_url='https://github.com/owner/repo/actions/runs/2')]
        with patch('sys.argv', ['schedule_gap_issue', '--repo', 'owner/repo']), \
             patch('pilot.schedule_gap_issue.github', return_value=json.dumps({'workflow_runs': runs}).encode()), \
             patch('pilot.schedule_gap_issue.datetime') as clock, \
             patch('pilot.schedule_gap_issue.subprocess.run') as runner:
            clock.now.return_value = now
            main()
        runner.assert_not_called()

    def test_write_permission_is_only_on_trusted_notification_job(self):
        source = (Path(__file__).parents[2] / '.github/workflows/source-schedule-watchdog.yml').read_text(encoding='utf-8')
        self.assertNotIn('write', source.split('jobs:', 1)[0])
        self.assertEqual(source.count('issues: write'), 1)
        self.assertNotIn('contents: write', source)
        self.assertIn('ref: main', source)
        self.assertIn('persist-credentials: false', source)
        self.assertIn('GH_TOKEN: ${{ github.token }}', source)
        self.assertNotIn('create-github-app-token', source)
        self.assertIn('cancel-in-progress: false', source)
