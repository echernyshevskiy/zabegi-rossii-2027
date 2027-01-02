"""Keep source course identities and review changes without deleting catalogue IDs."""

from copy import deepcopy
import re

from pilot.check_sources import make_field, configured_sources
from pilot.review_queue import classify_field, fingerprint, safe_link, table_cell
from pilot.field_freshness import timestamp
from pilot.course_matching import REVIEW_IDENTITY, validated, compare, catalogue_gaps
from pilot.course_reconciliation import accepted_additions, accepted_measurements


SHIRT_OPTION = re.compile(r'\s*\+\s*(?:\d+\s+)?футболк[аиуы]\s*$', re.I)
TEAM_SIZE = re.compile(r'\b(\d+\s+)человека?\b', re.I)
OTHER_DISCIPLINES = {'каникросс', 'рогейн', 'ориентирование'}


def catalogue_options(records):
    """Keep purchase variants in the inventory but count only running courses in its gaps."""
    def identity(row, name):
        name = TEAM_SIZE.sub(r'\1человек', ' '.join(name.casefold().split()))
        return name, row['km'], row.get('date'), row['relay'], row['audience']

    plain = {}
    for row in records:
        if not row.get('mapping_changed') and not SHIRT_OPTION.search(row['name']):
            key = identity(row, row['name'])
            plain[key] = plain.get(key, 0) + 1

    def counts(row):
        if row.get('catalog_id') is not None or row.get('mapping_changed'):
            return True
        name = SHIRT_OPTION.sub('', row['name'])
        if plain.get(identity(row, name)) == 1 and name != row['name']:
            return False
        return name.strip().casefold() not in OTHER_DISCIPLINES

    return [row for row in records if counts(row)]


OTHER_START = re.compile(r'онлайн|online|виртуальн|virtual|ходьб|nordic|каникросс|велос|\bbike\b|лыж|самокат|рогейн|ориентир', re.I)
COURSE_WORD = re.compile(r'[^\W\d_]{3,}')
LENGTH_WORDS = {'забег', 'дистанция', 'трейл', 'бег', 'run', 'trail'}


def course_words(name):
    return set(COURSE_WORD.findall((name or '').casefold().replace('ё', 'е'))) - LENGTH_WORDS


def matched_by_length(records, slots):
    """Pair a source course with the only catalogue course of the same length and day.

    Used solely to count composition gaps: the pair is never saved and never binds
    a price or a start time. The length must be equal without rounding, the day explicit
    on both sides, and the match unique on both sides, bound courses included. When both
    names carry a title («Гулар», «Тауита»), the titles must share a word.
    """
    def key(row):
        return row.get('km'), row.get('date')

    taken = {r['catalog_id'] for r in records if r.get('catalog_id') is not None}
    result = []
    for row in records:
        same = [s for s in slots if key(s) == key(row)]
        if (row.get('catalog_id') is None and None not in key(row) and not row.get('mapping_changed')
                and not row['relay'] and row['audience'] != 'kids' and not OTHER_START.search(row['name'])
                and len(same) == 1 and same[0]['id'] not in taken
                and sum(key(r) == key(row) for r in records) == 1):
            title, source = course_words(same[0].get('name')), course_words(row['name'])
            if not title or not source or title & source:
                row = dict(row, catalog_id=same[0]['id'])
        result.append(row)
    return result


def compare_reviewed_reference(reference, records, rename_rules=None):
    """Apply a pinned interpretation to the identical raw reference for comparison."""
    observed = {row['code']: row for row in records if not row.get('mapping_changed')}
    compared = []
    for old in reference:
        code = old['code']
        current = observed.get(code)
        if (current and current.get('reviewed_original') and not old.get('mapping_changed')
                and old.get('catalog_id') in (None, current.get('catalog_id'))
                and {k: old.get(k) for k in REVIEW_IDENTITY} == current['reviewed_original']
                and all(old.get(k) == value for k, value in current.get('reviewed_conditions', {}).items())):
            old = dict(old, km=current['km'], catalog_id=current.get('catalog_id'))
            if current.get('date') is None:
                old['date'] = None
            if old['audience'] == 'unknown':
                old['audience'] = current['audience']
        rule = (rename_rules or {}).get(code, {})
        previous_name = rule.get('previous_observed_name')
        if (current and previous_name and not old.get('mapping_changed')
                and old.get('catalog_id') == current.get('catalog_id') == rule['id']
                and all(current.get(key) == value for key, value in rule['observed'].items())
                and all(old.get(key) == current.get(key) for key in ('km', 'raw_km', 'date', 'relay', 'audience'))
                and old['name'] == previous_name
                and old['variants'] == [dict(code=code, name=previous_name)]
                and current['variants'] == [dict(code=code, name=current['name'])]):
            old = dict(old, name=current['name'], variants=current['variants'])
        compared.append(old)
    return compared


def update_inventory(report,baselines,previous,decisions):
    if previous and (previous.get('version')!=1 or not isinstance(previous.get('sources'),dict)):
        raise ValueError('Unsupported course inventory state')
    state=deepcopy(previous) if previous else {'version':1,'sources':{}}
    definitions={s.key:s for s in configured_sources(baselines)}
    by_url={}
    for result in report['sources']:
        if result.get('race') in baselines and any(f['field']=='course_inventory' for f in result.get('fields',[])):
            race=baselines[result['race']]
            by_url[result['url']]=min(race['id'],by_url.get(result['url'],race['id']))
    for result in report['sources']:
        name=result.get('race');key=result['source'];old=state['sources'].get(key)
        if name not in baselines:
            continue
        race=baselines[name]
        source=definitions.get(key)
        if not source or source.race!=name or source.url!=result['url']:
            continue
        if by_url.get(result['url'],race['id'])!=race['id']:
            continue  # One organiser event shared by road/trail catalogue cards.
        rows=[f for f in result.get('fields',[]) if f['field']=='course_inventory' and f['decision']=='observed_only']
        if 'error' in result or len(rows)!=1:
            if old:
                old['last_error']=result.get('error','Состав дистанций не прочитан')
            continue
        try:
            records=validated(rows[0]['observed'])
        except ValueError as error:
            if old:old['last_error']=str(error)
            continue
        if old and timestamp(result['checked_at'])<timestamp(old['last_seen']):
            continue
        scope=rows[0].get('scope','running_courses')
        original=old if old and old['url']==result['url'] else None
        schema=rows[0].get('schema',1)
        migrated=original if original and original.get('schema',1)!=schema else None
        if migrated:
            old_version=migrated.get('schema',1)
            old_subject=f"inventory:{key}:"+(f's{old_version}:' if old_version!=1 else '')+fingerprint(migrated['reference'])[:12]
            if migrated.get('changes'):
                result['fields'].append(make_field('course_changes',{}, {},'Снимок пересобран после уточнения правил вариантов',old_subject))
            original=None
        reference=original['reference'] if original else records
        subject=f"inventory:{key}:"+(f's{schema}:' if schema!=1 else '')+fingerprint(reference)[:12]
        from pilot.course_identity import bind_inventory, bindings
        comparison_reference = reference
        if key == f"russiarunning-commerce-{race['id']}":
            # Autoadmission and commercial inventory read the same native
            # event. Keep the saved reference and question revision addressable.
            admission = dict(race, _binding_source=f"new-race-{race['id']}", _binding_url=result['url'])
            records = bind_inventory(dict(observed=records), admission, admitted=True)['observed']
            comparison_reference = bind_inventory(dict(observed=reference), admission, admitted=True)['observed']
        # A course added by hand is stored under this very source, not new-race-N.
        # Exact source, URL, native code, name, length and date are required;
        # only an audience which the platform leaves unknown is tolerated.
        own = dict(race, _binding_source=key, _binding_url=result['url'])
        records = bind_inventory(dict(observed=records), own, admitted=True)['observed']
        comparison_reference = bind_inventory(dict(observed=comparison_reference), own, admitted=True)['observed']
        records=bind_inventory(dict(observed=records),race)['observed']
        from pilot.scope_policy import adult,composition,composition_slots
        gap_records=catalogue_options(records) if key.startswith(('russiarunning-', 'new-race-')) and scope=='running_courses' else records
        # Детские старты не сверяются: их появление, исчезновение и пробелы не создают вопросов.
        # С 15.12 — и детские без пометки (название, до 1 км), и эстафеты: см. pilot/scope_policy.py.
        gap_slots=composition_slots(race['slots']);gap_records=composition(gap_records,race['slots'])
        if key.startswith('russiarunning-') and scope=='running_courses':gap_records=matched_by_length(gap_records,gap_slots)
        gap=catalogue_gaps(gap_records,dict(race,slots=gap_slots),scope,rows[0].get('tracked_ids',[]))
        signature=fingerprint([{k:s.get(k) for k in ('id','name','km','date','audience','disciplineCode')} for s in race['slots']])
        if original and original.get('dismissed_catalog')==signature and original.get('dismissed_source')==fingerprint(records):
            gap={}
        binding = bindings().get(key, {})
        rename_rules = (binding.get('inventory')
                        if binding.get('race_id') == race['id'] and binding.get('url') == result['url'] else None)
        reviewed_reference = compare_reviewed_reference(comparison_reference, records, rename_rules)
        changes=compare(composition(reviewed_reference,race['slots']), composition(records,race['slots']))
        if gap:changes['catalogue_gaps']=gap
        added = accepted_additions(changes, records, race, result['url'])
        if added:
            changes['added'] = [row for row in changes['added'] if row['code'] not in added]
            if not changes['added']:
                del changes['added']
        # The reference moves only when nothing else is open: otherwise the
        # remaining question would lose its identity. Once accepted, a later
        # disappearance of the course is reported as any other.
        accepted = bool(added) and not changes
        confirmed = deepcopy(changes) if accepted_measurements(changes,reference,records,race) else None
        if confirmed:
            changes={}
        field=make_field('course_changes',changes,{},'Изменения состава и вариантов площадки',subject)
        target=classify_field(field,race['id'])[0]
        revision=fingerprint([{},[fingerprint(changes)]])
        decision=decisions.get(target,{})
        entry=dict(race_id=race['id'],race=name,url=result['url'],scope=scope,
                   schema=schema,
                   reference=reference,latest=records,changes=changes,
                   first_seen=original['first_seen'] if original else result['checked_at'],
                   last_seen=result['checked_at'],last_error=None)
        if confirmed:
            entry['catalogue_confirmed_changes']=confirmed
        if migrated:
            entry['previous_schema_reference']=migrated['reference']
        elif original and 'previous_schema_reference' in original:
            entry['previous_schema_reference']=original['previous_schema_reference']
        if accepted:
            entry.update(reference=records, accepted_additions=sorted(added))
        if decision.get('revision')==revision and decision.get('outcome')=='dismiss':
            entry.update(reference=records,changes={},dismissed_catalog=signature,dismissed_source=fingerprint(records))
        elif original:
            for property in ('dismissed_catalog','dismissed_source'):
                if property in original:entry[property]=original[property]
        state['sources'][key]=entry
        # No empty entry for an untouched first observation. Once a discrepancy
        # exists, an empty comparison resolves it only against fresh valid data.
        if changes or (original and original.get('changes')):
            result['fields'].append(field)
    return state


def render_inventory(state):
    lines=['# Состав дистанций и варианты площадок','','Снимки хранят коды площадки отдельно от постоянных номеров календаря. '
           'Изменения не удаляют дистанции, не переносят отметки и не публикуются без редакторской проверки. '
           'Для MyRace без явных километров отслеживаются названия активностей; число в условном названии не считается фактической длиной.',
           'Пустой ответ или ошибка не затирают последний снимок. Отклонение по точной ревизии принимает текущий состав как новую точку отсчёта.',
           '', '[Полные снимки и изменения](course-inventory.json) · [Очередь](README.md) · [Покрытие](coverage.md)', '',
           '| Забег | Источник | Снимок | Дистанций / активностей | Добавлено | Исчезло | Изменено | Пробелы каталога | Последняя ошибка |',
           '|---|---|---|---:|---:|---:|---:|---:|---|']
    for key,row in sorted(state['sources'].items(),key=lambda pair:(pair[1]['race'],pair[0])):
        change=row['changes'];gaps=change.get('catalogue_gaps',{})
        lines.append('| '+' | '.join([table_cell(row['race']),f'[{table_cell(key)}]({safe_link(row["url"])})',
                     table_cell(row['last_seen']),str(len(row['latest'])),str(len(change.get('added',[]))),
                     str(len(change.get('removed',[]))),str(len(change.get('changed',[]))),
                     str(sum(len(v) for v in gaps.values())),table_cell(row.get('last_error'))])+' |')
    return '\n'.join(lines)+'\n'
