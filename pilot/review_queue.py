"""Keep dated editorial decisions separate from raw source observations."""

from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from itertools import chain
import json
import re
from urllib.parse import quote, urlsplit

from pilot.auto_apply import moscow_day
from pilot.check_sources import (
    DISCOVERY_SOURCES, KITS, SOURCE_REGISTRY, configured_sources, event_url_key, evidence_url, race_name_key, location_key,
    reviewed_regulations,
)
from pilot import night_start


FIELD_NAMES = {
    'race_addition':'Новый старт',
    'tariff_schedule':'Опубликованные тарифы', 'source_notes':'Пометки источников', 'cancellation':'Отмена старта',
    'price_rub': 'Взнос, ₽', 'date_range': 'Даты забега', 'distances_km': 'Дистанции, км',
    'registration': 'Статус регистрации', 'slot_start': 'Время старта', 'km': 'Длина дистанции',
    'night_start': 'Ночное время старта',
    'ascent_m': 'Набор высоты, м', 'lineup': 'Состав дистанций', 'regulation_revision': 'Редакция положения',
    'registration_signal': 'Признак регистрации',
    'season_announcement': 'Анонс сезона',
    'regulation_link': 'Ссылка на новую редакцию положения',
    'course_changes': 'Изменения дистанций и вариантов',
    'regulation_changes': 'Изменения и проверка положений',
    'schedule_review': 'Данные положения: требуют проверки',
    'time_limit_min': 'Лимит времени, мин',
    'course_binding': 'Неоднозначная привязка дистанции',
    'price_until': 'Цена действует по дату включительно',
    'course_addition': 'Добавление проверенной дистанции',
}
DISCOVERY_SECTIONS = {
    'new': 'Новые старты', 'date_conflict': 'Расхождения у известных стартов', 'ambiguous': 'Неоднозначные совпадения',
    'announcement': 'Анонсы организаторов',
}
TECHNICAL_SIGNALS = {'no_verified_availability', 'missing', 'no_online_links'}


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def safe_link(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme == 'https' and parsed.hostname and not (parsed.username or parsed.password):
            return quote(url, safe=':/%?&=+@#,-._~')
    except ValueError:
        pass
    return ''


def table_cell(value):
    if value is None:
        return '—'
    if isinstance(value, list):
        value = ' / '.join(map(str, value))
    if isinstance(value, dict) and 'candidate_ids' in value and 'platform_code' in value:
        candidates = ', '.join(f'№{sid}' for sid in value['candidate_ids']) or 'нет'
        value = f"Требуется привязка: {value['name']}, {value['date']}; варианты календаря: {candidates}"
    if isinstance(value,dict):
        labels={'added':'Добавлено','removed':'Исчезло','changed':'Изменено',
                'unlisted_courses':'Нет в календаре','not_found_in_source':'Не найдены на площадке',
                'identity_or_length_changed':'Изменилась длина или привязка',
                'new_links':'Новые ссылки','editions':'Изменилась редакция','needs_review':'Требует проверки',
                'links_changed':'Сменились ссылки'}
        parts=[]
        for key,title in labels.items():
            rows=value.get(key,value.get('catalogue_gaps',{}).get(key,[]))
            if rows:
                names=', '.join(str(r.get('reason') or r.get('validation') or r.get('name') or r.get('code') or r.get('km') or '') for r in rows[:5])
                parts.append(f'{title}: {len(rows)}'+(f' ({names})' if names else ''))
        value='; '.join(parts) if parts else 'Без изменений' if not value else str(value)
    return escape(' '.join(str(value).split())).translate(str.maketrans(
        {'|': '&#124;', '[': '&#91;', ']': '&#93;', '\x60': '&#96;'}))


def role_rank(field, source):
    if field in ('price_rub', 'price_until') and source.startswith('tariffs-'):
        return 3
    role = SOURCE_REGISTRY['source_roles'].get(source)
    if source.startswith('regulation-'):
        role = 'regulation'
    if source.startswith('russiarunning-'):
        role = 'registration'
    elif source.startswith(('myrace-', 'toplist-', 'regplace-')):
        role = 'registration'
    elif source.startswith(('runningcommunity-', 'heroleague-', 'programme-')):
        role = 'organizer'
    if field in ('price_rub', 'price_until', 'registration', 'registration_signal'):
        return {'registration': 3, 'organizer': 2, 'regulation': 1}.get(role, 0)
    return {'regulation': 3, 'organizer': 2, 'registration': 1}.get(role, 0)


def slot_code(field):
    prefix, _, _ = field['evidence'].partition(':')
    return field.get('slot_code') or (prefix if re.fullmatch(r'[\w-]+', prefix) and 'raceDate=' in field['evidence'] else None)


def service_time_reason(field, source, race_id, verified_documents):
    ids = set(field.get('shared_start_ids', []))
    if (field['field'] == 'slot_start' and source.startswith('russiarunning-')
            and race_id in verified_documents and len(ids) > 1 and field.get('slot_id') in ids):
        facts = defaultdict(set)
        for fact in reviewed_regulations().get(str(race_id), {}).get('facts', []):
            if fact['field'] == 'slot_start' and fact.get('slot_id') in ids:
                facts[fact['slot_id']].add(fact['value'])
        if (all(len(facts[sid]) == 1 for sid in ids)
                and len(set.union(*(facts[sid] for sid in ids))) > 1
                and all(value[:10] == field['observed'][:10] for sid in ids for value in facts[sid])):
            return 'Общее время вариантов одной длины; проверенное положение задаёт разные старты'
    rule = SOURCE_REGISTRY['service_times'].get(str(race_id), {})
    if (field['field'] == 'slot_start' and source.startswith('russiarunning-') and field['observed'] in rule.get('values', ())
            and ('slots' not in rule or slot_code(field) in rule['slots'])
            and ('document' not in rule or race_id in verified_documents)):
        return rule['reason']
    if (field['field'] == 'slot_start' and source.startswith('programme-') and 'slots' in rule
            and field['observed'] in rule.get('values', ()) and slot_code(field) in rule['slots']
            and ('document' not in rule or race_id in verified_documents)):
        # Запись редактора о конкретной дистанции действует и для программы организатора: автоприменение
        # уже считает такое время служебным (autopilot.normalize), очередь не должна спорить с ним (22.12.2026).
        return rule['reason']
    return None


def classify_field(field, race_id):
    key = field['field']
    value = field['observed']
    subject = ' '.join(field['subject'].split())
    code = slot_code(field) if key in ('slot_start', 'course_binding') else None
    if key in ('km','time_limit_min','price_until','course_addition') and field.get('slot_id') is not None:code=f"course-{field['slot_id']}"
    if key == 'registration_signal' and isinstance(value, str) and value in TECHNICAL_SIGNALS:
        return None
    if value == 'Данные не подтверждены':
        if not field['evidence'].startswith(('Среди слотов отсутствуют', 'Повторяющиеся дистанции')):
            return None
        key, value, subject = 'lineup', field['evidence'], 'event'
    if key not in FIELD_NAMES:
        return None
    if key == 'slot_start':
        label = KITS.sub('', subject).strip()
        if label != subject:
            code = race_name_key(label)
            if field.get('slot_relay') is True:
                code = f'relay:{code}'
            subject = label
    if key == 'price_rub':
        code = f"course-{field['slot_id']}" if field.get('slot_id') is not None else None
        if code is None:
            return None
    if key in ('slot_start','km','time_limit_min','price_until','price_rub') and field.get('slot_id') is not None:code=f"course-{field['slot_id']}"
    target = f'{race_id}:{key}:{code if code is not None else race_name_key(subject)}'
    return target, key, value, subject


def raw_discoveries(report, baselines):
    dismissed = {(item['date'], event_url_key(item['link'])) for item in SOURCE_REGISTRY['discovery_dismissed']}
    for result in report['sources']:
        if (result['source'] not in DISCOVERY_SOURCES and not result['source'].startswith('lottery-')) or 'error' in result:
            continue
        for field in result.get('fields', ()):
            if field['field'] == 'season_announcement' and field['observed'].get('announced'):
                announcement = field['observed']
                key = f"announcement:{result['source']}:{announcement['season']}"
                yield key, {
                    'category': 'announcement', 'race_id': None, 'race': announcement['organizer'],
                    'start': '', 'field': 'season_announcement', 'subject': 'event', 'current': None,
                    'observations': [dict(source=result['source'], url=announcement['url'],
                                          value=announcement.get('note') or f"Анонсирован сезон {announcement['season']}", rank=2,
                                          evidence=field['evidence'], checked_at=result['checked_at'])],
                }
            if field['field'] != 'race_lead':
                continue
            lead = field['observed']
            url_key = event_url_key(lead['link'])
            if (lead['date'], url_key) in dismissed:
                continue
            category = lead.get('category')
            race_id = lead.get('race_id')
            names = lead['possible_matches']
            if category is None:
                category = 'date_conflict' if len(names) == 1 else 'ambiguous' if names else 'new'
                race_id = baselines.get(names[0], {}).get('id') if len(names) == 1 else None
                if race_id and baselines[names[0]]['dates'][0] <= lead['date'] <= baselines[names[0]]['dates'][1]:
                    continue
            provider_identity = ([result['source'], lead['provider_event_id']]
                                 if lead.get('provider_event_id') else None)
            identity = race_id or provider_identity or url_key or [race_name_key(lead['name']), location_key(lead['place'])]
            key = f'discovery:{fingerprint(identity)[:20]}'
            current_dates = next((data['dates'] for data in baselines.values() if data['id'] == race_id), None) if race_id else None
            yield key, {
                'category': category, 'race_id': race_id, 'race': lead['name'], 'start': lead['date'],
                'field': 'date_range', 'subject': 'event', 'current': current_dates,
                'discovery_members': [dict(id=key, native_key=key, source=result['source'], name=lead['name'],
                                           place=lead['place'], date=lead['date'], url=lead['link'],
                                           primary_urls=sorted({u for u in lead.get('alternate_links', []) if safe_link(u)}))],
                'observations': [dict(source=result['source'], url=lead['link'], value=lead['date'],
                                      rank=1 if result['source'] == 'myrace-index' else 0,
                                      evidence=' · '.join(filter(None, (lead['place'], lead['distances'], ', '.join(names)))),
                                      checked_at=result['checked_at'])],
            }


def classified_discoveries(report, baselines, previous=None):
    """Keep distinct events separate even when their calendar uses one URL."""
    groups = defaultdict(list)
    for key, item in raw_discoveries(report, baselines):
        groups[key].append(item)
    for key, rows in groups.items():
        if any(row.get('race_id') is not None or not row.get('discovery_members') for row in rows):
            for row in rows:
                yield key, row
            continue
        distinct = {}
        for row in rows:
            member = row['discovery_members'][0]
            identity = (member['source'], race_name_key(member['name']), location_key(member['place']), member['date'])
            if identity in distinct:
                distinct[identity]['observations'].extend(o for o in row['observations']
                                                         if o not in distinct[identity]['observations'])
            else:
                distinct[identity] = row
        old = (previous or {}).get(key, {})
        historical = {}
        for entry in (previous or {}).values():
            for member in entry.get('discovery_members', []):
                if member.get('native_key', member['id']) == key:
                    historical[member['id']] = member
        ordered = sorted(distinct, key=lambda identity: (
            not (race_name_key(old.get('race', '')) == identity[1] and old.get('start') == identity[3]), identity))
        assigned = set()
        for identity in ordered:
            matches = [native for native, member in historical.items()
                       if (member['source'], race_name_key(member['name']), location_key(member['place'])) == identity[:3]]
            exact = [native for native in matches if historical[native]['date'] == identity[3]]
            matches = exact or matches
            native = matches[0] if len(matches) == 1 else None
            base_available = (key not in assigned and (not old or (
                race_name_key(old.get('race', '')) == identity[1]
                and (key not in historical or location_key(historical[key]['place']) == identity[2]))))
            if native is None:
                native = key if base_available else 'discovery:' + fingerprint([key, identity])[:20]
            if native in assigned:
                native = 'discovery:' + fingerprint([key, identity])[:20]
            assigned.add(native)
            row = distinct[identity]
            row['discovery_members'][0]['id'] = native
            yield native, row


def document_revisions(report, configured, previous):
    revisions = dict(previous)
    for result in report['sources']:
        source = configured.get(result['source'])
        if (not source or not source.key.startswith('regulation-') or source.url != result['url']
                or source.race != result['race']):
            continue
        if result.get('regulation_current') is False:
            revisions[source.key.removeprefix('regulation-')] = 'unverified-current-link'
            continue
        if 'error' in result:
            continue
        values = [field['observed'] for field in result.get('fields', ()) if field['field'] == 'regulation_revision']
        if len(values) == 1 and isinstance(values[0], str) and re.fullmatch(r'[\da-f]{64}', values[0]):
            revisions[source.key.removeprefix('regulation-')] = values[0]
    return revisions


def field_observations(report, baselines, configured, verified_documents):
    from pilot.document_schedule import observations
    for result in observations(report):
        if result.get('race') in baselines:
            from pilot.course_identity import bind_result
            result=bind_result(result,baselines[result['race']])
        source = configured.get(result['source'])
        name = result.get('race')
        if not source or source.race != name or source.url != result['url'] or name not in baselines or 'error' in result:
            continue
        race = baselines[name]
        for field in result.get('fields', ()):
            if field.get('platform_ascent'):
                continue  # Набор с площадки заполняется сам или остаётся пустым: вопросов не создаёт.
            if (result.get('document_monitor_grouped') and field['field'] in ('regulation_link','regulation_revision')
                    and field['decision'] in ('candidate','review')):
                continue  # One consolidated, revision-specific question per event.
            if field['field'] == 'price_rub' and 'price_rub' not in source.checks:
                continue
            classified = classify_field(field, race['id'])
            if not classified:
                continue
            key, field_name, value, subject = classified
            reason = service_time_reason(field, source.key, race['id'], verified_documents)
            decision = 'ignored' if reason else field['decision']
            # Лимит из программы сам вопроса не создаёт, но виден в вопросе, если положение называет другой.
            if (decision == 'observed_only' and field_name not in ('slot_start', 'km', 'ascent_m', 'price_rub')
                    and not field.get('programme_limit')) or (
                    decision == 'review' and field_name == 'slot_start' and field['baseline'] is None
                    and isinstance(value,str) and value.endswith(' 00:00') and role_rank(field_name, source.key) < 2):
                continue
            yield key, {'category': 'change', 'race_id': race['id'], 'race': name, 'field': field_name,
                        'start': race['dates'][0], 'subject': subject, 'current': field['baseline'],
                        'observations': [dict(source=source.key, url=evidence_url(source, result), value=value,
                                              evidence=reason or field['evidence'],
                                              rank=role_rank(field_name, source.key), decision=decision,
                                              slot_km=field.get('slot_km'),identity_error=field.get('identity_error'), source_code=slot_code(field), slot_relay=field.get('slot_relay'),
                                              document_edition=result.get('document_edition'),
                                              extractor_signature=result.get('extractor_signature'),
                                              page=field.get('page'),fragment=field.get('fragment'),slot_id=field.get('slot_id'),
                                              tariff_verified=field.get('tariff_verified', False),
                                              valid_from=field.get('valid_from'), valid_through=field.get('valid_through'),
                                              price_rub=field.get('price_rub'),
                                              move_single_day_courses=field.get('move_single_day_courses',False),
                                              shift_times=field.get('shift_times'),
                                              name_change=field.get('name_change'),
                                              checked_at=result['checked_at'])]}


def review_entries(report, baselines, configured, verified_documents, previous=None, decisions=None):
    from pilot.discovery_groups import consolidate
    groups = {}
    fields = field_observations(report, baselines, configured, verified_documents)
    discoveries = consolidate(classified_discoveries(report, baselines, previous), previous, decisions)
    for key, item in chain(fields, discoveries):
        group = groups.setdefault(key, item)
        if group is not item:
            group['observations'].extend(item['observations'])
            if group['current'] is None and item['current'] is not None:
                group['current'] = item['current']
    return groups


def price_review_observations(observations, day):
    from pilot.auto_apply import moscow_day
    from work.price_data import price_day

    today = price_day(day) if day else None
    for evidence in observations:
        start, end = evidence.get('valid_from'), evidence.get('valid_through')
        if start is None and end is None:
            yield evidence
            continue
        as_of = today or moscow_day(evidence['checked_at'])
        try:
            first = price_day(start) if start is not None else as_of
            last = price_day(end) if end is not None else as_of
            malformed = start is not None and end is not None and first > last
        except ValueError:
            malformed = True
        if malformed:
            yield dict(evidence, decision='review')
        elif first <= as_of <= last:
            yield evidence


def retire_legacy_price_questions(entries, groups, checked_prices, decisions):
    from pilot.field_freshness import timestamp

    def price_fact(evidence):
        return tuple(evidence.get(k) for k in (
            'source', 'url', 'slot_id', 'slot_km', 'value', 'valid_from', 'valid_through'))

    facts = {}
    for key in checked_prices:
        facts[key] = {price_fact(e): timestamp(e['checked_at']) for e in groups[key]['observations']
                      if e['decision'] in ('unchanged', 'candidate', 'observed_only')
                      and type(e['value']) is int}
    for key, item in list(entries.items()):
        if (item['field'] != 'price_rub' or item['status'] != 'pending'
                or not re.fullmatch(r'\d+:price_rub:\d+(?:\.\d+)?', key)
                or decisions.get(key, {}).get('revision') == item['revision']):
            continue
        observations = [e for e in item['observations'] if e['decision'] != 'ignored']
        if not observations or any(type(e.get('slot_id')) is not int for e in observations):
            continue
        successors = set()
        for evidence in observations:
            target = f"{item['race_id']}:price_rub:course-{evidence['slot_id']}"
            seen = facts.get(target, {}).get(price_fact(evidence))
            if seen is None or seen < timestamp(evidence['checked_at']):
                break
            successors.add(target)
        else:
            # Distance keys could combine several tickets. Archive their evidence
            # only after every ticket is represented by a permanent ID.
            entries[key] = dict(item, status='resolved', superseded_by=sorted(successors))


def consolidate_course_inventory_questions(entries, fresh, decisions, day):
    from pilot.auto_apply import moscow_day, read_in_run

    pairs = defaultdict(dict)
    for key in sorted(fresh):
        item = entries[key]
        if (item['field'] != 'course_changes' or item['status'] != 'pending'
                or key in decisions or len(item['observations']) != 1):
            continue
        evidence = item['observations'][0]
        source = re.fullmatch(r'(russiarunning|toplist)(-commerce)?-(\d+)', evidence['source'])
        if not source or source[3] != str(item['race_id']) or evidence['decision'] != 'candidate':
            continue
        if day and not read_in_run(evidence['checked_at'], day):
            continue
        # Два чтения одного прогона по разные стороны полуночи остаются парой.
        checked = day or moscow_day(evidence['checked_at']).isoformat()
        reference = item['subject'].rsplit(':', 2)[-2:]
        signature = (item['race_id'], source[1], evidence['url'], checked,
                     tuple(reference), item['revision'])
        pairs[signature][bool(source[2])] = key
    for pair in pairs.values():
        if set(pair) == {False, True}:
            canonical, duplicate = pair[False], pair[True]
            entries[duplicate] = dict(entries[duplicate], status='resolved',
                                      resolved_by=canonical, duplicate_of=canonical)


TOLERANCE_RESOLVED_BY = 'start-tolerance-2026-12-22'


def start_tolerance_note(item):
    """Вопрос о времени старта не нужен: источники и календарь расходятся не больше чем на 30 минут.

    Нужна однозначная привязка каждого прочитанного времени; служебное время площадки (`ignored`) в
    расчёт не входит. Описание выбора возвращается для журнала, либо None, когда допуск не применим."""
    from pilot import start_tolerance
    if item['category'] != 'change' or item['field'] != 'slot_start' or start_tolerance.moment(item['current']) is None:
        return None
    live = [e for e in item['observations'] if e.get('decision') != 'ignored']
    if (not live or any(e.get('decision') not in ('unchanged', 'candidate', 'observed_only') or e.get('identity_error')
                        or e.get('slot_id') is None or start_tolerance.moment(e['value']) is None for e in live)
            or len({e['slot_id'] for e in live}) != 1):
        return None
    values = [e['value'] for e in live]
    chosen = start_tolerance.earliest(values)
    if (chosen is None or not start_tolerance.within_tolerance([item['current'], chosen])
            or len({*values, item['current']}) == 1):  # согласие источников — не расхождение, отмечать нечего
        return None
    return dict(rule=start_tolerance.RULE, chosen=chosen, current=item['current'],
                reason=start_tolerance.explain(values + [item['current']], min([chosen, item['current']], key=start_tolerance.moment)),
                considered=sorted({(e['source'], e['value']) for e in live}))


def decide_entry(key, item, old, decisions):
    observations = item['observations']
    highest = max(evidence['rank'] for evidence in observations)
    strongest = [evidence for evidence in observations if evidence['rank'] == highest]
    values = {fingerprint(evidence['value']): evidence['value'] for evidence in strongest}
    concrete = [evidence for evidence in strongest if evidence.get('decision') != 'review']
    relevant = item['category'] != 'change' or any(
        (evidence.get('decision') in ('candidate', 'review') or (
            item['field'] in ('price_rub', 'price_until') and item['current'] is None
            and evidence.get('decision') == 'observed_only'))
        and evidence['value'] != item['current'] for evidence in strongest)
    revision_data=[item['current'],sorted(values)]
    renames=sorted((e['source'],fingerprint(e['name_change'])) for e in strongest if e.get('name_change'))
    if renames:revision_data.append(renames)
    if item['field'] == 'date_range' and any(e.get('move_single_day_courses') for e in strongest):
        revision_data.append(sorted((e['source'],fingerprint(e.get('shift_times'))) for e in strongest
                                    if e.get('move_single_day_courses')))
    if item['field'] in ('price_rub', 'price_until'):
        periods = sorted({(e['source'], e.get('slot_id'), e.get('valid_from') or '', e.get('valid_through') or '',
                           e.get('price_rub')) for e in strongest if e.get('tariff_verified')})
        if periods:
            revision_data.append(periods)
    if item['field'] == 'slot_start':
        bindings = sorted({(e['source'], e['slot_id'], e.get('slot_km'))
                           for e in strongest if e.get('slot_id') is not None})
        if bindings:
            revision_data.append(bindings)
    provenance=sorted({(e['source'],e['document_edition'],e.get('extractor_signature')) for e in strongest if e.get('document_edition')})
    if provenance:revision_data.append(provenance)
    revision=fingerprint(revision_data)
    stamp = max(evidence['checked_at'] for evidence in observations)
    tolerance = start_tolerance_note(item) if key not in decisions else None  # решение редактора главнее
    if tolerance:
        relevant = False
    state = 'pending' if relevant else 'resolved'
    confirmed_current = any(evidence['value'] == item['current'] for evidence in concrete)
    disagreeing_secondary = any(evidence['rank'] < highest and evidence['value'] != item['current']
                                and evidence.get('decision') in ('candidate', 'review') for evidence in observations)
    if not (relevant or old or (confirmed_current and disagreeing_secondary)):
        return None
    decision = decisions.get(key, {})
    selected = decision.get('value', next(iter(values.values())) if len(values) == 1 else None)
    if relevant and decision.get('revision') == revision:
        if decision.get('outcome') == 'dismiss':
            state = 'dismissed'
        elif decision.get('outcome') == 'approve' and fingerprint(selected) in values:
            state = 'approved'
    item.update(id=key, status=state, revision=revision, first_seen=old['first_seen'] if old else stamp,
                last_seen=stamp, proposed=selected,
                proposal_evidence=next((evidence for evidence in concrete if evidence['value'] == selected), None),
                decision_note=decision.get('note', '') if decision.get('revision') == revision else '',
                decision_url=decision.get('url', '') if decision.get('revision') == revision else '')
    if tolerance:
        item.update(resolved_by=TOLERANCE_RESOLVED_BY, tolerance=tolerance)
    return item


def update_queue(report, baselines, previous, decisions):
    if previous and (previous.get('version') != 1 or not isinstance(previous.get('entries'), dict)):
        raise ValueError('Unsupported review queue state')
    entries = dict(previous.get('entries', {}))
    from pilot.course_identity import canonical_key
    decisions=dict(decisions)
    for alias,decision in list(decisions.items()):
        target=canonical_key(alias,baselines)
        historical=entries.get(alias,{})
        ids={o.get('slot_id') for o in historical.get('observations',[]) if o.get('decision')!='ignored'}
        sid=(historical.get('proposal_evidence') or {}).get('slot_id')
        if target!=alias and target not in decisions and (decision.get('outcome')=='dismiss' or sid is not None and ids=={sid} and target.endswith(':course-'+str(sid))):decisions[target]=decision
    configured = {source.key: source for source in configured_sources(baselines)}
    from pilot.document_schedule import definitions,observations
    configured.update({s.key:s for s in definitions(baselines)})
    from pilot.document_facts import definitions as fact_definitions
    configured.update({s.key:s for s in fact_definitions(report,baselines)})
    revisions = document_revisions(report, configured, previous.get('document_revisions', {}))
    verified = {int(key) for key, document in reviewed_regulations().items() if revisions.get(key) == document['sha256']}
    groups = review_entries(report, baselines, configured, verified, entries, decisions)
    from pilot.scope_policy import entry_out_of_scope, RESOLVED_BY
    # Отключённые решением владельца вопросы не создаются, прежние открытые закрываются.
    groups = {key: item for key, item in groups.items() if not entry_out_of_scope(item, baselines)}
    # Ночное детское время спрашивается по самому календарю, в том числе у детских дистанций,
    # — по стартам, источники которых есть в этом отчёте.
    read = {name: baselines[name] for name in (r.get('race') for r in report.get('sources', ())) if name in baselines}
    if read:
        groups.update(night_start.questions(read, max(r['checked_at'] for r in report['sources'])))
        ids = {race['id'] for race in read.values()}
        for key, item in list(entries.items()):
            if item['field'] == 'night_start' and item['status'] == 'pending' and item['race_id'] in ids and key not in groups:
                entries[key] = dict(item, status='resolved', resolved_by='catalogue')
    for key, item in list(entries.items()):
        if item.get('status') == 'pending' and key not in decisions and entry_out_of_scope(item, baselines):
            entries[key] = dict(item, status='resolved', resolved_by=RESOLVED_BY)
    fresh = set()
    checked_prices = set()
    unavailable = {result['source'] for result in observations(report) if 'error' in result}
    blocked={r['source']:set(r.get('blocked_fields',[])) for r in report.get('document_schedules',[])}
    for key, item in groups.items():
        if item['field'] == 'price_rub':
            current_observations = list(price_review_observations(item['observations'], report.get('day')))
            if not current_observations:
                continue
            item = dict(item, observations=current_observations)
        old = entries.get(key)
        if old is None:
            aliases=[r for alias,r in entries.items() if alias!=key and canonical_key(alias,baselines)==key and {o.get('slot_id') for o in r.get('observations',[]) if o.get('decision')!='ignored'}=={o.get('slot_id') for o in item['observations']} and None not in {o.get('slot_id') for o in r.get('observations',[])}]
            if len(aliases)==1:old=aliases[0]
        if old is None and item['field'] == 'slot_start' and isinstance(item['current'],str):
            ids = {e.get('slot_id') for e in item['observations'] if e['rank'] >= 2}
            if len(ids) == 1 and None not in ids and any(
                    r['field'] == 'slot_start' and r['status'] == 'pending' and r['race_id'] == item['race_id']
                    and r['current'] == item['current']
                    and {o.get('slot_id') for o in r['observations'] if o.get('decision') != 'ignored'} == ids
                    for r in entries.values()):
                # Retain a confirmed fact even if only its old purchase alias
                # was previously a question; the evidence is useful to close it.
                old = dict(first_seen=max(e['checked_at'] for e in item['observations']),observations=[])
        newest_rank = max(evidence['rank'] for evidence in item['observations'])
        if old and any((evidence['source'] in unavailable or item['field'] in blocked.get(evidence['source'],set())) and evidence['rank'] >= newest_rank
                       for evidence in old['observations']):
            continue
        if item['field'] == 'price_rub':
            checked_prices.add(key)
        current = decide_entry(key, item, old, decisions)
        if current:
            entries[key] = current
            fresh.add(key)
            for alias in list(entries):
                if alias!=key and item['field'] != 'price_rub' and canonical_key(alias,baselines)==key:
                    historical=entries[alias]
                    ids={o.get('slot_id') for o in historical.get('observations',[]) if o.get('decision')!='ignored'}
                    sid=(current.get('proposal_evidence') or {}).get('slot_id')
                    if ids=={sid} and sid is not None and historical.get('current')==current.get('current') and historical.get('last_seen','')<=current.get('last_seen',''):
                        entries[alias]=dict(historical,status='resolved',resolved_by=key,identity_migration=True,migration_previous_status=historical['status'])
    retire_legacy_price_questions(entries, groups, checked_prices, decisions)
    consolidate_course_inventory_questions(entries, fresh, decisions, report.get('day'))
    # Retain superseded native records for audit; no decision or old digest is
    # rewritten. A failed source never causes its only surviving record to close.
    for key in list(fresh):
        item = entries[key]
        if item['category'] != 'new':
            continue
        for member in item.get('discovery_members', []):
            alias = member['id']
            if (alias != key and alias in entries and alias not in fresh
                    and alias not in decisions and entries[alias]['status'] == 'pending'):
                entries[alias] = dict(entries[alias], status='resolved', duplicate_of=key, resolved_by=key)
                fresh.add(alias)
    # Older purchase-option keys sometimes used a normalized shirt label. A
    # fresh authoritative programme can settle that legacy question only when
    # the same permanent ID and current calendar timestamp are explicit.
    from pilot.field_freshness import timestamp
    confirmed = {}
    for key in sorted(fresh):
        item = entries[key]
        if (item['field'] != 'slot_start' or item['status'] != 'resolved'
                or not isinstance(item['current'],str) or item['proposed'] != item['current']):
            continue
        proof = item.get('proposal_evidence') or {}
        if proof.get('rank', 0) >= 2 and proof.get('slot_id') is not None:
            confirmed[item['race_id'],proof['slot_id'],item['current']] = key
    for key, item in list(entries.items()):
        if key in fresh or item['field'] != 'slot_start' or item['status'] != 'pending':
            continue
        ids = {o.get('slot_id') for o in item['observations'] if o.get('decision') != 'ignored'}
        if len(ids) != 1 or None in ids:
            continue
        target = confirmed.get((item['race_id'],next(iter(ids)),item['current']))
        if target and timestamp(entries[target]['last_seen']) >= timestamp(item['last_seen']):
            entries[key] = dict(item,status='resolved',resolved_by=target,last_seen=entries[target]['last_seen'])
            fresh.add(key)
    consolidated={item['race_id']:key for key,item in entries.items()
                  if key in fresh and item['field']=='regulation_changes'}
    for key in fresh:
        if entries[key]['field'] == 'course_binding':
            code=key.split(':course_binding:',1)[1]
            for previous_time,old in list(entries.items()):
                if old['field']=='slot_start' and old['race_id']==entries[key]['race_id'] and any(o.get('source_code')==code for o in old.get('observations',[])):
                    entries[previous_time] = dict(old, status='resolved', resolved_by=key)
    for key,item in list(entries.items()):
        if item['field'] in ('regulation_link','regulation_revision') and item['race_id'] in consolidated:
            entries[key]=dict(item,status='resolved',resolved_by=consolidated[item['race_id']])
    from pilot.course_reconciliation import binding_resolution
    results={r['source']:r for r in report['sources']}
    for key,item in list(entries.items()):
        if item['field'] != 'course_binding' or item['status'] != 'pending' or key in decisions:
            continue
        resolutions = []
        for evidence in item['observations']:
            source=configured.get(evidence['source'])
            result=results.get(evidence['source'])
            race=baselines.get(item['race'])
            if (not source or not result or not race or source.race != item['race']
                    or race['id'] != item['race_id'] or source.url != result['url']
                    or result.get('race') != item['race']):
                break
            resolution = binding_resolution(dict(item, observations=[evidence]), result, race,
                                            explicit_only=key in fresh or len(item['observations']) > 1)
            if not resolution:
                break
            resolutions.append(resolution)
        else:
            if resolutions and len({r['resolved_course_id'] for r in resolutions}) == 1:
                selected = max(resolutions, key=lambda row: timestamp(row['last_seen']))
                entries[key] = dict(item, **selected)
                fresh.add(key)
    # Editorial decisions remain possible during an outage. They do not make
    # an old observation fresh, so the draft still needs a new source response.
    for key, item in list(entries.items()):
        decision = decisions.get(key, {})
        if key in fresh or decision.get('revision') != item['revision']:
            continue
        outcome = decision.get('outcome')
        selected = decision.get('value', item.get('proposed'))
        highest = max(e['rank'] for e in item['observations'])
        matching = [e for e in item['observations'] if e['rank'] == highest
                    and fingerprint(e['value']) == fingerprint(selected)]
        if outcome == 'dismiss' or (outcome == 'approve' and matching):
            entries[key] = dict(item, status='dismissed' if outcome == 'dismiss' else 'approved',
                                decision_note=decision.get('note', ''), decision_url=decision.get('url', ''))
            if outcome == 'approve':
                entries[key].update(proposed=selected, proposal_evidence=matching[0])
    # Вопрос, записанный по коду программы до того, как её чтение привязали к дистанции, закрывается:
    # то же чтение теперь идёт по постоянному номеру (course-N), там и сверяется.
    bound_codes = defaultdict(set)
    for item in groups.values():
        for proof in item['observations']:
            if proof.get('source_code') and proof.get('slot_id') is not None:
                bound_codes[proof['source'], proof['source_code']].add(proof['slot_id'])
    for target, item in list(entries.items()):
        if target in fresh or target in decisions or item['field'] != 'slot_start' or item['status'] != 'pending':
            continue
        live = [o for o in item.get('observations', []) if o.get('decision') != 'ignored']
        if not live or any(o.get('slot_id') is not None or not o.get('source_code') for o in live):
            continue  # речь только о вопросах по коду, где ни одно чтение не было привязано к дистанции
        ids = [bound_codes.get((o['source'], o['source_code']), set()) for o in live]
        if all(len(found) == 1 for found in ids) and len({next(iter(found)) for found in ids}) == 1:
            sid = next(iter(ids[0]))
            entries[target] = dict(item, status='resolved', identity_migration=True,
                                   resolved_by=f"{item['race_id']}:slot_start:course-{sid}")
    observed_ids={}
    for target in fresh:
        for proof in entries[target].get('observations',[]):
            if proof.get('source_code') and (proof.get('slot_id') is not None or proof.get('identity_error')):
                observed_ids.setdefault((proof['source'],proof['source_code']),set()).add(proof['slot_id'])
    for target,item in list(entries.items()):
        if target in fresh or item['status']!='approved':continue
        changed=[sorted(observed_ids[proof['source'],proof['source_code']],key=str) for proof in item.get('observations',[]) if proof.get('source_code') and (proof['source'],proof['source_code']) in observed_ids and proof.get('slot_id') not in observed_ids[proof['source'],proof['source_code']]]
        if changed:entries[target]=dict(item,status='pending',proposal_evidence=None,revision=fingerprint([item['revision'],'source-binding-changed',changed]))
    # An already merged addition is no longer a question even if its source
    # is unavailable. This changes queue state, never source freshness.
    races_by_id = {race['id']: race for race in baselines.values()}
    for key, item in list(entries.items()):
        if (key in fresh or item['category'] != 'change' or item['current'] is not None
                or review_bucket(item) != 'ready'):
            continue
        race = races_by_id.get(item['race_id'])
        bindings = {(e.get('slot_id'), e.get('slot_km')) for e in item['observations']}
        if not race or len(bindings) != 1:
            continue
        slot_id, km = next(iter(bindings))
        if slot_id is None or km is None:
            continue
        matches = [s for s in race['slots'] if s.get('id') == slot_id and s['km'] == km]
        if len(matches) != 1:
            continue
        slot = matches[0]
        current = slot.get('limit') if item['field'] == 'time_limit_min' else (
            f"{slot.get('date', race['dates'][0])} {slot['time']}" if slot.get('time') else None)
        if current == item['proposed']:
            entries[key] = dict(item, status='resolved', current=current, resolved_by='catalogue')
    discoveries = {result['source']: result['checked_at'] for result in report['sources']
                   if result['source'] in DISCOVERY_SOURCES and 'error' not in result}
    if discoveries:
        reviewed_leads = {(rule['date'],event_url_key(rule['link'])) for rule in SOURCE_REGISTRY['discovery_dismissed']}
        for key, item in entries.items():
            if key in fresh or item['category'] not in DISCOVERY_SECTIONS or item['status'] == 'resolved':
                continue
            checked = [discoveries[evidence['source']] for evidence in item['observations']
                       if evidence['source'] in discoveries]
            if not checked:
                continue
            if (item['status'] == 'pending' and all((o['value'],event_url_key(o['url'])) in reviewed_leads
                                                   for o in item['observations'])
                    and max(timestamp(stamp) for stamp in checked) >= timestamp(item['last_seen'])):
                item.update(status='resolved',resolved_by='source-review-rule',last_seen=max(checked))
                fresh.add(key)
                continue
            links = {event_url_key(evidence['url']) for evidence in item['observations'] if evidence['url']}
            verified_ids = {race_id for url, race_id in SOURCE_REGISTRY['discovery_aliases'].items()
                            if event_url_key(url) in links}
            matched = [race for race in baselines.values() if race['id'] == item['race_id'] or (
                not item['race_id'] and (race['id'] in verified_ids or
                links.intersection(event_url_key(link) for link in race['links'] if link)))]
            if len(matched) == 1 and all(matched[0]['dates'][0] <= evidence['value'] <= matched[0]['dates'][1]
                                         for evidence in item['observations']):
                entries[key] = dict(item, status='resolved', last_seen=max(checked))
    return {'version': 1, 'entries': entries, 'document_revisions': revisions}, fresh


def review_bucket(row):
    """Put a pending question in a review lane without changing its decision."""
    if row['field'] == 'regulation_changes':
        return 'document'
    observations = row['observations']
    if (row['field'] == 'course_addition' and row['current'] is None and row.get('proposed') is not None
            and observations and all(o['rank'] == 3 and o.get('decision') == 'candidate'
                                     and o.get('document_edition') and o['value'] == row['proposed']
                                     for o in observations)):
        return 'ready'
    if (row['field'] in ('price_rub', 'price_until') and row.get('proposed') is not None
            and any(o.get('tariff_verified') and o.get('valid_through') for o in observations)
            and all(o['value'] == row['proposed'] and o.get('decision') in
                    ('candidate', 'unchanged', 'observed_only') for o in observations)):
        return 'ready'
    if (row['current'] is None and row['field'] in ('slot_start', 'time_limit_min')
            and observations and all(observation['rank'] == 3
                                     and observation.get('decision') == 'candidate'
                                     and observation['value'] == row['proposed']
                                     for observation in observations)):
        return 'ready'
    return 'conflict'


def weekly_document(row):
    """Delay uncertain identity/season documents, preserving them in the queue."""
    if row['status'] != 'pending' or review_bucket(row) != 'document':
        return False
    proposal = row.get('proposed')
    if not isinstance(proposal, dict) or not proposal.get('needs_review'):
        return False
    if set(proposal) - {'needs_review', 'new_links', '_document_signature'}:
        return False
    return all(finding.get('validation') in
               {'season_unconfirmed', 'wrong_season', 'identity_unconfirmed'}
               for finding in proposal['needs_review'])


def child_start(row):
    return row['field'] == 'slot_start' and bool(re.search(
        r'детск|kids|trailkids|mile_f', row['subject'] + ' ' + row['id'], re.I))


def review_counts(state):
    pending = [row for row in state['entries'].values() if row['status'] == 'pending']
    groups = Counter(review_bucket(row) for row in pending)
    weekly = sum(weekly_document(row) for row in pending)
    return dict(total=len(pending), ready=groups['ready'], document=groups['document'],
                conflict=groups['conflict'], weekly=weekly,
                daily=groups['document'] - weekly + groups['conflict'],
                children=sum(child_start(row) for row in pending))


def render_queue(state, title='Очередь проверки календаря', *, weekly=False):
    rows = sorted(state['entries'].values(), key=lambda item: (item['start'], item['race'], item['id']))
    pending = [row for row in rows if row['status'] == 'pending']
    counts = review_counts(state)
    if weekly:
        sections = [('Проверить документ · еженедельная сводка',
                     [row for row in pending if weekly_document(row)])]
        lines = [f'# {title}', '',
                 f"Документов в еженедельной сводке — **{counts['weekly']}**.", '',
                 'Эти вопросы не удалены. Они вернутся в ежедневную очередь, если изменятся ссылка, содержание или извлечённые сведения.', '']
    else:
        sections = [
            ('Готово принять', [row for row in pending if review_bucket(row) == 'ready']),
            ('Проверить документ', [row for row in pending
                                   if review_bucket(row) == 'document' and not weekly_document(row)]),
            ('Расхождение источников', [row for row in pending
                                       if review_bucket(row) == 'conflict' and not child_start(row)]),
            ('Детские старты · низкий приоритет', [row for row in pending
                                                   if review_bucket(row) == 'conflict' and child_start(row)]),
            ('Одобрено', [row for row in rows if row['status'] == 'approved']),
            ('Отклонено', [row for row in rows if row['status'] == 'dismissed']),
            ('Сверено с календарём', [row for row in rows if row['status'] == 'resolved']),
        ]
        lines = [f'# {title}', '',
                 f"Требуют решения — **{counts['total']}**. Готово принять — **{counts['ready']}**. "
                 f"Проверить документ — **{counts['document']}**. Расхождение источников — **{counts['conflict']}**.", '',
                 f"В ежедневной очереди — **{counts['daily']}**. "
                 f"Ещё **{counts['weekly']}** документов находятся в [еженедельной сводке](weekly-review.md).", '',
                 'Внутри групп старты отсортированы по дате. Детские старты показаны отдельно с низким приоритетом.', '']
    for label, group in sections:
        if not group:
            continue
        lines.extend([f'## {label} · {len(group)}', '', '| Старт | Поле | Сейчас | Источники | Сверка | ID |',
                      '|---|---|---|---|---|---|'])
        for row in group:
            evidence = []
            for finding in row['observations']:
                value = table_cell(finding['value'])
                url = safe_link(finding['url'])
                name = f"[{table_cell(finding['source'])}]({url})" if url else table_cell(finding['source'])
                proof = table_cell(finding['evidence'])
                evidence.append(f'{value} ({name}) · {proof}')
            if row.get('decision_note'):
                reason = table_cell(row['decision_note'])
                source = safe_link(row.get('decision_url', ''))
                evidence.append(f'{reason} · [Сверка]({source})' if source else reason)
            field = FIELD_NAMES[row['field']]
            subject = f" · {table_cell(row['subject'])}" if row['subject'] != 'event' else ''
            record = f"{table_cell(row['start'])} · {table_cell(row['race'])}"
            lines.append(f"| {record} | {field}{subject} | {table_cell(row['current'])} | {'<br>'.join(dict.fromkeys(evidence))} "
                         f"| {table_cell(moscow_day(row['last_seen']).isoformat())} | {table_cell(row['id'])} |")
        lines.append('')
    return '\n'.join(lines) + '\n'
