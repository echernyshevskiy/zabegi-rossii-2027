"""«День прогона» — московский. С 00:00 до 03:00 по Москве дата по UTC ещё вчерашняя (отказ PR №516 22.12.2026).

Все моменты времени заданы явно: тесты не зависят от часов компьютера."""
from copy import deepcopy
from datetime import date, datetime, timezone
import unittest
from unittest.mock import Mock

from pilot.autopilot_validation import confirms, explained, selected
from pilot.catalog_patch import apply_field
from pilot.pr_validation import collect_with_retry
from pilot.quality_history import update_history
from pilot.tests.test_registration_deadline import NAME, ONE, URL, context, result
from pilot.validate_draft_registration import changed_deadlines, validate, validate_deadlines


def utc(day, hour, minute):
    return datetime(2027, 11, day, hour, minute, tzinfo=timezone.utc)


# Момент чтения по UTC и московская дата в этот момент.
MOMENTS = (
    (utc(1, 20, 59), '2027-11-01'),
    (utc(1, 21, 0), '2027-11-02'),
    (utc(1, 22, 3), '2027-11-02'),
    (utc(1, 23, 59), '2027-11-02'),
    (utc(2, 0, 0), '2027-11-02'),
)
NIGHT = utc(1, 22, 3)  # 01:03 2 ноября по Москве
FIELDS = ('registration', 'registration_deadline')


def read(moment, base, **report):
    """Отчёт проверки регистрации: как в облаке, без поля `day`, если его не передали."""
    return dict(sources=[result(ONE, base, moment)], **report)


class NightWindow(unittest.TestCase):
    def test_a_fresh_read_is_accepted_at_any_hour(self):
        base, _ = context()
        baselines = {NAME: base}
        for moment, day in MOMENTS:
            for extra in ({}, {'day': day}):
                for field in FIELDS:
                    with self.subTest(moment=moment.isoformat(), report=extra, field=field):
                        self.assertIsNotNone(selected(read(moment, base, **extra), baselines, NAME, field))

    def test_yesterday_by_moscow_is_still_rejected(self):
        base, _ = context()
        # 20:59 UTC — ещё 1 ноября по Москве; прогон 2 ноября такое чтение не принимает.
        stale = read(utc(1, 20, 59), base, day='2027-11-02')
        # И наоборот: дата по UTC не подменяет московскую.
        utc_day = read(NIGHT, base, day='2027-11-01')
        for report in (stale, utc_day):
            for field in FIELDS:
                with self.subTest(day=report['day'], field=field):
                    choice, why = explained(report, {NAME: base}, NAME, field)
                    self.assertIsNone(choice)
                    self.assertEqual(why, 'Источник не проверен в день прогона')

    def test_a_time_without_a_zone_is_rejected(self):
        base, _ = context()
        for extra in ({}, {'day': '2027-11-02'}):
            report = read(NIGHT, base, **extra)
            report['sources'][0]['checked_at'] = '2027-11-02T01:03:00'
            for field in FIELDS:
                with self.subTest(report=extra, field=field):
                    self.assertIsNone(selected(report, {NAME: base}, NAME, field))

    def test_the_pr_check_confirms_deadline_and_status_at_night(self):
        base, details = context()
        baselines = {NAME: base}
        honest = deepcopy(details)
        honest[NAME].update(deadline='2027-12-05', deadlineSource=URL)
        changes = changed_deadlines(details, honest)
        for moment, _ in MOMENTS:
            report = read(moment, base)
            with self.subTest(moment=moment.isoformat()):
                self.assertEqual(validate_deadlines(report, changes, baselines), [])
                self.assertEqual(validate(report, [(NAME, 'open')], baselines), [])
                self.assertTrue(confirms(report, baselines, NAME, 'registration', 'open'))

    def test_an_invented_value_is_rejected_at_night(self):
        base, details = context()
        baselines = {NAME: base}
        report = read(NIGHT, base)
        forged = deepcopy(details)
        forged[NAME].update(deadline='2027-12-08', deadlineSource=URL)
        self.assertEqual(validate_deadlines(report, changed_deadlines(details, forged), baselines),
                         [f'{NAME}: срок расходится с площадкой'])
        self.assertEqual(len(validate(report, [(NAME, 'closed')], baselines)), 1)

    def test_the_refusal_names_the_reason(self):
        base, details = context()
        honest = deepcopy(details)
        honest[NAME].update(deadline='2027-12-05', deadlineSource=URL)
        failures = validate_deadlines(read(NIGHT, base, day='2027-11-03'), changed_deadlines(details, honest), {NAME: base})
        self.assertEqual(failures, [f'{NAME}: срок приёма заявок не подтверждён свежим чтением площадки '
                                    '(Источник не проверен в день прогона)'])


class RecordedDays(unittest.TestCase):
    def test_the_registration_check_is_dated_by_moscow(self):
        detail = dict(state='open', slots=[])
        item = dict(field='registration', current='open', proposed='closed',
                    proposal_evidence=dict(checked_at=NIGHT.isoformat(), url=URL))
        self.assertTrue(apply_field(item, [], detail, dict(dates=['2027-12-12'] * 2)))
        self.assertEqual(detail['registrationCheck']['on'], '2027-11-02')

    def test_the_age_of_a_question_is_counted_in_moscow_days(self):
        queue = {'entries': {'a': {'status': 'pending', 'field': 'registration', 'first_seen': NIGHT.isoformat()}}}
        report = dict(input='live', day=date(2027, 11, 3).isoformat(), sources=[])
        history = update_history({}, report, queue, {}, 'run')
        self.assertEqual(history['runs'][0]['oldest_pending_days'], 1)


class CollectionOverMidnight(unittest.TestCase):
    def days(self, *values):
        return Mock(side_effect=[date(2027, 11, value) for value in values])

    def test_reads_split_by_midnight_are_collected_again(self):
        early, late = {'sources': [], 'day': '2027-11-02'}, {'sources': [], 'day': '2027-11-02', 'again': True}
        collect = Mock(side_effect=[early, late])
        self.assertIs(collect_with_retry(collect, sleep=Mock(), clock=self.days(1, 2)), late)
        self.assertEqual(collect.call_count, 2)

    def test_reads_of_one_day_are_collected_once(self):
        collect = Mock(return_value={'sources': []})
        collect_with_retry(collect, sleep=Mock(), clock=self.days(2, 2))
        self.assertEqual(collect.call_count, 1)

    def test_the_delayed_retry_over_midnight_is_also_of_one_day(self):
        failed = {'sources': [{'url': 'https://organizer.example', 'error': 'timeout', 'error_phase': 'download'}]}
        good = {'sources': []}
        collect = Mock(side_effect=[failed, good, good])
        self.assertIs(collect_with_retry(collect, sleep=Mock(), clock=self.days(1, 1, 1, 2)), good)
        self.assertEqual(collect.call_count, 3)


if __name__ == '__main__':
    unittest.main()
