import unittest

from pilot.review_queue import review_bucket, review_counts, weekly_document, render_queue


def finding(key, field, current, proposed, source='regulation-schedule-86',
            rank=3, validation=None, start='2027-01-23'):
    if validation:
        proposed = {'needs_review': [{'url': 'https://example.org/rules.pdf',
                                       'validation': validation}]}
    return {
        'id': key, 'status': 'pending', 'category': 'change', 'race_id': 86,
        'race': 'Проверочный старт', 'field': field, 'start': start,
        'subject': '10 км', 'current': current, 'proposed': proposed,
        'last_seen': '2026-12-07T12:00:00Z',
        'observations': [{
            'source': source, 'url': 'https://example.org/rules.pdf',
            'value': proposed, 'rank': rank, 'decision': 'candidate',
            'evidence': 'Проверенное положение', 'checked_at': '2026-12-07T12:00:00Z',
        }],
    }


class ReviewPresentationTests(unittest.TestCase):
    def test_ready_requires_empty_field_and_uncontested_regulation(self):
        item = finding('86:slot_start:course-1', 'slot_start', None, '2027-01-23 20:00')
        self.assertEqual(review_bucket(item), 'ready')
        item['observations'].append(dict(item['observations'][0], value='2027-01-23 21:00'))
        self.assertEqual(review_bucket(item), 'conflict')
        item['observations'].pop()
        item['current'] = '2027-01-23 19:00'
        self.assertEqual(review_bucket(item), 'conflict')

    def test_uncertain_season_is_weekly_but_scan_is_daily(self):
        season = finding('4:regulation_changes:event', 'regulation_changes', {},
                         None, validation='season_unconfirmed')
        scan = finding('1:regulation_changes:event', 'regulation_changes', {},
                       None, validation='needs_ocr')
        self.assertTrue(weekly_document(season))
        self.assertFalse(weekly_document(scan))
        state = {'entries': {item['id']: item for item in (season, scan)}}
        counts = review_counts(state)
        self.assertEqual((counts['document'], counts['weekly'], counts['daily']), (2, 1, 1))
        self.assertIn('еженедельной сводке', render_queue(state))
        self.assertIn('4:regulation_changes:event', render_queue(state, weekly=True))
        self.assertNotIn('1:regulation_changes:event', render_queue(state, weekly=True))

    def test_groups_sort_by_start_and_keep_every_question(self):
        late = finding('late', 'slot_start', None, '2027-06-01 10:00', start='2027-06-01')
        early = finding('early', 'time_limit_min', None, 60, start='2027-01-01')
        conflict = finding('conflict', 'slot_start', '2027-02-01 10:00',
                           '2027-02-01 11:00', rank=1, start='2027-02-01')
        state = {'entries': {item['id']: item for item in (late, early, conflict)}}
        output = render_queue(state)
        self.assertLess(output.index('early'), output.index('late'))
        for item in state['entries'].values():
            self.assertEqual(output.count('| ' + item['id'] + ' |'), 1)


if __name__ == '__main__':
    unittest.main()
