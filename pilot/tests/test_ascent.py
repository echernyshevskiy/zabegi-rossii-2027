"""Набор высоты с площадки: распознавание, только пустое значение и весь путь до проверки PR."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pilot import autopilot as p
from pilot.auto_apply import moscow_day
from pilot.ascent import fields, from_label, published
from pilot.autopilot_data import patch as patch_data
from pilot.candidate_cards import extract
from pilot.check_sources import MOSCOW, check_source, configured_sources
from pilot.proposal_validation import partition
from pilot.review_queue import update_queue
from pilot.validate_draft_courses import catalogue, changed_fields, validate
from work.web_assets import browser_data

RID = 990001
NAME = 'Проверочный трейл'
URL = 'https://toplist.run/race/proverka-2027'
DAY = datetime.now(MOSCOW).date().isoformat()
RACES = f'{RID}|05-01||MOS|||T|R|{NAME}|Москва|Org||{URL}|{URL}\n'


def toplist_page(courses):
    """`courses` — (ID, длина, название карточки, поле climb)."""
    event = {'@type': 'Event', 'name': NAME + ' 2027', 'url': URL, 'startDate': '2027-05-01', 'endDate': '2027-05-01'}
    pool = []

    def ref(value):
        pool.append(value)
        return len(pool) - 1

    rows = ref([ref(dict(id=ref(code), length=ref(km), distanceDate=ref('2027-05-01'), isRegistrationOpen=ref(1),
                         slotNumber=ref(100), registrationsCount=ref(0), climb=ref(climb)))
                for code, km, _, climb in courses])
    ref(dict(id=ref(1), name=ref(event['name']), slug=ref('proverka-2027'), beginDate=ref('2027-05-01'),
             endDate=ref('2027-05-01'), isRegistrationOpen=ref(1), distances=rows))
    cards = ''.join('<div class="race-distance-card"><div class="race-distance-card__title">'
                    f'{label}</div></div>' for _, _, label, _ in courses)
    return (f'<title>{event["name"]}</title><script type="application/ld+json">{json.dumps(event)}</script>{cards}'
            f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(pool)}</script>')


COURSES = [(11, 6, '6 км / +175 м', 175), (12, 12, '12 км / +405 м', 405), (13, 0.6, '0.6 км / Детский / +25 м', 25)]


def slots():
    def slot(sid, km, code, **extra):
        return dict(id=sid, km=km, legacyKeys=[[km, '']],
                    sourceBinding=dict(source=f'toplist-{RID}', url=URL, code=str(code)), **extra)

    return [slot(1, 6, 11), slot(2, 12, 12, ascent=400), slot(3, 0.6, 13, audience='kids')]


def baselines():
    return {NAME: dict(id=RID, dates=['2027-05-01'] * 2, slots=slots(), distances=[6, 12], prices={},
                       links=[URL], state=None, cancelled=False, autopilotNotes={}, place='Москва')}


def reviewed_bindings():
    """Как в course_bindings.json: билет TopList связан с постоянным номером дистанции человеком."""
    rows = {str(code): dict(id=sid, catalogue=dict(km=km), observed=dict(km=km, date='2027-05-01'))
            for sid, (code, km, _, _) in enumerate(COURSES, 1)}
    return {f'toplist-{RID}': dict(race_id=RID, url=URL, inventory=rows)}


def read(courses=COURSES, base=None):
    base = base or baselines()
    source = next(s for s in configured_sources(base) if s.key == f'toplist-{RID}')
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / (source.key + '.source')).write_text(toplist_page(courses), encoding='utf-8')
        with patch('pilot.course_identity.bindings', return_value=reviewed_bindings()):
            result = check_source(source, base[NAME], Path(folder))
    # День прогона — по времени самой проверки: DAY берётся при загрузке модуля, и около полуночи
    # по Москве они расходятся (так тест упал на GitHub в 00:00 21.12.2026).
    return dict(sources=[result], day=moscow_day(result['checked_at']).isoformat(), input='live', status='complete')


class Recognition(unittest.TestCase):
    def test_explicit_forms(self):
        for label, value in [('6 км / +175 м', 175), ('4.8 км / +420м / Такмак', 420), ('10 км (+550 м)', 550),
                             ('+175 м', 175), ('Ультра 160 км | D+5500 м', 5500), ('КРЕСТ ПЛЮС 23 км; D+ 3 000м', 3000),
                             ('30 км D+ 1200', 1200), ('Трейл 7 км. Набор 440 м', 440),
                             ('10 км (набор высоты +550 м)', 550), ('71,5 км, набор высот: 359 м', 359)]:
            with self.subTest(label=label):
                self.assertEqual(from_label(label), value)

    def test_length_limit_altitude_drop_and_ambiguous_text_are_not_ascent(self):
        for label in ['800 м', '5 км + 500 м', '5 км +500 м', 'Набор участников 175', 'набор 175 мест',
                      'Высота 2150 м над уровнем моря', 'перепад высот 150 м', 'спуск 600 м', 'D- 600 м', '+175 участников',
                      'набор высоты 100–150 м', 'набор высоты не больше 300 м', 'набор высоты до 1400 м',
                      'набор около 700 м', 'набор высоты от 100 до 800 метров', '≈ +175 м', 'набор ~100 м',
                      'набор 100 м на круг', 'D+ 100-150', '+175 м / набор 200 м', 'набор высоты отсутствует',
                      '10 км / +0 м', '+2 мили', '', None]:
            with self.subTest(label=label):
                self.assertIsNone(from_label(label))

    def test_separate_platform_field_and_name_must_agree(self):
        self.assertEqual(published('6 км', 175), 175)
        self.assertEqual(published('6 км / +175 м', 0), 175)
        self.assertEqual(published('6 км / +175 м', 175), 175)
        self.assertIsNone(published('6 км / +175 м', 200))
        self.assertIsNone(published('6 км', 0))


class Pipeline(unittest.TestCase):
    def test_only_empty_adult_course_is_filled_and_verified_before_merge(self):
        base = baselines()
        report = read(base=base)
        found = [f for f in report['sources'][0]['fields'] if f['field'] == 'ascent_m']
        self.assertEqual([(f['slot_id'], f['observed']) for f in found], [(1, 175)])  # 400 и детская — не трогаем

        changes, _ = p.normalize(report, base, {}, include_confirmed=True)
        changes = [c for c in changes if c['field'] == 'ascent_m']
        preview = p.classify(changes, day=report['day'], auto_apply='on')
        self.assertEqual([(c['slot_id'], c['old'], c['new']) for c in preview['automatic']], [(1, None, 175)])

        details = {NAME: dict(slots=slots())}
        accepted, refused = partition(report, preview['automatic'], base, details, RACES)
        self.assertEqual((len(accepted), refused), (1, []))
        files = patch_data(accepted, details, RACES)
        after = json.loads(files['work/race_details.json'])
        self.assertEqual(after[NAME]['slots'][0]['ascent'], 175)
        self.assertEqual(after[NAME]['slots'][0]['ascentSource'], URL)
        self.assertEqual(after[NAME]['slots'][1]['ascent'], 400)
        self.assertNotIn('ascentSource', browser_data(after)[NAME]['slots'][0])

        diff = changed_fields(catalogue(RACES, details), catalogue(files['work/races.txt'], after))
        self.assertEqual(diff, [dict(race_id=RID, slot_id=1, field='ascent_m', old=None, new=175)])
        self.assertEqual(validate(report, diff, base)[0], [])
        # Площадка изменила значение или перестала его показывать — слияния не будет.
        for courses in ([(11, 6, '6 км / +190 м', 190), *COURSES[1:]], [(11, 6, '6 км', 0), *COURSES[1:]]):
            self.assertEqual(len(validate(read(courses, base), diff, base)[0]), 1)

        undone = patch_data([dict(accepted[0], old=175, new=None)], after, RACES, rollback=True)
        self.assertEqual(json.loads(undone['work/race_details.json'])[NAME]['slots'][0], slots()[0])

    def test_recorded_value_is_never_replaced_automatically(self):
        change = dict(policy_version=2, race=NAME, race_id=RID, field='ascent_m', old=400, new=405, slot_id=2,
                      binding_verified=True, subject='12 км', start='2027-05-01', end='2027-05-01',
                      evidence=[dict(source=f'toplist-{RID}', url=URL, rank=2, value=405,
                                     checked_at=DAY + 'T10:00:00+03:00')])
        self.assertFalse(p.classify([change], day=DAY, auto_apply='on')['automatic'])
        manual = {NAME: dict(slots=slots())}
        edited = deepcopy(manual)
        edited[NAME]['slots'][1]['ascent'] = 450
        # Правка редактора без ascentSource площадкой не проверяется — как и раньше.
        self.assertEqual(changed_fields(catalogue(RACES, manual), catalogue(RACES, edited)), [])

    def test_no_questions_for_platform_ascent_or_its_conflict(self):
        base = baselines()
        report = read(base=base)
        other = deepcopy(report['sources'][0])
        other['source'] = f'toplist-commerce-{RID}'
        next(f for f in other['fields'] if f['field'] == 'ascent_m')['observed'] = 200
        report['sources'].append(other)
        changes, _ = p.normalize(report, base, {}, include_confirmed=True)
        self.assertFalse([c for c in changes if c['field'] == 'ascent_m'])
        queue = update_queue(report, base, {}, {})[0]
        self.assertFalse([e for e in queue['entries'].values() if e.get('field') == 'ascent_m'])

    def test_unbound_or_conflicting_rows_give_nothing(self):
        race = dict(slots=[dict(id=1, km=6)])

        def inventory(*rows):
            return dict(fields=[dict(field='course_inventory', observed=list(rows))])

        row = dict(code='a', name='6 км / +175 м', km=6, audience='unknown', catalog_id=1)
        self.assertEqual(len(fields(inventory(row), race)), 1)
        self.assertFalse(fields(inventory(dict(row, catalog_id=None)), race))
        self.assertFalse(fields(inventory(dict(row, mapping_changed=True)), race))
        self.assertFalse(fields(inventory(dict(row, audience='kids')), race))
        self.assertFalse(fields(inventory(row, dict(row, code='b', name='6 км / +180 м')), race))

    def test_ascent_takes_only_free_room_in_the_limits(self):
        def change(field, sid, old, new):
            return dict(policy_version=2, race=NAME, race_id=RID, field=field, old=old, new=new, slot_id=sid,
                        binding_verified=True, subject=str(sid), start='2027-05-01', end='2027-05-01',
                        evidence=[dict(source='myrace-1', url='https://myrace.info/events/1', rank=1, value=new,
                                       checked_at=DAY + 'T10:00:00+03:00')])

        batch = [change('price_rub', 1, 1000, 1100), change('ascent_m', 2, None, 175), change('ascent_m', 3, None, 200)]
        for name, limit in [('MAX_RUN', 2), ('MAX_RACE', 2)]:
            with self.subTest(limit=name), patch.object(p, name, limit):
                result = p.classify(batch, day=DAY, auto_apply='on')
                self.assertEqual([c['field'] for c in result['automatic']], ['price_rub', 'ascent_m'])
                self.assertEqual([c['slot_id'] for c in result['executor']], [3])
                self.assertFalse(result['alerts'])


class NewCourses(unittest.TestCase):
    def test_new_course_from_the_platform_arrives_with_ascent(self):
        def row(code, km, name, audience='adult'):
            return dict(code=code, name=name, km=km, date='2027-05-01', relay=False, audience=audience,
                        variants=[dict(code=code, name=name)])

        base = baselines()
        rows = [row('new-1', 25, '25 км / +900 м'), row('new-2', 1, '1 км / +30 м', 'kids'), row('new-3', 40, '40 км')]
        url = 'https://myrace.info/events/1'
        report = dict(day=DAY, sources=[dict(source='myrace-1', race=NAME, url=url, checked_at=DAY + 'T10:00:00+03:00',
                                             fields=[dict(field='course_inventory', observed=rows, baseline=None,
                                                          decision='observed_only', evidence='Дистанции')])])
        changes, _ = p.normalize(report, base, {})
        added = {c['new']['km']: c['new'] for c in changes if c['field'] == 'course_addition'}
        self.assertEqual({km: slot.get('ascent') for km, slot in added.items()}, {25: 900, 1: None, 40: None})
        # Та же запись проходит проверку состава PR: ascent входит в разрешённые поля новой дистанции.
        before = {NAME: dict(slots=slots())}
        after = deepcopy(before)
        sid = next(c['slot_id'] for c in changes if c['field'] == 'course_addition' and c['new']['km'] == 25)
        after[NAME]['slots'].append(dict(added[25], id=4) if sid != 4 else added[25])
        diff = changed_fields(catalogue(RACES, before), catalogue(RACES, after))
        self.assertEqual([(c['field'], c['new'].get('ascent')) for c in diff], [('course_addition', 900)])

    def test_new_race_card_carries_ascent_of_adult_courses(self):
        card = dict(name='Забег', place='Москва', dates=['2027-05-01'] * 2,
                    slots=[dict(code='1', name='10 км / +250 м', km=10, audience='adult'),
                           dict(code='2', name='1 км / +25 м', km=1, audience='kids'),
                           dict(code='3', name='21 км', km=21, audience='adult')])
        with patch('pilot.candidate_cards.myrace', return_value=card):
            result = extract(b'', dict(provider='myrace'), dict(exclude_patterns=[], season=2027),
                             now=datetime.now(timezone.utc))
        self.assertEqual([s.get('ascent') for s in result['slots']], [250, None, None])


if __name__ == '__main__':
    unittest.main()
