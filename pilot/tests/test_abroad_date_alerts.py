import tempfile
from pathlib import Path
from unittest import TestCase

from pilot.abroad_additions import daily_proof
from pilot.abroad_date_alerts import update
from pilot.check_sources import make_field
from pilot.daily_digest import prepare, write_executor_queue


DAY = '2026-12-13'
RACE = 'Проверочный зарубежный марафон'
URL = 'https://example.org/marathon'
FRAGMENT = 'Sunday, 18 April 2027'
BASELINES = {RACE: {'id': 221}, 'Российский старт': {'id': 222}}
PROFILES = {'221': dict(provider='reviewed_abroad', url=URL, date_fragment=FRAGMENT, row='221|04-18||W-GBR|||A|C|' + RACE),
            '222': dict(provider='reviewed_html', url=URL)}


class AbroadDateAlerts(TestCase):
    def source(self, day=DAY, found=False, rid=221):
        source = dict(source=f'announcement-{rid}', race=next(name for name, race in BASELINES.items() if race['id']==rid),
                      url=URL, checked_at=day+'T09:00:00+03:00')
        try:
            proof = daily_proof(FRAGMENT if found else 'Schedule coming soon', PROFILES['221'])
        except ValueError as error:
            return dict(source, error=str(error), error_phase='parse')
        dates = ['2027-04-18'] * 2
        return dict(source, fields=[make_field('date_range', dates, dates, proof)])

    def scan(self, *sources, previous=None):
        return update(dict(input='live', sources=sources), BASELINES, PROFILES, previous or {})

    def test_only_confirmed_missing_abroad_date_appears_in_both_reports(self):
        alerts = self.scan(self.source(), self.source(rid=222))
        self.assertEqual(list(alerts), ['221'])
        self.assertEqual(alerts['221']['since'], DAY)
        queue = dict(version=1, entries={}, abroad_date_alerts=alerts)
        _, digest = prepare(queue, None, DAY)
        self.assertEqual(digest['question_count'], 0)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            write_executor_queue(folder, queue, {})
            for body in (digest['body'], (folder/'executor-review.md').read_text(encoding='utf-8')):
                self.assertIn('## Зарубежные старты', body)
                self.assertIn(f'| 221 | {RACE} | [Источник]({URL}) | {FRAGMENT} | {DAY} |', body)
                self.assertNotIn('Российский старт', body)

    def test_repeated_loss_and_outages_keep_first_day_and_recovery_clears_block(self):
        alerts = self.scan(self.source())
        next_day = '2026-12-14'
        repeated = self.scan(self.source(next_day), previous=alerts)
        self.assertEqual(repeated['221']['since'], DAY)
        outage = dict(self.source(next_day), error_phase='download', error='timeout')
        self.assertEqual(self.scan(outage), {})
        self.assertEqual(self.scan(outage, previous=repeated), repeated)
        self.assertEqual(self.scan(self.source(found=True), previous=repeated), repeated)
        reused = dict(self.source('2026-12-15', found=True), reused=True)
        self.assertEqual(self.scan(reused, previous=repeated), repeated)
        recovered = self.scan(self.source('2026-12-15', found=True), previous=repeated)
        self.assertEqual(recovered, {})
        queue = dict(version=1, entries={}, abroad_date_alerts=recovered)
        self.assertFalse(prepare(queue, None, '2026-12-15')[1]['body'])
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            write_executor_queue(folder, queue, {})
            self.assertNotIn('Зарубежные старты', (folder/'executor-review.md').read_text(encoding='utf-8'))
