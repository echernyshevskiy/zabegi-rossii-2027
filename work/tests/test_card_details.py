"""Подробности карточек отдельным файлом: состав двух файлов, сбой с повтором, автономный HTML."""
import functools
import hashlib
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
import unittest

WORK = Path(__file__).resolve().parents[1]
BEFORE_SEASON = '2026-12-31'


def freeze_browser_date(script, day=BEFORE_SEASON):
    source = script.read_text(encoding='utf-8')
    clock = ("globalThis.Date=class extends Date{constructor(...args){"
             f"super(...(args.length?args:['{day}T12:00:00Z']));"
             "}};\n")
    script.write_text(source.replace("'use strict';", "'use strict';\n"+clock, 1), encoding='utf-8')
sys.path.insert(0, str(WORK))
import check_live_site  # noqa: E402
from web_assets import DEFERRED_DETAIL_FIELDS, DEFERRED_RACE_FIELDS, split_details  # noqa: E402


def constant(js, name, start=''):
    return json.loads(re.search(r'const ' + re.escape(name) + r'=(' + start + r'.*?);\n', js, re.S)[1])


def build(output, *flags):
    result = subprocess.run([sys.executable, '-S', str(WORK/'build_report.py'), '--archive-date', BEFORE_SEASON, *flags, '--output', str(output)],
                            cwd=WORK.parent, capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    assert result.returncode == 0, result.stderr


def merge(light, extra):
    """То же, что делает страница, когда файл подробностей приходит."""
    races = json.loads(json.dumps(light))
    by_id = {str(race['id']): race for race in races}
    for race_id, part in extra.items():
        fields = dict(part)
        detail = fields.pop('detail', None)
        by_id[str(race_id)].update(fields)
        if detail:
            by_id[str(race_id)]['detail'].update(detail)
    return races


# Пробник дописывается в конец основного скрипта тестовой копии: первый запрос файла подробностей
# срывается (сервер отдаёт 404), повтор проходит.
PROBE = r'''
;(async()=>{
  const out={};
  const wait=check=>new Promise((done,fail)=>{const end=Date.now()+20000,step=()=>check()?done():Date.now()>end?fail(Error('timeout')):setTimeout(step,50);step();});
  try {
    const id=__ID__,race=byId.get(id),card=()=>get('race-detail-'+id),about=()=>card().querySelector('.race-about');
    get('race-button-'+id).click();
    out.early={state:detailsState,text:about().textContent,rows:card().querySelectorAll('.course-details tbody tr').length,
      buy:card().querySelectorAll('.save-distance').length};
    await wait(()=>detailsState==='failed');
    out.failed={text:about().textContent,retry:Boolean(about().querySelector('.race-details-retry'))};
    // Отметки и фильтры работают и без подробностей.
    const buy=card().querySelector('.save-distance');buy.click();out.bought=buy.getAttribute('aria-pressed');
    controls.query.value=race.name;controls.query.dispatchEvent(new Event('input',{bubbles:true}));out.found=visible.map(r=>r.id);
    controls.query.value='';controls.query.dispatchEvent(new Event('input',{bubbles:true}));
    const table=card().querySelector('.course-details'),saved=card().querySelector('.save-distance'),retry=about().querySelector('.race-details-retry');
    retry.focus();retry.click();
    out.retrying={state:detailsState,text:about().textContent,focus:document.activeElement.id};
    await wait(()=>detailsState==='ready');
    out.done={text:about().textContent,description:about().querySelector('.race-description')?.textContent,
      // Карточка дополнена на месте: те же узлы, раскрыта, отметка на месте.
      same:card().querySelector('.course-details')===table&&card().querySelector('.save-distance')===saved,
      open:!card().hidden,bought:saved.getAttribute('aria-pressed'),
      waiting:document.querySelectorAll('.race-details-wait').length,scripts:document.querySelectorAll('script[src*="details."]').length};
  } catch (error) {out.error=String(error&&error.stack||error)+' '+detailsState;}
  const pre=document.createElement('pre');pre.id='details-probe';pre.textContent=JSON.stringify(out);document.body.append(pre);
})();
'''


class Flaky(http.server.SimpleHTTPRequestHandler):
    requests = []

    def do_GET(self):
        if '/details.' in self.path:
            self.requests.append(self.path)
            if len(self.requests) == 1:
                return self.send_error(404)
        super().do_GET()

    def log_message(self, *args):
        pass


class CardDetailsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.site, cls.standalone = root/'site'/'index.html', root/'standalone'/'index.html'
        build(cls.site, '--web-assets')
        build(cls.standalone)
        assets = cls.site.parent/'assets'
        cls.script = next(assets.glob('calendar.*.js'))
        cls.js = cls.script.read_text(encoding='utf-8')
        cls.files = list(assets.glob('details.*.js'))
        content = cls.files[0].read_text(encoding='utf-8')
        cls.extra = json.loads(content[len('zabegiDetails('):-len(');\n')])
        cls.light = constant(cls.js, 'races', r'\[')
        cls.full = constant(cls.standalone.read_text(encoding='utf-8'), 'races', r'\[')

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_split_keeps_unknown_fields_in_the_list_and_does_not_change_the_source(self):
        records = [{'id': 1, 'source': 's', 'brandNew': 1, 'detail': {'description': 'd', 'state': 'open', 'brandNew': 2}},
                   {'id': 2, 'detail': {}}, {'id': 3}]
        original = json.loads(json.dumps(records))
        light, extra = split_details(records)
        self.assertEqual(light, [{'id': 1, 'brandNew': 1, 'detail': {'state': 'open', 'brandNew': 2}},
                                 {'id': 2, 'detail': {}}, {'id': 3}])
        self.assertEqual(extra, {1: {'source': 's', 'detail': {'description': 'd'}}})
        self.assertEqual(records, original)

    def test_two_files_together_are_the_full_data(self):
        self.assertEqual(len(self.files), 1)
        self.assertEqual(merge(self.light, self.extra), self.full)
        for race in self.light:
            self.assertFalse(DEFERRED_RACE_FIELDS & race.keys(), race['id'])
            self.assertFalse(DEFERRED_DETAIL_FIELDS & race.get('detail', {}).keys(), race['id'])
        # Отметкам, фильтрам и выгрузке в календарь всё нужное доступно сразу.
        for light, full in zip(self.light, self.full):
            for key in ('id', 'name', 'km', 'org', 'place', 'site', 'note'):
                self.assertEqual(light.get(key), full.get(key))
            for key in ('slots', 'retiredSlots', 'startPoint', 'regUrl', 'state', 'originalName'):
                self.assertEqual(light.get('detail', {}).get(key), full.get('detail', {}).get(key), (full['id'], key))
        descriptions = sum('description' in race.get('detail', {}) for race in self.full)
        self.assertGreater(descriptions, 200)
        self.assertEqual(sum('description' in part.get('detail', {}) for part in self.extra.values()), descriptions)

    def test_main_script_names_the_details_of_its_own_build(self):
        digest = hashlib.sha256(self.files[0].read_bytes()).hexdigest()[:20]
        self.assertEqual(self.files[0].name, f'details.{digest}.js')
        self.assertEqual(constant(self.js, 'detailsSource'), 'assets/' + self.files[0].name)
        self.assertNotIn('"description":', self.js)

    def test_standalone_page_has_everything_and_requests_nothing(self):
        page = self.standalone.read_text(encoding='utf-8')
        self.assertIsNone(constant(page, 'detailsSource'))
        self.assertNotRegex(page, r'assets/details\.[0-9a-f]')
        self.assertFalse((self.standalone.parent/'assets').exists())

    def test_in_browser_card_opened_early_failure_and_retry(self):
        chrome = check_live_site.browser()
        if not chrome:
            if os.environ.get('CI'):
                self.fail('Chrome не найден: проверка страницы в браузере обязательна в CI')
            self.skipTest('Chrome не найден')
        folder = Path(self.directory.name)/'probe'
        shutil.copytree(self.site.parent, folder)
        race = next(race for race in self.full if len(race.get('detail', {}).get('slots', [])) > 1
                    and race['detail'].get('description'))
        with (folder/'assets'/self.script.name).open('a', encoding='utf-8') as script:
            script.write(PROBE.replace('__ID__', str(race['id'])))
        freeze_browser_date(folder/'assets'/self.script.name)
        Flaky.requests = []
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Flaky, directory=str(folder)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for _ in range(3):
            Flaky.requests = []
            dom = check_live_site.dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=60000',
                                            # Общие отметки в тесте не трогаем: наружу браузер не ходит.
                                            '--host-resolver-rules=MAP * 0.0.0.0, EXCLUDE 127.0.0.1',
                                            '--dump-dom', f'http://127.0.0.1:{server.server_port}/index.html'], 90)
            if dom and 'id="details-probe"' in dom:
                break
        found = re.search(r'<pre id="details-probe">(.*?)</pre>', dom or '', re.S)
        self.assertTrue(found, 'страница не отрисовалась')
        result = json.loads(html.unescape(found[1]))
        self.assertNotIn('error', result, result.get('error'))
        text = lambda state: result[state]['text'].replace('\u00a0', ' ')
        self.assertIn('Загружаем описание…', text('early'))
        self.assertGreater(result['early']['rows'], 1)
        self.assertGreater(result['early']['buy'], 1)
        self.assertIn('Не удалось загрузить описание', text('failed'))
        self.assertTrue(result['failed']['retry'])
        self.assertIn(race['id'], result['found'])
        self.assertEqual(result['retrying']['focus'], f'race-button-{race["id"]}')
        self.assertIn('Загружаем описание…', text('retrying'))
        self.assertTrue(result['done']['description'])
        self.assertEqual((result['done']['same'], result['done']['open'], result['done']['waiting'], result['done']['scripts']),
                         (True, True, 0, 0))
        self.assertEqual((result['bought'], result['done']['bought']), ('true', 'true'))
        self.assertEqual(len(Flaky.requests), 2)


if __name__ == '__main__':
    unittest.main()
