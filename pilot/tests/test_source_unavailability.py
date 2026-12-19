import re
import unittest
from pathlib import Path
from unittest.mock import Mock

from pilot.source_unavailability import close_issues, create_issues, failure_streaks


def report(run_id, status, *, trigger='scheduled', url='https://example.org/source'):
    row = {'source': 'source-1', 'url': url, 'race': 'Забег'}
    if status == 'error':
        row.update(status='error', error='timeout')
    else:
        row.update(status='observed', fields=[])
    return {'run_id': run_id, 'trigger': trigger, 'input': 'live', 'sources': [row]}


class SourceUnavailabilityTests(unittest.TestCase):
    def test_two_consecutive_full_failures_create_one_issue(self):
        current = report(3, 'error')
        previous = [(2, report(2, 'error')), (1, report(1, 'observed'))]
        streak = failure_streaks(current, previous)
        self.assertEqual(next(iter(streak.values()))[:2], (2, 2))
        runner = Mock()
        self.assertEqual(create_issues('owner/repo', current, previous, '', runner=runner),
                         ['source-1'])
        self.assertEqual(runner.call_count, 1)
        self.assertIn('source-unavailable:source-1:2', runner.call_args.args[0][-1])
        self.assertEqual(create_issues('owner/repo', current, previous,
                                       '<!-- source-unavailable:source-1:2 -->',
                                       runner=runner), [])
        self.assertEqual(runner.call_count, 1)

    def test_one_failure_or_changed_source_does_not_create_issue(self):
        current = report(3, 'error')
        runner = Mock()
        for previous in ([], [(2, report(2, 'observed'))],
                         [(2, report(2, 'error', url='https://example.org/changed'))],
                         [(2, None)], [(2, report(2, 'error', trigger='morning'))]):
            with self.subTest(previous=previous):
                self.assertEqual(create_issues('owner/repo', current, previous, '',
                                               runner=runner), [])
        runner.assert_not_called()

    def test_success_resets_streak(self):
        current = report(4, 'error')
        previous = [(3, report(3, 'observed')), (2, report(2, 'error'))]
        streak = failure_streaks(current, previous)
        self.assertEqual(next(iter(streak.values()))[:2], (1, 4))

    def test_outage_recovers_after_two_successes_and_only_closes_matching_issues(self):
        runner = Mock()
        create_issues('owner/repo', report(2, 'error'), [(1, report(1, 'error'))], '', runner=runner)
        body = runner.call_args.args[0][-1]
        issue = dict(number=10, state='OPEN', body=body)
        runner.reset_mock()
        wrong_identity = dict(issue, number=11, body=body.replace('example.org', 'other.example'))
        missing_marker = dict(issue, number=12, body=body.split('\n', 1)[1])
        already_closed = dict(issue, number=13, state='CLOSED')
        self.assertEqual(close_issues('owner/repo', report(3, 'observed'), (2, report(2, 'error')),
                                      [issue], runner=runner), [])
        runner.assert_not_called()
        self.assertEqual(close_issues('owner/repo', report(4, 'observed'), (3, report(3, 'observed')),
                                      [issue, wrong_identity, missing_marker, already_closed], runner=runner), [10])
        runner.assert_called_once()
        command = runner.call_args.args[0]
        self.assertEqual(command[:4], ['gh', 'issue', 'close', '10'])
        self.assertIn('/actions/runs/3', command[-1])
        self.assertIn('/actions/runs/4', command[-1])

    def test_incomplete_coverage_does_not_count_toward_recovery(self):
        current = report(4, 'observed')
        body = '<!-- source-unavailable:source-1:1 -->\n- Забег: Забег\n- URL: https://example.org/source'
        issue = dict(number=10, state='OPEN', body=body)
        runner = Mock()
        for changes in (dict(primary_error='timeout'), dict(reused=True), dict(status='partial')):
            previous = report(3, 'observed')
            previous['sources'][0].update(changes)
            self.assertEqual(close_issues('owner/repo', current, (3, previous), [issue], runner=runner), [])
        self.assertEqual(close_issues('owner/repo', current, (3, None), [issue], runner=runner), [])
        runner.assert_not_called()

    def test_scheduled_notifier_requires_report_but_does_not_hide_test_failure(self):
        source=(Path(__file__).parents[2]/'.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        self.assertIn('report_status: ${{ steps.scan_outcome.outputs.status }}',source)
        job=source.split('  unavailable:',1)[1].split('  review_state:',1)[0]
        self.assertIn("needs.compare.outputs.report_status != ''",job)
        self.assertIn("github.event_name == 'schedule'",job)
        self.assertIn('name: source-pilot-report',job)
        # Do not gate on queue_ready: failed source scans still produce a
        # report and must retain their real source-unavailability notification.
        self.assertNotIn('queue_ready',job)
        self.assertIn('python -m unittest discover -s pilot/tests',source)
        # Тесты идут параллельно со сверкой, поэтому каждое пишущее задание ждёт их успеха само
        # или через review_state: сломанная main не меняет очередь, задачи и PR.
        jobs=dict(re.findall(r'^  (\w+):\n((?:    .*\n|\n)+)',source.split('\njobs:\n',1)[1],re.M))
        self.assertIn('unittest discover -s pilot/tests',jobs['tests'])
        self.assertNotIn('unittest discover',jobs['compare'])
        for name in ('unavailable','review_state','draft'):
            self.assertIn('needs: [tests, compare]',jobs[name])
            self.assertIn("needs.tests.result == 'success'",jobs[name])
        for name in ('auto_draft','daily_digest'):
            self.assertIn("needs.review_state.outputs.saved == 'true'",jobs[name])
        self.assertEqual(set(jobs),{'tests','compare','unavailable','review_state','daily_digest','reliability','auto_draft','draft'})


if __name__ == '__main__':
    unittest.main()
