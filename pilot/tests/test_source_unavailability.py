import unittest
from unittest.mock import Mock

from pilot.source_unavailability import create_issues, failure_streaks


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


if __name__ == '__main__':
    unittest.main()
