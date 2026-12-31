"""Разбор вопросов очереди о дистанциях 23.12.2026 (№150, 291, 294, 300, 306, 308, 328, 329)."""
import copy
import json
import unittest
from pathlib import Path

from pilot import check_sources as cs
from pilot.course_additions import reviewed_sequence
from pilot.course_inventory import fingerprint
from pilot.course_matching import apply_reviews, catalogue_gaps
from pilot.new_race_sources import reviewed_binding
from pilot.review_queue import role_rank, service_time_reason
from pilot.tests.test_ironstar_multi import EVENT, NOW, PAGE, by, race

from pilot.ironstar_prices import parse_multi

BASELINES = cs.load_baselines()


def baseline(rid):
    name, data = next((name, data) for name, data in BASELINES.items() if data['id'] == rid)
    return dict(copy.deepcopy(data), name=name)


def before_addition(rid, new_id):
    """Календарь без новой дистанции: тест действует и после её добавления."""
    data = baseline(rid)
    data['slots'] = [slot for slot in data['slots'] if slot['id'] < new_id]
    return data


def observed(rules):
    return [dict(rule['expected'], code=code, catalog_id=None, mapping_changed=False) for code, rule in rules.items()]


class PulkovoAgeGroups(unittest.TestCase):
    def test_age_groups_are_variants_of_the_two_calendar_courses(self):
        rules = cs.COURSE_REVIEWS['291']
        rows = apply_reviews(observed(rules), rules)
        self.assertEqual(sorted(row['catalog_id'] for row in rows), [1, 2, 2, 3, 3, 3])
        self.assertFalse(any(row['mapping_changed'] for row in rows))
        data = baseline(291)
        self.assertFalse(catalogue_gaps(rows, data, 'running_courses', [1, 2, 3]))

    def test_only_enabled_ten_km_ticket_confirms_price(self):
        from pilot.commercial import parse_rr_fresh

        event = dict(code='56ylegkoatleticheskiyprobegPulkovoPushkin')
        ticket = dict(code='be60cc2b-9d7d-4b98-9208-4e187e53a798', name='10 км ',
                      id='db84afdf-de0a-4712-9a91-5634ff70573c', distance=10,
                      disciplineCode='run', raceDate='2027-01-17T09:30:00', disableRegistration=False)
        short = dict(ticket, code='99a7592b-1f6e-4f5b-93f2-cfef7ab16d92', distance=2,
                     id='59f5eeca-2490-4a09-a8d9-661f9ce4be0a', name='2 км (открытая группа)',
                     disableRegistration=True)
        meta = dict(event, id='cac0db00-4fee-470d-ac83-0e9287846c3c', races=[ticket, short],
                    beginDate=ticket['raceDate'], endDate='2027-01-17T11:30:00')
        prices = [dict(RaceId=short['id'], Price=0, PriceRuleType=0),
                  dict(RaceId=ticket['id'], Price=2450, PriceRuleType=0)]

        def read():
            receipt = json.dumps([dict(EventId=meta['id'], RacePrices=prices)])
            fields = parse_rr_fresh(json.dumps(meta), baseline(291), event=event, companion=receipt)
            return [(f['slot_id'], f['observed']) for f in fields
                    if f['field'] == 'price_rub' and 'slot_id' in f]

        self.assertEqual(read(), [(1, 2450)])
        ticket['disableRegistration'] = True
        self.assertEqual(read(), [])
        ticket.update(disableRegistration=False, name='10 км с подарком')
        self.assertEqual(read(), [])

    def test_common_platform_hour_is_not_the_start_of_two_kilometres(self):
        def reason(code):
            field = dict(field='slot_start', observed='2027-01-17 09:30', slot_code=code, evidence='x')
            return service_time_reason(field, 'russiarunning-commerce-291', 291, set())

        self.assertTrue(reason('99a7592b-1f6e-4f5b-93f2-cfef7ab16d92'))
        self.assertIsNone(reason('be60cc2b-9d7d-4b98-9208-4e187e53a798'))


class BstLengths(unittest.TestCase):
    def test_ticket_numbers_resolve_to_the_regulation_lengths(self):
        from pilot.commercial import config
        course_map = config()['events']['294']['course_map']
        rows = [{'code': code, 'name': rule['name'], 'distance': rule['reported_km'], 'disciplineCode': 'trail',
                 'raceDate': '2027-05-01T19:00:00+03:00'} for code, rule in course_map.items()]
        slots = cs.russiarunning_slots({'races': rows}, ['2027-05-01', '2027-05-02'], course_map)
        self.assertEqual({row['code']: (row['catalog_slot_id'], km) for row, _, km in slots},
                         {'Tez-bair': (4, 53), 'bst': (6, 120)})


class RosaRunLengths(unittest.TestCase):
    def test_refined_length_keeps_price_and_start_on_the_bound_course(self):
        slot = {'id': 4, 'km': 7.2, 'name': 'ROSA PEAK', 'date': '2027-10-08', 'price': 6000, 'time': '14:00',
                'sourceBinding': {'source': 'official-commerce-150', 'url': EVENT['url'], 'code': 'ironstar:peak'}}
        fields = parse_multi(PAGE, race([slot]), event=EVENT, now=NOW)
        for name in ('price_rub', 'slot_start', 'km'):
            self.assertEqual((by(fields, name)['ROSA PEAK']['slot_km'], by(fields, name)['ROSA PEAK']['slot_id']),
                             (7.2, 4), name)
        self.assertEqual(by(fields, 'km')['ROSA PEAK']['decision'], 'candidate')
        records = {r['code']: r for r in by(fields, 'course_inventory')['event']['observed']}
        self.assertEqual((records['ironstar:peak']['catalog_id'], records['ironstar:peak']['km']), (4, 7))

    def test_organizer_page_can_confirm_a_length(self):
        self.assertEqual(role_rank('km', 'official-commerce-150'), 2)


class VladimirRenamedCourse(unittest.TestCase):
    URL = 'https://racetime.online/orgevent33/zabegrf2027'

    def record(self, name):
        return dict(code='distance:5.0', name=name, km=5.0, date='2027-05-22', audience='adult', relay=False,
                    variants=[dict(code='distance:5.0', name=name)])

    def test_only_the_reviewed_new_name_binds_to_the_course(self):
        data = baseline(329)
        bound = [slot for slot in data['slots'] if slot['id'] == 3]
        self.assertEqual(reviewed_binding(self.record('5 км'), bound, data, self.URL), bound)
        self.assertEqual(reviewed_binding(self.record('5 км. Эстафета'), bound, data, self.URL), [])
        self.assertEqual(reviewed_binding(self.record('5 км'), bound, data, self.URL + '-other'), [])


class NewCourseProfiles(unittest.TestCase):
    CASES = {306: (8, 3, '14:30'), 308: (8, 1, '09:10'), 328: (6, 1.3, '09:30')}

    def test_each_regulation_offers_exactly_one_new_course(self):
        for rid, (sid, km, time) in self.CASES.items():
            proposals = [slot for slot, _, _, old in reviewed_sequence(before_addition(rid, sid), '2026-12-23')
                         if old is None]
            self.assertEqual([(s['id'], s['km'], s['time']) for s in proposals], [(sid, km, time)], rid)

    def test_second_ticket_of_tyumen_waits_for_the_course(self):
        rules = cs.COURSE_REVIEWS['306']
        code = next(iter(rules))
        for data, expected in ((before_addition(306, 8), None), (self.added(), 8)):
            field = cs.inventory_field(observed(rules), tracked_ids=[])
            field = cs.inventory_fields(field, data)[0]
            row = next(r for r in field['observed'] if r['code'] == code)
            self.assertEqual(row.get('catalog_id'), expected)

    def added(self):
        data = before_addition(306, 8)
        data['slots'].append(next(slot for slot, _, _, _ in reviewed_sequence(data, '2026-12-23')))
        return data

    def test_platform_morning_hour_is_not_the_start_of_three_kilometres(self):
        field = dict(field='slot_start', observed='2027-05-22 06:00',
                     slot_code='26810e52-dc63-4d14-aa20-a61ef8143498', evidence='x')
        self.assertTrue(service_time_reason(field, 'russiarunning-commerce-306', 306, set()))


class ReviewedDismissals(unittest.TestCase):
    def test_each_dismissal_matches_the_exact_revision_of_its_change(self):
        decisions = json.loads(Path('pilot/review_decisions.json').read_text(encoding='utf-8'))
        change = {'changed': [{'code': 'distance:5.0', 'name': '5 км', 'fields': {
            'name': {'before': '5 км. Марафон 800 пройдет во второй раз', 'after': '5 км'},
            'purchase_variants': {'before': {'distance:5.0': '5 км. Марафон 800 пройдет во второй раз'},
                                  'after': {'distance:5.0': '5 км'}}}}]}
        decision = decisions['329:course_changes:inventory new race 329 s5 f0b917eb1162']
        self.assertEqual(decision['revision'], fingerprint([{}, [fingerprint(change)]]))
        self.assertEqual(decision['outcome'], 'dismiss')


if __name__ == '__main__':
    unittest.main()
