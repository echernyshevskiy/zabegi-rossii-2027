"""Report missing public card fields from the catalogue and saved observations."""

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from math import isfinite
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from pilot.field_coverage import capabilities
from pilot.field_freshness import MOSCOW, timestamp
from pilot.review_queue import safe_link, table_cell
from pilot.scope_policy import adult
from work.organizer_data import OrganizerRegistry


SUMMARY = {
    'total': 'Российские старты',
    'prices_all': 'Дистанции и все цены',
    'prices_some': 'Дистанции, цены есть у части',
    'prices_none': 'Дистанции без единой цены',
    'no_distances': 'Нет взрослой дистанции с длиной',
    'times_any': 'Есть время хотя бы одной дистанции',
    'times_all': 'Есть время каждой взрослой дистанции',
    'times_none': 'Нет времени ни одной взрослой дистанции',
    'registration': 'Указано состояние регистрации',
    'notes': 'Есть примечание',
    'descriptions': 'Есть описание',
    'descriptions_missing': 'Нет описания',
    'required_missing': 'Отсутствует хотя бы одно обязательное поле',
}
FIELDS = {'distances': 'Дистанции', 'prices': 'Цена', 'times': 'Время', 'registration': 'Регистрация'}
OBSERVED_FIELDS = {'prices': 'price_rub', 'times': 'slot_start', 'registration': 'registration'}
DOCUMENT_PATH = re.compile(r'\.(?:pdf|docx?)$|polozh|regulation|reglament|/rules|/conditions|/statement')
DOCUMENT_HOSTS = {'docs.google.com', 'disk.yandex.ru', 'disk.360.yandex.ru'}


def public_site(row, detail):
    raw = row[14] or row[13]
    page = urlsplit(raw)
    if (page.scheme == 'https' and page.hostname and raw != detail.get('regulationUrl')
            and page.hostname not in DOCUMENT_HOSTS and not DOCUMENT_PATH.search(unquote(page.path).lower())):
        return raw
    return ''


def recent(stamp, day):
    if not stamp:
        return False
    age = day - timestamp(stamp).astimezone(MOSCOW).date()
    return timedelta(0) <= age <= timedelta(days=7)


def gap_reason(field, slot_id, sources, documents, observations, inventory, hints, day):
    if field == 'distances' and any(
        source.url == record['url'] and recent(record['last_seen'], day) and not record.get('last_error')
        and any(course.get('km') and not course.get('exclude_from_catalogue')
                and not course.get('mapping_changed') for course in adult(record['latest']))
        for source in sources if (record := inventory.get(source.key))
    ):
        return 'Состав прочитан, требуется сверить и привязать дистанции'
    for item in observations:
        if item['field'] != OBSERVED_FIELDS.get(field):
            continue
        for fact in item.get('observations', []):
            if not recent(fact.get('checked_at'), day) or not any(
                source.key == fact.get('source') and source.url == fact.get('url') for source in sources
            ):
                continue
            if fact.get('slot_id') == slot_id and fact.get('value') is not None and fact.get('decision') == 'candidate':
                return 'Есть предложение в очереди, требуется применить после проверки'
    if field in hints:
        return hints[field]
    if any(field in capabilities(source, documents) for source in sources):
        return 'Чтение настроено, причину пробела нужно проверить по источнику'
    return 'Чтение поля не настроено, требуется проверить первоисточник'


def missing_slots(slots, key):
    return [slot for slot in slots if slot.get(key) in (None, '')]


def build(catalogue, sources, documents, *, day, queue=None, inventory=None, reviewed=None):
    day = date.fromisoformat(day)
    active = defaultdict(list)
    for source in sources:
        active[source.race].append(source)
    pending = defaultdict(list)
    for item in (queue or {}).get('entries', {}).values():
        if item['status'] == 'pending':
            pending[item.get('race_id')].append(item)
    inventory = (inventory or {}).get('sources', {})
    reviewed = reviewed or {}
    hints = reviewed.get('races', {}) if date.fromisoformat(reviewed.get('as_of', '1900-01-01')) <= day <= date.fromisoformat(reviewed.get('through', '1900-01-01')) else {}
    description_review = reviewed.get('description_reviews')
    without_text = {}
    date_conflicts = {}
    if description_review:
        reviewed_on = date.fromisoformat(description_review['as_of'])
        through = date.fromisoformat(description_review['through'])
        if reviewed_on <= day <= through:
            without_text = description_review['no_text']
            date_conflicts = description_review.get('date_conflicts', {})
    organizers = OrganizerRegistry.load()
    counts = Counter(dict.fromkeys(SUMMARY, 0))
    rows = []
    for race_id, race in sorted(catalogue.items()):
        row, detail = race['columns'], race['detail']
        if row[3].startswith('W-') or detail.get('retiredRace'):
            continue
        counts['total'] += 1
        counts['notes'] += bool(row[12].strip())
        has_description = bool(detail.get('description'))
        counts['descriptions'] += has_description
        counts['descriptions_missing'] += not has_description
        slots = adult(detail.get('slots', []))
        lengths = [slot for slot in slots if type(slot.get('km')) in (int, float)
                   and isfinite(slot['km']) and slot['km'] > 0]
        unpriced, untimed = missing_slots(slots, 'price'), missing_slots(slots, 'time')
        if not lengths:
            counts['no_distances'] += 1
        elif not unpriced:
            counts['prices_all'] += 1
        elif len(unpriced) < len(slots):
            counts['prices_some'] += 1
        else:
            counts['prices_none'] += 1
        counts['times_any'] += len(untimed) < len(slots)
        counts['times_all'] += bool(slots) and not untimed
        counts['times_none'] += len(untimed) == len(slots)
        registration = detail.get('state') in {'open', 'closed', 'soldout', 'planned'}
        counts['registration'] += registration
        names = ' / '.join(entry['name'] for entry in organizers.resolve(detail.get('organizer', row[10])))
        site = public_site(row, detail)
        required = [label for label, value in [('дата', row[1]), ('место', row[9]),
                    ('регион', row[3] if row[3] != 'RU' else ''), ('организатор', names), ('страница старта', site)]
                    if not value.strip()]
        gaps = []
        if not has_description:
            race_key = str(race_id)
            if url := date_conflicts.get(race_key):
                reason = 'в тексте организатора и в карточке площадки указаны разные даты старта'
            elif url := without_text.get(race_key):
                reason = 'у организатора нет текста о забеге с фактами для текущего сезона'
            if url:
                source = safe_link(url)
                gaps.append(f'Нет описания: {reason}. [Страница]({source}), проверено {reviewed_on:%d.%m.%Y}')
        for field, targets in [('distances', [None] if not lengths else []), ('prices', unpriced),
                               ('times', untimed), ('registration', [] if registration else [None])]:
            grouped = defaultdict(list)
            for slot in targets:
                slot_id = slot['id'] if slot else None
                reason = gap_reason(field, slot_id, active[row[8]], documents, pending[race_id],
                                    inventory, hints.get(str(race_id), {}), day)
                if slot_id is not None:
                    grouped[reason].append(str(slot_id))
                else:
                    grouped[reason]
            for reason, ids in grouped.items():
                unit = f" (№ {', '.join(ids)})" if ids else ''
                gaps.append(f'{FIELDS[field]}{unit} — {reason}')
        counts['required_missing'] += bool(required or not lengths)
        if required:
            gaps.append('В карточке отсутствуют обязательные поля: ' + ', '.join(required))
        if gaps:
            host = next((urlsplit(s.url).hostname for s in active[row[8]]
                         if s.key.startswith(('myrace-', 'russiarunning-', 'toplist-', 'regplace-', 'ironstar-'))), None)
            rows.append((names or 'Без публичного организатора', host or urlsplit(site).hostname or '—',
                         race_id, row[8], '<br>'.join(gaps)))
    return counts, sorted(rows, key=lambda row: (row[0].casefold(), row[1], row[2]))


def render(report):
    counts, rows = report
    lines = ['## Полнота карточек российских стартов', '',
             '№ в скобках — постоянный номер дистанции. Бесплатное участие и старт в полночь '
             'учитываются как заполненные поля. Снимок использует каталог и сохранённые наблюдения, '
             'детские дистанции исключены. Для стартов без дистанций цена и время появятся после добавления состава. '
             'Отметка об отсутствии текста у организатора появляется после ручной проверки источника.', '',
             '| Показатель | Стартов |', '| --- | ---: |']
    lines.extend(f'| {label} | {counts[key]} |' for key, label in SUMMARY.items())
    lines.extend(['', '| Организатор | Домен источника | № | Старт | Пробелы и причины |',
                  '| --- | --- | ---: | --- | --- |'])
    for organizer, host, race_id, name, gaps in rows:
        lines.append(f'| {table_cell(organizer)} | {table_cell(host)} | {race_id} | {table_cell(name)} | {gaps} |')
    if not rows:
        lines += ['', 'Пробелов нет.']
    return '\n'.join(lines) + '\n'


def load_reviewed(root):
    return json.loads((root / 'pilot/card_completeness_reasons.json').read_text(encoding='utf-8'))


def main():
    from pilot.check_sources import ROOT, configured_sources, load_baselines, reviewed_regulations
    from pilot.weekly_digest import catalogue
    from pilot.review_transport import read_git_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day', default=datetime.now(MOSCOW).date().isoformat())
    parser.add_argument('--state-ref', help='Git ref with saved queue and course inventory')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    races = catalogue((ROOT / 'work/races.txt').read_text(encoding='utf-8-sig'),
                      json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig')))
    queue = read_git_json(args.state_ref, 'queue.json', {}) if args.state_ref else {}
    inventory = read_git_json(args.state_ref, 'course-inventory.json', {}) if args.state_ref else {}
    report = render(build(races, configured_sources(load_baselines()), reviewed_regulations(), day=args.day,
                          queue=queue, inventory=inventory, reviewed=load_reviewed(ROOT)))
    if args.output:
        args.output.write_text(report, encoding='utf-8')
    else:
        print(report, end='')


if __name__ == '__main__':
    main()
