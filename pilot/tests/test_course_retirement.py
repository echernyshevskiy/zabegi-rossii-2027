"""Снятие дистанции, которую площадка больше не показывает (18.12.2026).

Повод: у №172 и №178 до исправления чтения Racetime записаны 6 и 5 км вместо 6,4/9,6 и 11,5/21,1 км.
"""
from copy import deepcopy
from unittest import TestCase

from pilot.validate_draft_courses import changed_fields, confirm_retirement

URL = 'https://racetime.online/ti/ChristmasRace2027'


def slot(sid, km, name, code):
    return dict(km=km, name=name, date='2027-01-07', id=sid, legacyKeys=[[km, name]],
                sourceBinding=dict(source='new-race-172', url=URL, code=code))


def race(slots, retired=()):
    return dict(id=172, name='Рождественский забег', dates=['2027-01-07'] * 2, slots=slots, retiredSlots=list(retired))


WRONG, RIGHT = slot(1, 6.0, '6 км', 'distance:6.0'), slot(2, 6.4, '6,4 км', 'distance:6.4')
BEFORE = race([WRONG, RIGHT])
AFTER = race([RIGHT], [dict(WRONG, replacedBy=2, reason='Длина была прочитана с ошибкой: на площадке 6,4 км')])


def report(codes, url=URL, error=False):
    result = dict(source='new-race-172', url=url, checked_at='2026-12-19T03:00:00+00:00',
                  fields=[dict(field='course_inventory', observed=[dict(code=c, variants=[dict(code=c)]) for c in codes])])
    if error:
        result['error'] = 'timeout'
    return dict(sources=[result])


class CourseRetirementTests(TestCase):
    def test_retirement_is_a_reviewable_change(self):
        changes = changed_fields({172: BEFORE}, {172: AFTER})
        self.assertEqual([(c['field'], c['slot_id']) for c in changes], [('course_retirement', 1)])
        self.assertEqual(confirm_retirement(report(['distance:6.4', 'distance:9.6']), BEFORE, changes[0])['gone'], 'distance:6.0')

    def test_source_must_drop_the_code_and_show_the_replacement(self):
        change = changed_fields({172: BEFORE}, {172: AFTER})[0]
        for broken in (report(['distance:6.0', 'distance:6.4']), report(['distance:9.6']),
                       report(['distance:6.4'], url='https://racetime.online/ti/Other'), report(['distance:6.4'], error=True), {}):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                confirm_retirement(broken, BEFORE, change)

    def test_out_of_scope_format_retires_while_platform_still_shows_it(self):
        walk = slot(3, 5.0, 'Северная ходьба', 'walk')
        retired = dict(walk, replacedBy=None, reason='Северная ходьба не ведётся')
        before = race([walk, RIGHT])
        change = changed_fields({172: before}, {172: race([RIGHT], [retired])})[0]
        self.assertTrue(confirm_retirement(report(['walk', 'distance:6.4']), before, change)['outside_scope'])

    def test_retired_entry_keeps_slot_reason_and_active_replacement(self):
        cases = [race([RIGHT]),  # номер просто пропал
                 race([RIGHT], [dict(WRONG, replacedBy=2)]),  # без причины
                 race([RIGHT], [dict(WRONG, replacedBy=5, reason='ошибка')]),  # замены нет
                 race([RIGHT], [dict(WRONG, km=6.4, replacedBy=2, reason='ошибка')]),  # дистанция изменена
                 race([RIGHT], [dict(WRONG, legacyKeys=[], replacedBy=2, reason='ошибка')])]  # потеряны ключи
        for after in cases:
            with self.subTest(after=after['retiredSlots']), self.assertRaises(ValueError):
                changed_fields({172: BEFORE}, {172: after})
        unbound = {k: v for k, v in WRONG.items() if k != 'sourceBinding'}
        with self.assertRaises(ValueError):  # без кода площадки нечем подтвердить пропажу
            changed_fields({172: race([unbound, RIGHT])}, {172: race([RIGHT], [dict(unbound, replacedBy=2, reason='ошибка')])})
        new_only = race([slot(3, 9.6, '9,6 км', 'distance:9.6')], [dict(WRONG, replacedBy=3, reason='ошибка')])
        with self.assertRaises(ValueError):  # замена должна уже быть в main
            changed_fields({172: race([WRONG])}, {172: new_only})

    def test_earlier_retirements_stay_untouched(self):
        old = race([WRONG, RIGHT], [dict(slot(9, 3.0, '3 км', 'x'), replacedBy=None, reason='отменена')])
        new = deepcopy(old)
        new['slots'] = [RIGHT]
        new['retiredSlots'] = [dict(WRONG, replacedBy=2, reason='ошибка')]
        with self.assertRaises(ValueError):
            changed_fields({172: old}, {172: new})
