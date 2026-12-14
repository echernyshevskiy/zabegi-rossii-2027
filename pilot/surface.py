"""Тип покрытия из явной строки организатора «Покрытие – …» (решение владельца 15.12.2026).

Сборщик не угадывает покрытие по месту («парк», «лес»): тип ставится, только если организатор
прямо написал, из чего трасса. Таблица:

- асфальт, брусчатка, плитка, резиновая или тартановая дорожка, бетон — «Асфальт» (A);
- твёрдое покрытие вместе с грунтом, тропами, песком или гравием — «Сититрейл» (C);
- только грунт, тропы, песок, гравий, трава — «Трейл» (T).

Снег, лёд и всё прочее не сопоставляются: тип остаётся «уточняется» (U).
"""
import argparse
import json
import re
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

PHRASE = re.compile(r'покрыти[ея](?:\s+трассы)?\s*[-–—:]\s*([^.;!?\n]{3,120})', re.I)
HARD = re.compile(r'асфальт|брусчат|плитк|резинов|тартан|бетон', re.I)
SOFT = re.compile(r'грунт|тропинк|троп[аыу]\b|песо?к|песчан|гравий|гравийн|щеб[её]н|трав[аяну]', re.I)
OTHER = re.compile(r'сне[гж]|л[её]д|ледян', re.I)
RR = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode='
USER_AGENT = 'zabegi-calendar-surface/1.0'


def phrases(text):
    return [' '.join(m[1].split()) for m in PHRASE.finditer(text or '')]


def classify(phrase):
    if OTHER.search(phrase):
        return None
    hard, soft = bool(HARD.search(phrase)), bool(SOFT.search(phrase))
    return 'C' if hard and soft else 'A' if hard else 'T' if soft else None


def surface_kind(text):
    """Тип по единственному однозначному описанию покрытия или None."""
    kinds = {classify(p) for p in phrases(text)}
    return kinds.pop() if len(kinds) == 1 and None not in kinds else None


def rr_text(payload):
    # Описание — необязательная подсказка: странный ответ площадки не должен откладывать новый старт.
    html = payload.get('descriptionHtml') if isinstance(payload, dict) else None
    if not isinstance(html, str):
        return ''
    return ' '.join(BeautifulSoup(html, 'html.parser').get_text(' ').split())


def rr_code(url):
    m = re.fullmatch(r'https://reg\.russiarunning\.com/event/([A-Za-z0-9_-]+)/?', url or '')
    return m[1] if m else None


def fetch_rr(code):
    request = Request(RR + code, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
    with urlopen(request, timeout=25) as response:
        return json.loads(response.read())


def update(races_text, fetch=fetch_rr):
    """Проставить тип стартам «уточняется» с явной строкой о покрытии на Russia Running."""
    lines, report = [], []
    for line in races_text.splitlines(keepends=True):
        row = line.rstrip('\r\n').split('|')
        if line.startswith('#') or len(row) < 15 or row[6] != 'U':
            lines.append(line)
            continue
        code = rr_code(row[14]) or rr_code(row[13])
        status, found = 'no_source', None
        if code:
            try:
                text = rr_text(fetch(code))
                found = surface_kind(text)
                status = 'set' if found else ('ambiguous' if phrases(text) else 'no_phrase')
                evidence = '; '.join(phrases(text))
            except Exception as error:  # noqa: BLE001 — отчёт, а не сбой прогона
                status, evidence = 'error', type(error).__name__
        else:
            evidence = ''
        if found:
            row[6] = found
            line = '|'.join(row) + line[len(line.rstrip('\r\n')):]
        lines.append(line)
        report.append(dict(id=int(row[0]), name=row[8], status=status, kind=found, evidence=evidence if code else ''))
    return ''.join(lines), report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    path = 'work/races.txt'
    text = open(path, encoding='utf-8', newline='').read()
    result, report = update(text)
    names = {'A': 'Асфальт', 'C': 'Сититрейл', 'T': 'Трейл'}
    print('| № | Старт | Итог | Строка организатора |\n|---|---|---|---|')
    for r in report:
        verdict = names.get(r['kind']) or {'no_source': 'нет страницы Russia Running', 'no_phrase': 'покрытие не указано',
                                          'ambiguous': 'не сопоставлено', 'error': 'страница не открылась'}[r['status']]
        print(f"| {r['id']} | {r['name']} | {verdict} | {r['evidence']} |")
    if args.apply and result != text:
        open(path, 'w', encoding='utf-8', newline='').write(result)


if __name__ == '__main__':
    main()
