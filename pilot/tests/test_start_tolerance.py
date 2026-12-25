"""Допуск 30 минут на время старта (решение владельца 22.12.2026): выбор, очередь, свежесть, проверка PR."""
from datetime import datetime, timedelta
import unittest

from pilot import autopilot as p
from pilot import start_tolerance as tol
from pilot import validate_draft_courses
from pilot.auto_apply import value_key
from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import SOURCE_REGISTRY
from pilot.field_freshness import confirmations
from pilot.review_queue import decide_entry, service_time_reason

DAY = '2026-12-22'
NAME = 'Проверочный старт'
BASE = '2027-05-01'
URL = 'https://organizer.example/event'


def at(clock, day=BASE):
    return f'{day} {clock}'


def shifted(value, minutes):
    return (datetime.strptime(value, '%Y-%m-%d %H:%M') + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M')


def evidence(source, value, **extra):
    return dict(source=source, url=f'https://{source}.example/event', rank=1, role='primary', value=value,
                checked_at=DAY + 'T10:00:00+03:00', decision='candidate', explicit=True, **extra)


def change(values, old=at('10:30'), **extra):
    """Правка времени старта дистанции с чтениями источников: values — {источник: время}."""
    return dict(policy_version=2, race=NAME, race_id=1, field='slot_start', old=old, new=min(values.values()),
                slot_id=1, binding_verified=True, subject='10 км', start=BASE, end=BASE, slot_day=BASE,
                evidence=[evidence(source, value) for source, value in values.items()], **extra)


class ToleranceFunctionTests(unittest.TestCase):
    def test_exactly_30_minutes_is_tolerated_and_31_is_not(self):
        self.assertEqual(tol.earliest([at('10:30'), at('11:00')]), at('10:30'))
        self.assertIsNone(tol.earliest([at('10:30'), at('11:01')]))
        self.assertEqual(tol.TOLERANCE_MINUTES, 30)

    def test_three_sources_use_the_largest_gap(self):
        self.assertEqual(tol.earliest([at('12:00'), at('12:10'), at('12:30')]), at('12:00'))
        self.assertIsNone(tol.earliest([at('12:00'), at('12:20'), at('12:31')]))

    def test_other_day_and_placeholders_are_not_tolerated(self):
        self.assertIsNone(tol.earliest([at('23:50'), at('00:10', '2027-05-02')]))
        self.assertIsNone(tol.earliest([at('00:00'), at('00:10')]))
        self.assertIsNone(tol.earliest([None, at('10:00')]))
        self.assertIsNone(tol.earliest([]))

    def test_later_within_is_only_a_small_raise(self):
        self.assertTrue(tol.later_within(at('10:30'), at('11:00')))
        self.assertFalse(tol.later_within(at('10:30'), at('11:01')))
        self.assertFalse(tol.later_within(at('10:30'), at('10:00')))
        self.assertFalse(tol.later_within(None, at('10:00')))


class AutopilotChoiceTests(unittest.TestCase):
    def classify(self, c, **kw):
        return p.classify([c], day=DAY, auto_apply='on', **kw)

    def test_two_sources_within_30_minutes_take_the_earlier(self):
        c = change({'programme-1': at('10:40'), 'official-commerce-1': at('10:10')}, old=at('10:25'))
        plan = self.classify(c)
        self.assertEqual([x['new'] for x in plan['automatic']], [at('10:10')])
        self.assertEqual(plan['executor'], [])
        proof = plan['automatic'][0]['selected']
        self.assertEqual(proof['tolerance']['rule'], tol.RULE)
        self.assertEqual({row['value'] for row in proof['tolerance']['considered']}, {at('10:10'), at('10:40')})

    def test_exactly_30_is_taken_and_31_is_a_question(self):
        ok = self.classify(change({'a-1': at('10:00'), 'b-1': at('10:30')}, old=at('10:15')))
        self.assertEqual([x['new'] for x in ok['automatic']], [at('10:00')])
        bad = self.classify(change({'a-1': at('10:00'), 'b-1': at('10:31')}, old=at('10:15')))
        self.assertEqual(bad['automatic'], [])
        self.assertTrue(bad['executor'][0]['conflict'])

    def test_three_sources_and_another_day(self):
        three = self.classify(change({'a-1': at('12:00'), 'b-1': at('12:10'), 'c-1': at('12:30')}, old=at('12:20')))
        self.assertEqual([x['new'] for x in three['automatic']], [at('12:00')])
        wide = self.classify(change({'a-1': at('12:00'), 'b-1': at('12:10'), 'c-1': at('12:31')}, old=at('12:20')))
        self.assertTrue(wide['executor'][0]['conflict'])
        days = change({'a-1': at('09:00'), 'b-1': at('09:10', '2027-05-02')}, old=at('09:05'))
        self.assertTrue(self.classify(days)['executor'][0]['conflict'])

    def test_other_fields_keep_their_conflicts(self):
        c = change({'a-1': 1000, 'b-1': 1010}, old=900)
        c.update(field='price_rub', new=1000)
        self.assertTrue(self.classify(c)['executor'][0]['conflict'])

    def test_shared_platform_time_does_not_replace_the_exact_programme(self):
        # Площадка показывает одно время на несколько дистанций (служебное): точное расписание программы главнее.
        c = change({'programme-1': at('10:25'), 'russiarunning-1': at('10:00')}, old=at('10:25'))
        for e in c['evidence']:
            e['service'] = e['source'] == 'russiarunning-1'
        c['new'] = at('10:25')
        self.assertEqual(p.choose(c['evidence'], field='slot_start')[0]['value'], at('10:25'))
        self.assertEqual(self.classify(c)['automatic'], [])  # менять нечего: календарь уже 10:25

    def test_editor_rollback_blocks_the_earliest_value(self):
        c = change({'a-1': at('10:00'), 'b-1': at('10:20')}, old=at('10:20'))
        self.assertEqual(p.reason(c, day=DAY, blocked={value_key(c)}), 'Это значение откатили; источник ещё не изменил его')


class NoFlappingTests(unittest.TestCase):
    def test_unread_source_does_not_raise_the_published_time(self):
        # Опубликовано 10:30 (по билетам). Билеты не прочитались, программа говорит 10:40: не поднимаем.
        c = change({'programme-1': at('10:40')}, old=at('10:30'), unread_sources=['official-commerce-1'])
        self.assertIn('не прочитан', p.reason(c, day=DAY, blocked=set()))
        self.assertEqual(p.classify([c], day=DAY, auto_apply='on')['automatic'], [])
        # Те же времена, когда все источники прочитаны: источник раннего времени сам показывает другое.
        read = change({'programme-1': at('10:40')}, old=at('10:30'))
        self.assertIsNone(p.reason(read, day=DAY, blocked=set()))

    def test_unread_source_does_not_stop_an_earlier_time_or_a_large_move(self):
        earlier = change({'programme-1': at('10:10')}, old=at('10:30'), unread_sources=['official-commerce-1'])
        self.assertIsNone(p.reason(earlier, day=DAY, blocked=set()))
        large = change({'programme-1': at('11:30')}, old=at('10:30'), unread_sources=['official-commerce-1'])
        self.assertIsNone(p.reason(large, day=DAY, blocked=set()))

    def test_normalize_marks_groups_with_unread_sources(self):
        race = dict(id=1, dates=[BASE, BASE], state='open',
                    slots=[dict(id=1, km=10, time='10:30', legacyKeys=[[10, '']])])
        field = dict(field='slot_start', observed=at('10:40'), baseline=at('10:30'), slot_id=1, slot_km=10,
                     decision='candidate', subject='10 км', evidence='x')
        report = dict(day=DAY, sources=[
            dict(race=NAME, source='programme-1', url=URL, checked_at=DAY + 'T10:00:00+03:00', fields=[field]),
            dict(race=NAME, source='official-commerce-1', url='https://registration.example/event',
                 checked_at=DAY + 'T10:00:00+03:00', error='timeout', fields=[])])
        changes, _ = p.normalize(report, {NAME: race}, {}, include_confirmed=True)
        slot_changes = [c for c in changes if c['field'] == 'slot_start']
        self.assertEqual(slot_changes[0]['unread_sources'], ['official-commerce-1'])
        self.assertIn('не прочитан', p.reason(slot_changes[0], day=DAY, blocked=set()))


def queue_item(current, observations, field='slot_start'):
    rows = []
    for source, rank, decision, value, sid in observations:
        rows.append(dict(source=source, url=f'https://{source}.example', value=value, rank=rank, decision=decision,
                         slot_id=sid, identity_error=None, checked_at=DAY + 'T10:00:00+03:00'))
    return dict(category='change', race_id=8, race=NAME, field=field, start=BASE, subject='10 км', current=current,
                observations=rows)


class QueueTests(unittest.TestCase):
    def decide(self, item, old=None, decisions=None):
        return decide_entry('8:slot_start:course-7', item, old, decisions or {})

    def test_gap_up_to_30_minutes_closes_the_question(self):
        item = queue_item(at('10:30'), [('russiarunning-8', 1, 'unchanged', at('10:30'), 7),
                                        ('programme-8', 2, 'candidate', at('10:40'), 7)])
        self.assertIsNone(self.decide(item))
        old = dict(first_seen=DAY + 'T07:00:00+00:00')
        closed = self.decide(queue_item(at('10:30'), [('russiarunning-8', 1, 'unchanged', at('10:30'), 7),
                                                      ('programme-8', 2, 'candidate', at('10:40'), 7)]), old)
        self.assertEqual(closed['status'], 'resolved')
        self.assertEqual(closed['resolved_by'], 'start-tolerance-2026-12-22')
        self.assertEqual(closed['tolerance']['rule'], tol.RULE)

    def test_calendar_later_than_the_earliest_source_is_not_a_question(self):
        item = queue_item(at('12:20'), [('russiarunning-8', 1, 'candidate', at('12:10'), 5),
                                        ('programme-8', 2, 'candidate', at('12:20'), 5)])
        entry = self.decide(item)
        self.assertEqual((entry['status'], entry['resolved_by']), ('resolved', 'start-tolerance-2026-12-22'))

    def test_31_minutes_stays_a_question(self):
        item = queue_item(at('10:30'), [('russiarunning-8', 1, 'unchanged', at('10:30'), 7),
                                        ('programme-8', 2, 'candidate', at('11:01'), 7)])
        self.assertEqual(self.decide(item)['status'], 'pending')

    def test_unbound_or_review_reading_stays_a_question(self):
        unbound = queue_item(at('10:30'), [('programme-8', 2, 'candidate', at('10:40'), None)])
        self.assertEqual(self.decide(unbound)['status'], 'pending')
        review = queue_item(at('10:30'), [('programme-8', 2, 'review', at('10:40'), 7)])
        self.assertEqual(self.decide(review)['status'], 'pending')

    def test_service_time_reading_is_not_counted(self):
        # Служебное время площадки (ignored) в расчёт не входит; остальное решает прежнее правило рангов.
        item = queue_item(at('10:30'), [('russiarunning-8', 1, 'ignored', at('10:00'), 7),
                                        ('programme-8', 2, 'candidate', at('11:30'), 7)])
        self.assertEqual(self.decide(item)['status'], 'pending')

    def test_editor_decision_wins(self):
        item = queue_item(at('10:30'), [('russiarunning-8', 1, 'unchanged', at('10:30'), 7),
                                        ('programme-8', 2, 'candidate', at('10:40'), 7)])
        entry = self.decide(item, decisions={'8:slot_start:course-7': dict(outcome='approve', value=at('10:40'), revision='x')})
        self.assertEqual(entry['status'], 'pending')

    def test_recorded_service_time_covers_the_organizer_programme_too(self):
        # №3: 13:00 записано как общее время для дистанций «10» и «21»; программа читает те же коды.
        # С нового положения (25.12.2026) для «3» 13:00 — настоящий старт.
        field = dict(field='slot_start', observed='2027-01-07 13:00', slot_code='10', evidence='x')
        self.assertTrue(service_time_reason(field, 'programme-3', 3, set()))
        self.assertIsNone(service_time_reason(dict(field, observed='2027-01-07 13:25'), 'programme-3', 3, set()))
        self.assertIsNone(service_time_reason(dict(field, slot_code='3'), 'programme-3', 3, set()))


class FreshnessTests(unittest.TestCase):
    def rows(self, *items):
        return [dict(rank=rank, source=f'source-{index}', race_id=1, last_observed=dict(value=value, at=DAY + 'T07:00:00+00:00'),
                      last_confirmed=dict(value=value, at=DAY + 'T07:00:00+00:00') if confirmed else None)
                for index, (rank, value, confirmed) in enumerate(items)]

    def test_gap_within_tolerance_is_not_a_conflict(self):
        rows = self.rows((1, at('10:30'), True), (2, at('10:40'), False))
        self.assertTrue(confirmations(rows, at('10:30'))[1])
        stamp, conflict = confirmations(rows, at('10:30'), 'slot_start')
        self.assertFalse(conflict)
        self.assertEqual(str(stamp), '2026-12-22')

    def test_old_readings_do_not_take_part(self):
        rows = self.rows((1, at('10:30'), True), (2, at('10:40'), False))
        rows[1]['last_observed']['at'] = '2026-12-01T07:00:00+00:00'
        self.assertTrue(confirmations(rows, at('10:30'), 'slot_start')[1])  # прежний разбор: давнее чтение спорит

    def test_gap_over_30_minutes_is_still_a_conflict(self):
        rows = self.rows((1, at('10:30'), True), (2, at('11:01'), False))
        self.assertTrue(confirmations(rows, at('10:30'), 'slot_start')[1])


class PullRequestCheckTests(unittest.TestCase):
    """Проверка PR понимает правило так же, как автоприменение: раннее принимает, выдуманное отклоняет."""

    def setUp(self):
        self.baselines = {n: b for n, b in load_baselines().items() if b['id'] == 8}
        self.race = next(iter(self.baselines.values()))
        self.name = next(iter(self.baselines))
        self.slot = next(s for s in self.race['slots'] if s['id'] == 5)
        self.old = f"{self.race['dates'][0]} {self.slot['time']}"

    def report(self, readings):
        fields = [dict(field='slot_start', observed=value, baseline=self.old, slot_id=5, slot_km=self.slot['km'],
                       decision='unchanged' if value == self.old else 'candidate', explicit=True)
                  for value in readings.values()]
        sources = []
        urls = {'official-commerce-8': 'https://registration.example/event', 'programme-8': 'https://hardadventure.ru/storm2027'}
        for (source, value), field in zip(readings.items(), fields):
            sources.append(dict(race=self.name, source=source, url=urls[source],
                                checked_at=DAY + 'T10:00:00+03:00', fields=[field]))
        return dict(day=DAY, status='complete', input='live', sources=sources, document_facts=[])

    def proposal(self, new):
        return [dict(race_id=8, slot_id=5, field='slot_start', old=self.old, new=new)]

    def test_earliest_is_accepted_and_invented_or_later_times_are_rejected(self):
        earlier = shifted(self.old, -10)
        report = self.report({'official-commerce-8': earlier, 'programme-8': self.old})
        failures, proof = validate_draft_courses.validate(report, self.proposal(earlier), self.baselines)
        self.assertEqual((failures, len(proof)), ([], 1))
        for fake in (shifted(self.old, -5), self.old, shifted(self.old, -40)):
            with self.subTest(new=fake):
                failures, proof = validate_draft_courses.validate(report, self.proposal(fake), self.baselines)
                self.assertEqual((len(failures), proof), (1, []))

    def test_gap_over_30_minutes_is_still_rejected(self):
        earlier = shifted(self.old, -31)
        report = self.report({'official-commerce-8': earlier, 'programme-8': self.old})
        failures, proof = validate_draft_courses.validate(report, self.proposal(earlier), self.baselines)
        self.assertEqual((len(failures), proof), (1, []))


class Hard8QueueTests(unittest.TestCase):
    """№8 HARD TRAIL STORM: программа теперь привязана к дистанциям, старые вопросы по коду закрываются."""

    def setUp(self):
        self.baselines = {n: b for n, b in load_baselines().items() if b['id'] == 8}
        self.name, self.race = next(iter(self.baselines.items()))
        self.day = self.race['dates'][0]

    def slot(self, sid):
        return next(s for s in self.race['slots'] if s['id'] == sid)

    def old_question(self, code, value, current):
        observation = dict(source='programme-8', url='https://hardadventure.ru/storm2027', value=value, rank=2,
                           decision='review', slot_id=None, source_code=code, identity_error='Нет однозначного постоянного ID дистанции',
                           checked_at='2026-12-22T07:32:00+00:00')
        return {f'8:slot_start:{code}': dict(category='change', race_id=8, race=self.name, field='slot_start',
                                              start=self.day, subject='x', current=current, id=f'8:slot_start:{code}',
                                              status='pending', revision='r', first_seen='2026-12-14T00:00:00+00:00',
                                              last_seen='2026-12-22T07:32:00+00:00', proposed=value,
                                              proposal_evidence=None, decision_note='', decision_url='',
                                              observations=[observation])}

    def test_programme_8_reading_is_bound_and_old_code_question_closes(self):
        from pilot.review_queue import update_queue
        slot = self.slot(7)
        current = f"{self.day} {slot['time']}"
        later = shifted(current, 15)
        field = dict(field='slot_start', observed=later, baseline=current, decision='candidate', subject='Трейл · 7 км',
                     slot_code='storm2027t6', slot_km=slot['km'], slot_id=None, evidence='Старт Т-7')
        report = dict(day=DAY, sources=[dict(race=self.name, source='programme-8', url='https://hardadventure.ru/storm2027',
                                             checked_at='2026-12-22T10:00:00+00:00', fields=[field])])
        previous = dict(version=1, entries=self.old_question('storm2027t6', later, current), document_revisions={})
        queue, fresh = update_queue(report, self.baselines, previous, {})
        self.assertEqual(queue['entries']['8:slot_start:storm2027t6']['status'], 'resolved')
        self.assertEqual(queue['entries']['8:slot_start:storm2027t6']['resolved_by'], '8:slot_start:course-7')
        self.assertNotIn('pending', {e['status'] for e in queue['entries'].values()})

    def test_kids_one_km_question_closes_by_the_scope_policy(self):
        from pilot.scope_policy import entry_out_of_scope
        kids = self.slot(3)
        self.assertEqual(kids.get('audience'), 'kids')
        question = self.old_question('storm20271km', None, f"{self.day} {kids['time']}")['8:slot_start:storm20271km']
        self.assertTrue(entry_out_of_scope(question, self.baselines))


if __name__ == '__main__':
    unittest.main()
