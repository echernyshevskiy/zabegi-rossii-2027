"""Check the prepared font without adding fontTools to the normal build."""

import hashlib
from html import unescape
import json
from pathlib import Path
import re
import unicodedata


def text_characters(text):
    """Conservatively include source text, HTML entities and escaped literals."""
    def literal(match):
        value = int(next(group for group in match.groups() if group is not None), 16)
        return chr(value) if value <= 0x10FFFF else match[0]
    decoded = unescape(re.sub(r'\\u\{([0-9a-fA-F]{1,6})\}|\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})', literal, text))
    for content in re.finditer(r'''content\s*:\s*(["'])(.*?)\1''', text, re.S):
        for match in re.finditer(r'\\([0-9a-fA-F]{1,6})(?:\s)?', content[2]):
            value = int(match[1], 16)
            if value <= 0x10FFFF:
                decoded += chr(value)
    # JSON/JS surrogate pairs denote a single character, not two glyphs.
    decoded = decoded.encode('utf-16-le', errors='surrogatepass').decode('utf-16-le', errors='surrogatepass')
    return {ord(char) for char in decoded if not unicodedata.category(char).startswith('C')}


def missing_message(missing):
    labels = [f'{chr(cp)!r} U+{cp:04X} ({unicodedata.name(chr(cp), "без имени")})' for cp in sorted(missing)]
    return ('В шрифте Inter отсутствуют символы: ' + ', '.join(labels)
            + '. Обновите подготовленный шрифт через work/prepare_font.py; см. DEVELOPMENT.md.')


def validate_font(text, font_path, manifest_path):
    font_path, manifest_path = Path(font_path), Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (manifest.get('version') != 1
            or manifest.get('sha256') != hashlib.sha256(font_path.read_bytes()).hexdigest()):
        raise ValueError('Шрифт и перечень его символов не совпадают. Повторите work/prepare_font.py.')
    codepoints = manifest.get('codepoints')
    if (not isinstance(codepoints, list) or not codepoints
            or any(type(cp) is not int or not 0 <= cp <= 0x10FFFF for cp in codepoints)):
        raise ValueError('Неверный перечень символов подготовленного шрифта.')
    missing = text_characters(text) - set(codepoints)
    if missing:
        raise ValueError(missing_message(missing))


def project_text(work):
    paths = sorted(path for path in Path(work).iterdir()
                   if path.suffix in ('.html', '.js', '.css', '.json', '.txt')
                   or path.name == 'build_report.py')
    return '\n'.join(path.read_text(encoding='utf-8-sig') for path in paths)
