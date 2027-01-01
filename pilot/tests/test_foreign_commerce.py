"""Offline, fixed-date checks for foreign entry conditions."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from pilot import abroad_card, field_coverage, field_freshness, foreign_commerce, race_additions, tier_monitor
from pilot.abroad_additions import check_profile
from pilot.check_sources import check_source

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)
HOME, FEES = 'https://example.org/race', 'https://example.org/fees'
DATE = 'Harbour Run 5 December 2027'
CLOSED = '2027 ballot closed on 1 October 2026'
PRICE = 'International 10 km USD 120'
INCLUDED = 'Entry for the 10 km is included in the tour'


class ForeignCommerce(unittest.TestCase):
    def setUp(self):
        self.p = dict(provider='reviewed_abroad', reviewed_on='2026-12-28',
                      row='900|12-05||W-CYM|||A|C|Harbour|City|Club||||', url=HOME, date_fragment=DATE,
                      pages=[dict(url=HOME, fragments=[DATE, CLOSED]),
                             dict(url=FEES, fragments=[PRICE, INCLUDED])],
                      detail=dict(state='closed', utcOffset='-05:00', currency='USD',
                                  slots=[dict(id=7, km=10, price=120)]),
                      commerce=[dict(field='registration', channel='ballot', state='closed',
                                     url=HOME, fragment=CLOSED, exclude=['Ballot reopened']),
                                dict(field='entry_fee', channel='ballot', slot_id=7, price=120,
                                     currency='USD', url=FEES, fragment=PRICE)])
        self.race = dict(id=900, links=[], region='W-CYM', utc_offset='-05:00', dates=['2027-12-05']*2,
                         state='closed', currency='USD', slots=deepcopy(self.p['detail']['slots']), distances=[10])
        self.b = {'Harbour': self.race}
        self.profiles = {'900': self.p}
        self.enterContext(patch('pilot.race_additions.profiles', return_value=self.profiles))
        self.enterContext(patch('pilot.tier_monitor.tier_ids', return_value={900}))
        self.enterContext(patch('pilot.check_sources.time.sleep'))

    def read(self, home=DATE+' '+CLOSED, fees=PRICE, now=NOW):
        check_profile(self.p)
        sources = race_additions.definitions(self.b, now=now)
        data = {HOME: home, FEES: fees}
        with patch('pilot.check_sources.fetch', side_effect=lambda s, *args: data[s.url].encode()):
            results = [check_source(s, self.race, None) for s in sources]
        for result in results:
            result['checked_at'] = now.isoformat()
        return dict(input='live', sources=results)

    def tier(self, report, previous=None, now=NOW):
        return tier_monitor.update(report, self.b, previous, now=now)

    def coverage(self, report, previous=None, now=NOW):
        items = list(foreign_commerce.observations(report, self.b, self.profiles, now))
        ledger = field_freshness.update_freshness(report, self.b, previous or {}, {}, commerce=items)
        data = field_coverage.build_coverage(ledger, self.b, report, {}, now.date())
        return ledger, data['races'][0]['fields']

    def test_confirm_without_emitting_changes(self):
        r = self.read()
        self.assertEqual(self.tier(r)['fresh_prices_and_registration'], 1)
        self.assertFalse(any(f['field'] in ('registration', 'price_rub') for s in r['sources'] for f in s['fields']))
        ledger, cells = self.coverage(r)
        self.assertEqual(cells['registration']['status'], 'fresh')
        self.assertEqual(cells['prices']['status'], 'fresh')
        fee, = [v for v in ledger['fields'].values() if v['field'] == 'entry_fee']
        self.assertEqual(fee['last_confirmed']['value'], dict(amount=120, currency='USD'))
        self.assertEqual(fee['slot_id'], 7)

    def test_date_or_response_must_be_trustworthy(self):
        for change in (dict(reused=True), dict(status='error'), dict(primary_error='blocked'),
                       dict(url=FEES), dict(race='Other'), dict(checked_at=(NOW+timedelta(hours=1)).isoformat()),
                       dict(checked_at=(NOW-timedelta(hours=25)).isoformat()), dict(fields=[])):
            r = self.read()
            r['sources'][0].update(change)
            self.assertEqual(len(self.tier(r)['gaps'][0]['missing']), 2)
        r = self.read()
        r['input'] = 'saved'
        self.assertEqual(len(self.tier(r)['gaps'][0]['missing']), 2)
        self.assertEqual(len(self.tier(self.read(home=CLOSED))['gaps'][0]['missing']), 2)

    def test_fields_independent_and_all_adults_required(self):
        for r, key in [(self.read(fees='Tour USD 120'), 'prices_checked_at'),
                       (self.read(home=DATE+' '+CLOSED+' Ballot reopened'), 'registration_checked_at')]:
            self.assertEqual(self.tier(r)['gaps'][0]['missing'], [key])
        previous = self.tier(self.read())
        blocked = self.read(home=DATE+' '+CLOSED+' Ballot reopened')
        self.assertEqual(self.tier(blocked, previous)['gaps'][0]['missing'], ['registration_checked_at'])
        self.race['slots'].append(dict(id=3, km=1, audience='kids'))
        self.assertEqual(self.tier(self.read())['fresh_prices_and_registration'], 1)
        self.race['slots'].append(dict(id=4, km=21.1))
        self.assertEqual(self.tier(self.read())['gaps'][0]['missing_price_ids'], [4])

    def test_no_credit_until_catalogue_matches(self):
        r = self.read()
        previous = self.tier(r)
        self.race.update(currency='EUR', state='open')
        self.assertEqual(len(self.tier(r, previous)['gaps'][0]['missing']), 2)
        _, cells = self.coverage(r)
        self.assertEqual(cells['prices']['conflicts'], 1)
        self.assertEqual(cells['registration']['conflicts'], 1)

    def test_outage_does_not_refresh_and_alerts_after_48_hours(self):
        good = self.tier(self.read())
        failed = self.tier(self.read(fees='Please wait'), good)
        later = NOW + timedelta(hours=49)
        state = self.tier(self.read(fees='Please wait', now=later), failed, later)
        self.assertEqual(state['fresh_prices_and_registration'], 1)
        self.assertEqual(state['alerts'][0]['url'], FEES)
        later = NOW + timedelta(hours=73)
        expired = self.tier(self.read(fees='Please wait', now=later), state, later)
        self.assertEqual(expired['gaps'][0]['missing'], ['prices_checked_at'])
        self.assertFalse(self.tier(self.read(now=later), expired, later)['alerts'])

    def test_included_is_not_a_price(self):
        for slots in [self.p['detail']['slots'], self.race['slots']]:
            del slots[0]['price']
        self.p['commerce'][1] = dict(field='package_included', slot_id=7, channel='tour',
                                     url=FEES, fragment=INCLUDED)
        r = self.read(fees=INCLUDED+' Deposit USD 120')
        _, cells = self.coverage(r)
        self.assertEqual(cells['prices']['included_ids'], [7])
        self.assertEqual(cells['prices']['fresh'], 0)
        self.assertEqual(self.tier(r)['gaps'][0]['missing'], ['prices_checked_at'])

    def test_no_union_of_incomplete_responses(self):
        rule = self.p['commerce'][1]
        rule['requires'] = [dict(url=FEES, fragment=INCLUDED)]
        checker = abroad_card.checker(self.p, FEES, NOW)
        merged = abroad_card.merge_reads(checker(PRICE.encode()), checker(INCLUDED.encode()))
        self.assertFalse(merged['commerce'])

    def test_bad_rules(self):
        for changes in [dict(currency='EUR'), dict(price=12), dict(slot_id=True), dict(slot_id=8),
                        dict(parts=[60,60]), dict(fragment=INCLUDED), dict(channel='deposit')]:
            p = deepcopy(self.p)
            p['commerce'][1].update(changes)
            with self.assertRaises(ValueError):
                check_profile(p)

    def test_local_tariff_boundary_and_catalogue_lag(self):
        self.p['price_steps'] = [dict(slot_id=7, price=150, url=FEES, fragment='10 km USD 150',
                                      replaces=[PRICE], **{'from': '2027-01-03 00:00'})]
        start = datetime(2027, 1, 3, 5, tzinfo=timezone.utc)
        previous = None
        for now in [start-timedelta(days=1), start-timedelta(minutes=1)]:
            previous = self.tier(self.read(now=now), previous, now)
            self.assertEqual(previous['fresh_prices_and_registration'], 1)
        r = self.read(fees='10 km USD 150', now=start)
        self.assertEqual(self.tier(r, previous, start)['fresh_prices_and_registration'], 0)
        self.race['slots'][0]['price'] = 150
        for now in [start, start+timedelta(days=1)]:
            self.assertEqual(self.tier(self.read(fees='10 km USD 150', now=now), now=now)['fresh_prices_and_registration'], 1)
            self.assertEqual(self.tier(self.read(now=now), now=now)['fresh_prices_and_registration'], 0)
    def test_no_numeric_prefix_or_stale_binding(self):
        good = self.tier(self.read())
        for suffix in ['0', '.50', ',50']:
            self.assertEqual(self.tier(self.read(fees=PRICE+suffix))['gaps'][0]['missing'], ['prices_checked_at'])
        self.race['slots'].append(dict(id=11, km=42))
        self.assertEqual(self.tier(self.read(), good)['gaps'][0]['missing_price_ids'], [11])

    def test_missing_page_in_partial_run_is_not_an_outage(self):
        r = self.read()
        r['sources'].pop()
        t = self.tier(r)
        self.assertEqual(t['gaps'][0]['missing'], ['prices_checked_at'])
        self.assertFalse(any('failure_since' in log for log in t['sources'].values()))

    def test_registration_window_and_multi_page_proof(self):
        rule = self.p['commerce'][0]
        rule.update(until='2027-01-02 07:00', requires=[dict(url=FEES, fragment=INCLUDED)])
        good = self.tier(self.read(fees=PRICE+' '+INCLUDED))
        self.assertEqual(good['fresh_prices_and_registration'], 1)
        self.assertEqual(self.tier(self.read())['gaps'][0]['missing'], ['registration_checked_at'])
        later = NOW + timedelta(minutes=1)
        self.assertEqual(self.tier(self.read(fees=PRICE+' '+INCLUDED, now=later), good, later)
                         ['gaps'][0]['missing'], ['registration_checked_at'])

    def test_fee_with_two_mandatory_charges(self):
        line = '10 km USD 100 + USD 10 insurance + USD 10 entry tax'
        self.p['pages'][1]['fragments'].append(line)
        self.p['commerce'][1].update(parts=[100, 10, 10], fragment=line)
        self.assertEqual(self.tier(self.read(fees=line))['fresh_prices_and_registration'], 1)
        self.assertEqual(self.tier(self.read(fees=line.split(' insurance')[0]))['fresh_prices_and_registration'], 0)
