import json
import re
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pilot.source_unavailability import (AUTHOR, apply_actions, existing_issues, failure_streaks,
                                       plan_signals, read_sources)


def report(run_id, status, *, trigger='scheduled', url='https://example.org/source'):
    row = {'source': 'source-1', 'url': url, 'race': 'Забег'}
    if status == 'error':
        row.update(status='error', error='timeout')
    else:
        row.update(status='observed', fields=[])
    return {'run_id': run_id, 'trigger': trigger, 'input': 'live', 'sources': [row]}


def moment(run_id):
    return f'2027-01-{run_id:02d}T00:00:00+00:00'


def site(run_id, **states):
    rows = []
    for key, state in states.items():
        row = dict(source=key, url=f'https://example.org/{key}', race=f'Старт {key}', checked_at=moment(run_id))
        if state == 'observed':
            row.update(status='observed', fields=[])
        else:
            text = ('<urlopen error timed out>' if state == 'error' else
                    '<urlopen error Temporary host cooldown; source not downloaded; retry after 58s>')
            row.update(status='error', error=text)
        rows.append(row)
    return dict(run_id=run_id, trigger='scheduled', input='live', sources=rows)


def legacy(source, first):
    return (f'<!-- source-unavailable:{source}:{first} -->\n\n- Забег: '
            + ('Забег' if source == 'source-1' else f'Старт {source}')
            + f'\n- URL: https://example.org/{"source" if source == "source-1" else source}\n')


def plan(current, previous, issues):
    return plan_signals('owner/repo', current, previous[0] if previous else None, previous, issues)


class GitHub:
    """Issues in memory, changed by the same commands the workflow would run."""

    def __init__(self, issues=()):
        self.issues = [dict(issue) for issue in issues]

    def run(self, current, previous):
        actions = plan(current, previous, self.issues)
        apply_actions('owner/repo', actions, runner=Mock())
        for item in actions:
            if item['action'] == 'create':
                self.issues.append(dict(number=100 + len(self.issues), state='OPEN',
                                        title=item['title'], body=item['body']))
                continue
            issue = next(row for row in self.issues if row['number'] == item['number'])
            if item['action'] == 'edit':
                issue.update(title=item['title'], body=item['body'])
            else:
                issue.update(state='CLOSED', closedAt=moment(current['run_id']))
        return actions


class SourceUnavailabilityTests(unittest.TestCase):
    def test_two_consecutive_full_failures_create_one_issue(self):
        current = report(3, 'error')
        previous = [(2, report(2, 'error')), (1, report(1, 'observed'))]
        streak = failure_streaks(current, previous)
        self.assertEqual(next(iter(streak.values()))[:2], (2, 2))
        github = GitHub()
        created = github.run(current, previous)
        self.assertEqual([item['action'] for item in created], ['create'])
        self.assertTrue(github.issues[0]['body'].startswith('<!-- source-unavailable-site:example.org -->'))
        self.assertEqual(github.run(current, previous), [])

    def test_one_failure_or_changed_source_does_not_create_issue(self):
        current = report(3, 'error')
        for previous in ([], [(2, report(2, 'observed'))],
                         [(2, report(2, 'error', url='https://example.org/changed'))],
                         [(2, None)], [(2, report(2, 'error', trigger='morning'))]):
            with self.subTest(previous=previous):
                self.assertEqual(GitHub().run(current, previous), [])

    def test_success_resets_streak(self):
        current = report(4, 'error')
        previous = [(3, report(3, 'observed')), (2, report(2, 'error'))]
        streak = failure_streaks(current, previous)
        self.assertEqual(next(iter(streak.values()))[:2], (1, 4))

    def test_outage_recovers_after_two_successes_and_only_closes_matching_issues(self):
        issue = dict(number=10, state='OPEN', body=legacy('source-1', 2))
        wrong_identity = dict(issue, number=11, body=issue['body'].replace('example.org', 'other.example'))
        already_closed = dict(issue, number=13, state='CLOSED')
        self.assertNotIn('close', [item['action'] for item in
                                   plan(report(3, 'observed'), [(2, report(2, 'error'))], [issue])])
        actions = plan(report(4, 'observed'), [(3, report(3, 'observed'))],
                       [issue, wrong_identity, already_closed])
        self.assertEqual([(item['action'], item['number']) for item in actions if item['action'] == 'close'],
                         [('close', 10)])
        self.assertIn('/actions/runs/3', actions[0]['comment'])
        self.assertIn('/actions/runs/4', actions[0]['comment'])

    def test_incomplete_coverage_does_not_count_toward_recovery(self):
        current = report(4, 'observed')
        issue = dict(number=10, state='OPEN', body=legacy('source-1', 1))
        for changes in (dict(primary_error='timeout'), dict(reused=True), dict(deferred=True),
                        dict(status='partial'), dict(regulation_current=False)):
            previous = report(3, 'observed')
            previous['sources'][0].update(changes)
            actions = plan(current, [(3, previous)], [issue])
            self.assertNotIn('close', [item['action'] for item in actions], changes)
        self.assertNotIn('close', [item['action'] for item in plan(current, [(3, None)], [issue])])

    def test_manual_and_selective_runs_prove_nothing(self):
        issue = dict(number=10, state='OPEN', body=legacy('source-1', 1))
        for changes in (dict(trigger='manual'), dict(recovery='selective'), dict(input='fixtures')):
            previous = dict(report(3, 'observed'), **changes)
            actions = plan(report(4, 'observed'), [(3, previous)], [issue])
            self.assertNotIn('close', [item['action'] for item in actions], changes)
            self.assertEqual(read_sources(previous), set())

    def test_whole_site_outage_gives_one_issue_listing_every_source(self):
        sources = dict(a='error', b='cooldown', c='cooldown')
        github = GitHub()
        github.run(site(2, **sources), [(1, site(1, **sources))])
        self.assertEqual(len(github.issues), 1)
        issue = github.issues[0]
        self.assertEqual(issue['title'], 'Источник недоступен: сайт example.org')
        for text in ('Старт a', 'Старт b', 'Старт c', 'истекло время', 'пауза после сбоя',
                     '/actions/runs/1', '/actions/runs/2'):
            self.assertIn(text, issue['body'])
        # Same failures, wording and retry delays aside: the text is left alone.
        for run_id, state in ((3, sources), (4, dict(a='cooldown', b='error', c='cooldown'))):
            actions = github.run(site(run_id, **state), [(run_id - 1, site(run_id - 1, **sources))])
            self.assertEqual([item for item in actions if item['action'] != 'edit'], [])
        self.assertEqual(github.run(site(5, **state), [(4, site(4, **state))]), [])

    def test_single_broken_page_is_named_while_the_site_works(self):
        state = dict(a='error', b='observed')
        github = GitHub()
        github.run(site(2, **state), [(1, site(1, **state))])
        self.assertEqual(github.issues[0]['title'], 'Источник недоступен: страница https://example.org/a')
        self.assertIn('сайт работает', github.issues[0]['body'])
        self.assertNotIn('Старт b', github.issues[0]['body'])

    def test_failure_answer_failure_updates_the_open_issue(self):
        down, up = dict(a='error'), dict(a='observed')
        github = GitHub()
        github.run(site(2, **down), [(1, site(1, **down))])
        self.assertEqual(github.run(site(3, **up), [(2, site(2, **down))]), [])
        self.assertEqual(github.run(site(4, **down), [(3, site(3, **up))]), [])
        actions = github.run(site(5, **down), [(4, site(4, **down)), (3, site(3, **up))])
        self.assertEqual([item['action'] for item in actions], ['edit'])
        self.assertEqual(len(github.issues), 1)
        self.assertIn('/actions/runs/1', actions[0]['body'])
        self.assertIn('/actions/runs/5', actions[0]['body'])

    def test_partial_then_full_recovery(self):
        down = dict(a='error', b='error')
        half = dict(a='observed', b='error')
        up = dict(a='observed', b='observed')
        github = GitHub()
        github.run(site(2, **down), [(1, site(1, **down))])
        github.run(site(3, **half), [(2, site(2, **down))])
        actions = github.run(site(4, **half), [(3, site(3, **half))])
        self.assertEqual([item['action'] for item in actions], ['edit'])
        self.assertIn('Уже читаются', actions[0]['body'])
        self.assertEqual(actions[0]['title'], 'Источник недоступен: страница https://example.org/b')
        github.run(site(5, **up), [(4, site(4, **half))])
        self.assertEqual(github.issues[0]['state'], 'OPEN')
        actions = github.run(site(6, **up), [(5, site(5, **up))])
        self.assertEqual([item['action'] for item in actions], ['close'])
        self.assertEqual(github.issues[0]['state'], 'CLOSED')
        # A new outage after the recovery is a new signal.
        github.run(site(8, **down), [(7, site(7, **down)), (6, site(6, **up))])
        self.assertEqual([issue['state'] for issue in github.issues], ['CLOSED', 'OPEN'])

    def test_changed_and_removed_addresses(self):
        down = dict(a='error', b='error')
        github = GitHub()
        github.run(site(2, **down), [(1, site(1, **down))])
        moved = site(3, a='observed', b='error')
        moved['sources'][1]['url'] = 'https://example.org/moved'
        self.assertNotIn('close', [item['action'] for item in github.run(moved, [(2, moved | dict(run_id=2))])])
        github = GitHub()
        github.run(site(2, **down), [(1, site(1, **down))])
        actions = github.run(site(4, a='observed'), [(3, site(3, a='observed'))])
        self.assertEqual([item['action'] for item in actions], ['close'])

    def test_manually_closed_issue_stays_closed_until_a_new_series(self):
        down, up = dict(a='error'), dict(a='observed')
        github = GitHub()
        github.run(site(2, **down), [(1, site(1, **down))])
        github.issues[0].update(state='CLOSED', closedAt=moment(2))
        self.assertEqual(github.run(site(3, **down), [(2, site(2, **down)), (1, site(1, **down))]), [])
        actions = github.run(site(6, **down), [(5, site(5, **down)), (4, site(4, **up))])
        self.assertEqual([item['action'] for item in actions], ['create'])

    def test_old_issues_are_folded_into_one_and_duplicates_closed(self):
        down = dict(a='error', b='error', c='cooldown')
        issues = [dict(number=number, state='OPEN', title='', body=legacy(source, first))
                  for number, source, first in ((21, 'b', 1), (20, 'a', 1), (30, 'a', 4), (31, 'b', 4))]
        github = GitHub(issues)
        actions = github.run(site(9, **down), [(8, site(8, **down))])
        self.assertEqual([(item['action'], item['number']) for item in actions],
                         [('edit', 20), ('close', 21), ('close', 30), ('close', 31)])
        self.assertEqual({item['reason'] for item in actions[1:]}, {'not planned'})
        self.assertIn('#20', actions[1]['comment'])
        for text in ('Старт a', 'Старт b', 'Старт c'):
            self.assertIn(text, actions[0]['body'])
        self.assertEqual(github.run(site(10, **down), [(9, site(9, **down))]), [])

    def test_unpublished_offers_on_a_confirmed_page_count_as_read(self):
        def pending(run_id, *fields, **changes):
            row = dict(source='source-1', url='https://example.org/source', race='Забег', status='partial',
                       checks=dict(price_rub='review', registration='review'), fields=list(fields), **changes)
            return dict(report(run_id, 'observed'), sources=[row])
        date = dict(field='date_range', decision='unchanged')
        price = dict(field='price_rub', decision='review', not_published=True)
        links = dict(field='regulation_links', decision='unchanged')
        issue = dict(number=10, state='OPEN', body=legacy('source-1', 1))
        actions = plan(pending(4, date, price), [(3, pending(3, date, price))], [issue])
        self.assertEqual([item['action'] for item in actions], ['close'])
        # A stub, a robot check or another event's page confirms no fact; neither does a mere review.
        for fields, changes in (((price, links), {}), ((date,), {}), ((dict(date, decision='review'), price), {}),
                                ((date, price), dict(deferred=True)), ((date, price), dict(reused=True)),
                                ((date, price), dict(error='captcha')), ((date, price), dict(primary_error='x'))):
            with self.subTest(fields=fields, changes=changes):
                self.assertEqual(read_sources(pending(3, *fields, **changes)), set())

    def test_issues_opened_by_others_are_ignored(self):
        rows = [dict(number=1, state='OPEN', body=legacy('source-1', 1), author=dict(login='stranger')),
                dict(number=2, state='OPEN', body=legacy('source-1', 1), author=dict(login=AUTHOR))]
        with patch('pilot.source_unavailability.subprocess.run',
                   return_value=Mock(stdout=json.dumps(rows))):
            self.assertEqual([row['number'] for row in existing_issues('owner/repo')], [2])

    def test_duplicates_stay_open_when_saving_the_list_fails(self):
        runner = Mock(side_effect=RuntimeError('edit failed'))
        actions = [dict(action='edit', number=1, title='t', body='b'),
                   dict(action='close', number=2, reason='not planned', comment='c')]
        with self.assertRaises(RuntimeError):
            apply_actions('owner/repo', actions, runner=runner)
        runner.assert_called_once()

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
        self.assertEqual(set(jobs),{'tests','compare','unavailable','review_state','daily_digest','reliability','auto_draft','draft','mayors'})
        # Мэрство — крайнее задание: ждёт тестов и очереди, но его никто не ждёт.
        self.assertIn('needs: [tests, compare, review_state]',jobs['mayors'])
        self.assertIn("needs.tests.result == 'success'",jobs['mayors'])
        self.assertNotRegex(source,r'needs:.*\bmayors\b')


if __name__ == '__main__':
    unittest.main()
