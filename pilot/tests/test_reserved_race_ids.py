"""Numbering between the trusted foreign profile PR and its data PR."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from pilot import new_races, proposal_validation, race_additions
from pilot.discovery_primary import fingerprint
from pilot.new_race_commands import build, fresh
from pilot.tests.test_new_races import NOW, RACES, ROUTE, candidate, card, payload, raw
from pilot.validate_draft_courses import catalogue


def profile(rid, *, abroad=True):
    columns = RACES.strip().split('|')
    columns[0] = str(rid)
    columns[3] = 'W-FRA' if abroad else 'MOS'
    columns[8] = f'Example Marathon {rid}' if abroad else f'Сверенный старт {rid}'
    url = f'https://example.org/race/{rid}'
    columns[14] = url
    row = '|'.join(columns)
    if abroad:
        date = 'May 1, 2027'
        return dict(provider='reviewed_abroad', row=row, detail=dict(state='planned', utcOffset='+02:00'),
                    distance_ids=[], url=url, date_fragment=date, pages=[dict(url=url, fragments=[date])])
    return dict(provider='reviewed_html', html_kind='otime', review_sha256='a' * 64,
                row=row, detail=dict(state='planned'), distance_ids=[], url=url)


def reservations():
    return {str(rid): profile(rid) for rid in range(2, 7)}


def auto_addition(rid):
    return new_races.change(card(), rid, '2026-12-10', ROUTE, NOW.isoformat())


def verify(base_rows, cards, known):
    head_rows = base_rows + ''.join(c['row'] + '\n' for c in cards)
    details = {c['row'].split('|')[8]: c['detail'] for c in cards}
    ids = {c['row'].split('|')[0]: c['distance_ids'] for c in cards}
    data = {
        ('base', 'work/races.txt'): base_rows,
        ('base', 'work/race_details.json'): '{}',
        ('head', 'work/races.txt'): head_rows,
        ('head', 'work/race_details.json'): json.dumps(details),
        ('head', 'work/distance_ids.json'): json.dumps({'races': ids}),
        ('head', 'work/map_locations.json'): '{}',
    }
    with (patch.object(race_additions, 'profiles', return_value=known),
          patch.object(race_additions, 'read', side_effect=lambda ref, path: data[ref, path])):
        return race_additions.verify_structure('base', 'head', catalogue(base_rows, {}), catalogue(head_rows, details))


class ReservedRaceIdTests(unittest.TestCase):
    def test_reservations_follow_profiles_and_catalogue(self):
        known = dict(reservations(), **{'10': profile(10, abroad=False)})
        self.assertEqual(race_additions.reserved_race_ids({1}, known=known), {2, 3, 4, 5, 6})
        published = {1, 2}
        self.assertEqual(race_additions.reserved_race_ids(published, known=known), {3, 4, 5, 6})
        del known['6']
        self.assertEqual(race_additions.reserved_race_ids(published, known=known), {3, 4, 5})
        self.assertEqual(race_additions.next_race_id(published, known=known), 6)

    def test_update_assigns_two_consecutive_numbers_above_reservations(self):
        for known, expected in [(reservations(), [7, 8]), ({}, [2, 3])]:
            with self.subTest(expected=expected):
                queue, routes, pages = self.batch()
                with (patch.object(race_additions, 'profiles', return_value=known),
                      patch.object(new_races, 'target', side_effect=lambda row: routes[row['id']])):
                    _, changes = new_races.update(queue, {}, RACES, {}, fetch=pages.__getitem__, now=NOW)
                self.assertEqual([c['race_id'] for c in changes], expected)

    def test_owner_command_builds_both_cards_above_reservations(self):
        files = {'work/races.txt': RACES, 'work/race_details.json': '{}', 'work/distance_ids.json': '{"races": {"1": []}}'}
        for known, expected in [(reservations(), [7, 8]), ({}, [2, 3])]:
            with self.subTest(expected=expected):
                queue, routes, pages = self.batch()
                entries = [dict(number=n, row=row, revision='r', list_sha='a' * 40)
                           for n, row in enumerate(queue['entries'].values(), 1)]
                with (patch.object(race_additions, 'profiles', return_value=known),
                      patch.object(new_races, 'target', side_effect=lambda row: routes[row['id']])):
                    selected = fresh(entries, files, fetch=pages.__getitem__, now=NOW)
                    self.assertEqual([c['race_id'] for c in selected], expected)
                    output, _ = build(selected, files)
                self.assertEqual(list(catalogue(output['work/races.txt'], {})), [1, *expected])

    def test_preflight_reassigns_after_rejecting_a_candidate(self):
        queue, routes, pages = self.batch()
        baselines = {row['name']: row for row in catalogue(RACES, {}).values()}
        with (patch.object(race_additions, 'profiles', return_value=reservations()),
              patch.object(new_races, 'target', side_effect=lambda row: routes[row['id']]),
              patch.object(proposal_validation, 'failures', side_effect=[['rejected for test'], []]),
              patch.object(proposal_validation, 'validate_files', return_value=[])):
            _, changes = new_races.update(queue, {}, RACES, {}, fetch=pages.__getitem__, now=NOW)
            accepted, rejected = proposal_validation.partition({'day': '2026-12-10'}, changes, baselines, {}, RACES)
        self.assertEqual([c['race_id'] for c in rejected], [7])
        self.assertEqual([c['race_id'] for c in accepted], [7])
        self.assertEqual(accepted[0]['race'], changes[1]['race'])
        self.assertTrue(accepted[0]['new']['row'].startswith('7|'))

    def test_foreign_data_can_fill_reserved_holes_after_a_russian_addition(self):
        known = reservations()
        base_rows = RACES + auto_addition(7)['new']['row'] + '\n'
        self.assertEqual([a['race_id'] for a in verify(base_rows, list(known.values()), known)], list(range(2, 7)))
        changed = deepcopy(known['2'])
        changed['row'] = changed['row'].replace('Example Marathon', 'Wrong Marathon')
        with self.assertRaisesRegex(ValueError, 'не совпадает'):
            verify(base_rows, [changed], known)
        for rid in (2, 9):
            with self.subTest(rid=rid), self.assertRaisesRegex(ValueError, 'Неверный ID'):
                verify(base_rows, [auto_addition(rid)['new']], known)

    def test_automatic_and_reviewed_russian_starts_use_same_sequence(self):
        known = dict(reservations(), **{'7': profile(7, abroad=False)})
        batch = [known['2'], known['7'], auto_addition(8)['new']]
        self.assertEqual([a['race_id'] for a in verify(RACES, batch, known)], [2, 7, 8])
        self.assertEqual([a['race_id'] for a in verify(RACES, [auto_addition(7)['new']], known)], [7])
        for rid in (2, 8):
            with self.subTest(rid=rid):
                with self.assertRaises(ValueError):
                    verify(RACES, [auto_addition(rid)['new']], known)
                reviewed = profile(rid, abroad=False)
                with self.assertRaises(ValueError):
                    verify(RACES, [reviewed], dict(reservations(), **{str(rid): reviewed}))
        with self.assertRaisesRegex(ValueError, 'Пропуск номера'):
            verify(RACES, [auto_addition(7)['new']], {'6': known['6']})

    def test_prepare_starts_after_reservations(self):
        domestic = profile(7, abroad=False)
        facts = dict(dates=['2027-05-01'] * 2)
        domestic['facts_sha256'] = fingerprint(facts)
        proof = dict(url=domestic['url'], facts=facts, facts_sha256=domestic['facts_sha256'],
                     checked_at=NOW.isoformat(), candidate_signature='test')
        state = dict(active=['ru'], entries={'ru': dict(latest=dict(url=domestic['url'], status='confirmed_core'),
                                                        last_success=proof)})
        with patch.object(race_additions, 'profiles', return_value=dict(reservations(), **{'7': domestic})):
            result = race_additions.prepare(state, RACES, {}, {'races': {'1': []}}, now=NOW)
        self.assertEqual([a['race_id'] for a in result['additions']], [7])
        self.assertEqual(result['blocked'], [])

    @staticmethod
    def batch():
        route2 = dict(ROUTE, code='Second2027', url=ROUTE['url'].replace('Test2027', 'Second2027'),
                      name='Зимний городской забег')
        routes = {'a': ROUTE, 'b': route2}
        queue = dict(entries={key: dict(candidate(key), race=route['name']) for key, route in routes.items()})
        pages = {ROUTE['url']: raw(), route2['url']: raw(dict(payload(), code=route2['code'], title=route2['name']))}
        return queue, routes, pages
