from copy import deepcopy
import json
from pathlib import Path
import re
from unittest import TestCase

from work.price_data import validate_price_dates


class PriceDateChecks(TestCase):
    def test_date_requires_a_real_price_and_a_canonical_calendar_day(self):
        detail = dict(slots=[dict(id=1, km=5, price=1000, priceUntil='2026-12-06')])
        validate_price_dates(detail, 'Race', '2027-05-01')
        for value in ('2027-02-29', '2027-1-1', '20270101', '2027-W01-1', None, True, [], '2028-01-01'):
            changed = deepcopy(detail)
            changed['slots'][0]['priceUntil'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_price_dates(changed, 'Race', '2027-05-01')
        detail['slots'][0].pop('price')
        with self.assertRaises(ValueError):
            validate_price_dates(detail, 'Race', '2027-05-01')

    def test_price_source_is_a_public_https_link(self):
        for value in ('javascript:alert(1)', 'http://example.org', 'https://name:secret@example.org', [], None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_price_dates(dict(slots=[dict(id=1, price=0, priceUntil='2027-01-01', priceSource=value)]),
                                     'Race', '2027-05-01')

    def test_migrated_dates_do_not_remain_in_registration_notes(self):
        details = json.loads((Path(__file__).parents[1]/'race_details.json').read_text(encoding='utf-8'))
        dated = set()
        for name, detail in details.items():
            self.assertFalse(re.search(r'(?:взнос|цен).*?(?:действу|повыша)', detail.get('registrationNote', ''), re.I), name)
            dated.update((name,s['id']) for s in [*detail.get('slots', []),*detail.get('retiredSlots',[])] if 'priceUntil' in s)
        migrated=json.loads((Path(__file__).parent/'fixtures/migrated-price-course-ids.json').read_text(encoding='utf-8'))
        expected={(r['race'],r['id']) for r in migrated}
        self.assertEqual(len(expected),40)
        self.assertTrue(expected <= dated, f'Migrated price dates missing: {expected-dated}')
        petersburg = details['Петербургский марафон «Пушкин — Петербург»']
        self.assertTrue(all(s['priceUntil'] == '2027-01-31' for s in petersburg['slots'] if 'price' in s))
        self.assertTrue(all(s['priceSource'] == 'https://pushkin-run.ru/pushkin-spb-2027' for s in petersburg['slots'] if 'price' in s))
