"""Сверка состава без детских стартов без пометки и без эстафет (15.12.2026)."""
import unittest
from datetime import datetime

from pilot.check_sources import russiarunning_lineup_change
from pilot.scope_policy import composition, legacy_scope, likely_kids


def row(name, km, catalog_id=None, relay=False, audience='unknown'):
    return dict(code=name, name=name, km=km, relay=relay, audience=audience, catalog_id=catalog_id, variants=[])


START = datetime(2027, 1, 5, 10, 0)
SLOTS = [dict(id=1, km=10), dict(id=2, km=0.5, name='Детский · 500 м', audience='kids'),
         dict(id=3, km=15, name='Эстафета 3×5 км')]


class Composition(unittest.TestCase):
    def test_unmarked_kids_starts_are_not_composition_questions(self):
        for name, km in [('500 метров, мальчики', 0.5), ('900 метров, девушки', 0.9), ('1.5 км для детей 6-13лет', 1.5),
                         ('СНЕЖИНКА', 1), ('XS', 1), ('600 м', 0.6), ('Подростки 12-14', 3)]:
            with self.subTest(name=name):
                self.assertTrue(likely_kids(row(name, km)))
        for name, km in [('2 км мужской старт', 2), ('3 км (с 10 лет)', 3), ('Индивидуальная гонка 4 км', 4)]:
            with self.subTest(name=name):
                self.assertFalse(likely_kids(row(name, km)))

    def test_bound_rows_follow_their_catalogue_course(self):
        rows = [row('10 км', 10, 1), row('500м', 0.5, 2), row('Эстафета', 15, 3), row('1 км', 1, 1),
                row('Команда 3 человека', None, relay=True), row('4 километра', 4)]
        self.assertEqual([r['name'] for r in composition(rows, SLOTS)], ['10 км', '1 км', '4 километра'])

    def test_missing_relay_slot_does_not_make_the_lineup_incomplete(self):
        known = [dict(id=1, km=10, date='2027-01-05'), dict(id=3, km=15, name='Эстафета 3×5 км', date='2027-01-05')]
        self.assertIsNone(russiarunning_lineup_change([(dict(name='10 км'), START, 10)], known, (10, 15)))
        self.assertIsNotNone(russiarunning_lineup_change([(dict(name='15 км'), START, 15)], known, (10, 15)))

    def test_missing_child_slots_do_not_mask_missing_adult_slots(self):
        adult = dict(id=1, km=10)
        children = [dict(id=2, km=0.4, audience='kids'), dict(id=3, km=0.8, audience='kids')]
        self.assertIsNone(russiarunning_lineup_change([(dict(name='10 км'), START, 10)],
                                                     [adult, *children], (10,)))
        self.assertIn('10', russiarunning_lineup_change([(dict(name='400 м'), START, 0.4)],
                                                       [adult, *children], (10,)))

    def test_legacy_scope_keeps_the_full_check(self):
        rows = [row('500м', 0.5), row('Команда', None, relay=True)]
        known = [dict(id=1, km=10), dict(id=3, km=15, name='Эстафета 3×5 км')]
        with legacy_scope():
            self.assertEqual(len(composition(rows, SLOTS)), 2)
            self.assertIn('эстафета', russiarunning_lineup_change([(dict(name='10 км'), START, 10)], known, (10, 15)))


if __name__ == '__main__':
    unittest.main()
