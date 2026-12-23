"""№333 HARD RUN: сверенное положение даёт пять времён и три лимита, и ничего больше (23.12.2026)."""
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import json

from pilot import autopilot_data, course_additions, night_start
from pilot.auto_apply import classify
from pilot.autopilot import normalize
from pilot.course_identity import bind_inventory
from pilot.document_monitor import aliases_for, inspect
from pilot.check_sources import (SOURCE_REGISTRY, Source, check_source, configured_sources, make_field,
                                 parse_reviewed_regulation)
from pilot.validate_draft_courses import service_hour

NAME, DAY, RUN_DAY = 'HARD RUN', '2027-02-22', '2026-12-23'
CARD = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=HARDRUN2027'
NIGHT = {1: '02:00', 2: '06:00', 3: '01:00', 5: '05:00'}  # так записано в карточке площадки
TIMES = {4: '09:00', 5: '10:00', 2: '10:20', 3: '12:00', 1: '12:30'}
LIMITS = {4: 390, 3: 180, 1: 90}
RAW = b'reviewed HARD RUN regulation, edition of 11.12.2026'


def race():
    # Дистанции карточки на 23.12.2026: (номер, длина, название, код площадки, детская, эстафета).
    rows = [(1, 10, '10 км', '10km', False, False), (2, 0.8, 'Детская миля', '1km', True, False),
            (3, 25, '25 км', '25km', False, False), (4, 50, '50 км', '50km', False, False),
            (5, 1.2, 'Детская Элита', 'elite_kids', True, False),
            (6, 6, 'КубГАУ Эстафета 2*3 км', 'kubGAU', False, True)]
    slots = []
    for sid, km, name, code, kids, relay in rows:
        slot = dict(id=sid, km=km, name=name, date=DAY, legacyKeys=[[km, name]],
                    sourceBinding=dict(source='new-race-333', url=CARD, code=code))
        if kids:
            slot['audience'] = 'kids'
        if relay:
            slot['disciplineCode'] = 'run-relay'
        if sid in NIGHT:
            slot[night_start.HELD] = NIGHT[sid]
        slots.append(slot)
    return dict(id=333, dates=[DAY, DAY], slots=slots, distances=[6, 10, 25, 50], prices={},
                links=[CARD], state='open', regulation_url=SOURCE_REGISTRY['regulations']['333']['url'])


class HardRunRegulationTests(TestCase):
    def setUp(self):
        self.document = deepcopy(SOURCE_REGISTRY['regulations']['333'])
        self.document['sha256'] = sha256(RAW).hexdigest()
        self.registry = deepcopy(SOURCE_REGISTRY)
        self.registry['regulations']['333'] = self.document
        self.race = race()
        self.card = Source('new-race-333', NAME, CARD, 'application/json', self.card_fields,
                           ('date_range', 'slot_start'))

    def card_fields(self, data, baseline):
        fields = [make_field('date_range', [DAY, DAY], baseline['dates'], 'Карточка первоисточника'),
                  make_field('regulation_links', [dict(url=self.document['url'], label='Положение')], None,
                             'Ссылка площадки на положение')]
        slots = {s['id']: s for s in baseline['slots']}
        for sid, clock in NIGHT.items():
            fields.append(dict(make_field('slot_start', f'{DAY} {clock}', None, 'Карточка первоисточника'),
                               slot_id=sid, slot_km=slots[sid]['km'], explicit=True))
        return fields

    def changes(self, raw=RAW, baseline=None):
        baseline = baseline or self.race
        documents = dict(SOURCE_REGISTRY['regulations'], **{'333': self.document})
        with patch.dict(SOURCE_REGISTRY, regulations=documents), \
                patch('pilot.new_race_sources.definitions', return_value=[self.card]):
            sources = {s.key: s for s in configured_sources({NAME: baseline})}
            rows = []
            for key, data in (('new-race-333', b'{}'), ('regulation-333', raw)):
                with patch('pilot.check_sources.fetch', return_value=data):
                    rows.append(check_source(sources[key], baseline, None))
            for row in rows:
                row['checked_at'] = RUN_DAY + 'T08:00:00+00:00'
            report = dict(input='live', day=RUN_DAY, sources=rows)
            changes, _ = normalize(report, {NAME: baseline}, self.registry)
        return classify(changes, day=RUN_DAY, auto_apply='on'), rows

    def test_exactly_five_times_and_three_limits_reach_their_courses(self):
        result, _ = self.changes()
        self.assertEqual(sorted((c['field'], c['slot_id'], c['new']) for c in result['automatic']),
                         sorted([('slot_start', sid, f'{DAY} {clock}') for sid, clock in TIMES.items()]
                                + [('time_limit_min', sid, minutes) for sid, minutes in LIMITS.items()]))
        self.assertEqual(result['executor'], [])

    def test_applied_values_clear_held_night_time_and_questions_and_leave_relay_alone(self):
        result, _ = self.changes()
        details = {NAME: dict(slots=deepcopy(self.race['slots']))}
        row = '333|02-22||KDA|||||HARD RUN|Краснодар||6, 10, 25, 50||x'
        files = autopilot_data.patch(result['automatic'], details, row + '\n')
        slots = {s['id']: s for s in json.loads(files['work/race_details.json'])[NAME]['slots']}
        self.assertEqual({sid: slots[sid]['time'] for sid in TIMES}, TIMES)
        self.assertEqual({sid: s['limit'] for sid, s in slots.items() if 'limit' in s}, LIMITS)
        self.assertEqual(slots[6], self.race['slots'][5])
        self.assertFalse(any(night_start.HELD in s for s in slots.values()))
        updated = dict(self.race, slots=list(slots.values()))
        self.assertEqual(list(night_start.questions({NAME: updated}, RUN_DAY)), [])
        repeat, _ = self.changes(baseline=updated)  # ночные часы карточки время не перебивают
        self.assertEqual(repeat['automatic'], [])
        self.assertEqual(repeat.get('executor', []), [])  # без правок: вопросов тоже нет

    def test_another_edition_publishes_nothing_and_keeps_the_question(self):
        result, rows = self.changes(raw=RAW + b' changed')
        self.assertEqual([(f['field'], f['decision']) for f in rows[1]['fields']],
                         [('regulation_revision', 'candidate')])
        self.assertEqual(result['automatic'], [])
        self.assertEqual({key for key, _ in night_start.questions({NAME: self.race}, RUN_DAY)},
                         {f'333:night_start:course-{sid}' for sid in NIGHT})

    def test_relay_has_no_fact_and_registry_records_the_exception(self):
        document = SOURCE_REGISTRY['regulations']['333']
        self.assertNotIn(6, {f['slot_id'] for f in document['facts']})
        self.assertIn('предварительным', document['notes'])
        fields = parse_reviewed_regulation(RAW, self.race, document=self.document)
        self.assertEqual({f['slot_id'] for f in fields if f['field'] == 'time_limit_min'}, set(LIMITS))


def with_short_course():
    """№333 после PR с данными: прежние дистанции и запись из проверенного предложения."""
    value = race()
    value['slots'] += [deepcopy(slot) for slot, _, _ in course_additions.proposals(333, RUN_DAY)]
    return value


class HardRunShortCourseTests(TestCase):
    setUp = HardRunRegulationTests.setUp
    changes = HardRunRegulationTests.changes

    def card_fields(self, data, baseline):
        fields = HardRunRegulationTests.card_fields(self, data, baseline)
        if any(s['id'] == 7 for s in baseline['slots']):  # часы 3 км в карточке — тоже заглушка
            fields.append(dict(make_field('slot_start', f'{DAY} 03:00', None, 'Карточка первоисточника'),
                               slot_id=7, slot_km=3, explicit=True))
        return fields

    def test_three_km_course_is_the_next_number_with_its_own_code(self):
        found = list(course_additions.reviewed_sequence(race(), RUN_DAY))
        self.assertEqual([(s['id'], s['name'], s['km'], s['time'], s['limit'], s['sourceBinding']['code'], old)
                          for s, _, _, old in found], [(7, '3 км', 3, '11:00', 40, '3km', None)])

    def test_walk_of_the_same_length_is_not_bound_to_the_running_course(self):
        rows = [dict(code=code, name=name, km=3, date=DAY, audience='unknown', relay=False,
                     variants=[dict(code=code)])
                for name, code in (('3 км - Северная ходьба', 'scandy_3km'), ('3 км', '3km'))]
        race_now = dict(with_short_course(), _binding_source='new-race-333', _binding_url=CARD)
        bound = bind_inventory(dict(observed=rows), race_now, admitted=True)['observed']
        self.assertEqual({row['code']: row.get('catalog_id') for row in bound}, {'3km': 7, 'scandy_3km': None})

    def test_placeholder_hour_never_replaces_the_regulation_start(self):
        result, rows = self.changes(baseline=with_short_course())
        self.assertFalse([c for c in result['automatic'] + result.get('executor', []) if c['slot_id'] == 7])
        self.assertEqual({(f['field'], f['decision']) for f in rows[1]['fields']
                          if f.get('slot_id') == 7 and f['field'] != 'course_addition'},
                         {('slot_start', 'unchanged'), ('time_limit_min', 'unchanged')})
        self.assertTrue(service_hour(333, 7, f'{DAY} 03:00'))
        empty = with_short_course()
        del empty['slots'][-1]['time']
        result, _ = self.changes(baseline=empty)
        self.assertEqual([c['new'] for c in result['automatic'] if c['field'] == 'slot_start' and c['slot_id'] == 7],
                         [f'{DAY} 11:00'])

    def test_other_courses_get_the_same_values_as_before(self):
        result, _ = self.changes(baseline=with_short_course())
        self.assertEqual(sorted((c['field'], c['slot_id'], c['new']) for c in result['automatic']),
                         sorted([('slot_start', sid, f'{DAY} {clock}') for sid, clock in TIMES.items()]
                                + [('time_limit_min', sid, minutes) for sid, minutes in LIMITS.items()]))


class HardRunScanReviewTests(TestCase):
    """Страницы положения — картинки: без визуальной сверки контроль документов отклоняет и файл, и факты."""

    def read(self, data=RAW):
        rule = next(r for r in SOURCE_REGISTRY['document_visual_reviews']
                    if r['url'] == SOURCE_REGISTRY['regulations']['333']['url'])
        self.assertEqual((rule['sha256'], rule['pages']), (SOURCE_REGISTRY['regulations']['333']['sha256'], 13))
        rule = dict(rule, sha256=sha256(RAW).hexdigest())

        def scan(body, *args, **kwargs):
            return dict(format='pdf', sha256=sha256(body).hexdigest(), edition=sha256(body).hexdigest(), pages=13,
                        validation='needs_ocr', reason='Нет текста')

        with patch.dict(SOURCE_REGISTRY, document_visual_reviews=[rule]), \
                patch('pilot.document_monitor.inspect_content', side_effect=scan):
            return inspect(rule['url'], set(), aliases_for(dict(race(), name=NAME), {}),
                           lambda *a: (data, 'application/pdf'))

    def test_reviewed_scan_is_accepted_only_as_the_exact_file(self):
        self.assertEqual((self.read()['validation'], self.read()['season']), ('valid', 2027))
        self.assertEqual(self.read(RAW + b' changed')['validation'], 'needs_ocr')
