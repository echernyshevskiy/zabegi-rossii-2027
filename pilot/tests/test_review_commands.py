import unittest

from pilot.review_commands import apply_comment, select_entries


def item(key, race_id, source, url, *, status='pending'):
    return {
        'id': key, 'race_id': race_id, 'status': status, 'field': 'slot_start',
        'current': None, 'proposed': '2027-01-23 20:00', 'revision': key + '-revision',
        'observations': [{
            'source': source, 'url': url, 'document_edition': 'sha-1',
            'rank': 3, 'decision': 'candidate', 'value': '2027-01-23 20:00',
        }],
    }


class ReviewCommandTests(unittest.TestCase):
    def setUp(self):
        self.queue = {'entries': {
            '86:slot_start:course-1': item('86:slot_start:course-1', 86,
                                           'regulation-schedule-86', 'https://example.org/rules'),
            '86:slot_start:course-2': item('86:slot_start:course-2', 86,
                                           'regulation-schedule-86', 'https://example.org/rules'),
            '67:slot_start:course-1': item('67:slot_start:course-1', 67,
                                           'regulation-schedule-67', 'https://example.org/other'),
        }}

    def test_group_accepts_one_document_with_one_comment(self):
        before = {'old': {'outcome': 'dismiss'}}
        updated, selected = apply_comment(self.queue, before,
                                          'принять 86:regulation-schedule-86',
                                          'https://github.com/owner/repo/issues/1#comment')
        self.assertEqual(len(selected), 2)
        self.assertEqual(updated['old'], before['old'])
        self.assertEqual(updated[selected[0]]['revision'], selected[0] + '-revision')
        self.assertEqual(updated[selected[1]]['outcome'], 'approve')
        self.assertNotIn('67:slot_start:course-1', updated)

    def test_existing_approval_for_the_same_revision_is_a_no_op(self):
        existing = {
            key: {'revision': row['revision'], 'outcome': 'approve',
                  'note': 'Уже подтверждено', 'url': row['observations'][0]['url']}
            for key, row in self.queue['entries'].items() if row['race_id'] == 86
        }
        updated, selected = apply_comment(self.queue, existing,
                                          'принять 86:regulation-schedule-86',
                                          'https://github.com/owner/repo/issues/1#comment')
        self.assertEqual(updated, existing)
        self.assertEqual(selected, [])

    def test_reject_one_question(self):
        updated, selected = apply_comment(self.queue, {}, 'отклонить 86:slot_start:course-1',
                                          'https://github.com/owner/repo/issues/1#comment')
        self.assertEqual(selected, ['86:slot_start:course-1'])
        self.assertEqual(updated[selected[0]]['outcome'], 'dismiss')

    def test_group_fails_on_mixed_documents(self):
        self.queue['entries']['86:slot_start:course-2']['observations'][0]['url'] = 'https://example.org/other'
        with self.assertRaises(ValueError):
            select_entries(self.queue, 'принять 86:regulation-schedule-86')

    def test_closed_question_cannot_be_decided_again(self):
        self.queue['entries']['86:slot_start:course-1']['status'] = 'approved'
        with self.assertRaises(ValueError):
            select_entries(self.queue, 'принять 86:slot_start:course-1')


if __name__ == '__main__':
    unittest.main()
