import unittest

from pilot.candidate_cards import kind
from pilot.surface import classify, surface_kind, update


class Surface(unittest.TestCase):
    def test_organiser_phrase_maps_to_catalogue_kind(self):
        self.assertEqual(surface_kind('Круг 1 км. Покрытие – асфальт и брусчатка. Длина круга 1 км.'), 'A')
        self.assertEqual(surface_kind('Покрытие - асфальт, резиновая беговая дорожка, местами брусчатка.'), 'A')
        self.assertEqual(surface_kind('Покрытие – асфальт и грунт.'), 'C')
        self.assertEqual(surface_kind('Покрытие трассы: грунт и лесные тропы.'), 'T')

    def test_no_guessing_without_an_explicit_phrase(self):
        self.assertIsNone(surface_kind('Скоростной асфальт и тенистые аллеи сада.'))
        self.assertIsNone(surface_kind('Покрытие – снег.'))
        self.assertIsNone(surface_kind('Покрытие – асфальт. Покрытие – грунт.'))
        self.assertIsNone(classify('разное'))

    def test_odd_platform_description_is_ignored(self):
        from pilot.surface import rr_text
        for payload in ({}, {'descriptionHtml': None}, {'descriptionHtml': {'x': 1}}, {'descriptionHtml': 123}, []):
            self.assertEqual(rr_text(payload), '')

    def test_name_keywords_still_win(self):
        self.assertEqual(kind('Лесной трейл', '', 'Покрытие – асфальт.'), 'T')
        self.assertEqual(kind('Марафон района', '', 'Покрытие – асфальт и грунт.'), 'C')
        self.assertEqual(kind('Марафон района'), 'U')

    def test_update_changes_only_unknown_rows_with_a_phrase(self):
        head = '# id|from|through|code|lat|lon|type|status|name|place|org|km|note|source|site\r\n'
        rows = ['1|01-01||MOS|||U|R|Первый|Москва||||https://reg.russiarunning.com/api/x|https://reg.russiarunning.com/event/ONE\r\n',
                '2|01-02||MOS|||U|R|Второй|Москва||||https://reg.russiarunning.com/api/x|https://reg.russiarunning.com/event/TWO\r\n',
                '3|01-03||MOS|||A|R|Третий|Москва||||https://reg.russiarunning.com/api/x|https://reg.russiarunning.com/event/ONE\r\n']
        pages = {'ONE': {'descriptionHtml': '<p>Покрытие – асфальт и грунт.</p>'}, 'TWO': {'descriptionHtml': '<p>Красивый парк.</p>'}}
        text, report = update(head + ''.join(rows), fetch=pages.__getitem__)
        self.assertEqual([line.split('|')[6] for line in text.splitlines()[1:]], ['C', 'U', 'A'])
        self.assertTrue(text.endswith('\r\n'))
        self.assertEqual([r['status'] for r in report], ['set', 'no_phrase'])


if __name__ == '__main__':
    unittest.main()
