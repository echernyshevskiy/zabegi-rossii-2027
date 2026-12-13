"""Зарубежные старты: проверка полей и сборка с тестовыми строками (на копии данных)."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))
from abroad_data import (NEIGHBOURS, NO_FLAG, abroad_fields, check_codes, flag_css, load_countries,  # noqa: E402
                         load_flag_codes, load_majors)

COUNTRIES = load_countries(WORK/'natural-earth-countries.json')
BERLIN = {'utcOffset': '+02:00', 'originalName': 'Example City Marathon', 'currency': 'EUR',
          'lottery': {'season': 2028, 'opens': '2027-10-01', 'closes': '2027-11-12', 'results': '2027-12-03',
                      'url': 'https://example.org/lottery'}}


class AbroadFieldTests(unittest.TestCase):
    def test_country_codes_have_a_prefix_and_never_clash_with_russian_regions(self):
        self.assertEqual(COUNTRIES['W-DEU'], 'Германия')
        self.assertEqual(COUNTRIES['W-KAZ'], 'Казахстан')
        self.assertNotIn('W-RUS', COUNTRIES)
        self.assertTrue(all(code.startswith('W-') for code in COUNTRIES))
        self.assertTrue(NEIGHBOURS <= set(COUNTRIES), NEIGHBOURS - set(COUNTRIES))
        with self.assertRaises(AssertionError):
            check_codes({'CHE': 'Швейцария'}, {'CHE', 'MOS'})

    def test_foreign_start_needs_its_time_zone_and_valid_fields(self):
        self.assertEqual(abroad_fields('Марафон', 'W-DEU', BERLIN, COUNTRIES), {'abroad': 'world'})
        self.assertEqual(abroad_fields('Марафон', 'W-KAZ', {'utcOffset': '+05:00'}, COUNTRIES), {'abroad': 'near'})
        for broken in ({}, {**BERLIN, 'utcOffset': '2:00'}, {**BERLIN, 'currency': 'euro'},
                       {**BERLIN, 'originalName': 'Марафон'}, {**BERLIN, 'originalName': ' X'},
                       {**BERLIN, 'lottery': {'season': 2028}},
                       {**BERLIN, 'lottery': {'season': 2028, 'opens': '2027-11-12', 'closes': '2027-10-01'}},
                       {**BERLIN, 'lottery': {'season': 2028, 'opens': '2027-10-01', 'url': 'http://x'}},
                       {**BERLIN, 'lottery': {'season': 2028, 'opens': '2027-10-01', 'extra': 1}},
                       # Цены без валюты на сайте выглядели бы как рубли.
                       {'utcOffset': '+02:00', 'slots': [{'id': 1, 'km': 42.195, 'price': 215}]}):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                abroad_fields('Марафон', 'W-DEU', broken, COUNTRIES)

    def test_flags_are_pictures_of_used_countries_only(self):
        codes = load_flag_codes(WORK/'natural-earth-countries.json')
        self.assertEqual((codes['W-DEU'], codes['W-KAZ']), ('de', 'kz'))
        self.assertNotIn('W-B35', codes)  # Абхазии флаг Грузии не ставим
        css = flag_css({'W-DEU', 'W-B35'}, codes, WORK/'flags')
        self.assertEqual(re.findall(r'\.flag-([a-z]{2})\{', css), ['de'])
        self.assertIn('data:image/svg+xml;base64,', css)
        with tempfile.TemporaryDirectory() as empty, self.assertRaisesRegex(AssertionError, 'Нет флага'):
            flag_css({'W-DEU'}, codes, empty)

    def test_world_majors_are_foreign_catalogue_starts(self):
        majors = load_majors(WORK/'world_majors.json', range(221, 300))
        self.assertEqual(len(majors), 7)
        with self.assertRaises(AssertionError):
            load_majors(WORK/'world_majors.json', range(222, 300))

    def test_russian_start_keeps_roubles_and_no_foreign_fields(self):
        self.assertEqual(abroad_fields('Забег', 'MOS', {'currency': 'RUB'}, COUNTRIES), {})
        self.assertEqual(abroad_fields('Забег', 'MOS', None, COUNTRIES), {})
        for broken in ({'currency': 'EUR'}, {'utcOffset': '+03:00'}, {'originalName': 'Run'}, {'lottery': BERLIN['lottery']}):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                abroad_fields('Забег', 'MOS', broken, COUNTRIES)


def build(work):
    output = work.parent / 'site' / 'index.html'
    result = subprocess.run([sys.executable, '-S', str(work/'build_report.py'), '--web-assets', '--output', str(output)],
                            cwd=work.parent, capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    assert result.returncode == 0, result.stderr
    return next((output.parent/'assets').glob('calendar.*.js')).read_text(encoding='utf-8')


def constant(js, name):
    return json.loads(re.search(r'const ' + re.escape(name) + r'=(.*?);\n', js, re.S)[1])


class AbroadBuildTests(unittest.TestCase):
    """Две тестовые строки (не настоящие старты) в копии данных: страна, валюта, точки и вид России."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        plain, abroad = root/'plain'/'work', root/'abroad'/'work'
        ignore = shutil.ignore_patterns('tests', '__pycache__')
        shutil.copytree(WORK, plain, ignore=ignore)
        shutil.copytree(WORK, abroad, ignore=ignore)
        races = (abroad/'races.txt').read_text(encoding='utf-8-sig')
        last = max(int(line.split('|')[0]) for line in races.splitlines() if line[:1].isdigit())
        cls.ids = last + 1, last + 2
        rows = [f'{cls.ids[0]}|09-26||W-DEU|52.5145|13.3501|A|D|Тестовый городской марафон|Берлин|Example Events||'
                '|https://example.org/marathon|https://example.org/',
                f'{cls.ids[1]}|04-11||W-KAZ|43.238|76.946|A|D|Тестовый полумарафон соседей|Алматы|Example Run||'
                '|https://example.org/half']
        (abroad/'races.txt').write_text(races.rstrip('\n') + '\n' + '\n'.join(rows) + '\n', encoding='utf-8')
        details = json.loads((abroad/'race_details.json').read_text(encoding='utf-8-sig'))
        details['Тестовый городской марафон'] = {**BERLIN, 'state': 'closed',
            'slots': [{'id': 1, 'km': 42.195, 'price': 215, 'date': '2027-09-26', 'legacyKeys': [[42.195, '']]}]}
        details['Тестовый полумарафон соседей'] = {'utcOffset': '+05:00',
            'slots': [{'id': 1, 'km': 21.1, 'legacyKeys': [[21.1, '']]}]}
        (abroad/'race_details.json').write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding='utf-8')
        registry = json.loads((abroad/'distance_ids.json').read_text(encoding='utf-8'))
        registry['races'].update({str(cls.ids[0]): [1], str(cls.ids[1]): [1]})
        (abroad/'distance_ids.json').write_text(json.dumps(registry, ensure_ascii=False), encoding='utf-8')
        cls.plain, cls.abroad = build(plain), build(abroad)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_foreign_starts_carry_country_currency_and_time_zone(self):
        races = {race['id']: race for race in constant(self.abroad, 'races')}
        names = constant(self.abroad, 'names')
        world, near = races[self.ids[0]], races[self.ids[1]]
        self.assertEqual((world['region'], world['abroad'], names['W-DEU']), ('W-DEU', 'world', 'Германия'))
        self.assertEqual((near['abroad'], names['W-KAZ']), ('near', 'Казахстан'))
        self.assertEqual(world['detail']['slots'][0]['currency'], 'EUR')
        self.assertNotIn('currency', near['detail']['slots'][0])
        self.assertEqual(world['detail']['utcOffset'], '+02:00')
        self.assertEqual(world['detail']['lottery']['season'], 2028)
        # В фильтр попадают ровно те страны, где есть старты.
        self.assertEqual({code for code in names if code.startswith('W-')},
                         {race['region'] for race in races.values() if 'abroad' in race})
        self.assertTrue(all(('abroad' in race) == race['region'].startswith('W-') for race in races.values()))
        self.assertEqual((world['flag'], near['flag']), ('de', 'kz'))
        # Флаг у каждого зарубежного старта, кроме Абхазии и Южной Осетии (своего флага в наборе нет).
        self.assertTrue(all(('flag' in race) == ('abroad' in race and race['region'] not in NO_FLAG) for race in races.values()))
        self.assertTrue(all(race['abroad'] == 'world' for race in races.values() if race.get('major')))

    def test_russia_home_view_ignores_foreign_points(self):
        for name in ('[width,height]', 'phoneView', '[worldX,worldY,worldW,worldH]'):
            self.assertEqual(constant(self.abroad, name), constant(self.plain, name), name)
        races = {race['id']: race for race in constant(self.abroad, 'races')}
        x, _ = races[self.ids[0]]['xy']
        russian = [race['xy'][0] for race in races.values() if race['xy'] and 'abroad' not in race]
        self.assertLess(x, min(russian))  # тестовая точка в Берлине — западнее всех российских стартов
        self.assertEqual(constant(self.abroad, 'shapes'), constant(self.plain, 'shapes'))


if __name__ == '__main__':
    unittest.main()
