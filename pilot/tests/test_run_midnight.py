"""Прогон, начатый незадолго до полуночи по Москве, не должен отклонять то, что прочитал после неё."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
import re
import unittest

from pilot import autopilot, auto_apply_live as live, queue_health as health
from pilot.auto_apply import RUN_LIMIT, classify, read_in_run
from pilot.review_queue import consolidate_course_inventory_questions
from pilot.tests.test_autopilot_stage1 import change
from pilot.tests.test_queue_health import many

DAY = '2027-11-01'
BEFORE = '2027-11-01T20:55:00+00:00'  # 23:55 МСК 1 ноября
AFTER = '2027-11-01T21:01:00+00:00'   # 00:01 МСК 2 ноября
YESTERDAY = '2027-10-31T20:59:00+00:00'  # 23:59 МСК 31 октября
NAIVE = '2027-11-01T23:55:00'


def read_at(stamp, **extra):
    result = change(**extra)
    result['evidence'][0]['checked_at'] = stamp
    return result


def at(stamp):
    return datetime.fromisoformat(stamp)


class FreshnessTests(unittest.TestCase):
    def test_run_day_and_first_minutes_after_midnight_are_fresh(self):
        for stamp in (BEFORE, AFTER, '2027-11-01T21:17:59+00:00', '2027-10-31T21:00:00+00:00'):
            with self.subTest(stamp=stamp):
                self.assertTrue(read_in_run(stamp, DAY))
                self.assertTrue(read_in_run(stamp, date.fromisoformat(DAY)))

    def test_yesterday_and_later_than_the_run_limit_are_stale(self):
        for stamp in (YESTERDAY, '2027-11-01T21:18:00+00:00', '2027-11-02T12:00:00+03:00'):
            with self.subTest(stamp=stamp):
                self.assertFalse(read_in_run(stamp, DAY))
        self.assertFalse(read_in_run(BEFORE, None))

    def test_time_without_zone_is_rejected(self):
        with self.assertRaises(ValueError):
            read_in_run(NAIVE, DAY)

    def test_limit_is_the_compare_job_timeout(self):
        workflow = (Path(__file__).parents[2] / '.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        job = workflow.split('\n  compare:', 1)[1]
        minutes = int(re.search(r'timeout-minutes: (\d+)', job)[1])
        self.assertEqual(RUN_LIMIT, timedelta(minutes=minutes))

    def test_collector_accepts_reading_after_midnight_and_keeps_rejecting_the_rest(self):
        def run(stamp):
            return autopilot.classify([read_at(stamp)], day=DAY, auto_apply='on')
        self.assertEqual(len(run(AFTER)['automatic']), 1)
        self.assertEqual(run(YESTERDAY)['executor'][0]['reason'], 'Источник не проверен в день прогона')
        with self.assertRaises(ValueError):
            run(NAIVE)

    def test_first_version_policy_uses_the_same_rule(self):
        import json
        saved = json.loads((Path(__file__).parent / 'fixtures/auto-apply-policy.json').read_text(encoding='utf-8'))

        def run(stamp):
            item = deepcopy(saved['price'])
            for proof in item['evidence']:
                proof['checked_at'] = stamp
            return classify([item], day='2026-12-08', auto_apply='on')
        self.assertEqual(len(run('2026-12-08T21:01:00+00:00')['automatic']), 1)
        self.assertEqual(run('2026-12-07T20:59:00+00:00')['owner'][0]['reason'],
                         'Наблюдение устарело для дня прогона по Москве')

    def test_rollback_veto_is_released_by_a_reading_after_midnight(self):
        event = dict(change(), kind='rollback')
        state = dict(live.load_state(), history=[event])
        for stamp, released in ((AFTER, True), (YESTERDAY, False)):
            with self.subTest(stamp=stamp):
                result = live.source_history(deepcopy(state), [read_at(stamp, new=2000)], DAY)
                self.assertEqual(result['history'][-1]['kind'] == 'source_observed', released)


class PublicationTests(unittest.TestCase):
    """Повторная проверка пакета перед PR и перед слиянием."""

    def day(self, *stamps, now):
        return live.publication_day([read_at(s) for s in stamps], at(now))

    def test_package_crossing_midnight_keeps_the_run_day(self):
        self.assertEqual(self.day(BEFORE, AFTER, now='2027-11-01T21:08:00+00:00'), DAY)
        self.assertEqual(self.day(BEFORE, now='2027-11-01T21:05:00+00:00'), DAY)
        package = [read_at(BEFORE), read_at(AFTER)]
        day = live.publication_day(package, at('2027-11-01T21:08:00+00:00'))
        for item in package:
            self.assertEqual(len(classify([item], day=day, auto_apply='on')['automatic']), 1)

    def test_old_reading_does_not_become_fresh_at_midnight(self):
        # Дневной прогон, опубликованный после полуночи, по-прежнему вчерашний.
        self.assertEqual(self.day('2027-11-01T10:00:00+00:00', now='2027-11-01T21:05:00+00:00'), '2027-11-02')
        # Старше предела прогона, и одно такое чтение отклоняет весь пакет.
        self.assertEqual(self.day('2027-11-01T20:46:00+00:00', AFTER, now='2027-11-01T21:05:00+00:00'),
                         '2027-11-02')
        self.assertEqual(self.day(NAIVE, now='2027-11-01T21:05:00+00:00'), '2027-11-02')

    def test_same_day_publication_is_unchanged(self):
        self.assertEqual(self.day(BEFORE, now='2027-11-01T20:59:00+00:00'), DAY)
        self.assertEqual(self.day(AFTER, now='2027-11-01T21:09:00+00:00'), '2027-11-02')

    def test_own_note_with_nominal_time_is_not_a_reading(self):
        note = read_at(DAY + 'T12:00:00+03:00')
        note['evidence'][0]['source'] = 'derived-notes'
        self.assertEqual(live.publication_day([read_at(BEFORE), note], at('2027-11-01T21:05:00+00:00')), DAY)


class JournalTests(unittest.TestCase):
    def test_queue_measurement_belongs_to_the_run_day(self):
        queue, files, baselines = many(1)
        report = dict(day='2026-12-08', input='live', status='complete', sources=[])

        def measure(now):
            return health.measure(queue, report, files=files, baselines=baselines, now=at(now))
        crossed = measure('2026-12-08T21:05:00+00:00')
        self.assertEqual((crossed['day'], crossed['complete']), ('2026-12-08', True))
        later = measure('2026-12-08T22:00:00+00:00')
        self.assertEqual((later['day'], later['complete']), ('2026-12-09', False))

    def test_duplicate_course_question_is_merged_across_midnight(self):
        def item(source, stamp):
            return dict(field='course_changes', status='pending', race_id=1, revision='r', subject='course:code:1',
                        observations=[dict(source=source, url='https://example.org', decision='candidate',
                                           checked_at=stamp)])
        entries = {'a': item('toplist-1', BEFORE), 'b': item('toplist-commerce-1', AFTER)}
        consolidate_course_inventory_questions(entries, {'a', 'b'}, {}, DAY)
        self.assertEqual(entries['b']['status'], 'resolved')


if __name__ == '__main__':
    unittest.main()
