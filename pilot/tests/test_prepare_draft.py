import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import ROOT, SOURCES, make_field
from pilot.prepare_draft import draft_id, main, propose_prices, render_summary, render_draft_body


MYRACE = SOURCES[0]
ARCTIC = SOURCES[1]


def report_for(source=MYRACE, *, km=5.8, old=4000, new=4500):
    return {'input': 'live', 'sources': [{
        'source': source.key, 'race': source.race, 'url': source.url,
        'checked_at': '2026-12-03T10:00:00+00:00', 'fields': [
            make_field('date_range', ['2027-04-25'] * 2, ['2027-04-25'] * 2, '25 апреля 2027'),
            dict(make_field('price_rub', new, old, f'{new} ₽', 'Basic'), slot_km=km,slot_id=1),
        ],
    }]}


class DraftChecks(unittest.TestCase):
    def test_course_facts_show_the_target_distance(self):
        body=render_draft_body([dict(race='Example',field='time_limit_min',subject='10 км',old=None,new=90,url='https://example.org')],'',{'entries':{}})
        self.assertIn('Лимит времени, мин · 10 км',body)

    def test_draft_body_is_bounded_and_links_to_full_evidence(self):
        rows=[dict(race='Example '+str(i),km=5,old=4000,new=4500,url='https://example.org/'+('a'*200)) for i in range(1000)]
        body=render_draft_body(rows,'https://github.com/owner/repo/actions/runs/123',{'entries':{}})
        self.assertLess(len(body),50000)
        self.assertIn('полный список',body)
        self.assertIn('/blob/pilot/review-state/README.md',body)
        self.assertTrue(body.endswith('\n'))

    def setUp(self):
        self.details = load_baselines()  # снимок каталога, не живые данные
        self.report = report_for()

    def test_summary_reports_registration_signals_separately(self):
        self.report['coverage'] = {'monitored_races': 2, 'catalog_races': 10,
                                   'check_status': {'observed': 4, 'signal': 1, 'error': 1},
                                   'registration_checks': {'observed': 1, 'signal': 1, 'error': 1}}
        self.report['sources'][0]['checks'] = {'registration': 'signal'}
        summary = render_summary(self.report, [])
        self.assertIn('**4 из 6**', summary)
        self.assertIn('| 1 | 1 | 0 | 0 | 1 |', summary)
        self.assertIn('| Данные получены | Только сигнал |', summary)

    def test_only_one_existing_price_changes(self):
        original = copy.deepcopy(self.details)
        prior = original[MYRACE.race]['slots'][0]
        expected = [{'race': MYRACE.race, 'km': 5.8, 'slot_id':1, 'old': 4000, 'new': 4500, 'source': MYRACE.key,
                     'url': MYRACE.url, 'checked_at': self.report['sources'][0]['checked_at']}]
        self.assertEqual(propose_prices(self.report, self.details), expected)
        prior['price'] = 4500
        self.assertEqual(self.details, original)
        self.assertIn('| 5.8 км | 4000 | 4500 |', render_summary(self.report, expected))

    def test_incomplete_source_cannot_mutate_prices_but_others_can(self):
        original = copy.deepcopy(self.details)
        self.report['sources'][0]['error'] = 'Empty response'
        self.report['sources'] += report_for(ARCTIC, km=3, old=1200, new=1300)['sources']
        proposed = propose_prices(self.report, self.details)
        self.assertEqual([item['race'] for item in proposed], [ARCTIC.race])
        self.assertEqual(self.details[MYRACE.race], original[MYRACE.race])
        summary = render_summary(self.report, proposed)
        self.assertIn('Ошибки источников', summary)
        self.assertIn('Empty response', summary)

    def test_stale_price_missing_price_and_zero_do_not_make_a_draft(self):
        for changes in ({'old': 3999}, {'old': None}, {'new': 0}, {'new': 4000}, {'new': False},
                        {'new': 40000}, {'new': 399}):
            with self.subTest(changes=changes):
                self.assertEqual(propose_prices(report_for(**changes), self.details), [])
                self.assertEqual(self.details[MYRACE.race]['slots'][0]['price'], 4000)

    def test_duplicate_targets_are_left_for_review(self):
        self.report['sources'][0]['fields'].extend(report_for(new=5000)['sources'][0]['fields'][1:])
        self.assertEqual(propose_prices(self.report, self.details), [])
        summary = render_summary(self.report, [])
        self.assertIn('Вопросы для проверки', summary)
        self.assertIn('| 4000 | 4500 (', summary)
        self.assertIn('<br>5000 (', summary)
        self.assertIn('Требуют решения — **1**', summary)

    def test_auto_mode_does_not_mix_unapproved_prices_or_automatic_targets_into_manual_pr(self):
        self.assertEqual(propose_prices(self.report, self.details, approved_only=True), [])
        sid = self.details[MYRACE.race]['slots'][0]['id']
        self.assertEqual(propose_prices(self.report, self.details,
                         exclude={(MYRACE.race, 'price_rub', sid)}), [])

    def test_first_price_needs_editorial_approval_and_fresh_matching_value(self):
        from pilot.review_queue import update_queue
        baselines = load_baselines()
        baselines[MYRACE.race]['prices'][5.8] = None
        self.details[MYRACE.race]['slots'][0].pop('price')
        report = report_for(old=None)
        queue, _ = update_queue(report, baselines, {}, {})
        key = f"{baselines[MYRACE.race]['id']}:price_rub:course-1"
        item = queue['entries'][key]
        self.assertEqual(item['status'], 'pending')
        self.assertEqual(propose_prices(report, self.details, queue=queue, baselines=baselines), [])
        decisions = {key: {'outcome': 'approve', 'revision': item['revision']}}
        approved, _ = update_queue(report, baselines, queue, decisions)
        self.assertEqual(approved['entries'][key]['status'], 'approved')
        changed = copy.deepcopy(report)
        changed['sources'][0]['fields'][1]['observed'] = 4600
        self.assertEqual(propose_prices(changed, self.details, queue=approved, baselines=baselines), [])
        reopened, _ = update_queue(changed, baselines, approved, decisions)
        self.assertEqual(reopened['entries'][key]['status'], 'pending')
        expired = copy.deepcopy(report)
        expired['day'] = '2027-01-01'
        expired['sources'][0]['fields'][1]['valid_through'] = '2026-12-31'
        self.assertEqual(propose_prices(expired, self.details, queue=approved, baselines=baselines), [])
        proposed = propose_prices(report, self.details, queue=approved, baselines=baselines)
        self.assertEqual(len(proposed), 1)
        self.assertEqual(proposed[0]['old'], None)
        self.assertEqual(self.details[MYRACE.race]['slots'][0]['price'], 4500)

    def test_date_move_and_wrong_source_are_left_for_review(self):
        date_field = self.report['sources'][0]['fields'][0]
        date_field.update(decision='candidate', observed=['2027-04-26'] * 2)
        self.assertEqual(propose_prices(self.report, self.details), [])
        self.report = report_for()
        self.report['sources'][0]['url'] = 'https://example.org/other-event'
        self.assertEqual(propose_prices(self.report, self.details), [])

    def test_same_price_change_has_same_draft_id_on_another_day(self):
        first = propose_prices(self.report, copy.deepcopy(self.details))
        self.report['sources'][0]['checked_at'] = '2026-12-04T10:00:00+00:00'
        second = propose_prices(self.report, copy.deepcopy(self.details))
        self.assertEqual(draft_id(first), draft_id(second))

    def test_cli_writes_a_separate_snapshot_and_refuses_saved_responses(self):
        baseline = ROOT / 'work/race_details.json'
        expected = baseline.read_bytes()
        # main() читает живой каталог, поэтому цену берём оттуда, а не константой.
        slots = json.loads(expected.decode('utf-8-sig'))[MYRACE.race]['slots']
        current = next(slot['price'] for slot in slots if slot['id'] == 1)
        self.report = report_for(old=current, new=current + 500)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            report_file = path / 'input.json'
            argv = ['prepare_draft', '--report', str(report_file), '--out-dir', str(path)]
            executor = path / 'executor-review.md'
            executor.write_text('Устаревшая строка', encoding='utf-8')
            report_file.write_text(json.dumps(self.report), encoding='utf-8')
            with patch('sys.argv', argv):
                main()
            self.assertEqual(baseline.read_bytes(), expected)
            self.assertEqual(len((path / 'draft-key.txt').read_text().strip()), 64)
            self.assertTrue((path / 'race_details.json').is_file())
            self.assertIn('Рабочая очередь исполнителя', executor.read_text(encoding='utf-8'))
            self.assertNotIn('Устаревшая строка', executor.read_text(encoding='utf-8'))
            self.assertFalse((path / 'daily-digest.md').exists())
            report_file.write_text(json.dumps(report_for(old=current, new=current)), encoding='utf-8')
            with patch('sys.argv', argv):
                main()
            self.assertFalse((path / 'draft-key.txt').exists())
            self.assertFalse((path / 'race_details.json').exists())
            report_file.write_text(json.dumps(dict(self.report, input='fixtures')), encoding='utf-8')
            with patch('sys.argv', argv), self.assertRaises(ValueError):
                main()
