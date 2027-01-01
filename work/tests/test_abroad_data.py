"""Зарубежные старты: проверка полей и сборка с тестовыми строками (на копии данных)."""
import functools
import html
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import date
import unittest

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))
from abroad_data import (NEIGHBOURS, NO_FLAG, abroad_fields, check_codes, flag_css, load_countries,  # noqa: E402
                         load_flag_codes, load_majors)

import check_live_site  # noqa: E402
from cbr_rates import moscow_today, reference_rub  # noqa: E402
from work.tests.test_card_details import BEFORE_SEASON, freeze_browser_date  # noqa: E402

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

    def test_lottery_without_dates_names_the_usual_period(self):
        usual = {'season': 2028, 'usual': 'в октябре – начале ноября', 'url': 'https://example.org/lottery'}
        for lottery in (usual, {**usual, 'kind': 'qualifying', 'usual': 'в сентябре'}):
            self.assertEqual(abroad_fields('Марафон', 'W-DEU', {**BERLIN, 'lottery': lottery}, COUNTRIES),
                             {'abroad': 'world'})
        for broken in ({**usual, 'opens': '2027-10-01'},  # объявленные даты заменяют обычный период
                       {**usual, 'results': '2027-12-03'},
                       {key: value for key, value in usual.items() if key != 'season'},
                       {key: value for key, value in usual.items() if key != 'url'},
                       {**usual, 'extra': 1}, {**usual, 'kind': 'lottery'}, {**usual, 'usual': ''},
                       {**usual, 'usual': 'обычно в октябре'}, {**usual, 'usual': 'в октябре.'},
                       {**usual, 'usual': 'в октябре ' * 10}):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                abroad_fields('Марафон', 'W-DEU', {**BERLIN, 'lottery': broken}, COUNTRIES)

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


def build(work, *extra):
    output = work.parent / 'site' / 'index.html'
    result = subprocess.run([sys.executable, '-S', str(work/'build_report.py'), '--web-assets', '--archive-date', BEFORE_SEASON, '--output', str(output), *extra],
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
        details['Тестовый городской марафон'] = {**BERLIN, 'state': 'open', 'regUrl': 'https://example.org/register',
            'deadline': '2027-09-01', 'deadlineTime': '23:59',
            'slots': [{'id': 1, 'km': 42.195, 'price': 215, 'date': '2027-09-26', 'time': '09:15', 'legacyKeys': [[42.195, '']]}]}
        details['Тестовый полумарафон соседей'] = {'utcOffset': '+05:00',
            'slots': [{'id': 1, 'km': 21.1, 'legacyKeys': [[21.1, '']]}]}
        (abroad/'race_details.json').write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding='utf-8')
        registry = json.loads((abroad/'distance_ids.json').read_text(encoding='utf-8'))
        registry['races'].update({str(cls.ids[0]): [1], str(cls.ids[1]): [1]})
        (abroad/'distance_ids.json').write_text(json.dumps(registry, ensure_ascii=False), encoding='utf-8')
        # Курс ЦБ «на сегодня» (как при публикации): евро 90 ₽ — справочно 215 € ≈ 19 400 ₽.
        cls.rates = {'date': moscow_today().isoformat(), 'rates': {'EUR': 90.0, 'USD': 80.0, 'GBP': 105.0, 'NZD': 45.0, 'AUD': 50.0, 'TRY': 1.6, 'ZAR': 4.5, 'KZT': 0.15, 'UZS': 0.0065}}
        (root/'rates.json').write_text(json.dumps(cls.rates), encoding='utf-8')
        cls.plain, cls.abroad = build(plain), build(abroad, '--cbr-rates', str(root/'rates.json'))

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
        # Справочные рубли по курсу ЦБ — только у иностранной цены и только со сборки с курсом.
        self.assertEqual((world['detail']['slots'][0]['priceRub'], world['detail']['fxOn']), (19400, self.rates['date']))
        self.assertNotIn('fxOn', near['detail'])
        self.assertFalse(any('priceRub' in slot or 'fxOn' in race.get('detail', {})
                             for race in races.values() if 'abroad' not in race for slot in race.get('detail', {}).get('slots', [])))
        plain = constant(self.plain, 'races')
        self.assertFalse(any('fxOn' in race.get('detail', {}) for race in plain))
        foreign = [race for race in races.values() if race.get('detail', {}).get('currency', 'RUB') != 'RUB'
                   and any('price' in slot for slot in race['detail']['slots'])]
        for race in foreign:
            rate = self.rates['rates'][race['detail']['currency']]
            self.assertEqual([slot.get('priceRub') for slot in race['detail']['slots']],
                             [reference_rub(slot['price'], rate) if slot.get('price') else None for slot in race['detail']['slots']])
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
        maps = [next((Path(self.folder.name)/kind/'site'/'assets').glob('map.*.js')).read_bytes() for kind in ('plain', 'abroad')]
        self.assertEqual(maps[0], maps[1])  # контуры регионов и соседей не зависят от зарубежных стартов

    def test_page_in_browser_filters_searches_and_shows_foreign_prices_and_times(self):
        """Настоящая страница в Chrome без окна: фильтры, поиск, валюта и местное время зарубежных стартов."""
        chrome = check_live_site.browser()
        if not chrome:
            if os.environ.get('CI'):
                self.fail('Chrome не найден: проверка страницы в браузере обязательна в CI')
            self.skipTest('Chrome не найден')
        site = Path(self.folder.name) / 'abroad' / 'site'
        script = next((site / 'assets').glob('calendar.*.js'))
        # Пробник дописывается в конец скрипта страницы (только в тестовой копии) и пишет итог в DOM.
        script.write_text(script.read_text(encoding='utf-8') + PROBE.replace('__WORLD__', str(self.ids[0])), encoding='utf-8')
        freeze_browser_date(script)
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for _ in range(3):
            dom = check_live_site.dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=30000',
                                            '--dump-dom', f'http://127.0.0.1:{server.server_port}/index.html'], 90)
            if dom and 'id="abroad-probe"' in dom:
                break
        found = re.search(r'<pre id="abroad-probe">(.*?)</pre>', dom or '', re.S)
        self.assertTrue(found, 'страница не отрисовалась')
        result = json.loads(html.unescape(found[1]))
        self.assertNotIn('error', result, result.get('error'))
        races = {race['id']: race for race in constant(self.abroad, 'races')}
        majors = sorted(json.loads((WORK/'world_majors.json').read_text(encoding='utf-8'))['races'])
        # «Мировые мейджоры» — ровно семь стартов из списка, и кнопка снимает фильтр обратно.
        self.assertEqual(result['majors'], majors)
        self.assertEqual(result['afterMajors'], len(races))
        # Регион: группы «Россия» и «Другие страны»; «Все другие страны» — только зарубежные.
        self.assertEqual(result['groups'][:1], ['Россия'])
        self.assertIn('Другие страны', result['groups'])
        self.assertEqual(result['world'], sorted(i for i, r in races.items() if r.get('abroad') == 'world'))
        self.assertEqual(result['russia'], sorted(i for i, r in races.items() if 'abroad' not in r))
        # Поиск по оригинальному названию и латиницей с диакритикой.
        self.assertEqual(result['original'], [self.ids[0]])
        self.assertIn(246, result['istanbul'])
        # Цена в валюте старта, рядом — справочные рубли по курсу ЦБ с датой курса над таблицей.
        self.assertIn('€', result['price'])
        self.assertNotIn('₽', result['price'])
        # Неразрывные пробелы: «≈», число и знак рубля не разрываются.
        self.assertEqual(result['rub'], '≈\u00a019\u00a0400\u00a0₽')
        day = date.fromisoformat(self.rates['date'])
        self.assertIn(f'по\u00a0курсу ЦБ на\u00a0{day.day}\u00a0', result['fx'])
        self.assertIn(str(day.year), result['fx'])
        self.assertGreater(result['russianTotal'], 200)
        self.assertEqual(result['russianCards'], result['russianTotal'])
        self.assertEqual(result['russianFx'], 0)
        self.assertEqual((result['fxBelowTable'], result['fxSmaller'], result['fxMuted']), ('TABLE', True, True))
        # Время: «по местному времени», а в календаре 09:15 по Берлину (UTC+2) — это 07:15 UTC.
        self.assertIn('по местному времени', result['deadline'].replace('\u00a0', ' '))
        self.assertNotIn('мск', result['deadline'])
        self.assertIn('DTSTART:20270926T071500Z', result['calendar'])
        self.assertEqual((result['cardLinks'], result['aboutBelowTable'], result['cardHeadings']), (0, True, 0))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


PROBE = r'''
;setTimeout(()=>{
  const out={};
  try {
    const ids=()=>visible.map(race=>race.id).sort((a,b)=>a-b);
    const set=(control,value,event)=>{control.value=value;control.dispatchEvent(new Event(event,{bubbles:true}));};
    const majors=document.getElementById('quick-majors');
    majors.click();out.majors=ids();majors.click();out.afterMajors=visible.length;
    out.groups=[...controls.region.querySelectorAll('optgroup')].map(group=>group.label);
    set(controls.region,'@world','change');out.world=ids();
    set(controls.region,'@russia','change');out.russia=ids();
    set(controls.region,'','change');
    set(controls.query,'example city','input');out.original=ids();
    set(controls.query,'istanbul','input');out.istanbul=ids();
    set(controls.query,'','input');
    const id=__WORLD__,race=races.find(race=>race.id===id),detail=document.getElementById('race-detail-'+id);
    // Карточку раскрываем, как посетитель: неразрывные пробелы в ней ставятся при первом раскрытии.
    if (detail.hidden) document.getElementById('race-button-'+id).click();
    const price=detail.querySelector('.price-value');
    out.price=price.firstChild.textContent;out.rub=price.querySelector('.price-rub')?.textContent;
    const fx=detail.querySelector('.price-fx');out.fx=fx?.textContent;
    // Пояснение — под таблицей, мельче и бледнее цены.
    out.fxBelowTable=fx?.previousElementSibling?.tagName;
    out.fxSmaller=parseFloat(getComputedStyle(fx).fontSize)<parseFloat(getComputedStyle(price).fontSize);
    out.fxMuted=getComputedStyle(fx).color!==getComputedStyle(price).color;
    // Содержимое карточки строится при раскрытии: сначала раскрываем все российские.
    const russian=races.filter(race=>!race.abroad).map(race=>{
      const node=document.getElementById('race-detail-'+race.id);
      if (node?.hidden) document.getElementById('race-button-'+race.id).click();
      return node;
    });
    out.russianTotal=russian.length;
    out.russianCards=russian.filter(node=>node?.querySelector('.race-planning')).length;
    out.russianFx=russian.filter(node=>node&&node.querySelector('.price-rub, .price-fx')).length;
    out.deadline=detail.querySelector('.reg-summary')?.textContent||'';
    // Ссылок в карточке нет (сайт — в названии), всё о забеге — под таблицей дистанций, без подзаголовков.
    out.cardLinks=detail.querySelectorAll('a').length;
    out.aboutBelowTable=Boolean(detail.querySelector('.course-details').compareDocumentPosition(detail.querySelector('.race-about'))&Node.DOCUMENT_POSITION_FOLLOWING);
    out.cardHeadings=detail.querySelectorAll('h3,dt').length;
    out.calendar=calendarEvent(race,race.detail.slots[0]);
  } catch (error) {out.error=String(error&&error.stack||error);}
  const pre=document.createElement('pre');pre.id='abroad-probe';pre.textContent=JSON.stringify(out);document.body.append(pre);
},1500);
'''


if __name__ == '__main__':
    unittest.main()
