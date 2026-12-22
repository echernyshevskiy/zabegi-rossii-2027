"""Программы городов ЗаБег.РФ на Russia Running: время дистанций читается из `programHtml`."""
from copy import deepcopy
import json
import re
from pathlib import Path
from unittest import TestCase

from pilot.check_sources import SOURCE_REGISTRY, load_baselines, parse_api_programme

CITIES = {
    '304': {1: '2027-05-22 09:10', 2: '2027-05-22 09:00', 3: '2027-05-22 09:20'},  # 21,1 км: билет 09:10, берём раннее
    '309': {1: '2027-05-22 09:00', 2: '2027-05-22 09:00', 3: '2027-05-22 09:00'},
    '310': {1: '2027-05-22 09:00', 2: '2027-05-22 09:00', 3: '2027-05-22 09:00'},
    '328': {1: '2027-05-22 09:15', 2: '2027-05-22 09:00', 3: '2027-05-22 09:25'},  # в программе нет года
    '330': {1: '2027-05-22 09:00', 2: '2027-05-22 09:00', 3: '2027-05-22 12:15', 4: '2027-05-22 08:00'},  # расписание в описании
}


class ZabegProgrammeTests(TestCase):
    def setUp(self):
        self.payloads = json.loads((Path(__file__).parent / 'fixtures/zabeg-programmes.json').read_text(encoding='utf-8'))
        baselines = load_baselines()  # живой каталог: тест проверяет привязку дистанций, а не их время
        self.races = {str(r['id']): dict(r, name=n) for n, r in baselines.items()}

    def parse(self, key, payload=None):
        return parse_api_programme(json.dumps(payload or self.payloads[key]), self.races[key],
                                   event=SOURCE_REGISTRY['api_programmes'][key])

    def test_programme_gives_start_of_each_bound_distance(self):
        for key, expected in CITIES.items():
            with self.subTest(city=key):
                fields = self.parse(key)
                self.assertEqual({f['slot_id']: f['observed'] for f in fields if f['field'] == 'slot_start'}, expected)

    def test_wrong_day_year_or_event_code_confirms_nothing(self):
        for key in CITIES:
            field = SOURCE_REGISTRY['api_programmes'][key].get('field', 'programHtml')
            for kind in ('code', 'day', 'year'):
                payload = deepcopy(self.payloads[key])
                if kind == 'code':
                    payload['code'] = 'other'
                elif kind == 'day':
                    payload[field] = re.sub(r'(?<!\d)22(\s+мая)', r'23\1', payload[field])
                elif key not in ('328', '330'):
                    payload[field] = payload[field].replace('2027', '2026')
                else:
                    continue  # у №328 и №330 года в дате программы нет — он берётся из дат события
                with self.subTest(city=key, kind=kind), self.assertRaises(ValueError):
                    self.parse(key, payload)

    def test_changed_binding_of_a_distance_is_not_confirmed(self):
        race = deepcopy(self.races['309'])
        next(s for s in race['slots'] if s['id'] == 2)['km'] = 9
        fields = parse_api_programme(json.dumps(self.payloads['309']), race, event=SOURCE_REGISTRY['api_programmes']['309'])
        self.assertNotIn(2, {f['slot_id'] for f in fields if f['field'] == 'slot_start' and f['decision'] != 'review'})
