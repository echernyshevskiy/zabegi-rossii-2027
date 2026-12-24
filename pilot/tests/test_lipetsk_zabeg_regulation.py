"""№308 «ЗаБег.РФ · Липецк»: время каждой дистанции по п. 5.7 положения, а не из билета (24.12.2026)."""
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import json

from pilot import autopilot_data
from pilot.auto_apply import classify
from pilot.autopilot import normalize
from pilot.check_sources import (SOURCE_REGISTRY, Source, check_source, configured_sources, make_field,
                                 parse_reviewed_regulation)
from pilot.document_monitor import aliases_for, compact, validate
from pilot.validate_draft_courses import service_hour

NAME, DAY, RUN_DAY = 'ЗаБег.РФ · Липецк', '2027-05-22', '2026-12-24'
CARD = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=lipetsk2027'
RAW = b'reviewed Lipetsk regulation, 2027'
# Номер дистанции: (длина, название, код билета, детская, возраст от, возраст до, время билета, время положения).
COURSES = {
    1: (5, '5 км (16+)', '40db8a89-0b16-4370-942e-2e9525801182', False, 16, None, '08:00', '07:55'),
    2: (0.5, '500м - Детский забег (6-8лет)', '567f030e-2e18-415e-bb3a-579331312ca7', True, 6, 8, '11:55', '12:10'),
    3: (1, '1 км (дети 6-9 лет)', '857cacd3-f54d-477b-9f04-624073879f9e', True, 6, 9, '09:10', '11:45'),
    4: (1, '1 км (дети 10-14 лет)', '9b78cd3b-bb3e-439e-9afc-946757aa8b64', True, 10, 14, '09:25', '09:25'),
    5: (21.1, '21.1 км (18+)', 'b2daaa69-7608-4746-9a44-ddb8cbb41912', False, 18, None, '09:00', '09:00'),
    6: (0.5, '500м - Детский забег (3-5лет)', 'cd303504-f18d-453e-bd99-37105310a848', True, 3, 5, '11:45', '12:00'),
    7: (10, '10 км (18+)', 'f2c5a8bf-9a05-4dfb-9d29-9a8fc1ee7e67', False, 18, None, '09:00', '09:00'),
    # Билет взрослого 1 км сборщик этой карточки не читает; время — из положения.
    8: (1, '1 км (15+ лет)', '87b77008-3082-4b40-aac2-5e29748855e9', False, 15, None, None, '09:10'),
}
CHANGED = {1: '07:55', 2: '12:10', 3: '11:45', 6: '12:00'}


def race():
    slots = []
    for sid, (km, name, code, kids, low, high, ticket, official) in COURSES.items():
        slot = dict(id=sid, km=km, name=name, date=DAY, time=ticket or official, minAge=low,
                    legacyKeys=[[km, name]], sourceBinding=dict(source='new-race-308', url=CARD, code=code))
        if high:
            slot['maxAge'] = high
        if kids:
            slot['audience'] = 'kids'
        slots.append(slot)
    return dict(id=308, dates=[DAY, DAY], slots=slots, distances=[0.5, 1, 5, 10, 21.1], prices={},
                links=[CARD], state='open', regulation_url=SOURCE_REGISTRY['regulations']['308']['url'])


class LipetskRegulationTests(TestCase):
    def setUp(self):
        self.document = deepcopy(SOURCE_REGISTRY['regulations']['308'])
        self.document['sha256'] = sha256(RAW).hexdigest()
        self.document.pop('additions')  # добавление дистанции 15+ проверяется отдельно
        self.registry = deepcopy(SOURCE_REGISTRY)
        self.registry['regulations']['308'] = self.document
        self.card = Source('new-race-308', NAME, CARD, 'application/json', self.card_fields,
                           ('date_range', 'slot_start'))

    def card_fields(self, data, baseline):
        fields = [make_field('date_range', [DAY, DAY], baseline['dates'], 'Карточка первоисточника'),
                  make_field('regulation_links', [dict(url=self.document['url'], label='Положение')], None,
                             'Ссылка площадки на положение')]
        slots = {s['id']: s for s in baseline['slots']}
        for sid, course in COURSES.items():
            if course[6]:
                fields.append(dict(make_field('slot_start', f'{DAY} {course[6]}',
                                              f"{DAY} {slots[sid]['time']}", 'Точная дистанция первоисточника'),
                                   slot_id=sid, slot_km=course[0], explicit=True))
        return fields

    def changes(self, baseline=None, raw=RAW):
        baseline = baseline or race()
        documents = dict(SOURCE_REGISTRY['regulations'], **{'308': self.document})
        with patch.dict(SOURCE_REGISTRY, regulations=documents), \
                patch('pilot.new_race_sources.definitions', return_value=[self.card]):
            sources = {s.key: s for s in configured_sources({NAME: baseline})}
            rows = []
            for key, data in (('new-race-308', b'{}'), ('regulation-308', raw)):
                with patch('pilot.check_sources.fetch', return_value=data):
                    rows.append(check_source(sources[key], baseline, None))
            for row in rows:
                row['checked_at'] = RUN_DAY + 'T08:00:00+00:00'
            report = dict(input='live', day=RUN_DAY, sources=rows)
            found, _ = normalize(report, {NAME: baseline}, self.registry)
        return classify(found, day=RUN_DAY, auto_apply='on')

    def test_each_course_has_its_own_fact(self):
        facts = {f['slot_id']: f for f in self.document['facts']}
        self.assertEqual({sid: f['value'][11:] for sid, f in facts.items()},
                         {sid: course[7] for sid, course in COURSES.items()})
        for sid, (km, name, code, kids, low, high, _, _) in COURSES.items():
            fact = facts[sid]
            self.assertEqual((fact['km'], fact['slot'], fact['audience']), (km, code, 'kids' if kids else 'adult'))
            identity = fact['identity']
            self.assertEqual((identity['name'], identity['minAge'], identity.get('maxAge'),
                              identity['sourceBinding']['code']), (name, low, high, code))

    def test_three_one_km_and_two_500_m_starts_get_their_own_times(self):
        result = self.changes()
        self.assertEqual(sorted((c['slot_id'], c['old'][11:], c['new'][11:]) for c in result['automatic']),
                         sorted((sid, COURSES[sid][6], clock) for sid, clock in CHANGED.items()))
        self.assertEqual(result.get('executor', []), [])

    def test_ticket_hours_do_not_return_after_the_data_change(self):
        details = {NAME: dict(slots=race()['slots'])}
        row = '308|05-22||LIP|||U|C|ЗаБег.РФ · Липецк|Липецк|x||0.5, 1, 5, 10, 21.1||x'
        files = autopilot_data.patch(self.changes()['automatic'], details, row + '\n')
        slots = json.loads(files['work/race_details.json'])[NAME]['slots']
        self.assertEqual({s['id']: s['time'] for s in slots},
                         {sid: course[7] for sid, course in COURSES.items()})
        repeat = self.changes(baseline=dict(race(), slots=slots))
        self.assertEqual((repeat['automatic'], repeat.get('executor', [])), ([], []))

    def test_fact_is_not_moved_to_a_course_with_another_age_or_ticket(self):
        for change in (dict(minAge=10, maxAge=14), dict(name='1 км (дети 10-14 лет)'),
                       dict(sourceBinding=race()['slots'][3]['sourceBinding'])):
            baseline = race()
            baseline['slots'][2].update(change)
            fields = parse_reviewed_regulation(RAW, baseline, document=self.document)
            self.assertNotIn(3, {f.get('slot_id') for f in fields}, change)

    def test_event_hour_is_service_only_because_no_course_starts_then(self):
        self.assertTrue(service_hour(308, 1, f'{DAY} 08:00'))
        for sid, course in COURSES.items():
            self.assertFalse(service_hour(308, sid, f'{DAY} {course[7]}'), sid)

    def test_document_is_read_only_with_the_reviewed_name(self):
        text = ('ПОЛОЖЕНИЕ о проведении Всероссийского полумарафона «ЗаБег.РФ» в Липецкой области. '
                'Липецк, 2027. 3.3. Дата проведения Полумарафона: 22 мая 2027 года.')
        self.assertEqual(validate(text, aliases_for(dict(race(), name=NAME), {}))['validation'],
                         'identity_unconfirmed')
        rule, = SOURCE_REGISTRY['document_identity']['308']['documents']
        self.assertEqual((rule['url'], rule['sha256']),
                         (SOURCE_REGISTRY['regulations']['308']['url'],
                          SOURCE_REGISTRY['regulations']['308']['sha256']))
        self.assertEqual(validate(text, [compact(rule['alias'])])['validation'], 'valid')
