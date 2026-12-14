import gzip
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pilot.ironstar_prices import parse_multi

PAGE = gzip.decompress((Path(__file__).parent / 'fixtures' / 'ironstar-rosa-run-2027.html.gz').read_bytes())
EVENT = {'provider': 'ironstar_multi', 'url': 'https://iron-star.com/event/rosa-run-2027', 'title': 'ROSA RUN 2027',
         'courses': {'Peak': 'ROSA PEAK', 'Carnival': 'ROSA CARNIVAL', 'Green': 'ROSA GREEN TRAIL',
                     'Red': 'ROSA RED TRAIL', 'Black': 'ROSA BLACK TRAIL'}}
NOW = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)


def race(slots=()):
    return {'id': 150, 'dates': ['2027-10-08', '2027-10-10'], 'state': 'planned', 'slots': list(slots)}


def by(fields, field):
    return {f.get('subject'): f for f in fields if f['field'] == field}


class IronstarMultiTests(unittest.TestCase):
    def test_saved_rosa_run_page_gives_every_course(self):
        fields = parse_multi(PAGE, race(), event=EVENT, now=NOW)
        starts = {k: f['observed'] for k, f in by(fields, 'slot_start').items()}
        self.assertEqual(starts, {'ROSA PEAK': '2027-10-08 14:00', 'ROSA CARNIVAL': '2027-10-09 10:00',
                                  'ROSA GREEN TRAIL': '2027-10-10 09:30', 'ROSA RED TRAIL': '2027-10-10 09:00',
                                  'ROSA BLACK TRAIL': '2027-10-10 08:30'})
        self.assertEqual({k: f['observed'] for k, f in by(fields, 'price_rub').items()},
                         {'ROSA PEAK': 7000, 'ROSA CARNIVAL': 2500, 'ROSA GREEN TRAIL': 7000,
                          'ROSA RED TRAIL': 9000, 'ROSA BLACK TRAIL': 11000})
        self.assertEqual({k: f['observed'] for k, f in by(fields, 'time_limit_min').items()},
                         {'ROSA PEAK': 180, 'ROSA CARNIVAL': 90, 'ROSA GREEN TRAIL': 120,
                          'ROSA RED TRAIL': 390, 'ROSA BLACK TRAIL': 540})
        inventory = by(fields, 'course_inventory')['event']['observed']
        self.assertEqual({(r['code'], r['km'], r['date']) for r in inventory},
                         {('ironstar:peak', 7, '2027-10-08'), ('ironstar:carnival', 2.1, '2027-10-09'),
                          ('ironstar:green', 9, '2027-10-10'), ('ironstar:red', 16, '2027-10-10'),
                          ('ironstar:black', 28, '2027-10-10')})
        self.assertEqual(by(fields, 'date_range')['event']['decision'], 'unchanged')
        self.assertEqual(by(fields, 'registration')['event']['observed'], 'open')

    def test_bound_slot_gets_its_id_and_real_baseline(self):
        slot = {'id': 4, 'km': 7, 'name': 'ROSA PEAK', 'date': '2027-10-08', 'price': 6000, 'time': '14:00',
                'sourceBinding': {'source': 'official-commerce-150', 'url': EVENT['url'], 'code': 'ironstar:peak'}}
        fields = parse_multi(PAGE, race([slot]), event=EVENT, now=NOW)
        price = by(fields, 'price_rub')['ROSA PEAK']
        self.assertEqual((price['slot_id'], price['baseline'], price['decision']), (4, 6000, 'candidate'))
        self.assertEqual(by(fields, 'slot_start')['ROSA PEAK']['decision'], 'unchanged')

    def test_unmapped_offer_is_a_question_not_a_course(self):
        event = dict(EVENT, courses={k: v for k, v in EVENT['courses'].items() if k != 'Carnival'})
        fields = parse_multi(PAGE, race(), event=event, now=NOW)
        lineup = [f for f in fields if f['field'] == 'lineup']
        self.assertEqual(len(lineup), 1)
        self.assertIn('Carnival', lineup[0]['evidence'])
        self.assertEqual(len(by(fields, 'course_inventory')['event']['observed']), 4)

    def test_registration_after_its_end_is_not_open(self):
        fields = parse_multi(PAGE, race(), event=EVENT, now=datetime(2027, 10, 7, 12, tzinfo=timezone.utc))
        self.assertEqual(by(fields, 'registration')['event']['decision'], 'review')

    def test_other_event_page_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_multi(PAGE, race(), event=dict(EVENT, url='https://iron-star.com/event/other-2027'), now=NOW)


if __name__ == '__main__':
    unittest.main()
