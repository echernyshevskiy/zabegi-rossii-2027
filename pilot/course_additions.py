"""Explicitly reviewed course additions; no fuzzy mapping or automatic consent."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json


def today():
    return datetime.now(timezone(timedelta(hours=3))).date().isoformat()


def same(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def proposals(race_id, day=None):
    from pilot.check_sources import reviewed_regulations
    document = reviewed_regulations().get(str(race_id), {})
    day = day or today()
    result = []
    for addition in document.get('additions', []):
        slot = deepcopy(addition['slot'])
        periods = addition.get('tariffs', [])
        active = [p for p in periods if p['from'] <= day <= p['through']]
        if periods:
            if len(active) != 1:
                continue
            period = active[0]
            if type(period['price']) is not int or period['price'] < 0:
                raise ValueError('Неверная подтверждённая цена новой дистанции')
            slot.update(price=period['price'], priceUntil=period['through'], priceSource=document['url'])
        result.append((slot, document, addition['evidence']))
    return result


def verify_slot(race_id, slot, race, day=None):
    if race.get('id') != race_id:
        raise ValueError('Новая дистанция относится к другому старту')
    candidates = [(s, d) for s, d, _ in proposals(race_id, day) if same(s, slot)]
    if len(candidates) != 1 or type(slot.get('id')) is not int:
        raise ValueError('Новая дистанция не совпадает с проверенным предложением main')
    ids = [s['id'] for s in race['slots']]
    if slot['id'] != max(ids, default=0) + 1 or slot['id'] in ids:
        raise ValueError('Новой дистанции нужен следующий свободный постоянный номер')
    day_of_course = date.fromisoformat(slot['date'])
    if 'time' in slot:
        datetime.strptime(slot['date'] + ' ' + slot['time'], '%Y-%m-%d %H:%M')
    if day_of_course.year != 2027 or not race['dates'][0] <= slot['date'] <= race['dates'][1]:
        raise ValueError('Дата новой дистанции вне программы')
    if type(slot['km']) not in (int, float) or not 0 < slot['km'] <= 1000:
        raise ValueError('Неверная длина новой дистанции')
    if any(s['km'] == slot['km'] and s.get('audience', 'adult') == slot.get('audience', 'adult')
           and s.get('name', '') == slot.get('name', '') and s.get('date', race['dates'][0]) == slot['date']
           for s in race['slots']):
        raise ValueError('Такая дистанция уже есть в календаре')
    return candidates[0][1]


def reviewed_sequence(race, day=None):
    """Read exact proposals in ID order without making them catalogue entries."""
    context = dict(race, slots=list(race['slots']))
    for slot, document, evidence in sorted(proposals(race['id'], day), key=lambda entry: entry[0]['id']):
        existing = next((s for s in context['slots'] if s['id'] == slot['id']), None)
        if existing is not None:
            if same(existing, slot):
                yield slot, document, evidence, existing
            continue
        try:
            verify_slot(race['id'], slot, context, day)
        except ValueError:
            continue
        context['slots'].append(slot)
        yield slot, document, evidence, None


def page_sources(names):
    from functools import partial
    from pilot.check_sources import Source, reviewed_regulations

    return [Source(f'course-addition-page-{rid}', names[int(rid)], proof['url'], 'text/html',
                   partial(read_organizer_proof, proof=proof), ('course_addition_proof',))
            for rid, doc in reviewed_regulations().items()
            if int(rid) in names and (proof := doc.get('addition_proof'))]


def read_organizer_proof(data, baseline, *, proof):
    from pilot.abroad_additions import page_text
    from pilot.check_sources import make_field

    text = page_text(data)
    fragments = proof['fragments']
    if not fragments or not all(fragment in text for fragment in fragments):
        raise ValueError('В программе организатора изменились факты о новой дистанции')
    return [make_field('course_addition_proof', fragments, fragments, 'Точная программа организатора')]


def confirm(report, race, slot):
    """A complete current regulation and its current platform link must both match."""
    from pilot.check_sources import configured_sources
    from pilot.auto_apply import moscow_day
    day = report.get('day')
    if not day:
        raise ValueError('Нет дня свежей проверки новой дистанции')
    documents = [document for candidate, document, _, previous in reviewed_sequence(race, day)
                 if previous is None and same(candidate, slot)]
    if len(documents) != 1:
        raise ValueError('Новая дистанция не совпадает с проверенным предложением main')
    document = documents[0]
    definitions = {s.key: s for s in configured_sources({race['name']: race})}
    key = 'regulation-'+str(race['id'])
    definition = definitions.get(key)
    proofs = []
    profile = document.get('addition_proof')
    binding = slot.get('sourceBinding', {})
    current_link = False
    current_ticket = organizer_proof = not profile
    for source in report.get('sources', []):
        known = definitions.get(source.get('source'))
        try:
            fresh = moscow_day(source['checked_at']).isoformat() == day
        except (ValueError,KeyError,TypeError):
            fresh = False
        if (not known or known.race != race['name'] or known.url != source.get('url')
                or source.get('race') != race['name'] or 'error' in source
                or not fresh):
            continue
        if profile:
            listing = source['source'] == profile['listing']
        else:
            listing = (source['source'].startswith('russiarunning-')
                       or source['source'] == f"new-race-{race['id']}" and source['url'] == binding.get('url'))
        organizer = profile and source['source'] == f"course-addition-page-{race['id']}"
        if listing or organizer:
            current_link |= any(f['field'] == 'regulation_links' and any(
                link['url'] == document['url'] for link in f['observed']) for f in source.get('fields', []))
            if profile and binding.get('source') == source['source'] and binding.get('url') == source['url']:
                current_ticket |= any(f['field'] == 'course_inventory' and f['decision'] == 'observed_only'
                    and sum(row['code'] == binding['code'] and row['name'] == slot['name']
                            for row in f['observed']) == 1 for f in source.get('fields', []))
        if organizer:
            organizer_proof |= any(f['field'] == 'course_addition_proof' and f['decision'] == 'unchanged'
                and f['observed'] == profile['fragments'] for f in source.get('fields', []))
        if (source['source'] != key or definition is None or source.get('regulation_current') is False
                or source.get('sha256') != document['sha256']):
            continue
        revisions = [f for f in source.get('fields', []) if f['field'] == 'regulation_revision']
        if len(revisions) != 1 or revisions[0]['observed'] != document['sha256'] or revisions[0]['decision'] != 'unchanged':
            continue
        proofs += [dict(url=document['url'], checked_at=source['checked_at'],
                        document_edition=document['sha256'], fragment=f['evidence'])
                   for f in source.get('fields', []) if f['field'] == 'course_addition'
                   and f['decision'] == 'candidate' and f['baseline'] is None and same(f['observed'], slot)
                   and f.get('slot_id') == slot['id']]
    if not current_link or len(proofs) != 1:
        raise ValueError('Новая дистанция не подтверждена свежим полным положением и его текущей ссылкой')
    if not current_ticket or not organizer_proof:
        raise ValueError('Новая дистанция не подтверждена текущим билетом и программой организатора')
    if profile:
        proofs.append(dict(url=profile['url'], fragment=' … '.join(profile['fragments'])))
    return proofs


def register(registry, race_id, slot_id):
    if registry.get('version') != 1 or not isinstance(registry.get('races'),dict):
        raise ValueError('Повреждён реестр постоянных номеров')
    old = registry['races'].get(str(race_id))
    if (not isinstance(old,list) or any(type(i) is not int or i <= 0 for i in old)
            or len(old) != len(set(old)) or type(slot_id) is not int
            or slot_id != max(old,default=0)+1):
        raise ValueError('Новый номер нельзя брать из прежнего реестра или пропускать номера')
    registry['races'][str(race_id)] = old + [slot_id]


def verify_registry(before, after, changes):
    expected = deepcopy(before)
    for change in changes:
        if change['field'] == 'course_addition':
            register(expected,change['race_id'],change['slot_id'])
    if not same(expected,after):
        raise ValueError('Реестр ID изменён вне точных проверенных добавлений')
