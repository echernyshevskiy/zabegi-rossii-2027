import json
import unittest

from pilot.check_sources import SourceError
from pilot.course_identity import bind_inventory
from pilot.course_matching import catalogue_gaps
from pilot.souz_svobod import parse


class SouzSvobodTests(unittest.TestCase):
    event_id = '99c758b1-6921-485c-bce2-a9acce9d38c9'
    url = f'https://souz-svobod.ru/api/distances?event_id={event_id}'
    code = f'{event_id}:3km'
    slot = dict(id=4, km=3, name='3 км', date='2027-07-03', minAge=13,
                sourceBinding=dict(source='official-commerce-134', url=url, code=code))
    race = dict(id=134, dates=['2027-07-03', '2027-07-04'], slots=[slot],
                _binding_source='official-commerce-134', _binding_url=url)
    ticket = dict(id=code, eventId=event_id, code='3km', name='3 км', isActive=True,
                  eventDate='2027-07-03', minAge=13, currentPrice=1800, price=1600)

    def test_exact_ticket_and_current_price(self):
        fields = parse(json.dumps([self.ticket]), self.race, event={'event_id': self.event_id})
        row = fields[0]['observed'][0]
        self.assertEqual((row['catalog_id'], row['date'], row['min_age']), (4, '2027-07-03', 13))
        self.assertEqual((fields[1]['slot_id'], fields[1]['observed']), (4, 1800))
        for rows in ([self.ticket, self.ticket], [dict(self.ticket, isActive=False)],
                     [dict(self.ticket, eventId='other')], [dict(self.ticket, eventDate='2026-07-03')]):
            with self.subTest(rows=rows), self.assertRaises(SourceError):
                parse(json.dumps(rows), self.race, event={'event_id': self.event_id})

    def test_toplist_stale_day_only_applies_to_exact_inventory_ticket(self):
        race = dict(self.race, _binding_source='toplist-134',
                    _binding_url='https://toplist.run/race/treil-zolotaya-versta-2027')
        row = dict(code='45793', name='3 км', km=3, date='2027-07-04', relay=False,
                   audience='unknown', catalog_id=None, variants=[dict(code='45793', name='3 км')])
        for date in ('2027-07-03', '2027-07-04'):
            records = bind_inventory(dict(observed=[dict(row, date=date)]), race)['observed']
            self.assertEqual(records[0]['date'], date)
            self.assertEqual(catalogue_gaps(records, race, 'running_courses', [4]), {})
        for changed in (dict(row, date='2027-07-05'), dict(row, km=3.1),
                        dict(row, variants=[dict(code='other', name='3 км')])):
            records = bind_inventory(dict(observed=[changed]), race)['observed']
            self.assertIsNone(records[0]['catalog_id'])
            self.assertTrue(catalogue_gaps(records, race, 'running_courses', [4]))
        unrelated = dict(race, slots=[dict(self.slot, sourceBinding={})])
        records = bind_inventory(dict(observed=[row]), unrelated)['observed']
        self.assertIsNone(records[0]['catalog_id'])
