"""Build a reproducible seven-day policy preview from downloaded Actions archives.

python -m pilot.auto_apply_replay --archives .pilot/autoapply --output reviews/autoapply-stage1-2026-12-08
Reads historical Git blobs as data only; does not run old code or contact sources.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import gzip
import json
from pathlib import Path
import subprocess

from pilot.auto_apply import classify, digest, moscow_day
from pilot.registration_status import text_status
from pilot.review_queue import FIELD_NAMES, table_cell, safe_link


def git_file(sha, path, default=None):
    result = subprocess.run(['git', 'show', f'{sha}:{path}'], capture_output=True)
    if result.returncode:
        if default is not None:
            return default
        raise ValueError(f'Missing historical baseline {sha}:{path}')
    return result.stdout.decode('utf-8-sig')


def context(sha):
    details = json.loads(git_file(sha, 'work/race_details.json'))
    registry = json.loads(git_file(sha, 'pilot/source_registry.json', '{}'))
    races = {}
    for row in csv.reader(git_file(sha, 'work/races.txt').splitlines(), delimiter='|', quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith('#'):
            continue
        if row[0].isdigit():
            rid, start, end = row[:3]
            name = row[8]
        else:
            start, end = row[:2]
            name = row[7]
            rid = 'legacy:' + name
        races[name] = dict(id=int(rid) if rid.isdigit() else rid,
                           dates=['2027-' + start, '2027-' + (end or start)], **details.get(name, {}))
    return races, registry


def role(source, registry):
    if source.startswith(('regulation-', 'tariffs-')):
        return 'regulation'
    if source.startswith(('myrace', 'russiarunning', 'toplist')):
        return 'registration'
    return registry.get('source_roles', {}).get(source, 'unknown')


def explicit_status(result, field):
    if text_status(field.get('evidence', '')) == field['observed']:
        return True
    source = result['source']
    states = field.get('course_states', [])
    if source.startswith('russiarunning'):
        # rr_course requires explicit flags/window; a bare slot count is never enough.
        return bool(states) and all(s.get('state') and s.get('reason') for s in states)
    if source.startswith('toplist'):
        # Old TopList soldout was derived from counts alone.
        return field['observed'] == 'open' and bool(states)
    return False


def stable_slot(result, field, race):
    sid = field.get('slot_id')
    if sid is None:
        inventory = [f for f in result.get('fields', []) if f['field'] == 'course_inventory'
                     and f.get('decision') != 'review' and isinstance(f['observed'], list)]
        matches = [r for f in inventory for r in f['observed']
                   if r.get('km') == field.get('slot_km') and not r.get('mapping_changed')]
        ids = {r.get('catalog_id') for r in matches}
        if len(ids) == 1 and None not in ids:
            sid = ids.pop()
    slots = [s for s in race.get('slots', []) if sid is not None and s.get('id') == sid
             and s.get('km') == field.get('slot_km')]
    return (sid, slots[0]) if len(slots) == 1 else (None, None)


def document_verified(result, race, registry, documents):
    edition = result.get('document_edition')
    if result['source'].startswith('regulation-schedule-'):
        row = documents.get('races', {}).get(str(race['id']), {})
        docs = row.get('latest', {})
        return any(d.get('url') == result['url'] and d.get('validation') == 'valid'
                   and d.get('season') == 2027 and d.get('sha256') == edition == d.get('edition')
                   and d.get('checked_at') == result['checked_at']
                   and d.get('schedule', {}).get('document_edition') == edition
                   and d.get('schedule', {}).get('rule_signature') == result.get('extractor_signature')
                   and row.get('reference', {}).get(key, {}).get('sha256') == edition
                   for key, d in docs.items())
    reviewed = registry.get('regulations', {}).get(str(race['id']), {})
    revisions = [f['observed'] for f in result.get('fields', []) if f['field'] == 'regulation_revision']
    return (bool(reviewed.get('sha256')) and revisions == [reviewed['sha256']]
            and result.get('regulation_current') is not False and result['url'] == reviewed.get('url'))


def normalize(report, races, registry, documents, *, include_confirmed=False):
    groups = {}
    ignored = Counter()
    for result in [*report['sources'], *report.get('document_schedules', [])]:
        race = races.get(result.get('race'))
        if not race:
            ignored['unmatched_source'] += 1
            # Discovery findings remain visible, never eligible automatically.
            race = dict(id='discovery:' + result['source'], dates=['', ''])
        source_role = role(result['source'], registry)
        for field in result.get('fields', []):
            name = field['field']
            if name not in FIELD_NAMES and name not in {'race_lead'}:
                continue
            sid, slot = stable_slot(result, field, race)
            subject = field.get('subject', 'event')
            # An unbound observation stays separate; it cannot silently prove a bound one.
            target = ['id', sid] if sid is not None else ['unbound', field.get('slot_km'), subject]
            lead = field['observed'] if name == 'race_lead' and isinstance(field['observed'], dict) else {}
            if lead:
                target = ['discovery', lead.get('link') or lead.get('name')]
            key = json.dumps([race['id'], name, target], ensure_ascii=False)
            old = field.get('baseline')
            if slot:
                if name == 'price_rub':
                    old = slot.get('price')
                elif name == 'time_limit_min':
                    old = slot.get('limit')
                elif name == 'slot_start':
                    old = f"{slot.get('date', race['dates'][0])} {slot['time']}" if slot.get('time') else None
            elif name == 'registration':
                old = race.get('state')
            rank = ({'registration': 3, 'regulation': 3 if result['source'].startswith('tariffs-') else 1,
                     'organizer': 2}.get(source_role, 0) if name in ('price_rub', 'registration', 'price_until')
                    else {'regulation': 3, 'organizer': 2, 'registration': 1}.get(source_role, 0))
            evidence = dict(source=result['source'], role=source_role, rank=rank, url=lead.get('link') or result['url'],
                            value=field['observed'], decision=field.get('decision'),
                            checked_at=result['checked_at'], fragment=field.get('fragment') or field.get('evidence'),
                            slot_km=field.get('slot_km'), binding_verified=slot is not None,
                            unavailable='error' in result, suspicious=bool(field.get('suspicious')) or (
                                name in {'price_rub', 'slot_start', 'time_limit_min', 'registration'}
                                and field.get('baseline') != old),
                            explicit=explicit_status(result, field) if name == 'registration' else False,
                            document_verified=document_verified(result, race, registry, documents)
                            if source_role == 'regulation' else False,
                            tariff_verified=bool(field.get('tariff_verified')),
                            valid_from=field.get('valid_from'), valid_through=field.get('valid_through'))
            if name == 'registration':
                windows = [f for f in result.get('fields', []) if f['field'] == 'registration_window'
                           and f.get('decision') != 'review' and isinstance(f['observed'], list)
                           and len(f['observed']) == 2 and f['observed'][1]]
                evidence['published_close'] = bool(windows)
            if name == 'slot_start' and source_role == 'registration':
                value = field['observed']
                rules = registry.get('service_times', {}).get(str(race['id']), {})
                # Explicit shared groups or reviewed service values, never arbitrary conflicts.
                evidence['service'] = (isinstance(value, str) and value.endswith(' 00:00')) or (
                    sid is not None and sid in field.get('shared_start_ids', [])
                    and len(field['shared_start_ids']) > 1) or (
                    value in rules.get('values', []) and ('slots' not in rules or field.get('slot_code') in rules['slots']))
            group = groups.setdefault(key, dict(race=lead.get('name') or result.get('race') or result['source'], race_id=race['id'],
                start=race['dates'][0], end=race['dates'][1], field=name, subject=subject,
                slot_id=sid, binding_verified=slot is not None, old=old, evidence=[], relevant=False))
            group['evidence'].append(evidence)
            group['relevant'] |= (field.get('decision') in ('candidate', 'review') or (
                old is None and name in {'price_rub', 'race_lead'} and field.get('decision') == 'observed_only')) and field['observed'] != old
            group['suspicious'] = group.get('suspicious', False) or bool(field.get('suspicious'))
    # Unbound secondary facts may veto a proposal; they never establish its identity.
    for group in groups.values():
        if group['slot_id'] is None or group['field'] not in {'price_rub', 'slot_start', 'time_limit_min'}:
            continue
        kms = {e.get('slot_km') for e in group['evidence']}
        other = [e for g in groups.values() if g is not group and g['race_id'] == group['race_id']
                 and g['field'] == group['field'] and g['slot_id'] is None
                 for e in g['evidence'] if e.get('slot_km') in kms and e.get('slot_km') is not None]
        group['evidence'].extend(other)
    changes = []
    for group in groups.values():
        if not group.pop('relevant') and not include_confirmed:
            continue
        usable = [e for e in group['evidence'] if not e.get('service') and not e.get('unavailable')]
        if not usable:
            if all(e.get('service') for e in group['evidence']):
                ignored['service_time'] += 1
                continue
            usable = group['evidence']
        strongest = max(e['rank'] for e in usable)
        group['new'] = next(e['value'] for e in usable if e['rank'] == strongest)
        if group['old'] == group['new']:
            # Lower ranked conflicts still need a visible owner explanation.
            group['new'] = next((e['value'] for e in usable if e['value'] != group['old']), group['new'])
        changes.append(group)
    return changes, dict(ignored)


def render(bundle):
    rows = {}
    daily = defaultdict(lambda: dict(reports=0, automatic=0, owner=0, alerts=0))
    for run in bundle['runs']:
        result = classify(run['changes'], day=run['day'], auto_apply='on', history=run.get('history', []))
        stats = daily[run['day']]
        stats['reports'] += 1
        for bucket in ('automatic', 'owner'):
            stats[bucket] += len(result[bucket])
            for change in result[bucket]:
                key = digest([bucket, change['race'], change['field'], change.get('slot_id'),
                              change['subject'], table_cell(change['old']), table_cell(change['new']), change.get('reason'),
                              change.get('price_until')])
                row = rows.setdefault(key, dict(change, bucket=bucket, runs=[]))
                row['evidence'] = list({digest(e): e for e in [*row['evidence'], *change['evidence']]}.values())
                row['runs'].append(run['run_id'])
        stats['alerts'] += len(result['alerts'])
    lines = ['# Этап 1: пробный разбор за 2–8 декабря 2026', '',
             'Ничего не применено и не слито. Ни один workflow не изменён. AUTO_APPLY=on здесь — только расчёт «что было бы»; '
             'реальный выключатель и автослияние не подключены.', '',
             'Каждый архив сопоставлен с календарём и реестром источников на SHA его запуска. '
             'Это повторная классификация исторических наблюдений, а не симуляция последовательных слияний: '
             'ручные изменения той недели остаются в исторической базе. Повторы в таблицах объединены; '
             'разные прежние/новые значения или причины показаны отдельно. Источники повторно не опрашивались.', '',
             f"Архивов: **{len(bundle['runs'])}**. Время — Москва. Снимок списка архивов: {bundle['captured_on']}.", '',
             '| День | Архивов | Автоматически, с повторами | Владельцу, с повторами | Срабатываний лимита |',
             '|---|---:|---:|---:|---:|']
    first = date.fromisoformat(bundle['from'])
    for offset in range(7):
        day = (first + timedelta(days=offset)).isoformat()
        s = daily[day]
        lines.append(f"| {day} | {s['reports']} | {s['automatic']} | {s['owner']} | {s['alerts']} |")
    lines.extend(['', 'День без архива означает отсутствие сохранённого отчёта, а не отсутствие изменений. '
                  '8 декабря показан только до момента выгрузки. В частичном запуске проверяется доказательство '
                  'каждого поля; ошибка другого, несвязанного источника не помечает все находки подозрительными.', '',
                  'Доказанная независимость источников в старых отчётах не записывалась. '
                  'Поэтому один URL или два зеркала сами по себе не разрешают цену. '
                  'Постоянный номер дистанции берётся из явной привязки/инвентаря, а не угадывается по километрам. '
                  'Продление только срока цены — ручное: в брифе разрешено переносить срок вместе с новой ценой.', '',
                  'Журнал откатов новой политики пока пуст: этап 2 не запускался. Предохранитель отката '
                  'проверен отдельно на сохранённых сценариях; перед включением понадобится сохранять такой журнал.', ''])
    for run in bundle['runs']:
        result = classify(run['changes'], day=run['day'], auto_apply='on')
        blocked = [c for c in result['owner'] if c['reason'].startswith('Слишком много')]
        if blocked:
            counts = Counter(c['race'] for c in blocked)
            sources = sorted({e['url'] for c in blocked for e in c['evidence']})
            lines.extend([f"Предохранитель: [запуск {run['run_id']}](https://github.com/echernyshevskiy/zabegi-rossii-2027/actions/runs/{run['run_id']}) — "
                          f"{len(blocked)} изменений всего, максимум {max(counts.values())} у одного старта. "
                          'Слишком много изменений сразу — вероятно, сломался разборщик источника. '
                          'Весь автоматический набор переведён в ручной. Источники: '
                          + ', '.join(f'[документ {i+1}]({url})' for i, url in enumerate(sources)) + '.', ''])
    for bucket, label in [('automatic', 'Было бы автоматически'), ('owner', 'Ушло бы владельцу')]:
        selected = [r for r in rows.values() if r['bucket'] == bucket]
        lines.extend([f'## {label}: {len(selected)} уникальных строк', '',
                      '| Старт · дистанция | Поле | Было → стало | Источник | Почему / срок цены | Архивы запусков |',
                      '|---|---|---|---|---|---|'])
        if not selected:
            lines.append('| — | — | — | — | — | — |')
        for row in sorted(selected, key=lambda r: (r['start'], r['race'], r['field'], str(r.get('slot_id')))):
            sources = sorted({safe_link(e['url']) for e in row['evidence']})
            links = '<br>'.join(f'[источник {i+1}]({url})' for i, url in enumerate(sources) if url)
            runs = sorted(set(row['runs']))
            shown = runs if len(runs) <= 2 else [runs[0], runs[-1]]
            runlinks = ' · '.join(f'[{n}](https://github.com/echernyshevskiy/zabegi-rossii-2027/actions/runs/{n})' for n in shown)
            if len(runs) > 2:
                runlinks += f' (всего {len(runs)})'
            note = row.get('reason') or ('Цена действует до ' + row['price_until'] if row.get('price_until') else 'Условия категории выполнены')
            if note.startswith('Слишком много'):
                note = 'Слишком много изменений сразу; весь прогон заблокирован (источники указаны выше)'
            subject = '' if row['subject'] == 'event' else ' · ' + row['subject']
            def display(value):
                states = {'open': 'открыта', 'planned': 'ожидается', 'closed': 'закрыта',
                          'soldout': 'лимит исчерпан', 'unknown': 'нет подтверждения'}
                if isinstance(value, dict) and 'name' in value and 'date' in value:
                    return table_cell(' · '.join(str(value.get(k, '')) for k in ('name', 'date', 'place')))
                return table_cell(states.get(value, value) if isinstance(value, str) else value)
            lines.append('| ' + ' | '.join([table_cell(row['race'] + subject),
                table_cell(FIELD_NAMES.get(row['field'], 'Новый старт / расхождение даты' if row['field'] == 'race_lead' else row['field'])),
                f"{display(row['old'])} → {display(row['new'])}", links, table_cell(note), runlinks]) + ' |')
        lines.append('')
    lines.extend(['## Происхождение', '', '| Запуск | День | SHA календаря | SHA-256 отчёта |', '|---|---|---|---|'])
    for run in bundle['runs']:
        lines.append(f"| [{run['run_id']}](https://github.com/echernyshevskiy/zabegi-rossii-2027/actions/runs/{run['run_id']}) | {run['day']} | {run['head_sha']} | {run['report_sha256']} |")
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.archives / 'manifest.json').read_text(encoding='utf-8-sig'))
    runs, cache = [], {}
    from hashlib import sha256
    for artifact in sorted(manifest, key=lambda a: a['created_at']):
        folder = args.archives / str(artifact['id'])
        raw = (folder / 'report.json').read_bytes()
        report = json.loads(raw)
        sha = artifact['workflow_run']['head_sha']
        if sha not in cache:
            cache[sha] = context(sha)
        docs = folder / 'documents.json'
        changes, ignored = normalize(report, *cache[sha], json.loads(docs.read_text(encoding='utf-8')) if docs.exists() else {})
        day = moscow_day(min(r['checked_at'] for r in report['sources'])).isoformat()
        if not '2026-12-02' <= day <= '2026-12-08':
            continue
        if report.get('input') != 'live':
            for change in changes:
                change['suspicious'] = True
        runs.append(dict(run_id=artifact['workflow_run']['id'], artifact_id=artifact['id'], head_sha=sha,
                         day=day, report_sha256=sha256(raw).hexdigest(), archive_digest=artifact.get('digest'),
                         changes=changes, ignored=ignored, history=[]))
    bundle = dict(version=1, **{'from': '2026-12-02', 'to': '2026-12-08'}, captured_on='2026-12-08', runs=runs)
    args.output.with_suffix('.md').write_text(render(bundle), encoding='utf-8')
    with args.output.with_suffix('.json.gz').open('wb') as stream:
        stream.write(gzip.compress(json.dumps(bundle, ensure_ascii=False, sort_keys=True).encode(), mtime=0))
    print(json.dumps(dict(reports=len(runs), changes=sum(len(r['changes']) for r in runs)), ensure_ascii=False))


if __name__ == '__main__':
    main()
