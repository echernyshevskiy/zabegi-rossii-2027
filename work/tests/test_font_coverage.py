import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from unittest import TestCase

from work.font_coverage import text_characters, validate_font


WORK = Path(__file__).parents[1]
FONT = WORK / 'territory-inter.woff2'
MANIFEST = WORK / 'territory-inter-coverage.json'


class FontCoverage(TestCase):
    def test_required_letters_currency_arrows_and_number_spaces_are_available(self):
        validate_font('ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz '
                      'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ '
                      'абвгдеёжзийклмнопрстуфхцчшщъыьэюя 1\u00a0234\u202f567 ₽ «Тест» — … ←↑→↓ ≥',
                      FONT, MANIFEST)

    def test_literal_entity_javascript_and_css_escapes_cannot_hide_a_missing_character(self):
        for text in ('Старт Ω', 'Старт &#937;', r'Старт \u03A9', r'Старт \u{3A9}', r'content:"\3A9 "'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'U\\+03A9'):
                validate_font(text, FONT, MANIFEST)
        self.assertIn(0x10400, text_characters(r'\uD801\uDC00'))
        self.assertNotIn(0xD801, text_characters(r'\uD801\uDC00'))
        self.assertNotIn(0x10400, text_characters(r'\uD801 text \uDC00'))

    def test_manifest_is_bound_to_the_actual_font_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / 'font.woff2'
            changed.write_bytes(FONT.read_bytes() + b'changed')
            with self.assertRaisesRegex(ValueError, 'не совпадают'):
                validate_font('Тест', changed, MANIFEST)

    def test_prepared_asset_saves_at_least_350_kib_in_the_embedded_font(self):
        # Baseline font from main before stage 7: 352240 bytes, base64 469656 bytes.
        self.assertGreaterEqual(469656 - len(base64.b64encode(FONT.read_bytes())), 350 * 1024)
        manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
        self.assertEqual(manifest['axes'], {'opsz': [14.0, 14.0, 32.0], 'wght': [100.0, 400.0, 900.0]})

    def test_real_build_works_without_site_packages_and_embeds_font_and_license(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'index.html'
            result = subprocess.run([sys.executable, '-S', str(WORK / 'build_report.py'), '--output', str(output)],
                                    cwd=WORK.parent, capture_output=True, encoding='utf-8',
                                    env=dict(os.environ, PYTHONIOENCODING='utf-8'))
            self.assertEqual(result.returncode, 0, result.stderr)
            html = output.read_text(encoding='utf-8')
            embedded = re.search(r'data:font/woff2;base64,([A-Za-z0-9+/=]+)', html)
            self.assertIsNotNone(embedded)
            self.assertEqual(hashlib.sha256(base64.b64decode(embedded[1])).digest(), hashlib.sha256(FONT.read_bytes()).digest())
            self.assertIn((WORK / 'territory-inter-license.txt').read_text(encoding='utf-8'), html)
            self.assertNotRegex(html, r'<script\b[^>]*\bsrc=|<link\b[^>]*rel=["\']stylesheet')

    def test_real_build_rejects_a_rare_character_in_page_or_catalogue_before_writing_html(self):
        for source in ('report.template.html', 'race_details.json'):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as directory:
                work = Path(directory) / 'work'
                shutil.copytree(WORK, work, ignore=shutil.ignore_patterns('__pycache__', 'tests'))
                path = work / source
                if source.endswith('.json'):
                    details = json.loads(path.read_text(encoding='utf-8'))
                    next(iter(details.values()))['note'] = 'Проверка Ω'
                    path.write_text(json.dumps(details, ensure_ascii=False), encoding='utf-8')
                else:
                    path.write_text(path.read_text(encoding='utf-8') + '<p>Проверка Ω</p>', encoding='utf-8')
                output = Path(directory) / 'result.html'
                result = subprocess.run([sys.executable, '-S', str(work / 'build_report.py'), '--output', str(output)],
                                        cwd=directory, capture_output=True, encoding='utf-8',
                                        env=dict(os.environ, PYTHONIOENCODING='utf-8'))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('U+03A9', result.stderr)
                self.assertIn('prepare_font.py', result.stderr)
                self.assertFalse(output.exists())
