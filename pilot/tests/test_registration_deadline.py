"""Срок приёма заявок с RussiaRunning: пояс, общий срок взрослых дистанций, заглушки, весь путь до проверки PR."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from pilot import autopilot as p
from pilot import registration_deadline as rule
from pilot.auto_apply import moscow_day
from pilot.auto_apply_live import render_body
from pilot.autopilot_data import patch as patch_data
from pilot.check_sources import SOURCE_REGISTRY, baseline_deadline, parse_russiarunning_api
from pilot.field_freshness import race_cells, update_freshness
from pilot.proposal_validation import partition, validate_files
from pilot.review_queue import update_queue
from pilot.validate_draft_registration import changed_deadlines, validate_deadlines

RID = 990002
NAME = 'Проверочный забег со сроком'
CODE = 'Deadline2027'
URL = f'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode={CODE}'
START = '2027-12-12T09:00:00'
NOW = datetime(2027, 11, 1, 12, tzinfo=timezone.utc)
DAY = moscow_day(NOW.isoformat()).isoformat()
RACES = f'{RID}|12-12||MOS|||T|R|{NAME}|Москва|Org||{URL}|{URL}\n'
ROOT = Path(__file__).resolve().parents[2]


def slot(code, km, close, name=None, start=START, **extra):
    row = dict(code=code, name=name or f'{km} км', distance=km, disciplineCode='run', raceDate=start,
               registrationOpenDate='2027-01-10T09:00:00', registrationCloseDate=close, disableRegistration=False,
               isParticipantLimitReached=False, hideAvailabilityParticipantsCount=True, availableRegistrationsCount=None)
    return dict(row, **extra)


def event(slots, zone=3):
    return dict(code=CODE, beginDate=START, endDate=START, timeZoneOffset=zone, races=slots)


def baseline(region='MOS', deadline=None, km=(5, 10), **extra):
    return dict(id=RID, state='open', dates=['2027-12-12'] * 2, distances=list(km), prices={}, links=[URL],
                cancelled=False, autopilotNotes={}, place='Москва',
                slots=[dict(id=i, km=k) for i, k in enumerate(km, 1)], region=region, utc_offset=None,
                registration_deadline=deadline, **extra)


def read(payload, base=None, now=NOW):
    fields = parse_russiarunning_api(json.dumps(payload), base or baseline(), code=CODE, now=now)
    return [f for f in fields if f['field'] == 'registration_deadline']


def value(payload, base=None, now=NOW):
    found = read(payload, base, now)
    return found[0]['observed'] if found else None


class Rule(unittest.TestCase):
    def test_one_deadline_for_every_adult_course_is_a_day_without_hours(self):
        close = '2027-12-05T20:59:00'  # 23:59 по Москве
        self.assertEqual(value(event([slot('a', 5, close), slot('b', 10, close)])), dict(date='2027-12-05', time=None))

    def test_the_zone_comes_from_the_event_not_from_a_guess(self):
        # Одно и то же «20:59» — конец суток по Москве, но не по Новосибирску и не по Калининграду.
        close = '2027-12-05T20:59:00'
        self.assertEqual(value(event([slot('a', 5, close)], 7), baseline('NVS', km=(5,))), dict(date='2027-12-06', time='03:59'))
        self.assertEqual(value(event([slot('a', 5, '2027-12-05T16:59:00')], 7), baseline('NVS', km=(5,))),
                         dict(date='2027-12-05', time=None))
        self.assertEqual(value(event([slot('a', 5, '2027-12-05T21:59:00')], 2), baseline('KGD', km=(5,))),
                         dict(date='2027-12-05', time=None))

    def test_midnight_is_the_end_of_the_previous_day(self):
        # 21:00 UTC = 00:00 по Москве: запись открыта весь предыдущий день, часов не пишем.
        self.assertEqual(value(event([slot('a', 5, '2027-12-05T21:00:00')]), baseline(km=(5,))),
                         dict(date='2027-12-05', time=None))
        # В Омске (+6) это 18:00 UTC: срок пересекает сутки относительно UTC, но не местные.
        self.assertEqual(value(event([slot('a', 5, '2027-12-05T18:00:00')], 6), baseline('OMS', km=(5,))),
                         dict(date='2027-12-05', time=None))

    def test_a_real_hour_is_kept_only_when_the_site_clock_matches_the_platform(self):
        close = '2027-12-05T09:00:00'  # 12:00 по Москве
        self.assertEqual(value(event([slot('a', 5, close)]), baseline(km=(5,))), dict(date='2027-12-05', time='12:00'))
        # Пояс площадки не совпал с поясом сайта — часы не доверяем, остаётся день.
        self.assertEqual(value(event([slot('a', 5, close)], 4), baseline(km=(5,))), dict(date='2027-12-05', time=None))
        self.assertEqual(value(event([slot('a', 5, close)], None), baseline(km=(5,))), dict(date='2027-12-05', time=None))

    def test_different_hours_the_same_day_give_the_day_only(self):
        found = value(event([slot('a', 5, '2027-12-05T09:00:00'), slot('b', 10, '2027-12-05T20:59:00')]))
        self.assertEqual(found, dict(date='2027-12-05', time=None))

    def test_different_days_give_no_common_deadline(self):
        self.assertIsNone(value(event([slot('a', 5, '2027-12-04T20:59:00'), slot('b', 10, '2027-12-05T20:59:00')])))

    def test_the_site_never_closes_while_an_adult_course_is_open(self):
        # Позднее из совпадающих по дню сроков — по нему запись точно не закрыта.
        found = value(event([slot('a', 5, '2027-12-05T06:00:00'), slot('b', 10, '2027-12-05T14:00:00')]))
        self.assertEqual(found['date'], '2027-12-05')
        zone = rule.site_offset(baseline())
        self.assertGreaterEqual(rule.moment(found), datetime(2027, 12, 5, 17))  # 14:00 UTC = 17:00 мск
        self.assertEqual(zone.total_seconds(), 3 * 3600)

    def test_children_charity_and_corporate_slots_do_not_decide(self):
        close = '2027-12-05T20:59:00'
        slots = [slot('a', 5, close), slot('b', 10, close),
                 slot('k', 1, '2027-12-12T05:00:00', 'Детский забег 1 км'),
                 slot('c', 5, '2027-11-20T20:59:00', 'Благотворительный слот 5 км'),
                 slot('o', 10, '2027-12-10T20:59:00', 'Корпоративный 10 км'),
                 slot('f', 5, '2027-10-01T20:59:00', '5 км', organizationRegistration=True)]
        self.assertEqual(value(event(slots)), dict(date='2027-12-05', time=None))
        self.assertIsNone(value(event([slot('k', 1, close, 'Детский забег 1 км')]), baseline(km=(1,))))

    def test_a_catalogue_kids_course_is_not_adult_even_with_a_neutral_name(self):
        base = baseline(km=(5, 3))
        base['slots'][1]['audience'] = 'kids'
        base['slots'][1]['sourceBinding'] = dict(code='k')
        payload = event([slot('a', 5, '2027-12-05T20:59:00'), slot('k', 3, '2027-12-02T20:59:00', 'Забег 3 км', catalog_slot_id=None)])
        # Привязка идёт по постоянному номеру дистанции каталога.
        kind = rule.slot_kind(dict(name='Забег 3 км', catalog_slot_id=2), 3, base)
        self.assertEqual(kind, 'kids')
        self.assertEqual(rule.slot_kind(dict(name='Забег 3 км', catalog_slot_id=1), 3, base), 'adult')
        self.assertIsNotNone(payload)

    def test_stubs_are_not_taken(self):
        close = '2027-12-05T20:59:00'
        stubs = {
            'в день старта': '2027-12-12T04:00:00',
            'после старта': '2027-12-13T04:00:00',
            'ровно на начало старта': '2027-12-12T06:00:00',
            'в прошлом': '2027-10-01T20:59:00',
            'без года сезона': '2030-01-01T00:00:00',
            'раньше открытия': '2027-01-05T20:59:00',
            'нет значения': None,
            'не дата': 'скоро',
        }
        for title, bad in stubs.items():
            with self.subTest(title):
                self.assertIsNone(value(event([slot('a', 5, close), slot('b', 10, bad)])))
        self.assertEqual(value(event([slot('a', 5, close), slot('b', 10, close)])), dict(date='2027-12-05', time=None))

    def test_all_courses_closing_on_the_start_morning_is_a_default_not_a_deadline(self):
        morning = '2027-12-12T04:00:00'  # 07:00 по Москве в день старта у каждой дистанции
        self.assertIsNone(value(event([slot('a', 5, morning), slot('b', 10, morning)])))

    def test_a_deadline_that_has_passed_is_not_written(self):
        late = datetime(2027, 12, 6, 12, tzinfo=timezone.utc)
        self.assertIsNone(value(event([slot('a', 5, '2027-12-05T20:59:00')]), baseline(km=(5,)), late))

    def test_a_deadline_with_an_open_registration_in_the_past_is_not_written(self):
        # Площадка подтверждает прошедший срок статусом «закрыта»: срок не нужен и не пишется.
        late = datetime(2027, 12, 6, 12, tzinfo=timezone.utc)
        fields = parse_russiarunning_api(json.dumps(event([slot('a', 5, '2027-12-05T20:59:00')])), baseline(km=(5,)),
                                         code=CODE, now=late)
        self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), 'closed')
        self.assertFalse([f for f in fields if f['field'] == 'registration_deadline'])

    def test_region_offsets_match_the_site_table(self):
        script = (ROOT / 'work/planning.js').read_text(encoding='utf-8')
        table = re.search(r'const raceUtcOffsets=\{(.*?)\};', script, re.S)[1]
        self.assertEqual(dict(re.findall(r"(\w+):'([+-]\d\d:00)'", table)), rule.REGION_OFFSETS)
        self.assertIn("||'+03:00'", script)  # у региона без пояса сайт считает по Москве, как и мы
        self.assertEqual(rule.DEFAULT_OFFSET, '+03:00')

    def test_moments_compare_by_the_instant_not_by_the_way_it_is_written(self):
        # «4 января, 00:00» и «до 3 января» закрывают запись в один миг; «до 4 января» — на сутки позже.
        self.assertTrue(rule.same_moment(dict(date='2027-01-04', time='00:00'), dict(date='2027-01-03', time=None)))
        self.assertFalse(rule.same_moment(dict(date='2027-01-04', time=None), dict(date='2027-01-03', time=None)))
        self.assertFalse(rule.same_moment(dict(date='2027-01-03', time='12:00'), dict(date='2027-01-03', time=None)))
        self.assertFalse(rule.same_moment(None, dict(date='2027-01-03', time=None)))


def result(payload, base, now=NOW):
    return dict(source=f'russiarunning-{RID}', race=NAME, url=URL, checked_at=now.isoformat(),
                fields=parse_russiarunning_api(json.dumps(payload), base, code=CODE, now=now))


def report(payload, base, now=NOW):
    return dict(sources=[result(payload, base, now)], day=moscow_day(now.isoformat()).isoformat(), input='live', status='complete')


def context(detail=None, **extra):
    """База и карточки: `detail` — то, что лежит в race_details.json."""
    detail = dict(state='open', slots=[dict(id=1, km=5), dict(id=2, km=10)], **(detail or {}))
    base = baseline(deadline=baseline_deadline(detail), **extra)
    return base, {NAME: detail}


ONE = event([slot('a', 5, '2027-12-05T20:59:00'), slot('b', 10, '2027-12-05T20:59:00')])


def changes(payload, base, now=NOW):
    rows, _ = p.normalize(report(payload, base, now), {NAME: base}, {}, include_confirmed=True)
    return [c for c in rows if c['field'] == 'registration_deadline']


class Pipeline(unittest.TestCase):
    def test_empty_field_is_filled_and_verified_before_merge(self):
        base, details = context()
        rep = report(ONE, base)
        found = changes(ONE, base)
        self.assertEqual([(c['old'], c['new']) for c in found], [(None, dict(date='2027-12-05', time=None))])
        plan = p.classify(found, day=rep['day'], auto_apply='on')
        self.assertEqual(len(plan['automatic']), 1)
        accepted, refused = partition(rep, plan['automatic'], {NAME: base}, details, RACES)
        self.assertEqual((len(accepted), refused), (1, []))
        after = json.loads(patch_data(accepted, details, RACES)['work/race_details.json'])
        self.assertEqual((after[NAME]['deadline'], after[NAME].get('deadlineTime'), after[NAME]['deadlineSource']),
                         ('2027-12-05', None, URL))
        self.assertEqual(changed_deadlines(details, after), [(NAME, dict(date='2027-12-05', time=None), URL)])
        self.assertEqual(validate_files(rep, {NAME: base}, details, RACES, patch_data(accepted, details, RACES)), [])

    def test_hours_are_written_and_removed_with_the_value(self):
        base, details = context()
        rep = report(event([slot('a', 5, '2027-12-05T09:00:00'), slot('b', 10, '2027-12-05T09:00:00')]), base)
        change = p.classify(changes(event([slot('a', 5, '2027-12-05T09:00:00'), slot('b', 10, '2027-12-05T09:00:00')]), base),
                            day=rep['day'], auto_apply='on')['automatic']
        written = json.loads(patch_data(change, details, RACES)['work/race_details.json'])
        self.assertEqual((written[NAME]['deadline'], written[NAME]['deadlineTime']), ('2027-12-05', '12:00'))
        later = [dict(c, old=c['new'], new=dict(date='2027-12-07', time=None)) for c in change]
        extended = json.loads(patch_data(later, written, RACES)['work/race_details.json'])
        self.assertEqual((extended[NAME]['deadline'], 'deadlineTime' in extended[NAME]), ('2027-12-07', False))

    def test_extension_by_the_organiser_arrives_by_itself(self):
        saved = dict(deadline='2027-12-01', deadlineSource=URL)
        base, details = context(saved)
        found = changes(ONE, base)
        self.assertEqual([(c['old'], c['new']) for c in found],
                         [(dict(date='2027-12-01', time=None), dict(date='2027-12-05', time=None))])
        plan = p.classify(found, day=report(ONE, base)['day'], auto_apply='on')
        self.assertEqual(len(plan['automatic']), 1)
        self.assertEqual(plan['executor'], [])

    def test_unchanged_deadline_is_not_a_change(self):
        base, _ = context(dict(deadline='2027-12-05', deadlineSource=URL))
        self.assertFalse(p.classify(changes(ONE, base), day=DAY, auto_apply='on')['automatic'])

    def test_source_that_is_not_read_never_removes_the_old_deadline(self):
        base, _ = context(dict(deadline='2027-12-05', deadlineSource=URL))
        failed = dict(source=f'russiarunning-{RID}', race=NAME, url=URL, checked_at=NOW.isoformat(), error='HTTP 503')
        rows, _ = p.normalize(dict(sources=[failed], day=DAY), {NAME: base}, {}, include_confirmed=True)
        self.assertFalse([c for c in rows if c['field'] == 'registration_deadline'])
        # Прочитано, но общего срока нет (разные дни) — прежний срок остаётся.
        split = event([slot('a', 5, '2027-12-04T20:59:00'), slot('b', 10, '2027-12-05T20:59:00')])
        self.assertFalse(changes(split, base))

    def test_a_manual_deadline_is_not_silently_overwritten(self):
        base, details = context(dict(deadline='2027-12-07'))
        found = changes(ONE, base)
        self.assertEqual(len(found), 1)
        plan = p.classify(found, day=report(ONE, base)['day'], auto_apply='on')
        self.assertFalse(plan['automatic'])
        self.assertIn('вручную', plan['executor'][0]['reason'])
        # Тот же миг, записанный иначе, расхождением не считается.
        same, _ = context(dict(deadline='2027-12-06', deadlineTime='00:00'))
        self.assertFalse(p.classify(changes(ONE, same), day=DAY, auto_apply='on')['automatic'])
        # Устаревшее ручное значение (срок уже прошёл), когда организатор продлил, уступает площадке.
        stale, _ = context(dict(deadline='2027-10-20'))
        self.assertEqual(len(p.classify(changes(ONE, stale), day=DAY, auto_apply='on')['automatic']), 1)

    def test_validation_of_the_pr_accepts_the_read_value_and_rejects_an_invented_one(self):
        base, details = context()
        rep = report(ONE, base)
        for invented in (dict(date='2027-12-08', time=None), dict(date='2027-12-05', time='10:00')):
            with self.subTest(invented=invented):
                forged = deepcopy(details)
                forged[NAME].update(deadline=invented['date'], deadlineSource=URL)
                if invented['time']:
                    forged[NAME]['deadlineTime'] = invented['time']
                self.assertEqual(len(validate_deadlines(rep, changed_deadlines(details, forged), {NAME: base})), 1)
        honest = deepcopy(details)
        honest[NAME].update(deadline='2027-12-05', deadlineSource=URL)
        self.assertEqual(validate_deadlines(rep, changed_deadlines(details, honest), {NAME: base}), [])
        # Адрес источника подменён.
        wrong = deepcopy(honest)
        wrong[NAME]['deadlineSource'] = 'https://example.com/event'
        self.assertEqual(len(validate_deadlines(rep, changed_deadlines(details, wrong), {NAME: base})), 1)
        # Площадка срок больше не отдаёт — правка не подтверждается.
        gone = report(event([slot('a', 5, '2027-12-04T20:59:00'), slot('b', 10, '2027-12-05T20:59:00')]), base)
        self.assertEqual(len(validate_deadlines(gone, changed_deadlines(details, honest), {NAME: base})), 1)
        # Значение, внесённое человеком (без deadlineSource), проверяется обычным разбором PR, как раньше.
        manual = deepcopy(details)
        manual[NAME]['deadline'] = '2027-12-08'
        self.assertEqual(changed_deadlines(details, manual), [])

    def test_the_pr_check_rejects_a_changed_manual_value_with_a_platform_mark(self):
        base, details = context(dict(deadline='2027-12-07'))
        forged = deepcopy(details)
        forged[NAME].update(deadline='2027-12-05', deadlineSource=URL)
        self.assertEqual(len(validate_deadlines(report(ONE, base), changed_deadlines(details, forged), {NAME: base})), 1)

    def test_removal_only_when_the_organiser_reopened_registration(self):
        base, details = context(dict(deadline='2027-10-20', deadlineSource=URL))
        # Взрослая дистанция открыта, прежний срок прошёл, нового общего срока площадка не даёт.
        unclear = event([slot('a', 5, '2027-12-05T20:59:00'), slot('b', 10, '2027-12-12T04:00:00')])
        found = changes(unclear, base)
        self.assertEqual([(c['old'], c['new']) for c in found], [(dict(date='2027-10-20', time=None), None)])
        rep = report(unclear, base)
        plan = p.classify(found, day=rep['day'], auto_apply='on')
        self.assertEqual(len(plan['automatic']), 1)
        accepted, refused = partition(rep, plan['automatic'], {NAME: base}, details, RACES)
        self.assertEqual((len(accepted), refused), (1, []))
        cleared = json.loads(patch_data(accepted, details, RACES)['work/race_details.json'])[NAME]
        self.assertFalse({'deadline', 'deadlineTime', 'deadlineSource'} & set(cleared))
        # Срок ещё не прошёл, внесён вручную или запись не открыта — не трогаем.
        for detail in (dict(deadline='2027-11-20', deadlineSource=URL), dict(deadline='2027-10-20')):
            kept, _ = context(detail)
            self.assertFalse(changes(unclear, kept))
        shut = event([slot('a', 5, '2027-12-05T20:59:00', isParticipantLimitReached=True, availableRegistrationsCount=0),
                      slot('b', 10, '2027-12-12T04:00:00', disableRegistration=True)])
        self.assertFalse(changes(shut, base))

    def test_no_questions_in_the_queue(self):
        base, _ = context()
        with patch.dict(SOURCE_REGISTRY['platform_events'], {str(RID): dict(code=CODE)}):
            queue = update_queue(report(ONE, base), {NAME: base}, {}, {})[0]
        self.assertFalse([e for e in queue['entries'].values() if 'deadline' in e.get('field', '')])
        self.assertNotIn('registration_deadline', __import__('pilot.review_queue', fromlist=['FIELD_NAMES']).FIELD_NAMES)

    def test_deadlines_take_only_free_room_in_the_limits(self):
        def change(field, sid, old, new, race_id=RID):
            return dict(policy_version=2, race=NAME, race_id=race_id, field=field, old=old, new=new, slot_id=sid,
                        binding_verified=True, subject=str(sid), start='2027-12-12', end='2027-12-12',
                        evidence=[dict(source='myrace-1', url='https://myrace.info/events/1', rank=1, value=new,
                                       explicit=True, checked_at=DAY + 'T10:00:00+03:00')])

        def deadline(race_id, new=dict(date='2027-12-05', time=None)):
            row = change('registration_deadline', None, None, new, race_id)
            row['evidence'][0].update(source=f'russiarunning-{race_id}', url=URL)
            return row

        prices = [change('price_rub', i, 1000, 1100, 1) for i in range(1, 4)]
        batch = [deadline(RID), *prices, deadline(RID + 1), deadline(RID + 2)]
        for name, limit in (('MAX_RUN', 4), ('MAX_RACE', 3)):
            with self.subTest(limit=name), patch.object(p, name, limit):
                chosen = p.classify(batch, day=DAY, auto_apply='on')['automatic']
                self.assertEqual([c['field'] for c in chosen][:3], ['price_rub'] * 3)
        with patch.object(p, 'MAX_RUN', 4):
            plan = p.classify(batch, day=DAY, auto_apply='on')
            self.assertEqual(len(plan['automatic']), 4)
            self.assertEqual(sum(c['field'] == 'price_rub' for c in plan['automatic']), 3)
            self.assertTrue(all(c.get('deferred_by_run_limit') for c in plan['executor']))

    def test_the_description_of_the_pr_names_the_field_and_the_value(self):
        base, _ = context(dict(deadline='2027-12-01', deadlineSource=URL))
        plan = p.classify(changes(ONE, base), day=DAY, auto_apply='on')
        body = render_body(dict(changes=plan['automatic']), 'https://github.com/o/r/actions/runs/1')
        self.assertIn('Срок приёма заявок', body)
        self.assertIn('до 2027-12-01 → до 2027-12-05', body)

    def test_the_ledger_confirms_the_recorded_deadline_and_flags_a_difference(self):
        base, details = context(dict(deadline='2027-12-05', deadlineSource=URL))
        rep = report(ONE, base)
        with patch.dict(SOURCE_REGISTRY['platform_events'], {str(RID): dict(code=CODE)}):
            ledger = update_freshness(rep, {NAME: base}, {}, {})
        facts = [f for f in ledger['fields'].values() if f['field'] == 'registration_deadline']
        self.assertEqual([f['last_confirmed']['value'] for f in facts], ['2027-12-05'])
        self.assertNotEqual(race_cells(base, facts, NOW.date())[-1], '—')
        other, _ = context(dict(deadline='2027-12-09', deadlineSource=URL))
        self.assertIn('асхождение', race_cells(other, facts, NOW.date())[-1])
        self.assertEqual(race_cells(context()[0], [], NOW.date())[-1], '—')


if __name__ == '__main__':
    unittest.main()
