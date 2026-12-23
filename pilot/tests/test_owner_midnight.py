"""Ответ владельца, обработанный на переходе через полночь по Москве, не должен отклоняться."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from pilot import course_additions as additions, owner_decisions as owner
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import update_queue
from pilot.tests import test_course_additions as base

BEFORE = '2026-12-08T20:59:00+00:00'  # 23:59 МСК 8 декабря
AFTER = '2026-12-08T21:01:00+00:00'   # 00:01 МСК 9 декабря
YESTERDAY = '2026-12-07T20:59:00+00:00'
NAIVE = '2026-12-08T23:59:00'


class CollectAcrossMidnightTests(unittest.TestCase):
    # Только подготовка отчёта и очереди, без повторного запуска чужих тестов.
    setUp = base.CourseAdditionTests.setUp
    report = base.CourseAdditionTests.report
    selection = base.CourseAdditionTests.selection

    def collect(self, stamps, *, start=BEFORE, end=AFTER):
        """Прогнать collect_fresh: чтение начато в start, часы после него показывают end."""
        report, queue, row = self.selection()
        for result, stamp in zip(report['sources'], stamps):
            result['checked_at'] = stamp
        clock = [datetime.fromisoformat(start)]

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock[0].astimezone(tz)

        def read(group, baselines, documents):
            clock[0] = datetime.fromisoformat(end)
            keys = {source.key for source in group}
            return [result for result in report['sources'] if result['source'] in keys]

        with patch.object(owner, 'datetime', Clock), \
                patch('pilot.check_sources.load_baselines', return_value=self.baselines), \
                patch('pilot.check_sources.check_group', read), \
                patch('pilot.check_sources.invalidate_superseded_documents'), \
                patch('pilot.document_monitor.update'), \
                patch('pilot.course_inventory.update_inventory'):
            fresh, baselines = owner.collect_fresh([row], {})
        self.assertEqual(len(fresh['sources']), 2)
        return fresh, queue, row, baselines

    def confirm(self, stamps, **clock):
        fresh, queue, row, baselines = self.collect(stamps, **clock)
        return owner.confirm_revision([row], queue, fresh, baselines)

    def test_decision_survives_reading_that_crosses_midnight(self):
        for stamps in ((BEFORE, BEFORE), (BEFORE, AFTER), (AFTER, AFTER)):
            with self.subTest(stamps=stamps):
                fresh, queue, row, baselines = self.collect(stamps)
                self.assertEqual(fresh['day'], base.DAY)
                self.assertEqual(owner.confirm_revision([row], queue, fresh, baselines)[0]['id'], row['id'])

    def test_reading_started_after_midnight_belongs_to_the_new_day(self):
        fresh = self.collect((AFTER, AFTER), start=AFTER, end=AFTER)[0]
        self.assertEqual(fresh['day'], '2026-12-09')

    def test_yesterday_and_naive_readings_are_still_rejected(self):
        for stamps, clock in (((YESTERDAY, YESTERDAY), {}), ((BEFORE, YESTERDAY), {}), ((BEFORE, NAIVE), {}),
                              ((BEFORE, BEFORE), dict(start=AFTER, end=AFTER))):
            with self.subTest(stamps=stamps, clock=clock), self.assertRaises(ValueError):
                self.confirm(stamps, **clock)


if __name__ == '__main__':
    unittest.main()
