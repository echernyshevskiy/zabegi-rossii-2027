import functools
import hashlib
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from work import check_live_site as live


POPEN = subprocess.Popen


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class LiveSiteCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / 'assets').mkdir()
        self.page = b'<link href="assets/a.css"><script src="assets/a.js"></script>'
        (self.root / 'index.html').write_bytes(self.page)
        (self.root / 'assets/a.css').write_text('body{}', encoding='utf-8')
        (self.root / 'assets/a.js').write_text('render();const mapSource="assets/map.0c2d.js";const worldSource="assets/world.0a1b.js";'
                                               'const detailsSource="assets/details.0e3f.js";', encoding='utf-8')
        (self.root / 'assets/details.0e3f.js').write_text('zabegiDetails({"1":{"detail":{"description":"Трасса"}}});\n',
                                                         encoding='utf-8', newline='\n')
        (self.root / 'assets/world.0a1b.js').write_text('zabegiWorld([["CAN","Канада","M0 0l1 1z"]]);', encoding='utf-8')
        (self.root / 'assets/map.0c2d.js').write_text('zabegiMap({"shapes":[["MOS","M0 0l1 1z"]],"near":[]});', encoding='utf-8')
        (self.root / 'races.json').write_text(json.dumps({'version': 1, 'races': [{'id': 1}, {'id': 2}]}), encoding='utf-8')
        (self.root / 'organizer-statistics.json').write_text('{}', encoding='utf-8')
        (self.root / 'proposal-publications.json').write_text('{}', encoding='utf-8')
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(QuietHandler, directory=str(self.root)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_port}/'
        patcher = mock.patch.object(live, 'fetch', functools.partial(live.fetch, attempts=1, pause=0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_check(self, **kwargs):
        return live.check(self.base, wait=0, render=False, **kwargs)[0]

    def test_published_site_matching_the_build_passes(self):
        self.assertEqual(self.run_check(index_sha=hashlib.sha256(self.page).hexdigest(), races=2), [])

    def test_stale_page_missing_file_and_wrong_count_are_reported(self):
        problems = self.run_check(index_sha='0' * 64, races=2)
        self.assertTrue(any('не совпадает с собранной' in p for p in problems))
        (self.root / 'assets/a.js').unlink()
        problems = self.run_check(races=3)
        self.assertTrue(any('assets/a.js' in p for p in problems))
        self.assertTrue(any('стартов 2, а собрано 3' in p for p in problems))

    def test_world_outlines_loaded_by_the_map_code_are_checked(self):
        world = self.root / 'assets/world.0a1b.js'
        world.write_text('<html>Not found</html>', encoding='utf-8')
        self.assertTrue(any('world.0a1b.js' in p and 'повреждены' in p for p in self.run_check(races=2)))
        world.unlink()
        self.assertTrue(any('world.0a1b.js' in p for p in self.run_check(races=2)))
        (self.root / 'assets/a.js').write_text('render()', encoding='utf-8')
        self.assertTrue(any('файл контуров мира' in p for p in self.run_check(races=2)))

    def test_map_outlines_loaded_after_the_list_are_checked(self):
        outlines = self.root / 'assets/map.0c2d.js'
        outlines.write_text('<html>Not found</html>', encoding='utf-8')
        self.assertTrue(any('map.0c2d.js' in p and 'повреждены' in p for p in self.run_check(races=2)))
        outlines.unlink()
        self.assertTrue(any('map.0c2d.js' in p for p in self.run_check(races=2)))
        (self.root / 'assets/a.js').write_text('render();const worldSource="assets/world.0a1b.js";', encoding='utf-8')
        self.assertTrue(any('файл контуров карты' in p for p in self.run_check(races=2)))

    def test_card_details_loaded_after_the_list_are_checked(self):
        details = self.root / 'assets/details.0e3f.js'
        details.write_text('<html>Not found</html>', encoding='utf-8')
        self.assertTrue(any('details.0e3f.js' in p and 'повреждены' in p for p in self.run_check(races=2)))
        details.write_text('zabegiDetails({"1":{', encoding='utf-8')  # обрыв на середине
        self.assertTrue(any('details.0e3f.js' in p and 'повреждены' in p for p in self.run_check(races=2)))
        details.unlink()
        self.assertTrue(any('details.0e3f.js' in p for p in self.run_check(races=2)))
        (self.root / 'assets/a.js').write_text('render()', encoding='utf-8')
        self.assertTrue(any('файл подробностей' in p for p in self.run_check(races=2)))

    def test_private_person_surname_in_card_details_is_reported(self):
        surname = live.private_surnames()[0]
        (self.root / 'assets/details.0e3f.js').write_text(f'zabegiDetails({{"1":{{"detail":{{"terrain":"{surname}"}}}}}});\n',
                                                         encoding='utf-8', newline='\n')
        self.assertTrue(any(surname in p and 'details' in p for p in self.run_check()))

    def test_private_person_surname_in_published_code_is_reported(self):
        surname = live.private_surnames()[0]
        (self.root / 'assets/a.js').write_text(f'const org="{surname}"', encoding='utf-8')
        self.assertTrue(any(surname in p for p in self.run_check()))

    def test_hung_browser_is_retried_and_reported_only_if_it_never_answers(self):
        # 12.12.2026 браузер проверки завис один раз, и исправный сайт получил красную проверку.
        page = '<div id="races"><div class="race"></div><div class="race open"></div></div>'
        with mock.patch.object(live, 'browser', return_value='chrome'):
            with mock.patch.object(live, 'dump_dom', side_effect=[None, page]) as run:
                self.assertEqual(live.rendered_races('http://x/'), (2, ''))
                self.assertEqual(run.call_count, 2)
            with mock.patch.object(live, 'dump_dom', return_value=None) as run:
                count, why = live.rendered_races('http://x/')
                self.assertEqual((count, run.call_count), (0, 3))
                self.assertIn('завис', why)

    def test_hung_process_is_stopped(self):
        started = time.monotonic()
        code = 'import sys,time;print("x",flush=True);time.sleep(60)'
        script = self.root / 'hang.py'
        script.write_text(code, encoding='utf-8')
        launcher = [sys.executable, str(script)]
        with mock.patch.object(live.subprocess, 'Popen', side_effect=lambda command, **kw: POPEN([command[0], command[2]], **kw)):
            self.assertIsNone(live.dump_dom(launcher, 1))
        self.assertLess(time.monotonic() - started, 30)

    def test_private_surnames_come_from_source_data(self):
        surnames = live.private_surnames()
        self.assertIn('Родниковский', surnames)  # «Фамилия Имя Отчество»
        self.assertIn('Панкратов', surnames)  # реестр частных лиц, «Имя Фамилия»
        self.assertNotIn('Артём', surnames)


if __name__ == '__main__':
    unittest.main()
