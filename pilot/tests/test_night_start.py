"""Ночное время детского старта: вопрос в очереди вместо публикации (23.12.2026).

Образцы повторяют часы карточек HARD RUN и «Южного слона»; личных данных в них нет.
"""
import unittest
from unittest.mock import patch

from pilot import autopilot as p
from pilot import check_sources
from pilot import new_races as n
from pilot import night_start
from pilot import validate_draft_courses
from pilot.candidate_cards import extract
from pilot.review_queue import render_queue, update_queue
from pilot.tests.test_new_races import NOW, ROUTE, payload, raw

DAY = '2027-02-22'
STAMP = '2026-12-23T10:00:00+03:00'
HARD_RUN = (('10 км', 10, '02:00'), ('25 км', 25, '01:00'), ('Детская миля', 0.8, '06:00'),
            ('Детская элита', 1.2, '05:00'))
SOUTH_ELEPHANT = (('9 км', 9, '05:00'), ('6 км', 6, '10:00'), ('25 км', 25, '09:00'), ('Детский трейл', 0.5, '05:00'))


def card(rows):
    data = payload()
    template = data['races'][0]
    data.update(beginDate=DAY + 'T00:00:00', endDate=DAY + 'T00:00:00', races=[
        dict(template, code=f'c{i}', name=name, distance=km, raceDate=f'{DAY}T{clock}:00',
             registrationCloseDate='2027-02-20T00:00:00+03:00') for i, (name, km, clock) in enumerate(rows)])
    return extract(raw(data), ROUTE, n.rules(), NOW)


def published(rows):
    """Дистанции нового старта так, как они попадут в календарь."""
    new = n.materialize(card(rows), 900, '2026-12-23', ROUTE)
    return {s['name']: s for s in new['detail']['slots']}


def slot(sid, km, **extra):
    return dict(id=sid, km=km, name=f'{km:g} км', date=DAY, **extra)


def baseline(slots):
    return {'id': 900, 'dates': [DAY, DAY], 'slots': slots, 'links': ['https://example.org/race']}


def change(race, sid, clock, **proof):
    """Правка времени дистанции из чтения площадки — так, как её собирает автоматика."""
    source = 'russiarunning-commerce-900'
    target = next(s for s in race['slots'] if s['id'] == sid)
    field = dict(field='slot_start', subject=target['name'], observed=f'{DAY} {clock}', baseline=None,
                 decision='candidate', evidence='raceDate', slot_id=sid, slot_km=target['km'])
    report = dict(day='2026-12-23', sources=[dict(source=source, race='Старт', url='https://reg.russiarunning.com/x',
                                                  checked_at=STAMP, fields=[field])])
    changes, _ = p.normalize(report, {'Старт': race}, check_sources.SOURCE_REGISTRY)
    found, = changes
    found['selected'].update(proof)
    return p.reason(found, day='2026-12-23', blocked=set())


def queue(race, previous=None):
    report = dict(sources=[dict(source='russiarunning-commerce-900', race='Старт', url='https://reg.russiarunning.com/x',
                                checked_at=STAMP, fields=[])])
    return update_queue(report, {'Старт': race}, previous or {}, {})[0]


class NewStarts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_hard_run_is_added_without_any_of_the_night_hours(self):
        slots = published(HARD_RUN)
        self.assertEqual(len(slots), 4)
        self.assertEqual([name for name, s in slots.items() if 'time' in s], [])
        self.assertEqual({name: s['heldTime'] for name, s in slots.items()},
                         {name: clock for name, _, clock in HARD_RUN})

    def test_south_elephant_keeps_the_day_hours_only(self):
        slots = published(SOUTH_ELEPHANT)
        self.assertEqual({name: s.get('time') for name, s in slots.items()},
                         {'9 км': None, '6 км': '10:00', '25 км': '09:00', 'Детский трейл': None})

    def test_ordinary_kids_start_passes(self):
        slots = published((('10 км', 10, '10:00'), ('Детский забег', 1, '09:00')))
        self.assertEqual(slots['Детский забег']['time'], '09:00')
        self.assertNotIn('heldTime', slots['Детский забег'])

    def test_adult_night_start_alone_is_published(self):
        # Часы настоящих ночных стартов: «Дорога в Лавру», Elbrus, CrazyOwl50, Altai, Dagestan, «Первый старт».
        for clock in ('02:00', '22:00', '03:00', '00:05', '01:00', '04:00'):
            with self.subTest(clock=clock):
                slots = published((('33 км', 33.8, clock), ('Детский забег', 1, '11:00')))
                self.assertEqual(slots['33 км']['time'], clock)

    def test_threshold(self):
        self.assertEqual([night_start.night(c) for c in ('21:59', '22:00', '06:59', '07:00', None)],
                         [False, True, True, False, False])


class Updates(unittest.TestCase):
    def test_night_time_of_a_kids_course_is_refused(self):
        kid = slot(1, 1, audience='kids')
        self.assertEqual(night_start.reason(900, kid, DAY + ' 05:00', set()), night_start.KIDS_REASON)
        self.assertIsNone(night_start.reason(900, kid, DAY + ' 09:00', set()))

    def test_adult_night_time_next_to_a_doubtful_kids_start_is_a_question(self):
        race = baseline([slot(1, 25), slot(2, 1, audience='kids', heldTime='06:00')])
        self.assertEqual(change(race, 1, '01:00'), night_start.ADULT_REASON)
        self.assertIsNone(change(race, 1, '09:00'))

    def test_adult_night_time_without_such_a_start_is_applied(self):
        for clock in ('00:05', '02:00', '22:00'):
            with self.subTest(clock=clock):
                self.assertIsNone(change(baseline([slot(1, 33.8), slot(2, 1, audience='kids', time='11:00')]), 1, clock))

    def test_reviewed_regulation_wins(self):
        race = baseline([slot(1, 25), slot(2, 1, audience='kids', heldTime='06:00')])
        self.assertIsNone(change(race, 1, '01:00', document_verified=True))
        facts = {'900': dict(facts=[dict(field='slot_start', slot_id=2, value=DAY + ' 06:00')])}
        with patch('pilot.check_sources.reviewed_regulations', return_value=facts):
            self.assertIsNone(night_start.reason(900, race['slots'][1], DAY + ' 06:00', set()))
            self.assertEqual(night_start.doubtful_kids_days(900, race['slots'], DAY), set())
            self.assertIsNone(change(race, 1, '01:00'))


class Queue(unittest.TestCase):
    def test_held_and_published_night_starts_become_questions(self):
        race = baseline([slot(1, 25, heldTime='01:00'), slot(2, 1, audience='kids', time='05:00'),
                         slot(3, 33.8, time='02:00'), slot(4, 0.5, audience='kids', time='09:00')])
        state = queue(race)
        rows = [r for r in state['entries'].values() if r['status'] == 'pending']
        self.assertEqual(sorted(r['id'] for r in rows), ['900:night_start:course-1', '900:night_start:course-2'])
        text = render_queue(state)
        self.assertIn('Ночное время старта', text)
        self.assertIn(night_start.KIDS_REASON, text)

        race['slots'][0]['time'] = '09:00'
        race['slots'][1].pop('time')
        closed = queue(race, state)['entries']
        self.assertEqual({r['status'] for r in closed.values()}, {'resolved'})


class CurrentData(unittest.TestCase):
    def test_hours_of_the_two_starts_are_service_time_and_may_be_removed(self):
        for rid, value in ((179, '2027-03-28 05:00'), (333, '2027-02-22 01:00'), (333, '2027-02-22 02:00'),
                           (333, '2027-02-22 05:00'), (333, '2027-02-22 06:00')):
            with self.subTest(rid=rid, value=value):
                self.assertTrue(validate_draft_courses.service_hour(rid, 1, value))


if __name__ == '__main__':
    unittest.main()
