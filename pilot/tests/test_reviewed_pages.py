"""Российский старт без площадки и разборщика: сверка по фрагментам официальных страниц (16.12.2026)."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from pilot import race_additions
from pilot.abroad_additions import check_profile
from pilot.tests.test_reserved_race_ids import RACES, auto_addition, profile, verify

URL = 'https://summer.example.ru/'
DATE = 'Фестиваль 12–14 июня 2027'


def domestic(rid):
    """Профиль reviewed_pages: как зарубежный, но с российским регионом."""
    base = profile(rid)
    columns = base['row'].split('|')
    columns[3], columns[8], columns[14] = 'KLU', f'Летний фестиваль {rid}', URL
    return dict(provider='reviewed_pages', row='|'.join(columns), detail=dict(state='planned'),
                distance_ids=[], url=URL, date_fragment=DATE, pages=[dict(url=URL, fragments=[DATE, 'TRAIL 50 48,2 км'])])


def page(*fragments):
    return ('<html><body><p>' + '</p><p>'.join(fragments) + '</p></body></html>').encode()


class ReviewedPagesTests(unittest.TestCase):
    def test_profile_is_only_for_russian_regions_and_abroad_only_for_foreign(self):
        check_profile(domestic(2))
        foreign = domestic(2)
        foreign['row'] = foreign['row'].replace('|KLU|', '|W-FRA|')
        with self.assertRaisesRegex(ValueError, 'российского региона'):
            check_profile(foreign)
        abroad = deepcopy(domestic(2))
        abroad['provider'] = 'reviewed_abroad'
        with self.assertRaisesRegex(ValueError, 'зарубежного'):
            check_profile(abroad)
        for change in (lambda p: p.update(pages=[]), lambda p: p.update(date_fragment='2027'),
                       lambda p: p['pages'][0].update(url='http://summer.example.ru/')):
            broken = domestic(2)
            change(broken)
            with self.assertRaises(ValueError):
                check_profile(broken)

    def test_number_is_reserved_and_data_must_match_profile(self):
        known = {'2': domestic(2)}
        self.assertEqual(race_additions.reserved_race_ids({1}, known=known), {2})
        self.assertEqual(race_additions.next_race_id({1}, known=known), 3)
        self.assertEqual([a['race_id'] for a in verify(RACES, [known['2']], known)], [2])
        changed = deepcopy(known['2'])
        changed['detail'] = dict(state='open')
        with self.assertRaisesRegex(ValueError, 'не совпадает'):
            verify(RACES, [changed], known)
        self.assertEqual([a['race_id'] for a in verify(RACES, [auto_addition(3)['new']], known)], [3])

    def test_pages_are_read_again_and_daily_check_uses_date_fragment(self):
        p = domestic(2)
        proof = race_additions.confirm(dict(race_id=2, profile=p), lambda url: page(DATE, 'TRAIL 50 48,2 км'))
        self.assertEqual(proof['pages'][0]['url'], URL)
        with self.assertRaises(ValueError):
            race_additions.confirm(dict(race_id=2, profile=p), lambda url: page(DATE))
        baseline = dict(dates=['2027-05-01', '2027-05-01'])
        fields = race_additions.parse_announcement(page(DATE), baseline, profile=p)
        self.assertEqual(fields[0]['field'], 'date_range')

    def test_autopilot_never_adds_it_and_daily_source_exists(self):
        p = domestic(2)
        with patch.object(race_additions, 'profiles', return_value={'2': p}):
            result = race_additions.prepare(dict(active=[], entries={}), RACES, {}, {'races': {'1': []}})
            self.assertEqual((result['additions'], result['blocked']), ([], []))
            name = p['row'].split('|')[8]
            sources = race_additions.definitions({name: dict(id=2)})
        self.assertEqual([s.key for s in sources], ['announcement-2'])


class OfficialFirstPageTests(unittest.TestCase):
    def test_aggregator_cannot_be_the_first_page(self):
        p = domestic(2)
        p['url'] = p['pages'][0]['url'] = 'https://probeg.org/event/1/'
        with self.assertRaisesRegex(ValueError, 'не агрегатор'):
            check_profile(p)
        p['pages'].append(dict(url=URL, fragments=[DATE]))
        with self.assertRaisesRegex(ValueError, 'не агрегатор'):
            check_profile(p)
        p['pages'].reverse()
        p['url'] = URL
        check_profile(p)  # агрегатор допустим как дополнительная страница

    def test_exceptions_are_bound_to_number_and_name(self):
        from pilot.abroad_additions import AGGREGATOR_EXCEPTIONS
        p = domestic(259)
        p['url'] = p['pages'][0]['url'] = 'https://probeg.org/event/1/'
        p['row'] = p['row'].replace('Летний фестиваль 259', AGGREGATOR_EXCEPTIONS['259'])
        check_profile(p)
        p['row'] = p['row'].replace(AGGREGATOR_EXCEPTIONS['259'], 'Другой старт')
        with self.assertRaisesRegex(ValueError, 'не агрегатор'):
            check_profile(p)
        self.assertEqual(set(AGGREGATOR_EXCEPTIONS), {'259', '260', '261'})  # список не растёт

    def test_real_profiles_follow_the_rule(self):
        for rid, p in race_additions.profiles().items():
            if p.get('provider') == 'reviewed_pages':
                with self.subTest(rid=rid):
                    check_profile(p)


def updates(old, new, known):
    """reviewed_updates на одном старте №2: old/new — (row, detail, ids)."""
    import json
    from pilot.validate_draft_courses import catalogue
    def files(state):
        row, detail, ids = state
        name = row.split('|')[8]
        return {'work/races.txt': row + '\n', 'work/race_details.json': json.dumps({name: detail}),
                'work/distance_ids.json': json.dumps({'races': {'2': ids}})}
    data = {('base', k): v for k, v in files(old).items()} | {('head', k): v for k, v in files(new).items()}
    def cat(state):
        return catalogue(state[0] + '\n', {state[0].split('|')[8]: state[1]})
    with (patch.object(race_additions, 'profiles', return_value=known),
          patch.object(race_additions, 'read', side_effect=lambda ref, path: data[ref, path])):
        return race_additions.reviewed_updates('base', 'head', cat(old), cat(new))


class RussianReviewedUpdateTests(unittest.TestCase):
    def setUp(self):
        self.old = domestic(2)
        self.old['detail'] = dict(state='unknown', slots=[dict(id=1, km=10, name='10 км', legacyKeys=[[10, '10 км']])])
        self.old['distance_ids'] = [1]
        self.new = deepcopy(self.old)
        self.new['detail'] = dict(state='open', description='Новый текст', slots=[
            *self.old['detail']['slots'], dict(id=2, km=5, name='5 км', legacyKeys=[[5, '5 км']])])
        self.new['distance_ids'] = [1, 2]

    def state(self, p):
        return p['row'], p['detail'], p['distance_ids']

    def test_exact_profile_update_is_confirmed_by_profile_pages(self):
        result = updates(self.state(self.old), self.state(self.new), {'2': self.new})
        self.assertEqual([u['race_id'] for u in result], [2])

    def test_other_changes_go_to_regular_checks(self):
        changed = deepcopy(self.new)
        changed['detail']['state'] = 'closed'
        self.assertEqual(updates(self.state(self.old), self.state(changed), {'2': self.new}), [])
        self.assertEqual(updates(self.state(self.old), self.state(self.new), {}), [])

    def test_permanent_distance_ids_are_kept(self):
        broken = deepcopy(self.new)
        broken['detail']['slots'] = broken['detail']['slots'][1:]
        broken['distance_ids'] = [2]
        with self.assertRaises(ValueError):
            updates(self.state(self.old), self.state(broken), {'2': broken})


if __name__ == '__main__':
    unittest.main()
