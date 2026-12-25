"""№3 «Рождественский полумарафон»: новое положение 2027 и общее время площадки (25.12.2026)."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import json

from pilot import autopilot_data
from pilot.auto_apply import classify
from pilot.autopilot import normalize
from pilot.check_sources import (SOURCE_REGISTRY, Source, check_source, configured_sources, make_field,
                                 russiarunning_start_times)
from pilot.review_queue import service_time_reason

NAME, DAY, RUN_DAY = 'Рождественский полумарафон', '2027-01-07', '2026-12-25'
CARD = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=ICE2027'
RAW = b'reviewed Omsk regulation, 2027'
# Номер дистанции: (длина, код на площадке, прежнее время, время по новому положению).
COURSES = {1: (3, '3', '13:10', '13:00'), 2: (10, '10', '13:00', '13:25'), 3: (21.1, '21', '13:00', '13:15')}
PAGE = ('<html><head><title>Рождественский полумарафон</title></head><body>Омск'
        '<p class="event-date">четверг, 07 января 2027</p><div class="schedule">06.01.2027 г. 10:00-20:00 допуск. '
        '07.01.2027 г. 12:00 начало работы городка; 13:00 старт забега на дистанции 3 км; '
        '13:15 старт забега на дистанции 21,0975 км; 13:25 старт забега на дистанции 10 км; '
        '16:00 окончание соревнований.</div></body></html>').replace('07.01.2027 г.', '7 января').encode()


def race():
    slots = [dict(id=sid, km=km, date=DAY, time=old, legacyKeys=[[km, '']])
             for sid, (km, _, old, _) in COURSES.items()]
    return dict(id=3, dates=[DAY, DAY], slots=slots, distances=[3, 10, 21.1], prices={}, links=[], state='open',
                regulation_url=SOURCE_REGISTRY['regulations']['3']['url'])


class OmskChristmasRegulationTests(TestCase):
    def setUp(self):
        self.document = deepcopy(SOURCE_REGISTRY['regulations']['3'])
        self.document['sha256'] = sha256(RAW).hexdigest()
        self.registry = deepcopy(SOURCE_REGISTRY)
        self.registry['regulations']['3'] = self.document

    def card_fields(self, data, baseline):
        """Карточка площадки: всем трём дистанциям 13:00 — разбор времени тот же, что в сборщике."""
        start = datetime.fromisoformat(f'{DAY}T13:00')
        rows = [(dict(code=code, name=f'{km:g} км', distance=km, raceDate=f'{DAY}T13:00:00', catalog_slot_id=sid),
                 start, km) for sid, (km, code, _, _) in COURSES.items()]
        return [make_field('date_range', [DAY, DAY], baseline['dates'], 'Карточка первоисточника'),
                make_field('regulation_links', [dict(url=self.document['url'], label='Положение')], None,
                           'Ссылка площадки на положение'),
                *russiarunning_start_times(rows, baseline)]

    def run_collector(self, baseline, *, keys=('russiarunning-3', 'regulation-3', 'programme-3')):
        documents = dict(SOURCE_REGISTRY['regulations'], **{'3': self.document})
        card = Source('russiarunning-3', NAME, CARD, 'application/json', self.card_fields,
                      ('date_range', 'slot_start'))
        with patch.dict(SOURCE_REGISTRY, regulations=documents):
            sources = {s.key: s for s in configured_sources({NAME: baseline})}
            sources['russiarunning-3'] = card
            rows = []
            for key in keys:
                data = {'russiarunning-3': b'{}', 'regulation-3': RAW, 'programme-3': PAGE}[key]
                with patch('pilot.check_sources.fetch', return_value=data):
                    rows.append(check_source(sources[key], baseline, None))
            for row in rows:
                self.assertNotIn('error', row)
                row['checked_at'] = RUN_DAY + 'T12:00:00+00:00'
            found, _ = normalize(dict(input='live', day=RUN_DAY, sources=rows), {NAME: baseline}, self.registry)
        return classify(found, day=RUN_DAY, auto_apply='on')

    def applied(self, changes):
        details = {NAME: dict(slots=race()['slots'])}
        row = '3|01-07||OMS|||A|R|Рождественский полумарафон|Омск|x||||x'
        files = autopilot_data.patch(changes, details, row + '\n')
        return dict(race(), slots=json.loads(files['work/race_details.json'])[NAME]['slots'])

    def test_registry_keeps_the_reviewed_programme(self):
        facts = {(f['field'], f['slot_id']): f['value'] for f in self.document['facts']}
        self.assertEqual(facts, {**{('slot_start', sid): f'{DAY} {c[3]}' for sid, c in COURSES.items()},
                                 ('time_limit_min', 3): 180})
        self.assertIn('/file/aa58e4e4-a13a-4ad7-a8b4-c7f6b84bfb9f/', self.document['url'])

    def test_new_times_and_half_marathon_limit_are_automatic(self):
        result = self.run_collector(race())
        self.assertEqual(sorted((c['field'], c['slot_id'], c['old'], c['new']) for c in result['automatic']),
                         sorted([*(('slot_start', sid, f'{DAY} {c[2]}', f'{DAY} {c[3]}') for sid, c in COURSES.items()),
                                 ('time_limit_min', 3, None, 180)]))
        self.assertEqual((result.get('owner', []), result.get('executor', [])), ([], []))

    def test_shared_platform_hour_does_not_return(self):
        """Правило «до 30 минут берём раннее» не возвращает 13:00 для 10 и 21,1 км: это общее время площадки."""
        updated = self.applied(self.run_collector(race())['automatic'])
        self.assertEqual({s['id']: s['time'] for s in updated['slots']}, {sid: c[3] for sid, c in COURSES.items()})
        self.assertEqual(updated['slots'][2]['limit'], 180)
        for keys in (('russiarunning-3', 'regulation-3', 'programme-3'), ('russiarunning-3',),
                     ('russiarunning-3', 'programme-3'), ('russiarunning-3', 'regulation-3')):
            result = self.run_collector(updated, keys=keys)
            self.assertEqual([c for c in result['automatic'] + result.get('owner', []) + result.get('executor', [])
                              if c['field'] == 'slot_start'], [], keys)

    def test_platform_hour_is_service_only_for_10_and_half_marathon(self):
        for sid, (km, code, _, _) in COURSES.items():
            field = dict(make_field('slot_start', f'{DAY} 13:00', None, f'{code}: {km:g} км, raceDate={DAY}T13:00:00'),
                         slot_code=code, slot_id=sid, slot_km=km)
            reason = service_time_reason(field, 'russiarunning-3', 3, {3})
            self.assertEqual(reason is None, sid == 1, sid)
