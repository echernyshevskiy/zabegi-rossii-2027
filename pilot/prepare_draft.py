"""Prepare a reviewable change to the published snapshot from pilot evidence."""

import argparse
import hashlib
import json
from collections import defaultdict
from html import escape
from math import isfinite
from pathlib import Path
from urllib.parse import quote

from pilot.check_sources import ROOT, SOURCES, configured_sources, load_baselines, price_change_needs_review


PRICE_SOURCES = {source.key: source for source in SOURCES if source.key in {'myrace', 'russiarunning'}}
FIELD_NAMES = {
    'price_rub': 'Взнос, ₽', 'date_range': 'Даты забега', 'distances_km': 'Дистанции, км',
    'registration': 'Статус регистрации', 'registration_signal': 'Признак регистрации',
    'registration_window': 'Окно регистрации', 'slot_start': 'Старт дистанции (местное время)',
    'km': 'Длина, км', 'ascent_m': 'Набор высоты, м',
}
REVIEWABLE_OBSERVATIONS = {'price_rub', 'registration_window', 'km', 'ascent_m'}


def price_observations(report):
    grouped = defaultdict(list)
    for result in report['sources']:
        source = PRICE_SOURCES.get(result['source'])
        if source is None or 'error' in result or result['race'] != source.race or result['url'] != source.url:
            continue
        fields = result.get('fields', [])
        dates = [field for field in fields if field['field'] == 'date_range']
        if len(dates) != 1 or dates[0]['decision'] != 'unchanged':
            continue
        for field in fields:
            km = field.get('slot_km')
            if field['field'] != 'price_rub' or type(km) not in (int, float) or not isfinite(km) or km <= 0:
                continue
            grouped[(source.race, km)].append((result, field))
    return grouped


def propose_prices(report, details):
    proposed = []
    for (race, km), observations in sorted(price_observations(report).items()):
        slots = [slot for slot in details.get(race, {}).get('slots', []) if slot['km'] == km]
        if len(slots) != 1 or len(observations) != 1:
            continue
        result, field = observations[0]
        old, new = field['baseline'], field['observed']
        if (field['decision'] != 'candidate' or type(old) is not int or type(new) is not int
                or old < 0 or new <= 0 or old == new or slots[0].get('price') != old
                or price_change_needs_review(old, new)):
            continue
        slots[0]['price'] = new
        proposed.append({'race': race, 'km': km, 'old': old, 'new': new,
                         'source': result['source'], 'url': result['url'], 'checked_at': result['checked_at']})
    return proposed


def draft_id(proposed):
    changes = [[item['race'], item['km'], item['old'], item['new']] for item in proposed]
    content = json.dumps(sorted(changes), ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def table_cell(value):
    if value is None:
        return '—'
    if isinstance(value, list):
        value = ' / '.join(map(str, value))
    return escape(' '.join(str(value).split())).translate(str.maketrans(
        {'|': '&#124;', '[': '&#91;', ']': '&#93;', '\x60': '&#96;'}))


def render_summary(report, proposed, run_url=''):
    summary = ['## Сравнение с опубликованным календарём', '']
    statuses = {'observed': 'Данные получены', 'partial': 'Данные частичны или спорны', 'error': 'Ошибка'}
    if coverage := report.get('coverage'):
        checks = coverage['check_status']
        summary.extend([
            f"Прямая проверка охватывает **{coverage['monitored_races']} из {coverage['catalog_races']}** стартов.",
            f"Данные прочитаны в **{checks.get('observed', 0)} из {sum(checks.values())}** проверок полей.",
            'Показатель учитывает настроенные поля у каждого источника. Расхождения с календарём показаны ниже.',
            '',
        ])
    summary.extend(['| Источник | Состояние | Совпадения | Кандидаты | Наблюдения | Спорно |',
                    '|---|---|---:|---:|---:|---:|'])
    for result in report['sources']:
        decisions = [field['decision'] for field in result.get('fields', [])]
        counts = [decisions.count(key) for key in ('unchanged', 'candidate', 'observed_only', 'review')]
        status = result.get('status', 'error' if 'error' in result else 'observed')
        label = ' · '.join(value for value in (result['race'], result['source']) if value)
        summary.append(f"| {table_cell(label)} | {statuses[status]} | {' | '.join(map(str, counts))} |")
    if run_url:
        summary.extend(['', f'[Прогон с источниками и отчётом]({run_url})'])

    summary.extend(['', '### Правки в черновике', ''])
    if proposed:
        summary.extend(['| Забег | Дистанция | Было, ₽ | Стало, ₽ | Источник |',
                        '|---|---:|---:|---:|---|'])
        for item in proposed:
            summary.append(f"| {table_cell(item['race'])} | {item['km']} км | {item['old']} | {item['new']} "
                           f"| [Источник]({item['url']}) |")
    else:
        summary.append('Подтверждённых изменений существующих взносов для черновика нет.')

    eligible = {(item['source'], item['race'], item['km']) for item in proposed}
    review = []
    errors = []
    leads = []
    source_urls = {source.key: source.url for source in configured_sources(load_baselines())}
    for result in report['sources']:
        if 'error' in result:
            errors.append((result, result['error']))
            continue
        for field in result.get('fields', []):
            if field['field'] == 'race_lead':
                leads.append(field['observed'])
                continue
            decision = field['decision']
            relevant = decision in {'candidate', 'review'} or (
                decision == 'observed_only' and field['field'] in REVIEWABLE_OBSERVATIONS)
            applied = field['field'] == 'price_rub' and (result['source'], result['race'], field.get('slot_km')) in eligible
            if not relevant or applied:
                continue
            review.append((result, field))
    if review:
        summary.extend(['', '### Вопросы для проверки', '',
                        '| Забег | Поле | Было | Наблюдение | Подтверждение | Источник |', '|---|---|---|---|---|---|'])
        for result, field in review:
            label = FIELD_NAMES.get(field['field'], field['field'])
            subject = '' if field['subject'] == 'event' else f" · {table_cell(field['subject'])}"
            url = source_urls.get(result['source'])
            link = f'[Источник]({url})' if url else '—'
            summary.append(f"| {table_cell(result['race'])} | {table_cell(label)}{subject} | "
                           f"{table_cell(field['baseline'])} | {table_cell(field['observed'])} | "
                           f"{table_cell(field['evidence'])} | {link} |")
    if leads:
        summary.extend(['', '### Новые старты и расхождения с подборкой', '',
                        'Сверьте сезон, место и дистанции с организатором перед добавлением.', '',
                        '| Дата | Забег | Локация | Дистанции по подборке | Ссылка для проверки | Сверить с |',
                        '|---|---|---|---|---|---|'])
        for lead in sorted(leads, key=lambda item: (item['date'], item['name'].casefold())):
            url = quote(lead['link'], safe=':/%?&=+@#,-._~')
            link = f'[Открыть]({url})' if url else '—'
            summary.append(f"| {lead['date']} | {table_cell(lead['name'])} | {table_cell(lead['place'])} | "
                           f"{table_cell(lead['distances'])} | {link} | "
                           f"{table_cell(', '.join(lead['possible_matches']) or None)} |")
    if errors:
        summary.extend(['', '### Ошибки источников', ''])
        for result, reason in errors:
            url = source_urls.get(result['source'])
            label = table_cell(result['source'])
            source = f'[{label}]({url})' if url else label
            race = f"{table_cell(result['race'])} · " if result['race'] else ''
            summary.append(f"- {race}{source}. {table_cell(reason)}.")
    return '\n'.join(summary) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=Path('.pilot/report.json'))
    parser.add_argument('--out-dir', type=Path, default=Path('.pilot'))
    parser.add_argument('--run-url', default='')
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding='utf-8'))
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    proposed = propose_prices(report, details)
    if report.get('input') != 'live':
        raise ValueError('Only live runs can prepare a patch; use propose_prices to test saved responses')
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / 'summary.md').write_text(render_summary(report, proposed, args.run_url), encoding='utf-8')
    outputs = (args.out_dir / 'race_details.json', args.out_dir / 'draft-key.txt')
    if proposed:
        outputs[0].write_text(json.dumps(details, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        outputs[1].write_text(draft_id(proposed) + '\n', encoding='ascii')
    else:
        for path in outputs:
            path.unlink(missing_ok=True)
    print(f'Proposed price changes: {len(proposed)}')


if __name__ == '__main__':
    main()
