import json
import unittest
from pathlib import Path

from pilot.abroad_additions import check_profile
from pilot.check_sources import SOURCE_REGISTRY, parse_html_programme
from pilot.commercial import config
from pilot.course_identity import bind_result
from pilot.race_additions import profiles

STAGES = {'20': 'mud', '30': 'rock', '54': 'swamp', '60': 'sand', '63': 'night'}
ROOT = Path(__file__).resolve().parents[2]


class HardTrail2027Test(unittest.TestCase):
    def test_profiles_are_valid_and_keep_permanent_numbers(self):
        details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8'))
        for rid in STAGES:
            profile = profiles()[rid]
            check_profile(profile)
            name = profile['row'].split('|')[8]
            slots = {slot['id']: slot for slot in profile['detail']['slots']}
            self.assertEqual(sorted(slots), profile['distance_ids'])
            for old in details[name].get('slots', []):
                self.assertEqual(old.get('name'), slots[old['id']].get('name'))
                self.assertEqual(old['legacyKeys'], slots[old['id']]['legacyKeys'])

    def test_start_times_follow_the_published_programmes(self):
        # Решение владельца 24.12.2026: предварительное время берётся; 1 км идёт волнами и остаётся без времени.
        for rid in ('20', '30', '63'):
            slots = profiles()[rid]['detail']['slots']
            self.assertEqual([s['km'] for s in slots if 'time' not in s], [1])
            rules = SOURCE_REGISTRY['html_programmes'][rid]['courses']
            self.assertEqual(sorted(r['id'] for r in rules.values()), sorted(s['id'] for s in slots))
        for rid in ('54', '60'):
            self.assertFalse([s for s in profiles()[rid]['detail']['slots'] if 'time' in s])
            self.assertNotIn(rid, SOURCE_REGISTRY['html_programmes'])

    def test_programme_reader_matches_the_profile(self):
        for rid in ('20', '30', '63'):
            profile = profiles()[rid]
            # Страница из сверенных фрагментов и посторонняя программа с той же датой ниже.
            event = SOURCE_REGISTRY['html_programmes'][rid]
            day = profile['date_fragment']
            lines = ' '.join(profile['pages'][0]['fragments'][-4:])
            page = (f'<div class="t-rec">Предварительное Расписание {event["title"]} {day} {lines} '
                    f'HARD BEER MILE {day} — 19:00 - Старт Т-20.</div>') if rid == '30' else (
                    f'<div class="t-rec">Предварительное Расписание {event["title"]} {day} {lines}</div>')
            detail = profile['detail']
            date = detail['slots'][0]['date']
            baseline = dict(id=int(rid), dates=[date, date], slots=detail['slots'])
            page = f'<title>{event["title"]}</title>' + page
            fields = parse_html_programme(page.encode('utf-8'), baseline, event=event)
            read = {f['slot_code']: f['observed'][11:] for f in fields
                    if f['field'] == 'slot_start' and f.get('slot_code')}
            expected = {code: slot['time'] for code, rule in event['courses'].items()
                        for slot in detail['slots'] if slot['id'] == rule['id'] and 'time' in slot}
            self.assertEqual(read, expected)
            # Каждое прочитанное время привязывается к своей дистанции.
            result = dict(source=f'programme-{rid}', url=event['url'], fields=fields)
            bound = {f['slot_code']: f['slot_id'] for f in bind_result(result, baseline)['fields']
                     if f['field'] == 'slot_start' and f.get('slot_code') in expected}
            self.assertEqual(bound, {code: event['courses'][code]['id'] for code in expected})

    def test_ticket_maps_point_to_profile_courses(self):
        commercial_events = config()['events']
        for rid in STAGES:
            event = SOURCE_REGISTRY['platform_events'][rid]
            course_map = event['course_map']
            self.assertEqual(commercial_events[rid]['code'], event['code'])
            self.assertEqual(commercial_events[rid]['course_map'], course_map)
            slots = {slot['id']: slot for slot in profiles()[rid]['detail']['slots']}
            self.assertEqual(sorted(rule['id'] for rule in course_map.values()), sorted(slots))
            for rule in course_map.values():
                self.assertEqual(rule.get('km', rule['reported_km']), slots[rule['id']]['km'])
            self.assertEqual(sorted(SOURCE_REGISTRY['service_times'][rid]['slots']), sorted(course_map))


if __name__ == '__main__':
    unittest.main()
