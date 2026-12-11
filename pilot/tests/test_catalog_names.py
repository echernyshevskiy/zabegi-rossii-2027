import unittest

from pilot.catalog_names import align_renamed
from pilot.validate_draft_registration import changed_states
from pilot.validate_draft_prices import changed_prices

BASE = '# id|from|...\n7|01-03||RU|||U|C|ЯКИМАНКА МАРАФОН|Москва|Org||||u\n8|01-04||MOS|||A|R|Другой|Москва|Org||||u\n'
HEAD = '7|01-03||MOS|||U|C|125 районов-марафонов — Якиманка|Москва|Org||||u\n8|01-04||MOS|||A|R|Другой|Москва|Org||||u\n'


class RenameTest(unittest.TestCase):
    def test_renamed_race_is_not_a_registration_change(self):
        before = {'ЯКИМАНКА МАРАФОН': {'state': 'unknown', 'slots': [{'id': 1, 'km': 5, 'price': 900}]}, 'Другой': {'state': 'open', 'slots': []}}
        after = {'125 районов-марафонов — Якиманка': {'state': 'unknown', 'slots': [{'id': 1, 'km': 5, 'price': 900}]}, 'Другой': {'state': 'open', 'slots': []}}
        with self.assertRaises(ValueError):
            changed_states(before, after)  # без сопоставления: старт «пропал»
        aligned = align_renamed(before, BASE, HEAD)
        self.assertEqual(changed_states(aligned, after), [])
        self.assertEqual(changed_prices(aligned, after), [])

    def test_real_change_after_rename_is_still_checked(self):
        before = {'ЯКИМАНКА МАРАФОН': {'state': 'unknown', 'slots': [{'id': 1, 'km': 5, 'price': 900}]}}
        after = {'125 районов-марафонов — Якиманка': {'state': 'open', 'slots': [{'id': 1, 'km': 5, 'price': 1200}]}}
        aligned = align_renamed(before, BASE, HEAD)
        self.assertEqual(changed_states(aligned, after), [('125 районов-марафонов — Якиманка', 'open')])
        self.assertEqual(len(changed_prices(aligned, after)), 1)

    def test_name_taken_by_another_race_is_not_merged(self):
        before = {'ЯКИМАНКА МАРАФОН': {'state': 'unknown'}, '125 районов-марафонов — Якиманка': {'state': 'open'}}
        self.assertEqual(align_renamed(before, BASE, HEAD), before)


if __name__ == '__main__':
    unittest.main()
