"""Keep a durable, source-specific ledger of verified calendar fields."""

from collections import defaultdict
from datetime import date, datetime, time, timezone
from itertools import chain
from math import isfinite

from pilot.check_sources import MOSCOW, configured_sources, evidence_url, reviewed_regulations
from pilot.review_queue import classify_field, fingerprint, role_rank, safe_link, service_time_reason, table_cell
from work.course_data import is_relay_course
from work.price_data import price_day


TRACKED = {'date_range', 'slot_start', 'distances_km', 'km', 'time_limit_min','price_rub', 'registration',
           'regulation_revision', 'document_read', 'lineup', 'registration_deadline'}
REGISTRATION_STATES = {'open', 'closed', 'soldout', 'planned'}
STALE_AFTER_DAYS = 7


def comparable(field, value):
    if field=='time_limit_min':return value if type(value) is int and 0<value<=43200 else None
    if field in ('regulation_revision', 'document_read'):
        return value if isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value) else None
    if field == 'registration':
        return value if isinstance(value, str) and value in REGISTRATION_STATES else None
    if field == 'registration_deadline':
        from pilot.registration_deadline import label, valid_value
        return label(value) if valid_value(value) else None
    if field == 'date_range':
        if isinstance(value, list) and len(value) == 2 and all(isinstance(day, str) for day in value):
            try:
                first, last = (date.fromisoformat(day) for day in value)
                if first.year == last.year == 2027 and first <= last:
                    return [first.isoformat(), last.isoformat()]
            except ValueError:
                pass
        return None
    if field == 'slot_start':
        if isinstance(value, str):
            try:
                parsed = datetime.strptime(value, '%Y-%m-%d %H:%M')
                if parsed.year == 2027 and parsed.time() != time.min:
                    return parsed.isoformat(' ', timespec='minutes')
            except ValueError:
                pass
        return None
    if field in ('distances_km', 'lineup'):
        if isinstance(value, list) and value and all(km_value(item) is not None for item in value):
            return sorted({km_value(item) for item in value})
        return None
    if field == 'km':
        return km_value(value)
    return value if type(value) is int and value >= 0 else None


def km_value(value):
    if type(value) in (int, float) and 0 < value <= 1000 and isfinite(value):
        return int(value) if value == int(value) else value
    return None


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError('Field observations must have a time zone')
    return parsed.astimezone(timezone.utc)


def price_applies_on(field, day):
    start, end = field.get('valid_from'), field.get('valid_through')
    try:
        return (start is None or price_day(start) <= day) and (end is None or day <= price_day(end))
    except ValueError:
        return False


def report_facts(report, baselines, documents):
    configured = {source.key: source for source in configured_sources(baselines)}
    from pilot.document_schedule import definitions,observations
    configured.update({s.key:s for s in definitions(baselines)})
    from pilot.document_facts import definitions as fact_definitions
    configured.update({s.key:s for s in fact_definitions(report,baselines)})
    for result in observations(report):
        source = configured.get(result['source'])
        race = baselines.get(result.get('race'))
        if not source or not race or source.race != result['race'] or source.url != result['url'] or 'error' in result:
            continue
        from pilot.course_identity import bind_result
        result=bind_result(result,race)
        fields = list(result.get('fields', ()))
        if (source.media_type in ('application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
                and result.get('regulation_current') is not False and comparable('document_read', result.get('sha256'))):
            fields.append({'field': 'document_read', 'subject': 'event', 'observed': result['sha256'],
                           'baseline': None, 'decision': 'observed_only', 'evidence': 'Файл положения прочитан'})
        event_dates = [comparable('date_range', field['observed']) for field in fields if field['field'] == 'date_range'
                       and field['decision'] in ('unchanged', 'candidate', 'observed_only')]
        same_dates = (not event_dates or event_dates == [race['dates']])
        incomplete_times = any(field['field'] == 'slot_start' and field['subject'] == 'event'
                               and field['observed'] == 'Данные не подтверждены'
                               for field in fields)
        url = evidence_url(source, result)
        checked = timestamp(result['checked_at'])
        at = checked.isoformat()
        checked_day = checked.astimezone(MOSCOW).date()
        for field in fields:
            name = field['field']
            if (name not in TRACKED or field['decision'] not in ('unchanged', 'candidate', 'observed_only')
                    or (name == 'slot_start' and incomplete_times)
                    or service_time_reason(field, source.key, race['id'], documents)):
                continue
            # A tariff schedule can include several prices for the same ticket.
            # Only the price applicable when the source was read is an observation.
            if name == 'price_rub' and not price_applies_on(field, checked_day):
                continue
            classified = classify_field(field, race['id'])
            value = comparable(name, field.get('matched_distances') if name == 'lineup' else field['observed'])
            if name == 'document_read':
                classified = (f"{race['id']}:document_read:event", name, value, 'event')
            if name == 'registration_deadline':
                # Срок читается как событие целиком; прочитанное значение подтверждает записанное в календаре.
                classified = (f"{race['id']}:registration_deadline:event", name, value, 'event')
            if classified is None or value is None:
                continue
            target, _, _, subject = classified
            current = comparable(name, field.get('matched_distances') if name == 'lineup' else
                                 race.get('registration_deadline') and {k: race['registration_deadline'][k] for k in ('date', 'time')}
                                 if name == 'registration_deadline' else field['baseline'])
            km = km_value(field.get('slot_km'))
            if name in ('slot_start', 'price_rub') and km is None:
                continue
            yield {
                'target': target, 'race_id': race['id'], 'field': name, 'subject': subject,
                'source': source.key, 'url': url, 'rank': role_rank(name, source.key), 'slot_km': km,
                'slot_day': (current or value)[:10] if name == 'slot_start' else None,
                'slot_relay': field.get('slot_relay'),
                'slot_audience': field.get('slot_audience'),
                'slot_id':field.get('slot_id'),
                'last_observed': {'value': value, 'at': at},
                'last_confirmed': {'value': value, 'at': at}
                if value == current and (name == 'date_range' or same_dates) else None,
            }


def manual_facts(baselines):
    for race in baselines.values():
        check = race.get('registration_check')
        if not check or not safe_link(check.get('url', '')) or check.get('state') not in REGISTRATION_STATES:
            continue
        at = datetime.combine(date.fromisoformat(check['on']), time.min, MOSCOW).astimezone(timezone.utc).isoformat()
        observation = {'value': check['state'], 'at': at}
        yield {
            'target': f"{race['id']}:registration:event", 'race_id': race['id'], 'field': 'registration',
            'subject': 'event', 'source': 'manual', 'url': check['url'], 'rank': 0, 'slot_km': None, 'slot_day': None,
            'last_observed': observation,
            'last_confirmed': observation if check['state'] == race['state'] else None,
        }


def update_freshness(report, baselines, previous, revisions, *, commerce=None):
    if previous and (previous.get('version') != 1 or not isinstance(previous.get('fields'), dict)
                     or not isinstance(previous.get('history'), list)):
        raise ValueError('Unsupported field freshness state')
    from pilot import foreign_commerce
    if commerce is None:
        from pilot.race_additions import profiles
        commerce = list(foreign_commerce.observations(report, baselines, profiles()))
    active_proofs = {item['binding'] for item in commerce}
    entries = dict(previous.get('fields', {}))
    from pilot.course_identity import canonical_key,key_aliases
    migrated={}
    for oldkey,fact in entries.items():
        target=canonical_key(fact['target'],baselines)
        if target!=fact['target']:
            fact=dict(fact,target=target,slot_id=key_aliases()[fact['target']]['id'],migrated_from=fact['target'])
            oldkey=fingerprint([fact['target'],fact['source'],fact['url']])
        previous_fact=migrated.get(oldkey)
        if not previous_fact or timestamp(fact['last_observed']['at'])>timestamp(previous_fact['last_observed']['at']):migrated[oldkey]=fact
    entries=migrated
    history = list(previous.get('history', ()))
    documents = {int(key) for key, document in reviewed_regulations().items() if revisions.get(key) == document['sha256']}
    findings = defaultdict(list)
    for fact in chain(manual_facts(baselines), report_facts(report, baselines, documents),
                      foreign_commerce.ledger(commerce)):
        key = fingerprint([fact['target'], fact['source'], fact['url']])
        findings[key].append(fact)
    for key, observations in findings.items():
        if len({fingerprint(row) for row in observations}) != 1:
            continue
        fact = observations[0]
        seen = fact['last_observed']
        if old := entries.get(key):
            before = old['last_observed']
            if timestamp(seen['at']) <= timestamp(before['at']):
                continue
            if before['value'] != seen['value']:
                history.append({k: fact[k] for k in ('target', 'race_id', 'field', 'subject', 'source', 'url')}
                               | {'before': before['value'], 'after': seen['value'], 'at': seen['at']})
            if 'commerce_proof' not in fact:
                fact['last_confirmed'] = fact['last_confirmed'] or old['last_confirmed']
        entries[key] = fact
    from pilot.autopilot import source_rank
    from pilot.check_sources import SOURCE_REGISTRY
    # Retain the transition in history, but never use yesterday's tariff as current evidence.
    entries = {k: f for k, f in entries.items()
               if 'commerce_proof' not in f or f['commerce_proof'] in active_proofs}
    for fact in entries.values():
        if fact['source']=='manual':continue
        trust=source_rank(fact['source'],fact['url'],SOURCE_REGISTRY)
        if trust in (1,2,3):
            fact['trust_rank']=trust
            fact['rank']=4-trust # existing ledger readers use larger priority values
    return {'version': 1, 'policy_version':2, 'fields': entries, 'history': history}


def service_row(row):
    """Чтение времени старта, похожее на общее время площадки из service_times.

    В журнале нет кода дистанции, поэтому сверяется только значение: лишнее исключение лишь убирает чтение
    из расчёта допуска. Служебное время не должно участвовать в выборе самого раннего."""
    from pilot.check_sources import SOURCE_REGISTRY
    rule = SOURCE_REGISTRY['service_times'].get(str(row.get('race_id')), {})
    return (not row['source'].startswith('regulation-') and row['last_observed']['value'] in rule.get('values', ()))


def confirmations(entries, expected, kind=None):
    if not entries or expected is None:
        return (None, False)
    rank = max(row['rank'] for row in entries)
    strongest = [row for row in entries if row['rank'] == rank]
    if kind == 'slot_start':
        # Расхождение времени старта до 30 минут в один день — не расхождение (решение владельца 22.12.2026).
        # В расчёт идут только свежие чтения: журнал хранит и давние, например служебное время площадки
        # до того, как оно было признано служебным. Если свежие чтения не спорят друг с другом и с
        # календарём, остаётся прежний разбор.
        from pilot import start_tolerance
        newest = max(timestamp(row['last_observed']['at']) for row in entries)
        live = [row for row in entries if (newest - timestamp(row['last_observed']['at'])).days <= STALE_AFTER_DAYS
                and not service_row(row)]
        seen = [row['last_observed']['value'] for row in live]
        if len({*seen, expected}) > 1 and start_tolerance.earliest([*seen, expected]) is not None:
            stamps = [timestamp(saved['at']).astimezone(MOSCOW).date() for row in live
                      if (saved := row['last_confirmed']) and saved['value'] == expected]
            return (max(stamps, default=None), False)
    conflict = any(row['last_observed']['value'] != expected for row in strongest)
    stamps = [timestamp(saved['at']).astimezone(MOSCOW).date() for row in strongest
              if (saved := row['last_confirmed']) and saved['value'] == expected]
    return (max(stamps, default=None), conflict)


def freshness_cell(checked, today):
    if not checked:
        return '—'
    stamps = [stamp for stamp, _ in checked if stamp is not None]
    conflict = any(clash for _, clash in checked)
    if not stamps:
        return 'Расхождение' if conflict else '—'
    oldest = min(stamps)
    parts = [oldest.strftime('%d.%m.%Y')]
    if len(stamps) != len(checked):
        parts.append(f'{len(stamps)} из {len(checked)}')
    if (today - oldest).days > STALE_AFTER_DAYS:
        parts.append('давно')
    if conflict:
        parts.append('расхождение')
    return ' · '.join(parts)


def race_cells(race, facts, today):
    by_kind = defaultdict(list)
    for fact in facts:
        by_kind[fact['field']].append(fact)
    from pilot.foreign_commerce import price_evidence
    starts=[];prices=[]
    for slot in race['slots']:
        sid=slot['id'];day=slot.get('date',race['dates'][0])
        if slot.get('time'):
            starts.append(confirmations([f for f in by_kind['slot_start'] if f.get('slot_id')==sid],f"{day} {slot['time']}",'slot_start'))
        if 'price' in slot:
            expected, rows = price_evidence(race, slot, facts)
            prices.append(confirmations(rows, expected))
    full_list = confirmations(by_kind['distances_km'], race.get('distances') or None)
    distances = [full_list]
    if full_list == (None, False) and by_kind['km'] and race.get('distances'):
        checked = defaultdict(list)
        for fact in by_kind['km']:
            slots = [slot for slot in race['slots'] if slot.get('audience')!='kids' and
                     type(fact.get('slot_id')) is int and slot['id']==fact['slot_id']]
            if len(slots) == 1:
                checked[slots[0]['km']].append(fact)
        distances = [confirmations(checked[km], km) for km in race['distances']]
    return (
        freshness_cell([confirmations(by_kind['date_range'], race['dates'])], today),
        freshness_cell(starts, today),
        freshness_cell(distances, today),
        freshness_cell(prices, today),
        freshness_cell([confirmations(by_kind['registration'], race.get('state'))], today),
        freshness_cell([confirmations([f for f in by_kind['time_limit_min'] if f.get('slot_id')==s['id']],s['limit'])
                        for s in race['slots'] if type(s.get('limit')) is int],today),
        freshness_cell([confirmations(by_kind['registration_deadline'],comparable(
            'registration_deadline',race.get('registration_deadline') and {k: race['registration_deadline'][k] for k in ('date', 'time')}))],today),
    )


def render_freshness(state, baselines, today):
    by_race = defaultdict(list)
    for record in state['fields'].values():
        by_race[record['race_id']].append(record)
    lines = [
        '# Свежесть полей календаря', '',
        f'**{today.strftime("%d.%m.%Y")} (мск).** Дата в ячейке показывает, когда источник подтвердил опубликованное значение.',
        f'«Давно» означает, что подтверждению больше {STALE_AFTER_DAYS} дней. «—» означает, что подтверждения нет.',
        'Для нескольких дистанций показана самая ранняя дата подтверждения и доля подтверждённых значений '
        'при неполном охвате. Расхождение отмечается отдельно.',
        '', f"Изменений ранее прочитанных значений в журнале — **{len(state['history'])}**.",
        '[Журнал по источникам и отдельным дистанциям](freshness.json) · [Очередь правок](README.md)', '',
        '| Забег | Даты | Время старта | Дистанции | Цена | Статус регистрации | Лимиты времени | Срок приёма заявок |',
        '|---|---|---|---|---|---|---|---|',
    ]
    for name, race in sorted(baselines.items(), key=lambda item: (item[1]['dates'][0], item[0])):
        cells = race_cells(race, by_race[race['id']], today)
        lines.append('| ' + ' | '.join([table_cell(name), *cells]) + ' |')
    return '\n'.join(lines) + '\n'
