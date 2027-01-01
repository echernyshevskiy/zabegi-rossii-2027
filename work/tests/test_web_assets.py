import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

WORK = Path(__file__).resolve().parents[1]


class WebBuildTests(unittest.TestCase):
    def test_archive_covers_every_month_of_a_past_race_and_keeps_ongoing_races_initial(self):
        from work.web_assets import publish_archive

        past = {'id': 4, 'start': '2027-01-31', 'end': '2027-02-02', 'detail': {'slots': [{'id': 71}]}}
        active = {'id': 5, 'start': '2027-02-02', 'end': '2027-02-03'}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            upcoming, archive = publish_archive([past, active], '2027-02-03', root)
            self.assertEqual(upcoming, [active])
            self.assertEqual(archive['locations'], {4: 2})
            self.assertEqual(set(archive['months']), {1, 2})
            for file in archive['months'].values():
                self.assertEqual(json.loads((root/file).read_bytes()), [past])

    def test_browser_data_excludes_only_editorial_fields(self):
        from work.web_assets import browser_data

        details = {
            'description': 'Race description',
            'autopilotNotes': ['note'],
            'newRaceSource': {'url': 'https://example.org/race'},
            'regulationUrl': 'https://example.org/rules',
            'descriptionSource': 'https://example.org/route',
            'registrationNote': 'Registration details',
            'slots': [{
                'id': 1,
                'price': 0,
                'time': '09:00',
                'sourceBinding': {'url': 'https://example.org/course'},
                'priceSource': 'https://example.org/price',
                'priceUntil': '2027-04-01',
            }, {'id': 2, 'heldTime': '05:00'}],
        }
        records = [{'id': 1, 'source': 'https://example.org/race', 'detail': details}, {'id': 2}]
        original = json.loads(json.dumps(records))
        self.assertEqual(browser_data(records), [
            {'id': 1, 'source': 'https://example.org/race', 'detail': {
                'description': 'Race description',
                'registrationNote': 'Registration details',
                'slots': [{'id': 1, 'price': 0, 'time': '09:00', 'priceUntil': '2027-04-01'}, {'id': 2}],
            }},
            {'id': 2},
        ])
        self.assertEqual(records, original)

    def test_html_tag_case_does_not_hide_an_extra_script_or_leave_main_inline(self):
        sys.path.insert(0, str(WORK))
        from web_assets import split_web_assets
        template='<SCRIPT>early()</sCrIpT><STYLE>url("data:font/woff2;base64,Zm9udA==")</style><img src="data:image/png;base64,aW1hZ2U="><ScRiPt>main()</SCRIPT>'
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            html=split_web_assets(template,folder)
            self.assertIn('<SCRIPT>early()</sCrIpT>',html)
            self.assertNotIn('main()',html)
            script=re.search(r'defer src="([^"]+)"',html)[1]
            self.assertEqual((folder/script).read_text(encoding='utf-8'),'main()')
            self.assertIn('rel="stylesheet"',html)
            self.assertIsNone(re.search('<style>',html,re.I))
            for extra in ('<SCRIPT>extra()</SCRIPT>','<script>extra()</script>'):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    split_web_assets(template+extra,folder)

    def test_web_build_is_small_complete_and_keeps_early_read_before_styles_and_data(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'nested' / 'index.html'
            result = subprocess.run([sys.executable, '-S', str(WORK/'build_report.py'), '--web-assets', '--output', str(output)],
                                    cwd=WORK.parent, capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
            self.assertEqual(result.returncode, 0, result.stderr)
            html = output.read_text(encoding='utf-8')
            self.assertLess(output.stat().st_size, 100_000)
            self.assertLess(html.index('teamStartup.start()'), html.index('rel="stylesheet"'))
            self.assertNotIn('const races=[', html)
            self.assertNotIn('data:font/', html)
            self.assertNotIn('data:image/png', html)
            refs = re.findall(r'(?:href|src)="(assets/[^"<>]+)"', html)
            self.assertEqual(len(refs), 2)
            contents = {}
            for ref in refs:
                path = output.parent/ref
                self.assertTrue(path.is_file(), ref)
                raw = path.read_bytes()
                self.assertIn(hashlib.sha256(raw).hexdigest()[:20], path.name)
                contents[path.suffix] = raw
            css = contents['.css'].decode('utf-8')
            font_name = re.search(r'url\("(inter\.[^"/]+\.woff2)"\)', css)[1]
            self.assertEqual((output.parent/'assets'/font_name).read_bytes(), (WORK/'territory-inter.woff2').read_bytes())
            js = contents['.js'].decode('utf-8')
            self.assertIn('const races=', js)
            race_payload = re.search(r'const races=(.*?);\n', js)[1]
            details = next((output.parent/'assets').glob('details.*.js')).read_text(encoding='utf-8')
            for payload in (race_payload, details):
                self.assertNotRegex(
                    payload,
                    r'"(?:autopilotNotes|sourceBinding|newRaceSource|regulationUrl|priceSource|descriptionSource)":',
                )
            for path in output.parent.rglob('*'):  # служебные часы не публикуются ни одним файлом
                if path.is_file():
                    self.assertNotIn(b'heldTime', path.read_bytes(), path.name)
            self.assertIn('teamPendingMarksHandler=applyPendingTeamMarks', js)
            self.assertIn('contact-open', js)
            self.assertNotIn('const TeamRead=', js)
            self.assertIn('calendar-load-error', html)
            self.assertRegex(html, r'<section id="catalog-map"[^>]*\bhidden')
            self.assertRegex(html, r'<div id="catalog-content"[^>]*\bhidden')
            self.assertRegex(html, r'<p id="catalog-loading"[^>]*role="status"')
            self.assertRegex(html, r'<div class="search-panel"[^>]*\binert')
            self.assertRegex(html, r'<div id="catalog-view-controls"[^>]*\binert')
            self.assertIn('onerror=', html)
            self.assertIn('defer src=', html)
            self.assertIn((WORK/'territory-inter-license.txt').read_text(encoding='utf-8'), html)
            self.assertGreater(len(json.loads((output.parent/'races.json').read_text(encoding='utf-8'))['races']), 0)

    def test_asset_names_follow_content_and_never_use_previous_payload(self):
        sys.path.insert(0, str(WORK))
        from web_assets import split_web_assets
        font = base64.b64encode(b'font').decode()
        image = base64.b64encode(b'image').decode()
        template = '<script>early()</script><style>src:url("data:font/woff2;base64,'+font+'")</style><img src="data:image/png;base64,'+image+'"><script>PAYLOAD</script>'
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            first = split_web_assets(template.replace('PAYLOAD', 'old()'), folder)
            second = split_web_assets(template.replace('PAYLOAD', 'new()'), folder)
            one = re.search(r'defer src="([^"]+)"', first)[1]
            two = re.search(r'defer src="([^"]+)"', second)[1]
            self.assertNotEqual(one, two)
            self.assertEqual((folder/two).read_text(encoding='utf-8'), 'new()')
            self.assertEqual(re.search(r'href="([^"]+)"', first)[1], re.search(r'href="([^"]+)"', second)[1])
