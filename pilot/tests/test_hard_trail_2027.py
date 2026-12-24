import json
import unittest
from pathlib import Path

from pilot.abroad_additions import check_profile
from pilot.check_sources import SOURCE_REGISTRY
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
            # Программа организатора названа предварительной: времени в профиле нет.
            self.assertFalse([slot for slot in slots.values() if 'time' in slot])

    def test_ticket_maps_point_to_profile_courses(self):
        for rid in ('20', '30'):
            course_map = SOURCE_REGISTRY['platform_events'][rid]['course_map']
            slots = {slot['id']: slot for slot in profiles()[rid]['detail']['slots']}
            self.assertEqual(sorted(rule['id'] for rule in course_map.values()), sorted(slots))
            for rule in course_map.values():
                self.assertEqual(rule.get('km', rule['reported_km']), slots[rule['id']]['km'])
            self.assertEqual(sorted(SOURCE_REGISTRY['service_times'][rid]['slots']), sorted(course_map))


if __name__ == '__main__':
    unittest.main()
