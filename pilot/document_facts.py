"""Bounded deterministic observations from readable, identified regulations.

Documents remain auxiliary. Only a fresh first-party event page linking the exact
document and agreeing on event dates can support an auxiliary time/limit fallback.
"""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import re

from pilot.check_sources import Source, make_field
from pilot.document_courses import minutes

MAX_TEXT = 120_000
KM = r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:км|km)\b'
MONTHS = 'января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря'
NUMERIC_DAY = r'\d{1,2}\.\d{1,2}\.20\d{2}'
# «09.10.2027-10.10.2027» — двухдневный старт; без этого читалась только первая дата.
DAY = rf'(?:{NUMERIC_DAY}(?:\s*[-–—]\s*{NUMERIC_DAY})?|\d{{1,2}}\s+(?:{MONTHS})\s+20\d{{2}})'


def event_range(value, dates):
    parts = re.split(r'\s*[-–—]\s*', value.strip()) if re.fullmatch(rf'{NUMERIC_DAY}\s*[-–—]\s*{NUMERIC_DAY}', value.strip()) else [value]
    first, last = dates(parts[0])[0], dates(parts[-1])[1]
    if last < first: raise ValueError('Конец раньше начала')
    return [first, last]


def extract(text, race):
    from pilot.document_schedule import dates
    result = dict(fields=[], issues=[], extractor='explicit-lines-v1')
    if len(text) > MAX_TEXT:
        result['issues'].append(dict(field='document', reason='Лимит читаемого текста; остальная часть не разобрана'))
    text = text[:MAX_TEXT]
    # Only event-date clauses, never registration windows, edition dates or laws.
    found = []
    pattern = rf'(?:дата(?: и время)? проведения(?: соревнований| соревнования| забега)?|сроки проведения|(?:забег|соревнования|соревнование) (?:состоится|состоятся|проводится|проводятся))\s*[:—–-]?\s*(?P<date>{DAY})'
    for match in re.finditer(pattern, ' '.join(text.split()), re.I):
        try: found.append((event_range(match['date'], dates), match[0]))
        except ValueError: continue
    values = {tuple(value) for value, _ in found}
    event_dates = list(next(iter(values))) if len(values) == 1 else None
    if event_dates:
        result['fields'].append(make_field('date_range', event_dates, race['dates'], found[0][1]))
    elif len(values) > 1:
        result['issues'].append(dict(field='date_range', reason='Разные даты проведения в документе'))
    observations = defaultdict(list)
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        if not line or len(line) > 600: continue
        if (re.search(r'выдач\w{0,2}\s*стартов\w{0,2}\s*пакет', line, re.I)
                and not re.search(r'\b(?:старт|лимит)\b|время\s+старта|начало\s+забега|контрольное\s+время',
                                  line, re.I)):
            continue  # PDF text may concatenate the words in a pickup window.
        if re.search(r'(?:около|примерно|\bдо|не более|не менее)\s*\d|[±~]|\d+\s*м\b',line,re.I):continue
        lengths = [float(m[1].replace(',', '.')) for m in re.finditer(KM, line, re.I)]
        if len(lengths) != 1: continue
        km = lengths[0]
        from pilot.check_sources import SOURCE_REGISTRY
        from pilot.course_identity import slot_by_id
        rules=race.get('documentCourseBindings',SOURCE_REGISTRY.get('document_course_bindings',{}).get(str(race.get('id')),[]))
        selected=[]
        for rule in rules:
            if set(rule.get('scope_ids',[]))!={s['id'] for s in race['slots']}:continue
            if not re.search(rule['pattern'],line,re.I):continue
            slot=slot_by_id(race,rule.get('slot_id'))
            if slot and all(slot.get(k,'adult' if k=='audience' else '')==v for k,v in rule['identity'].items()):selected.append(slot)
        slots=[s for s in selected if s['km']==km]
        if len(slots) != 1:
            if re.search(r'старт|лимит|контрольное время',line,re.I):result['issues'].append(dict(field='course_identity',reason='Строка документа не связана с постоянным ID',fragment=line))
            continue
        slot = slots[0]
        kids = bool(re.search(r'детск|kids|реб[её]н', line, re.I))
        relay = bool(re.search(r'эстафет|relay', line, re.I))
        if kids != (slot.get('audience') == 'kids'): continue
        if relay != ('эстафет' in slot.get('name','').casefold() or slot.get('disciplineCode') == 'run-relay'): continue
        if re.search(r'дистанци|забег|трейл', line, re.I):
            observations['km', slot['id']].append((km, line, slot))
        # A single clause must identify the course and its start, not collection,
        # ceremony, cut-off, transport or several waves.
        if re.search(r'\bстарт\b|время старта|начало забега', line, re.I) and not re.search(r'выдач|разминк|награжд|трансфер|волна|контрольн|до старта|после старта', line, re.I):
            times = re.findall(r'(?<!\d)([0-2]?\d:[0-5]\d)(?!\d)', line)
            if len(times) == 1 and event_dates == race['dates'] and event_dates[0] == event_dates[1]:
                try:
                    time = datetime.strptime(times[0], '%H:%M').strftime('%H:%M')
                    if time != '00:00': observations['slot_start', slot['id']].append((event_dates[0]+' '+time, line, slot))
                except ValueError: pass
        duration = re.search(r'(?:лимит(?: времени)?|контрольное время)\s*[:—–-]?\s*((?:\d+(?:[.,]\d+)?\s*(?:час(?:а|ов)?|ч\.?|минут(?:а|ы)?|мин\.?)(?![а-яёa-z])\s*)+)', line, re.I)
        if duration:
            try: observations['time_limit_min', slot['id']].append((minutes(duration[1]), line, slot))
            except ValueError: pass
    for (field, sid), rows in observations.items():
        if len({value for value, _, _ in rows}) != 1:
            result['issues'].append(dict(field=field, slot_id=sid, reason='Противоречивые строки документа'))
            continue
        value, fragment, slot = rows[0]
        old = slot['km'] if field == 'km' else slot.get('limit') if field == 'time_limit_min' else (
            slot.get('date',race['dates'][0])+' '+slot['time'] if slot.get('time') else None)
        f = make_field(field, value, old, fragment, slot.get('name') or f'{slot["km"]:g} км')
        if old is None: f['decision'] = 'candidate'
        f.update(slot_id=sid, slot_km=slot['km'], slot_audience=slot.get('audience','adult'), fragment=fragment)
        result['fields'].append(f)
    return result


def definitions(report, baselines):
    return [Source(r['source'],r['race'],r['url'],'text/plain',None,('date_range','slot_start','time_limit_min','km'))
            for r in report.get('document_facts',[]) if r.get('race') in baselines]


def reviewed(result, registry, race):
    """Положение сверено человеком: запись в реестре, та же ссылка и тот же файл до байта."""
    rid = str(race.get('id'))
    document = registry.get('regulations', {}).get(rid)
    return bool(document and result['source'] == 'regulation-'+rid and result['url'] == document['url']
                and result.get('document_edition') == result.get('sha256') == document['sha256']
                and result.get('regulation_current') is not False)


def organizer_site_page(result, registry, race):
    """Положение лежит на сайте организатора, а карточка ведёт на этот же сайт (решение владельца 22.12.2026, №66).

    Запись `regulations` явно называет страницу сайта организатора (`organizer_site`); карточка должна
    ссылаться именно на неё, а положение — лежать на том же домене. Ранг других источников не меняется:
    страница TopList по-прежнему агрегатор, и без этой записи правило не действует ни для одного старта.
    """
    from urllib.parse import urlsplit
    document = registry.get('regulations', {}).get(str(race.get('id')), {})
    site = document.get('organizer_site')
    if not isinstance(site, str) or not reviewed(result, registry, race):
        return False
    host = lambda url: (urlsplit(url).hostname or '').removeprefix('www.')
    return (urlsplit(site).scheme == 'https' and urlsplit(document['url']).scheme == 'https'
            and bool(host(site)) and host(site) == host(document['url']) and site in race.get('links', ()))


def support(result, report, registry, race):
    """Do not trust a bare document_verified flag supplied by a result."""
    from pilot.autopilot import source_rank
    from pilot.auto_apply import moscow_day
    from pilot.document_monitor import document_key
    from pilot.check_sources import configured_sources,load_baselines
    if report.get('input') != 'live' or result.get('error') or not result.get('document_edition'): return False
    if result.get('reused') or not (result.get('document_validation') == 'valid' or reviewed(result, registry, race)): return False
    doc_dates = [f['observed'] for f in result.get('fields',[]) if f['field']=='date_range' and f.get('decision')!='review']
    if doc_dates != [race['dates']]: return False
    if organizer_site_page(result, registry, race):
        from pilot.auto_apply import moscow_day
        return moscow_day(result['checked_at']).isoformat() == report.get('day')
    source_race=dict(load_baselines().get(result['race'],{}),**race) if 'links' not in race else race
    source_race.setdefault('links',[])
    configured = {s.key:s for s in configured_sources({result['race']:source_race})}
    for row in report.get('sources',[]):
        source = configured.get(row['source'])
        if not source or source.url != row['url'] or row.get('race') != result['race']: continue
        if source_rank(row['source'],row['url'],registry) != 1 or row.get('error') or row.get('primary_error') or row.get('reused'): continue
        if moscow_day(row['checked_at']).isoformat() != report.get('day') or moscow_day(result['checked_at']).isoformat() != report.get('day'): continue
        primary_dates = [f['observed'] for f in row.get('fields',[]) if f['field']=='date_range' and f.get('decision')!='review']
        links = [link['url'] for f in row.get('fields',[]) if f['field']=='regulation_links' and f.get('decision')=='observed_only' for link in f['observed']]
        if primary_dates == doc_dates and any(document_key(u)==document_key(result['url']) for u in links): return True
    return False


def attach(report, state, baselines, verified):
    report['document_facts'] = []
    for name, race in baselines.items():
        rid = str(race['id'])
        for key, info in state.get('races',{}).get(rid,{}).get('latest',{}).items():
            facts = info.get('facts')
            if not facts or info.get('validation')!='valid' or (rid,key) not in verified: continue
            # Reused or stale snapshots retain history but never get a new check.
            if info.get('checked_at') != report.get('document_checked_at'): continue
            fields = facts['fields']
            report['document_facts'].append(dict(source='regulation-auto-'+rid+'-'+sha256(key.encode()).hexdigest()[:12],
                race=name,url=info['url'],checked_at=info['checked_at'],fields=fields,
                document_validation='valid',document_edition=info['edition'],issues=facts.get('issues',[])))
    for row in report.get('document_schedules',[]):
        if 'error' not in row: row['document_validation']='valid'
