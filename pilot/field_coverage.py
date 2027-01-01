"""Describe configured checks, published values and confirmations independently."""

from collections import Counter, defaultdict
from datetime import date, datetime

from pilot.check_sources import configured_sources, reviewed_regulations
from pilot.field_freshness import STALE_AFTER_DAYS, comparable, confirmations, timestamp, MOSCOW
from pilot.review_queue import safe_link, table_cell
from work.course_data import is_relay_course


FIELDS = {'dates': 'Даты', 'distances': 'Дистанции взрослых', 'prices': 'Цены',
          'registration': 'Регистрация', 'times': 'Время старта','limits':'Лимиты времени', 'regulations': 'Положение'}
GROUP = {'date_range': 'dates', 'distances_km': 'distances', 'km': 'distances',
         'lineup': 'distances',
         'course_inventory': 'distances', 'course_changes': 'distances',
         'price_rub': 'prices', 'registration': 'registration', 'slot_start': 'times','schedule_review':'regulations',
         'time_limit_min':'limits','distance_bound_km':'distances',
          'regulation_revision': 'regulations', 'regulation_link': 'regulations', 'document_read': 'regulations',
          'regulation_changes': 'regulations'}
LABELS = {'fresh': 'Подтверждено', 'partial': 'Частично', 'stale': 'Давно',
          'unconfirmed': 'Нет подтверждений', 'unmonitored': 'Нет автоматики',
          'missing': 'Нет данных', 'review': 'Расхождение', 'read': 'Файл прочитан', 'matched': 'Сопоставлено'}


def capabilities(source, documents):
    fields = {GROUP[key] for key in source.checks if key in GROUP}
    if source.key.startswith('regulation-'):
        document = documents.get(source.key.removeprefix('regulation-'), {})
        fields.update(GROUP[fact['field']] for fact in document.get('facts', []) if fact['field'] in GROUP)
    if source.media_type in ('application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'):
        fields.add('regulations')
    return fields


def local_day(at):
    return timestamp(at).astimezone(MOSCOW).date()


def assessment(expected, facts, manual, today, kind=None, **identity):
    known = expected is not None
    confirmed, conflict = confirmations(facts, expected, kind)
    manual_on, _ = confirmations(manual, expected)
    return dict(identity, known=known, expected=expected,
                evidence=[dict(source=f['source'], url=f['url'], last_observed=f['last_observed'],
                               last_confirmed=f['last_confirmed']) for f in facts],
                confirmed_on=confirmed.isoformat() if confirmed else None,
                fresh=bool(confirmed and 0 <= (today-confirmed).days <= STALE_AFTER_DAYS),
                stale=bool(confirmed and (today-confirmed).days > STALE_AFTER_DAYS),
                conflict=conflict, manual_on=manual_on.isoformat() if manual_on else None)


def units_for(field, race, facts, manual, today):
    from pilot.foreign_commerce import price_evidence
    select = lambda kind: [f for f in facts if f['field'] == kind]
    if field in ('dates', 'registration'):
        kind, value = ('date_range', race['dates']) if field == 'dates' else ('registration', race.get('state'))
        return [assessment(comparable(kind, value), select(kind),
                           [f for f in manual if f['field'] == kind], today, subject='event')]
    if field == 'distances':
        lengths = race.get('distances', [])
        if not lengths:
            return [assessment(None, [], [], today, subject='adult_lineup')]
        full = select('distances_km')
        matched_on, matched_conflict = confirmations(select('lineup'), lengths)
        result = []
        for km in lengths:
            matching = []
            for fact in select('km'):
                slots = [s for s in race['slots'] if s.get('audience')!='kids' and
                         type(fact.get('slot_id')) is int and s['id']==fact['slot_id']]
                if len(slots) == 1 and slots[0]['km'] == km:
                    matching.append(fact)
            # A full adult list and a single course length have different values;
            # compare each at its own scope, never count one course as the list.
            length = assessment(km, matching, [], today, km=km)
            whole = assessment(lengths, full, [], today, km=km)
            candidates = [unit for unit in (length, whole) if unit['confirmed_on']]
            selected = max(candidates, key=lambda unit: unit['confirmed_on']) if candidates else length
            result.append(dict(selected, conflict=length['conflict'] or whole['conflict'] or matched_conflict,
                               matched_on=matched_on.isoformat() if matched_on else None,
                               matched_fresh=bool(matched_on and 0 <= (today-matched_on).days <= STALE_AFTER_DAYS)))
        return result
    slots = race['slots']
    if not slots:
        return [assessment(None, [], [], today, subject='unpublished_courses')]
    result = []
    for slot in slots:
        km = slot['km']
        day = slot.get('date', race['dates'][0])
        if field == 'prices':
            expected, matching = price_evidence(race, slot, facts)
        elif field=='limits':
            expected=comparable('time_limit_min',slot.get('limit'))
            matching=[f for f in select('time_limit_min') if type(f.get('slot_id')) is int and f['slot_id']==slot['id']]
        else:
            expected = comparable('slot_start', f"{day} {slot['time']}") if slot.get('time') else None
            if slot.get('time') == '00:00':
                # Published midnight is still data. The freshness ledger's
                # placeholder guard may leave it unconfirmed, but never missing.
                expected = datetime.strptime(f'{day} 00:00', '%Y-%m-%d %H:%M').strftime('%Y-%m-%d %H:%M')
            matching = [f for f in select('slot_start') if type(f.get('slot_id')) is int and f['slot_id']==slot['id']]
        result.append(assessment(expected, matching, [], today, 'slot_start' if field == 'times' else None, course_id=slot['id'], km=km))
    return result


def summarize(units, sources, issues, errors):
    stamps = [u['confirmed_on'] for u in units if u['confirmed_on']]
    known = sum(u['known'] for u in units)
    fresh = sum(u['fresh'] for u in units)
    stale = sum(u['stale'] for u in units)
    conflict = sum(u['conflict'] for u in units)
    status = ('review' if issues or conflict else 'unmonitored' if not sources else
              'missing' if not known else 'stale' if stale else 'fresh' if fresh == len(units) else
              'partial' if fresh else 'unconfirmed')
    return dict(status=status, configured=bool(sources), total=len(units), known=known,
                confirmed=len(stamps), fresh=fresh, stale=stale, conflicts=conflict,
                oldest_confirmation=min(stamps, default=None), sources=sources,
                issues=issues, errors=errors, units=units)


def build_coverage(state, baselines, report, queue, today, inventory=None):
    from pilot.document_schedule import definitions as schedule_definitions,observations
    definitions = (*configured_sources(baselines),*schedule_definitions(baselines))
    documents = reviewed_regulations()
    sources = {s.key: s for s in definitions}
    grouped = defaultdict(list)
    for fact in state['fields'].values():
        source = sources.get(fact['source'])
        if fact['source'] == 'manual' or (source and source.race in baselines
                and baselines[source.race]['id'] == fact['race_id']
                and fact['url'] in {source.url, source.fallback.url if source.fallback else None}):
            grouped[fact['race_id']].append(fact)
    latest = {r['source']: r for r in observations(report) if r['source'] in sources
              and r['url'] == sources[r['source']].url}
    from pilot.foreign_commerce import configured as commerce_urls
    from pilot.race_additions import profiles
    reviewed = profiles()
    records = []
    for name, race in sorted(baselines.items(), key=lambda item: (item[1]['dates'][0], item[0])):
        active = [s for s in definitions if s.race == name]
        facts = [f for f in grouped[race['id']] if f['source'] != 'manual']
        manual = [f for f in grouped[race['id']] if f['source'] == 'manual']
        cells = {}
        for field in FIELDS:
            urls = commerce_urls(reviewed.get(str(race['id']), {}), field)
            configured = [s for s in active if field in capabilities(s, documents)
                          or (s.url in urls and s.key.startswith(('announcement-', 'card-')))]
            evidence = [f for f in facts if f['source'] in {s.key for s in configured}]
            if urls and field == 'prices':
                # Legacy scheduled-price observations carry no currency.
                evidence = [f for f in evidence if f['field'] != 'price_rub']
            issues = [e['id'] for e in queue.get('entries', {}).values()
                      if e['race_id'] == race['id'] and GROUP.get(e['field']) == field
                      and e['status'] in ('pending', 'approved')]
            issues.extend(f'{s.key}:document_changed' for s in configured if
                          latest.get(s.key, {}).get('regulation_current') is False or any(
                              f['field'] == 'regulation_revision' and f['decision'] in ('candidate','review')
                              for f in latest.get(s.key, {}).get('fields', [])))
            errors = [s.key for s in configured if latest.get(s.key, {}).get('error')]
            issues.extend(s.key+':schedule_incomplete' for s in configured if any(
                GROUP.get(name)==field for name in latest.get(s.key,{}).get('blocked_fields',[])))
            source_rows = [dict(id=s.key, url=s.url,
                                checked_at=latest.get(s.key, {}).get('checked_at'),
                                error=latest.get(s.key, {}).get('error')) for s in configured]
            if field == 'regulations':
                reads = [f for f in evidence if f['field'] == 'document_read']
                revisions = [f for f in evidence if f['field'] == 'regulation_revision']
                expected = {s.key: documents.get(s.key.removeprefix('regulation-'), {}).get('sha256') for s in configured}
                revision_units = [assessment(expected[s.key], [f for f in revisions if f['source'] == s.key], [], today)
                                  for s in configured if expected[s.key]]
                cell = summarize(revision_units or [assessment(None, [], [], today)], source_rows, issues, errors)
                read_on = max((local_day(f['last_observed']['at']).isoformat() for f in reads), default=None)
                cell.update(link_present=bool(race.get('regulation_url') or configured), last_read=read_on,
                            revision_checked=bool(revision_units))
                if not revision_units:
                    cell['known'] = int(cell['link_present'])
                    cell['units'][0]['known'] = cell['link_present']
                if not issues and not cell['conflicts'] and read_on and not revision_units:
                    cell['status'] = 'read' if 0 <= (today-date.fromisoformat(read_on)).days <= STALE_AFTER_DAYS else 'stale'
                cells[field] = cell
                continue
            units = units_for(field, race, evidence, manual, today)
            cells[field] = summarize(units, source_rows, issues, errors)
            if field == 'prices':
                included = [f['slot_id'] for f in facts if f['field'] == 'package_included'
                            and f.get('last_confirmed') and
                            0 <= (today - local_day(f['last_confirmed']['at'])).days <= STALE_AFTER_DAYS]
                if included:
                    cells[field]['included_ids'] = sorted(included)
            if field == 'distances':
                snapshots=[entry for key,entry in (inventory or {}).get('sources',{}).items()
                           if entry['race_id']==race['id'] and key in sources and sources[key].url==entry['url']]
                cells[field]['inventory_last_seen']=max((s['last_seen'] for s in snapshots),default=None)
                cells[field]['matched_units'] = sum(u.get('matched_fresh', False) for u in units)
                if cells[field]['status'] in ('partial','unconfirmed') and cells[field]['matched_units'] == len(units):
                    cells[field]['status'] = 'matched'
                cells[field]['full_list_confirmed_on'] = next((stamp.isoformat() for stamp, _ in [confirmations(
                    [f for f in evidence if f['field'] == 'distances_km'], race.get('distances') or None)] if stamp), None)
            if field == 'registration':
                cells[field]['signal_sources'] = [s.key for s in configured if any(
                    f['field'] == 'registration_signal' for f in latest.get(s.key, {}).get('fields', []))]
        records.append(dict(id=race['id'], name=name, date=race['dates'][0], fields=cells))
        for field, cell in cells.items():
            cell['editorial_notes'] = [dict(id=e['id'], note=e.get('decision_note',''), url=e.get('decision_url',''))
                                       for e in queue.get('entries', {}).values()
                                       if e['race_id'] == race['id'] and GROUP.get(e['field']) == field
                                       and e['status'] == 'dismissed' and e.get('decision_note')]
    summary = {}
    for field in FIELDS:
        cells = [r['fields'][field] for r in records]
        summary[field] = dict(configured=sum(c['configured'] for c in cells),
                              statuses=dict(Counter(c['status'] for c in cells)),
                              units=sum(c['total'] for c in cells), fresh_units=sum(c['fresh'] for c in cells),
                              missing_units=sum(c['total']-c['known'] for c in cells),
                              unconfirmed_units=sum(c['total']-c['confirmed'] for c in cells),
                              fully_known=sum(c['known']==c['total'] for c in cells),
                              partly_known=sum(0<c['known']<c['total'] for c in cells),
                              without_values=sum(c['known']==0 for c in cells))
    return dict(version=1, day=today.isoformat(), stale_after_days=STALE_AFTER_DAYS,
                races_count=len(records), summary=summary, races=records)


def cell_text(cell):
    parts = [LABELS[cell['status']]]
    if cell.get('included_ids'):
        parts.append('Взнос включён в пакет для ID ' + ', '.join(map(str, cell['included_ids'])))
    if cell.get('last_read'):
        parts.append('чтение ' + cell['last_read'])
    elif cell['oldest_confirmation']:
        parts.append(cell['oldest_confirmation'])
    if cell['total'] > 1:
        parts.append(f"свежие {cell['fresh']}/{cell['total']}, в базе {cell['known']}/{cell['total']}")
    elif not cell['known']:
        parts.append('нет значения в базе')
    if cell.get('link_present') and not cell['configured']:
        parts.append('ссылка есть')
    manual = [u['manual_on'] for u in cell['units'] if u.get('manual_on')]
    if manual:
        parts.append('вручную ' + min(manual))
    if cell.get('signal_sources') and not cell['fresh']:
        parts.append('есть сигнал')
    if cell['errors']:
        parts.append('ошибка источника')
    if cell['status'] == 'review' and cell['editorial_notes']:
        parts.append('есть решение редактора')
    if cell.get('matched_units'):
        stamps=[u['matched_on'] for u in cell['units'] if u.get('matched_fresh')]
        parts.append(f"известные дистанции {cell['matched_units']}/{cell['total']} · {min(stamps)}")
    if cell.get('inventory_last_seen'):
        parts.append('состав отслеживается · '+local_day(cell['inventory_last_seen']).isoformat())
    if cell['sources']:
        parts.append(' '.join(f"[{table_cell(s['id'])}]({safe_link(s['url'])})" for s in cell['sources']))
    return ' · '.join(parts)


def render_coverage(coverage, *, include_races=True):
    total = coverage['races_count']
    lines = ['# Покрытие проверок по полям', '',
             f"На {coverage['day']} (мск), стартов — **{total}**. Настройка разборщика не означает подтверждение данных.",
             f"Свежими считаются подтверждения не старше {coverage['stale_after_days']} дней. Для дистанций показаны взрослые старты; "
             'время и цены учитывают все опубликованные варианты, включая детские. Неопубликованные значения остаются пробелами.',
             'Ручная проверка и сигнал регистрации не входят в автоматические подтверждения. '
             '«Файл прочитан» не означает проверку всех фактов положения. Изменённая редакция требует сверки. '
             'Учтённые редактором расхождения помечены отдельно и не означают новую открытую задачу. '
             '«Сопоставлено» означает, что площадка содержит известные дистанции; наличие новых дистанций эта проверка не исключает.', '',
             '[Подробные данные по дистанциям и источникам](coverage.json) · [Свежесть](freshness.md) · [Очередь](README.md)', '',
             '| Поле | Настроено, стартов | Подтверждено | Частично | Сопоставлено | Давно | Расхождение / вопрос | Нет автоматики | Нет данных | Нет подтверждений | Файл прочитан |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for field, title in FIELDS.items():
        row = coverage['summary'][field];counts = row['statuses']
        lines.append(f"| {title} | {row['configured']}/{total} | " + ' | '.join(str(counts.get(key, 0)) for key in
                     ('fresh','partial','matched','stale','review','unmonitored','missing','unconfirmed','read')) + ' |')
    lines.extend(['', 'Числа в статусах — количество стартов. В ячейках ниже указаны доли по отдельным значениям. '
                  'Если состав дистанций неизвестен, учитывается один пробел без предположения о числе дистанций.'])
    lines.extend(['', '## Полнота базы и подтверждений', '',
                  '| Поле | В базе полностью, стартов | Частично | Нет значений | Свежих значений / всего | Нет автоматического подтверждения |',
                  '|---|---:|---:|---:|---:|---:|'])
    for field, title in FIELDS.items():
        row=coverage['summary'][field]
        lines.append(f"| {title} | {row['fully_known']} | {row['partly_known']} | {row['without_values']} | "
                     f"{row['fresh_units']}/{row['units']} | {row['unconfirmed_units']} |")
    if not include_races:
        return '\n'.join(lines) + '\n'
    lines.extend(['', '## По каждому забегу', '', '| Забег | ' + ' | '.join(FIELDS.values()) + ' |',
                  '|---|' + '---|' * len(FIELDS)])
    for race in coverage['races']:
        lines.append('| ' + table_cell(f"{race['date']} · #{race['id']} · {race['name']}") + ' | '
                     + ' | '.join(cell_text(race['fields'][field]) for field in FIELDS) + ' |')
    return '\n'.join(lines) + '\n'
