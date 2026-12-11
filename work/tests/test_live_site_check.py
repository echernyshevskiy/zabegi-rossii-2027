import functools
import hashlib
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from work import check_live_site as live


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
        (self.root / 'assets/a.js').write_text('render()', encoding='utf-8')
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

    def test_private_person_surname_in_published_code_is_reported(self):
        surname = live.private_surnames()[0]
        (self.root / 'assets/a.js').write_text(f'const org="{surname}"', encoding='utf-8')
        self.assertTrue(any(surname in p for p in self.run_check()))

    def test_private_surnames_come_from_source_data(self):
        surnames = live.private_surnames()
        self.assertIn('Родниковский', surnames)  # «Фамилия Имя Отчество»
        self.assertIn('Панкратов', surnames)  # реестр частных лиц, «Имя Фамилия»
        self.assertNotIn('Артём', surnames)


if __name__ == '__main__':
    unittest.main()
