"""Автослияние PR с ориентирами: только новые проверенные точки и только после проверок."""
import json
import unittest
from unittest.mock import patch

from pilot import map_points_finish as m
from pilot.map_points import load_regions

REGIONS = load_regions()
ROWS = '\n'.join([
    '1|01-01||MOS|55.7|37.5|A|R|С координатами|Москва|Орг||||',
    '2|01-02||MOS|||A|R|Ждёт точки|Москва, парк Сосенки|Орг||||',
    '3|01-03||MOS|||A|R|Уже с точкой|Москва|Орг||||',
    '4|01-04||W-JPN|||A|R|Токио|Токио|Орг||||',
])
BEFORE = {'3': dict(lat=55.75, lon=37.62, precision='venue', source='https://example.org/plan')}
POINT = dict(lat=55.62, lon=37.6, precision='area', auto=True, source='https://www.openstreetmap.org/way/123')
SLUG = 'zabegi-bot'
BRANCH = 'pilot/map-points-' + 'a' * 64
MAIN, FORK, HEAD = 'm' * 40, 'f' * 40, 'h' * 40
PARK = dict(osm_type='way', osm_id=123, lat='55.62', lon='37.6', category='leisure', type='park',
            addresstype='park', name='Парк Сосенки', display_name='Парк Сосенки, район Котловка, Москва')
REQUIRED = ('build-and-test', 'Current catalogue prices', 'Current registration status',
            'Current schedule and course facts')


def after(**changes):
    return {**BEFORE, '2': dict(POINT, **changes)}


class Refusal(unittest.TestCase):
    def check(self, new, before=BEFORE, rows=ROWS):
        return m.refusal(before, new, rows, REGIONS)

    def test_new_landmark_inside_the_region_is_accepted(self):
        self.assertIsNone(self.check(after()))

    def test_crimea_point_is_read_the_same_way_as_in_the_search(self):
        """22.12.2026: Крым есть в контурах `load_regions`, поэтому автослияние понимает его точки так же, как поиск."""
        rows = ROWS + '\n5|03-21||CR|||U|C|Симферопольский полумарафон|Симферополь|Орг||||'
        point = dict(POINT, lat=44.952146, lon=34.102486, source='https://www.openstreetmap.org/relation/3030295')
        self.assertIsNone(self.check({**BEFORE, '5': point}, rows=rows))
        self.assertEqual(self.check({**BEFORE, '5': dict(point, lat=55.75, lon=37.62)}, rows=rows),
                         '№5: точка вне региона старта')
        city = dict(osm_type='relation', osm_id=3030295, lat='44.952146', lon='34.102486', category='place',
                    type='city', addresstype='city', name='Симферополь',
                    display_name='Симферополь, городской округ Симферополь, Республика Крым')
        self.assertIsNone(m.osm_refusal(BEFORE, {**BEFORE, '5': point}, rows, REGIONS,
                                        fetch=lambda url: [city]))

    def test_everything_else_waits_for_the_owner(self):
        cases = {
            'прежняя точка изменена': {**after(), '3': dict(BEFORE['3'], lat=55.8)},
            'прежняя точка удалена': {'2': POINT},
            'нет новых точек': dict(BEFORE),
            'точная площадка, а не ориентир': after(precision='venue'),
            'нет пометки auto': {**BEFORE, '2': {k: v for k, v in POINT.items() if k != 'auto'} | {'auto': False}},
            'лишнее поле': after(note='x'),
            'источник не OSM': after(source='https://example.org/way/1'),
            'вне региона': after(lat=59.94, lon=30.31),
            'не число': after(lat='55.6'),
            'старт с координатами в races.txt': {**after(), '1': POINT},
            'зарубежный старт': {**after(), '4': dict(POINT, lat=35.68, lon=139.76)},
            'неизвестный старт': {**after(), '99': POINT},
        }
        for name, new in cases.items():
            with self.subTest(name):
                self.assertIsNotNone(self.check(new))


def pr(**changes):
    value = dict(number=490, url='https://example.org/pr/490', state='OPEN', isDraft=False,
                 author={'login': 'app/' + SLUG, 'is_bot': True}, headRefName=BRANCH, headRefOid=HEAD,
                 baseRefName='main', baseRefOid=MAIN, isCrossRepository=False, mergeStateStatus='CLEAN',
                 autoMergeRequest=None,
                 statusCheckRollup=[dict(__typename='StatusContext', context=name, state='SUCCESS')
                                    for name in REQUIRED])
    value.update(changes)
    return value


class Finish(unittest.TestCase):
    def run_finish(self, current=None, files=(m.FILE,), main_points=None, new=None, enabled='on', merged=True,
                   osm=(PARK,)):
        current = current or pr()
        calls = []
        files_at = {FORK: json.dumps(BEFORE), MAIN: json.dumps(BEFORE if main_points is None else main_points),
                    HEAD: json.dumps(after() if new is None else new)}

        def command(*args):
            calls.append(args)
            if args[:3] == ('gh', 'pr', 'list'):
                return json.dumps([current])
            return ''

        def git(*args):
            if args[0] == 'ls-remote':
                return MAIN + '\trefs/heads/main'
            if args[0] == 'merge-base':
                return FORK
            if args[0] == 'diff':
                return '\n'.join(files)
            if args[0] == 'show':
                ref, path = args[1].split(':', 1)
                return ROWS if path == 'work/races.txt' else files_at[ref]
            return ''

        views = iter([current, current, dict(current, state='MERGED' if merged else 'OPEN')])
        with patch.object(m, 'command', command), patch.object(m, 'git', git), \
                patch.object(m, 'view', lambda repo, n: next(views)), patch('builtins.print'):
            m.finish('owner/repo', SLUG, enabled, REGIONS, fetch=osm if callable(osm) else lambda url: list(osm))
        return [c for c in calls if c[:3] == ('gh', 'pr', 'merge')]

    def test_green_pr_with_only_new_landmarks_is_merged_at_its_head(self):
        merges = self.run_finish()
        self.assertEqual(merges, [('gh', 'pr', 'merge', '490', '--repo', 'owner/repo', '--auto', '--squash',
                                   '--match-head-commit', HEAD)])

    def test_switch_off_means_no_merge_and_no_api_calls(self):
        with patch.object(m, 'command') as command:
            m.finish('owner/repo', SLUG, 'off', REGIONS)
        command.assert_not_called()

    def test_red_or_pending_checks_wait(self):
        rollup = [dict(__typename='StatusContext', context=n, state='PENDING' if n == 'build-and-test' else 'SUCCESS')
                  for n in REQUIRED]
        self.assertEqual(self.run_finish(pr(statusCheckRollup=rollup, mergeStateStatus='BLOCKED')), [])

    def test_other_authors_branches_and_drafts_are_ignored(self):
        for current in (pr(author={'login': 'someone', 'is_bot': False}), pr(headRefName='pilot/map-points-x'),
                        pr(headRefName='pilot/auto-' + 'a' * 64), pr(isDraft=True), pr(isCrossRepository=True)):
            with self.subTest(current['headRefName']):
                self.assertEqual(self.run_finish(current), [])

    def test_other_files_or_moved_points_in_main_wait_for_the_owner(self):
        self.assertEqual(self.run_finish(files=(m.FILE, 'work/races.txt')), [])
        self.assertEqual(self.run_finish(main_points={**BEFORE, '2': POINT}), [])
        self.assertEqual(self.run_finish(new=after(lat=59.94, lon=30.31)), [])

    def test_osm_object_is_rechecked_before_merge(self):
        street = dict(PARK, category='highway', type='residential', name='Сосенская улица')
        moved = dict(PARK, lat='55.70')

        def offline(url):
            raise OSError('timeout')

        for name, osm in (('улица вместо парка', (street,)), ('объект сдвинут', (moved,)),
                          ('объекта нет', ()), ('OSM недоступен', offline)):
            with self.subTest(name):
                self.assertEqual(self.run_finish(osm=osm), [])

    def test_merge_that_did_not_complete_is_disarmed(self):
        current = pr()
        calls = []
        views = iter([current, current, dict(current, autoMergeRequest={'enabledAt': 'now'})])

        def command(*args):
            calls.append(args)
            return json.dumps([current]) if args[:3] == ('gh', 'pr', 'list') else ''

        def git(*args):
            return {'ls-remote': MAIN + '\tx', 'merge-base': FORK, 'diff': m.FILE}.get(args[0]) or (
                ROWS if args[1].endswith('races.txt') else json.dumps(after() if args[1].startswith(HEAD) else BEFORE))

        with patch.object(m, 'command', command), patch.object(m, 'git', git), \
                patch.object(m, 'view', lambda repo, n: next(views)), patch('builtins.print'):
            m.finish('owner/repo', SLUG, 'on', REGIONS, fetch=lambda url: [PARK])
        self.assertIn(('gh', 'pr', 'merge', '490', '--repo', 'owner/repo', '--disable-auto'), calls)


if __name__ == '__main__':
    unittest.main()
