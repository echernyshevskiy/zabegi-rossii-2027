import json
import unittest
from datetime import date
from unittest.mock import patch

from pilot.autopilot import annotate, normalize
from pilot.check_sources import SOURCE_REGISTRY, SourceError, check_source, configured_sources, parse_toplist
from pilot.commercial import parse_toplist_public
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
        self.assertEqual(fields[0]['tracked_ids'], [4])
        self.assertEqual((fields[1]['slot_id'], fields[1]['observed']), (4, 1800))
        for rows in ([self.ticket, self.ticket], [dict(self.ticket, isActive=False)],
                     [dict(self.ticket, eventId='other')], [dict(self.ticket, eventDate='2026-07-03')]):
            with self.subTest(rows=rows), self.assertRaises(SourceError):
                parse(json.dumps(rows), self.race, event={'event_id': self.event_id})

    def test_ticket_checks_only_its_course_and_does_not_confirm_event_presence(self):
        name = 'Золотая верста'
        other_slots = [dict(id=1, km=7.4), dict(id=2, km=17.4), dict(id=3, km=24.5)]
        race = dict(self.race, slots=[*other_slots, self.slot], links=[], prices={})
        note = dict(kind='missing', field='course', slot_id=4, url=self.url)
        event_note = dict(kind='missing', field='event', slot_id=None,
                          url='https://toplist.run/race/treil-zolotaya-versta-2027')
        race['autopilotNotes'] = {'missing:4': note, 'missing:event': event_note}
        source = next(s for s in configured_sources({name: race}) if s.key == 'official-commerce-134')
        with patch('pilot.check_sources.fetch', return_value=json.dumps([self.ticket]).encode()):
            result = check_source(source, race, None)
            before_admission = check_source(source, dict(race, slots=other_slots), None)
        self.assertEqual(before_admission['fields'][0]['tracked_ids'], [])
        changes, _ = annotate([], {'sources': [before_admission]},
                              {name: dict(race, slots=other_slots, autopilotNotes={})}, {}, '2027-01-01')
        self.assertEqual(changes, [])
        changes, _ = annotate([], {'sources': [result]}, {name: race}, {}, '2027-01-01')
        self.assertEqual([change['new'] for change in changes], [{'missing:event': event_note}])

        with patch('pilot.check_sources.fetch', side_effect=SourceError('HTTP 404')):
            unavailable = check_source(source, race, None)
        self.assertEqual(annotate([], {'sources': [unavailable]}, {name: race}, {}, '2027-01-01')[0], [])

    def test_toplist_header_cannot_remove_july_3(self):
        name = 'Золотая верста'
        url = 'https://toplist.run/race/treil-zolotaya-versta-2027'
        race = dict(self.race, prices={})
        day = '2027-01-01'

        def result(source, first, last):
            event = {'@type': 'Event', 'url': url, 'name': name, 'startDate': first, 'endDate': last}
            html = ('<title>Золотая верста</title><script type="application/ld+json">'
                    + json.dumps(event) + '</script>')
            if source == 'toplist-134':
                fields = parse_toplist(html, race, url=url, today=date.fromisoformat(day))
            else:
                fields = parse_toplist_public(html, race, event={'url': url})
            return dict(source=source, race=name, url=url, fields=fields,
                        checked_at=day + 'T10:00:00+00:00')

        readers = ('toplist-134', 'toplist-commerce-134')
        sources = [result(source, '2027-07-04', '2027-07-04') for source in readers]
        self.assertTrue(all(row['fields'][0]['decision'] == 'review' for row in sources))
        changes, _ = normalize({'sources': sources, 'day': day}, {name: race}, SOURCE_REGISTRY)
        self.assertFalse(any(row['field'] == 'date_range' for row in changes))

        for source in readers:
            self.assertEqual(result(source, '2027-07-03', '2027-07-04')['fields'][0]['decision'], 'unchanged')
            self.assertEqual(result(source, '2027-07-10', '2027-07-11')['fields'][0]['decision'], 'candidate')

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
