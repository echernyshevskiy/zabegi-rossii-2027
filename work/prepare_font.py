"""One-time pyftsubset preparation; never called by build_report.py or CI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from font_coverage import missing_message, project_text, text_characters


WORK = Path(__file__).resolve().parent
SOURCE_REF = 'b44ecb59f9f16100119d588bd313d6194ba1b848'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Original full Inter WOFF2; otherwise read the recorded Git revision.')
    args = parser.parse_args()
    from fontTools.ttLib import TTFont
    import fontTools

    source_bytes = (args.source.read_bytes() if args.source else subprocess.check_output(
        ['git', 'show', f'{SOURCE_REF}:work/territory-inter.woff2'], cwd=WORK.parent))
    output = WORK / 'territory-inter.woff2'
    manifest_path = WORK / 'territory-inter-coverage.json'
    required = text_characters(project_text(WORK))
    # Full Russian and basic Latin alphabets, keyboard punctuation and Intl formatting.
    required.update(range(0x20, 0x7F))
    required.update(range(0x410, 0x450))
    required.update(map(ord, 'Ёё\u00a0\u2007\u2009\u202f\u2011\u2013\u2014\u2018\u2019\u201c\u201d…₽←↑→↓−≤≥'))
    # Зарубежные старты: оригинальные названия с диакритикой (Göteborg, Maratón, Łódź) и знаки валют.
    required.update(set(range(0xC0, 0x180)) - {0x149})  # ŉ устарела, её нет и в полном Inter
    required.update(map(ord, '€£¥'))
    required.add(0x307)  # строчная от турецкой «İ» (İstanbul) — «i» с надстрочной точкой
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / 'full.woff2'
        target = Path(directory) / 'subset.woff2'
        source.write_bytes(source_bytes)
        with TTFont(source) as original:
            missing = required - set(original.getBestCmap())
        if missing:
            raise ValueError(missing_message(missing) + ' Исходный полный шрифт также не содержит эти символы.')
        unicodes = ','.join(f'U+{cp:04X}' for cp in sorted(required))
        executable = Path(sys.executable).with_name('pyftsubset.exe' if os.name == 'nt' else 'pyftsubset')
        subprocess.run([str(executable), str(source), f'--unicodes={unicodes}',
                        f'--output-file={target}', '--flavor=woff2', '--layout-features+=tnum',
                        '--hinting', '--no-ignore-missing-unicodes', '--no-recalc-timestamp'], check=True)
        with TTFont(target) as prepared:
            codepoints = sorted(prepared.getBestCmap())
            if required - set(codepoints):
                raise ValueError(missing_message(required - set(codepoints)))
            axes = {axis.axisTag: [axis.minValue, axis.defaultValue, axis.maxValue]
                    for axis in prepared['fvar'].axes}
        data = target.read_bytes()
    manifest = dict(version=1, sha256=hashlib.sha256(data).hexdigest(), codepoints=codepoints,
                    axes=axes, source_sha256=hashlib.sha256(source_bytes).hexdigest(),
                    source_git_ref=SOURCE_REF, fonttools_version=fontTools.__version__)
    output.write_bytes(data)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Inter: {len(source_bytes)} -> {len(data)} bytes; {len(codepoints)} codepoints; axes {axes}')


if __name__ == '__main__':
    main()
