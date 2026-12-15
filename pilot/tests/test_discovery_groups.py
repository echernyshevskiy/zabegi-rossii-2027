from copy import deepcopy
from unittest import TestCase

from pilot.check_sources import load_baselines, make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import classified_discoveries, update_queue


STAMP = '2026-12-09T18:00:00Z'


def source(key='firstbegovoy-index', *, name='Пробег «Крещенские морозы»',
           place='Ростов-на-Дону', day='2027-01-19', url=None):
    url = url or ('https://1begovoy.ru/events/frost' if key.startswith('first') else
                  'https://probeg.org/event/999999/' if key == 'probeg-index' else
                  'https://get.run/races/europe/russia/frost/')
    lead = dict(name=name, date=day, place=place, link=url, distances='5 км',
                category='new', race_id=None, possible_matches=[])
    return dict(source=key, url=url, race=None, checked_at=STAMP,
                fields=[make_field('race_lead', lead, None, name)])


def pending(state):
    return {k: v for k, v in state['entries'].items() if v['status'] == 'pending'}


class DiscoveryGroupingTests(TestCase):
    def update(self, *sources, previous=None, decisions=None):
        return update_queue({'sources': list(sources)}, load_baselines(), previous or {}, decisions or {})[0]

    def test_distinctive_name_date_city_keep_all_sources_in_one_record(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская', name='Крещенские морозы')
        state = self.update(a, b)
        self.assertEqual(len(pending(state)), 1)
        row = next(iter(pending(state).values()))
        self.assertEqual({o['source'] for o in row['observations']}, {a['source'], b['source']})
        self.assertEqual(len(row['discovery_members']), 2)
        self.assertEqual({o['value'] for o in row['observations']}, {'2027-01-19'})

    def test_repeat_order_and_source_outage_preserve_canonical_id(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        first = self.update(a, b)
        self.assertEqual(self.update(b, a, previous=first), first)
        failed = dict(a, error='timeout', fields=[])
        held = self.update(failed, b, previous=first)
        self.assertEqual(held, first)
        self.assertEqual(self.update(a, b, previous=held), first)

    def test_new_provider_during_old_provider_outage_does_not_create_duplicate(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        original = self.update(a)
        held = self.update(dict(a, error='timeout', fields=[]), b, previous=original)
        self.assertEqual(held, original)  # Last good identity survives, no fake fresh evidence.
        recovered = self.update(a, b, previous=held)
        self.assertEqual(set(pending(recovered)), set(pending(original)))
        self.assertEqual(len(next(iter(pending(recovered).values()))['observations']), 2)

    def test_legacy_queue_keeps_oldest_id_and_marks_other_duplicate_resolved(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        old_a, old_b = self.update(a), self.update(b)
        key_a, key_b = next(iter(old_a['entries'])), next(iter(old_b['entries']))
        old_a['entries'][key_a]['first_seen'] = '2026-12-08T08:00:00Z'
        old_a['entries'].update(old_b['entries'])
        for row in old_a['entries'].values():
            row.pop('discovery_members')  # Pre-grouping queue format.
        merged = self.update(b, a, previous=old_a)
        self.assertEqual(list(pending(merged)), [key_a])
        self.assertEqual(merged['entries'][key_a]['first_seen'], '2026-12-08T08:00:00Z')
        self.assertEqual(merged['entries'][key_b]['duplicate_of'], key_a)
        self.assertEqual(merged['entries'][key_b]['status'], 'resolved')

    def test_different_date_city_region_season_and_park_stay_separate(self):
        a = source()
        cases = [dict(day='2027-01-20'), dict(place='Тула'),
                 dict(name='Крещенские морозы — весна'), dict(place='Локация уточняется')]
        for change in cases:
            with self.subTest(change=change):
                self.assertEqual(len(pending(self.update(a, source('probeg-index', **change)))), 2)
        for place_a, place_b in [('Михайловск · Свердловская', 'Ставропольский край, Михайловск'),
                                 ('Ключи · Алтай', 'Ключи · Камчатка'),
                                 ('Москва, парк Измайлово', 'Москва, парк Сокольники')]:
            self.assertEqual(len(pending(self.update(source(place=place_a), source('probeg-index', place=place_b)))), 2)

    def test_short_generic_name_and_same_provider_are_not_proof_of_duplicate(self):
        for name in ('Новогодний забег', 'Рождественский полумарафон'):
            self.assertEqual(len(pending(self.update(source(name=name), source('probeg-index', name=name)))), 2)
        self.assertEqual(len(pending(self.update(source(), source(url='https://1begovoy.ru/events/other')))), 2)

    def test_ambiguous_region_bridge_does_not_merge_distinct_places(self):
        a = source(place='Михайловск · Свердловская')
        b = source('probeg-index', place='Михайловск')
        c = source('getrun-index', place='Ставропольский край, Михайловск')
        self.assertEqual(len(pending(self.update(a, b, c))), 3)

    def test_changed_date_splits_previous_group_without_erasing_evidence(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        first = self.update(a, b)
        moved = deepcopy(b)
        moved['fields'][0]['observed']['date'] = '2027-01-20'
        split = self.update(a, moved, previous=first)
        self.assertEqual(len(pending(split)), 2)
        self.assertEqual({r['start'] for r in pending(split).values()}, {'2027-01-19', '2027-01-20'})
        self.assertTrue(all(len(r['observations']) == 1 for r in pending(split).values()))

    def test_decision_stays_on_original_id_when_only_an_alias_answers(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        first = self.update(a, b)
        key, row = next(iter(pending(first).items()))
        decision = {key: dict(outcome='dismiss', revision=row['revision'], note='Сверено редактором')}
        dismissed = self.update(a, b, previous=first, decisions=decision)
        self.assertEqual(dismissed['entries'][key]['status'], 'dismissed')
        survivor = b if key == row['discovery_members'][0]['id'] else a
        single = self.update(survivor, previous=dismissed, decisions=decision)
        self.assertEqual(set(single['entries']), set(dismissed['entries']))
        self.assertEqual(single['entries'][key]['status'], 'dismissed')
        self.assertFalse(pending(single))

    def test_independent_prior_decisions_are_not_merged_or_transferred(self):
        a, b = source(), source('probeg-index', place='Ростов-на-Дону · Ростовская')
        old = self.update(a)
        key, row = next(iter(old['entries'].items()))
        decisions = {key: dict(outcome='dismiss', revision=row['revision'])}
        result = self.update(a, b, previous=old, decisions=decisions)
        self.assertEqual(result['entries'][key]['status'], 'dismissed')
        self.assertEqual(len(pending(result)), 1)

    def test_shared_url_different_cities_and_dates_are_not_collapsed(self):
        a = source(url='https://example.org/calendar/')
        b = source('probeg-index', place='Тула', day='2027-01-20', url='https://example.org/calendar/')
        raw = list(classified_discoveries({'sources': [a, b]}, {}))
        self.assertEqual(len({key for key, _ in raw}), 2)
        state = self.update(a, b)
        self.assertEqual(len(pending(state)), 2)
        self.assertEqual(self.update(b, a, previous=state), state)

    def test_shared_url_native_ids_survive_missing_sibling_and_date_edit(self):
        a = source(url='https://example.org/calendar/')
        b = source('probeg-index', place='Тула', day='2027-01-20', url='https://example.org/calendar/')
        state = self.update(a, b)
        ids = {r['start']: k for k, r in pending(state).items()}
        for survivor in (a, b):
            again = self.update(survivor, previous=state)
            self.assertEqual(set(again['entries']), set(state['entries']))
            self.assertEqual(again['entries'][ids[survivor['fields'][0]['observed']['date']]]['race'], survivor['fields'][0]['observed']['name'])
        b['fields'][0]['observed']['date'] = '2027-01-21'
        changed = self.update(a, b, previous=state)
        self.assertEqual(changed['entries'][ids['2027-01-20']]['start'], '2027-01-21')

    def test_regional_prefix_is_normalized_but_no_place_is_invented(self):
        a = source(place='Иркутская область, Ангарск')
        b = source('probeg-index', place='Ангарск · Иркутская')
        row = next(iter(pending(self.update(a, b)).values()))
        self.assertEqual({m['place'] for m in row['discovery_members']}, {a['fields'][0]['observed']['place'], b['fields'][0]['observed']['place']})
