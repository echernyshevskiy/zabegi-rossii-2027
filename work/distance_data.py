"""Permanent course IDs and a catalogue independent of map/UI rendering."""

import json
import math
import subprocess

MAX_ID = 2**53 - 1


def valid_id(value):
    return type(value) is int and 0 < value <= MAX_ID


def legacy_key(value):
    if (not isinstance(value, list) or len(value) != 2
            or type(value[0]) not in (int, float) or not math.isfinite(value[0]) or value[0] <= 0
            or not isinstance(value[1], str)):
        raise ValueError(f'Invalid legacy distance key: {value!r}')
    return (value[0], value[1])


def validate_distances(records, registry, previous=None):
    if registry.get('version') != 1 or not isinstance(registry.get('races'), dict):
        raise ValueError('Invalid distance ID registry')
    registered = registry['races']
    if set(registered) != {str(r['id']) for r in records}:
        raise ValueError('Distance registry must contain every race exactly once')
    for race in records:
        race_id = str(race['id'])
        known = registered[race_id]
        if not isinstance(known, list) or not all(valid_id(n) for n in known) or len(known) != len(set(known)):
            raise ValueError(f'{race_id}: invalid or duplicate registered distance IDs')
        detail = race.get('detail', {})
        active = detail.get('slots', [])
        retired = detail.get('retiredSlots', [])
        ids, aliases = set(), {}
        for slot in [*active, *retired]:
            number = slot.get('id')
            if not valid_id(number) or number in ids:
                raise ValueError(f'{race_id}: missing, invalid or duplicate distance ID: {number!r}')
            ids.add(number)
            keys = slot.get('legacyKeys')
            if not isinstance(keys, list) or not keys:
                raise ValueError(f'{race_id}/{number}: retain legacyKeys for old browser marks')
            for key in keys:
                alias = legacy_key(key)
                if alias in aliases and aliases[alias] != number:
                    raise ValueError(f'{race_id}: ambiguous legacy distance key {key!r}')
                aliases[alias] = number
        active_ids = {s['id'] for s in active}
        for slot in retired:
            if ('replacedBy' not in slot or (slot['replacedBy'] is not None and slot['replacedBy'] not in active_ids)
                    or not isinstance(slot.get('reason'), str) or not slot['reason'].strip()):
                raise ValueError(f'{race_id}/{slot["id"]}: retirement needs replacedBy (active ID or null) and reason')
        if ids != set(known):
            raise ValueError(f'{race_id}: a registered distance disappeared without retiredSlots, or a new ID is not registered')
    if previous is not None:
        if previous.get('version') != 1 or not isinstance(previous.get('races'), dict):
            raise ValueError('Invalid previous distance ID registry')
        for race_id, old in previous['races'].items():
            if not set(old) <= set(registered.get(race_id, [])):
                raise ValueError(f'{race_id}: IDs from the previous published registry cannot be deleted or reused')


def previous_registry(work, ref=None):
    """Push builds pass the previous published commit; local builds prefer origin/main."""
    if ref and len(ref) == 40 and set(ref) == {'0'}:
        return None  # First push of a repository.
    candidates = [ref] if ref else ['origin/main', 'HEAD']
    for candidate in candidates:
        try:
            result = subprocess.run(['git', 'rev-parse', '--verify', '--end-of-options', f'{candidate}^{{commit}}'],
                                    cwd=work, text=True, capture_output=True)
        except OSError as error:
            if ref:
                raise ValueError(f'Cannot verify previous publication ref: {ref}') from error
            return None
        if result.returncode:
            if ref:
                raise ValueError(f'Previous publication ref is unavailable: {ref}')
            continue
        commit = result.stdout.strip()
        listed = subprocess.check_output(['git', 'ls-tree', '--name-only', commit, '--', 'work/distance_ids.json'],
                                         cwd=work.parent, text=True).strip()
        if not listed:
            return None  # Stage 1 and earlier did not publish permanent course IDs.
        content = subprocess.check_output(['git', 'show', f'{commit}:work/distance_ids.json'], cwd=work.parent)
        return json.loads(content)
    if ref:
        raise ValueError(f'Previous publication ref is unavailable: {ref}')
    return None  # Source archive: the checked-in registry still detects unmarked deletions.


def race_catalog(records):
    def distance_name(slot):
        return slot.get('label') or slot.get('name') or f'{slot["km"]:g}'.replace('.', ',') + ' км'
    return {'version': 1, 'races': [
        {'id': r['id'], 'name': r['name'], 'distances': [
            {'id': s['id'], 'name': distance_name(s)} for s in r.get('detail', {}).get('slots', [])
        ]} for r in records
    ]}
