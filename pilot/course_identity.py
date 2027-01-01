"""Permanent catalogue IDs are the only downstream course identity.

Native codes / exact HTML selectors are reviewed at the adapter boundary, never
resolved again from a changed price, clock, length or display name.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
from work.course_data import is_relay_course

COURSE_FIELDS={'price_rub','tariff_rub','price_until','tariff_schedule','slot_start','time_limit_min','km'}


def slot_by_id(race,sid):
    if type(sid) is not int or sid<=0:return None
    matches=[s for s in race.get('slots',[]) if type(s.get('id')) is int and s['id']==sid]
    return matches[0] if len(matches)==1 else None


def catalogue_matches(slot,expected,race):
    """Compare metadata guards after ID lookup, using the catalogue's day default.

    An omitted course day and an explicit event-start day are the same value.
    A different explicit day remains an identity mismatch; no ID is inferred.
    """
    for key,value in expected.items():
        actual=slot.get(key)
        if key=='date':
            if actual is None:actual=race['dates'][0]
            if value is None:value=race['dates'][0]
        if actual!=value:return False
    return True


def field_slot(field,race):
    slot=slot_by_id(race,field.get('slot_id'))
    if slot is None or field.get('mapping_changed') or field.get('identity_error'):return None
    if field.get('slot_km') is not None and field['slot_km']!=slot['km']:return None
    if field.get('slot_audience') is not None and field['slot_audience']!=slot.get('audience','adult'):return None
    if field.get('slot_relay') is not None and field['slot_relay']!=is_relay_course(slot):return None
    if field.get('slot_day') is not None and field['slot_day']!=slot.get('date',race['dates'][0]):return None
    return slot


@lru_cache(maxsize=1)
def bindings():return json.loads(Path(__file__).with_name('course_bindings.json').read_text(encoding='utf-8'))['sources']


def bind_result(result,race):
    """Translate a reviewed native selector once; unknown identities stay unbound."""
    result=deepcopy(result);rules=bindings().get(result['source'],{})
    rules=rules if rules.get('race_id')==race.get('id') and rules.get('url')==result.get('url') else {}
    for field in result.get('fields',[]):
        if field['field']=='course_inventory' and isinstance(field.get('observed'),list):field['schema']=5
    records=[r for f in result.get('fields',[]) if f['field']=='course_inventory' and isinstance(f.get('observed'),list) for r in f['observed']]
    native={}
    for row in records:
        rule=rules.get('inventory',{}).get(row['code'])
        if row.get('catalog_id') is None and rule:
            slot=slot_by_id(race,rule['id'])
            if slot and catalogue_matches(slot,rule['catalogue'],race) and all(row.get(k)==v for k,v in rule['observed'].items()):row['catalog_id']=slot['id']
        for code in [row['code'],*[v['code'] for v in row.get('variants',[])]]:
            native.setdefault(code,set()).add(row.get('catalog_id') if not row.get('mapping_changed') else None)
    for field in result.get('fields',[]):
        if field['field'] not in COURSE_FIELDS or field.get('decision')=='review':continue
        sid=field.get('slot_id');code=field.get('slot_code')
        if sid is None and code and len(native.get(code,set()))==1:sid=next(iter(native[code]))
        selector=code or field.get('subject')
        rule=rules.get('fields',{}).get(field['field']+'|'+str(selector))
        if sid is None and rule:
            slot=slot_by_id(race,rule['id'])
            if slot and catalogue_matches(slot,rule['catalogue'],race) and field.get('slot_km')==slot['km']:sid=slot['id']
        if sid is None and code:
            candidates=[s for s in race.get('slots',[]) if s.get('sourceBinding',{}).get('source')==result.get('source') and s.get('sourceBinding',{}).get('url')==result.get('url') and s.get('sourceBinding',{}).get('code')==code]
            if len(candidates)==1:sid=candidates[0]['id']
        expected=native.get(code,set())-{None} if code else set()
        if rule:expected.add(rule['id'])
        field['slot_id']=sid
        if (expected and expected!={sid}) or field_slot(field,race) is None:
            field.update(decision='review',identity_error='Нет однозначного постоянного ID дистанции',reported_slot_id=field.get('slot_id'),slot_id=None)
    return result


def adapter_entries(race):
    key=race.get('_binding_source');url=race.get('_binding_url')
    if key is not None:
        entry=bindings().get(key,{})
        return [entry] if entry.get('race_id')==race.get('id') and entry.get('url')==url else []
    return [entry for entry in bindings().values() if entry.get('race_id')==race.get('id')]


def reviewed_slot(race,field,selector,*,observed=None):
    """Exact migrated adapter selector; no lookup by a mutable value or length."""
    candidates=[]
    for entry in adapter_entries(race):
        rule=entry.get('fields',{}).get(field+'|'+str(selector))
        if rule and rule.get('observed')==observed:
            slot=slot_by_id(race,rule['id'])
            if slot and catalogue_matches(slot,rule['catalogue'],race):candidates.append(slot)
    ids={s['id'] for s in candidates}
    return candidates[0] if len(ids)==1 else None


def bind_inventory(field,race,*,admitted=False):
    field=deepcopy(field)
    for row in field.get('observed',[]):
        if row.get('catalog_id') is not None or row.get('mapping_changed'):continue
        ids=set()
        reviewed_days = {}
        for slot in race.get('slots',[]):
            binding=slot.get('sourceBinding',{})
            if race.get('_binding_source') is not None and (binding.get('source')!=race['_binding_source'] or binding.get('url')!=race.get('_binding_url')):continue
            if binding.get('code') not in {v['code'] for v in row.get('variants',[])}:continue
            audience_matches = slot.get('audience','adult') == row.get('audience') or (
                admitted and row.get('audience') == 'unknown')
            if (slot['km']==row.get('km') and slot.get('name','')==row.get('name')
                    and slot.get('date',race['dates'][0])==row.get('date') and audience_matches
                    and (not admitted or is_relay_course(slot) == row.get('relay'))):
                ids.add(slot['id'])
        for entry in adapter_entries(race):
            rule=entry.get('inventory',{}).get(row['code'])
            if rule:
                slot = slot_by_id(race, rule['id'])
                if slot and catalogue_matches(slot, rule['catalogue'], race) and all(
                        row.get(key) == value for key, value in rule['observed'].items()):
                    ids.add(slot['id'])
            date_review = entry.get('reviewed_dates', {}).get(row['code'])
            if date_review:
                # Only activate after the authoritative ticket is in the catalogue.
                targets = [slot for slot in race.get('slots', [])
                           if catalogue_matches(slot, date_review['catalogue'], race)]
                expected = date_review['observed']
                day = date_review['catalogue']['date']
                if row.get('date') == day:
                    expected = dict(expected, date=day)
                if len(targets) == 1 and all(row.get(key) == value for key, value in expected.items()):
                    sid = targets[0]['id']
                    reviewed_days[sid] = day
                    ids.add(sid)
        if len(ids) == 1:
            sid = ids.pop()
            row['catalog_id'] = sid
            if sid in reviewed_days:
                row['reviewed_catalogue'] = dict(date=reviewed_days[sid])
    return field


@lru_cache(maxsize=1)
def key_aliases():return json.loads(Path(__file__).with_name('course_key_aliases.json').read_text(encoding='utf-8'))['aliases']


def canonical_key(key,baselines):
    rule=key_aliases().get(key)
    if not rule:return key
    race=next((r for r in baselines.values() if r['id']==rule['race_id']),None)
    slot=slot_by_id(race,rule['id']) if race else None
    return rule['target'] if slot and catalogue_matches(slot,rule['catalogue'],race) else key


def native_slot_id(race,code):
    ids=set()
    for entry in adapter_entries(race):
        for rule in entry.get('inventory',{}).values():
            if code not in {v['code'] for v in rule['observed'].get('variants',[])}:continue
            slot=slot_by_id(race,rule['id'])
            if slot and catalogue_matches(slot,rule['catalogue'],race):ids.add(slot['id'])
    return next(iter(ids)) if len(ids)==1 else None
