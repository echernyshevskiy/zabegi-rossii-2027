"""№333 HARD RUN: сверенное положение даёт пять времён и три лимита, и ничего больше (23.12.2026)."""
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import json

from pilot import autopilot_data, night_start
from pilot.auto_apply import classify
from pilot.autopilot import normalize
from pilot.check_sources import (SOURCE_REGISTRY, Source, check_source, configured_sources, make_field,
                                 parse_reviewed_regulation)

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
