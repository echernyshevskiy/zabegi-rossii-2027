import json
import tempfile
import unittest
from pathlib import Path

from pilot.tier_monitor import fetch_team_priority, team_ids, team_marked_ids


BASELINES = {
    'A': {'id': 1, 'slots': []},
    'B': {'id': 2, 'slots': [{'id': 1, 'km': 5, 'supportPoint': True}]},
    'C': {'id': 3, 'slots': []},
}


class TeamPriorityTest(unittest.TestCase):
    def test_marked_races_from_public_counts(self):
        data = {'ok': True, 'races': {
            '1': {'want': {'count': 2}, 'run': {'count': 0}},
            '3': {'want': {'count': 0}, 'run': {'count': 0}},
            '7': {'want': {'count': 0}, 'run': {'count': 1}},
            'x': {'want': {'count': 5}},
        }, 'supportPoints': [{'raceId': 9, 'distanceId': 1}]}
        self.assertEqual(team_marked_ids(data), {1, 7, 9})

    def test_schema_change_is_rejected(self):
        with self.assertRaises(ValueError):
            team_marked_ids({'ok': False})

    def test_failed_read_removes_stale_file_and_keeps_card_support_points(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'team.json'
            path.write_text(json.dumps({'race_ids': [1, 3]}), encoding='utf-8')
            self.assertEqual(team_ids(BASELINES, path), {1, 2, 3})
            def broken(url):
                raise OSError('offline')
            self.assertFalse(fetch_team_priority(broken, path)['ok'])
            self.assertFalse(path.exists())
            self.assertEqual(team_ids(BASELINES, path), {2})

    def test_fetch_writes_only_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'team.json'
            result = fetch_team_priority(lambda url: {'ok': True, 'races': {'3': {'run': {'count': 1}}}}, path)
            self.assertEqual(result, {'ok': True, 'count': 1})
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'race_ids': [3]})
            self.assertEqual(team_ids(BASELINES, path), {2, 3})


if __name__ == '__main__':
    unittest.main()
