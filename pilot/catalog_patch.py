"""Apply approved, freshly observed fields to a draft copy of the calendar."""

from datetime import date, datetime
from math import isfinite

from work.course_data import catalog_distances, is_relay_course


PATCHABLE = {'date_range', 'slot_start', 'distances_km', 'km', 'time_limit_min','registration','price_until'}


def valid_day(value):
    try:
        return date.fromisoformat(value).year == 2027
    except (ValueError, TypeError):
        return False


def valid_km(value):
    return type(value) in (float, int) and 0 < value <= 1000 and isfinite(value)


def slot_timestamp(slot, default_date):
    return f"{slot.get('date', default_date)} {slot['time']}" if slot.get('time') else None


def apply_field(item, columns, detail, race):
    field, old, new = (item[key] for key in ('field', 'current', 'proposed'))
    evidence = item['proposal_evidence']
    slots = detail.get('slots', [])
    start, end = race['dates']
    if field == 'price_until':
        from work.price_data import price_day
        if not evidence.get('tariff_verified') or new != evidence.get('valid_through'):
            return False
        matches = [s for s in slots if s.get('id') == evidence.get('slot_id')
                   and s['km'] == evidence.get('slot_km') and s.get('priceUntil') == old
                   and 'price' in s and s['price'] == evidence.get('price_rub')]
        try:
            if len(matches) != 1 or price_day(new) > price_day(end):
                return False
        except (ValueError, TypeError):
            return False
        matches[0].update(priceUntil=new, priceSource=evidence['url'])
        return True
    if old == new:
        return False
    if field == 'date_range':
        shift = (evidence.get('move_single_day_courses') is True and isinstance(old,list) and isinstance(new,list)
                 and len(old) == len(new) == 2 and old[0] == old[1] and new[0] == new[1])
        if shift and any(slot.get('date',start) != old[0] or 'end' in slot
                         or (evidence.get('shift_times') or {}).get(str(slot.get('id'))) != slot.get('time')
                         for slot in slots):
            return False
        if (old != race['dates'] or not isinstance(new, list) or len(new) != 2
                or not all(valid_day(day) for day in new) or new[0] > new[1]
                or not all(new[0] <= (new[0] if shift else slot.get('date', start))
                           <= (new[1] if shift else slot.get('end', slot.get('date', start))) <= new[1]
                           for slot in slots if 'date' in slot or 'end' in slot)
                or detail.get('deadline', new[1]) > new[1]
                or detail.get('opensOn', new[0]) > new[0]
                or detail.get('opensMonth', new[0][:7]) > new[0][:7]):
            return False
        columns[1], columns[2] = new[0][5:], new[1][5:] if new[1] != new[0] else ''
        if shift:
            for slot in slots:
                if 'date' in slot:
                    slot['date'] = new[0]
        return True
    if field == 'registration':
        if (new not in ('open', 'closed', 'soldout', 'planned') or detail.get('state') != old
                or (new == 'open' and not detail.get('regUrl'))):
            return False
        detail['state'] = new
        detail['registrationCheck'] = {'on': evidence['checked_at'][:10], 'state': new, 'url': evidence['url']}
        return True
    if field == 'distances_km':
        if (old != catalog_distances(columns[11], slots) or not isinstance(new, list) or not new
                or not all(valid_km(km) for km in new) or len(new) != len(set(new))):
            return False
        adult = {slot['km'] for slot in slots if slot.get('audience') != 'kids'}
        # A changed list does not identify which permanent course was replaced.
        # Keep these proposals for editorial review; never drop IDs or invent them.
        if any('id' in slot for slot in slots) and set(new) != adult:
            return False
        children_only = {slot['km'] for slot in slots} - adult
        if children_only.intersection(new):
            return False
        if slots:
            detail['slots'] = [slot for slot in slots if slot.get('audience') == 'kids' or slot['km'] in new]
        columns[11] = ','.join(f'{value:g}' for value in sorted(set(new) - adult))
        detail.pop('distanceRangeKm', None)
        return True
    if field == 'km':
        matches = [slot for slot in slots
                   if slot['km'] == old and (slot.get('id')==evidence['slot_id'] if evidence.get('slot_id') is not None
                                            else slot.get('name', '').startswith(item['subject']))]
        if (len(matches) != 1 or not valid_km(new)
                or new in {float(km) for km in columns[11].split(',') if km}):
            return False
        target=matches[0]
        from pilot.document_courses import km_name_change
        try:name_change=km_name_change(race.get('id'),target,new)
        except (ValueError,KeyError,TypeError):return False
        if evidence.get('name_change')!=name_change:return False
        target_name=name_change['new'] if name_change else target.get('name','')
        if any(s is not target and s['km']==new and s.get('date',start)==target.get('date',start)
               and s.get('name','')==target_name and s.get('audience','adult')==target.get('audience','adult') for s in slots):return False
        matches[0]['km'] = new
        if name_change:matches[0]['name']=name_change['new']
        return True
    if field=='time_limit_min':
        matches=[s for s in slots if evidence.get('slot_id') is not None and s.get('id')==evidence['slot_id']
                 and s.get('limit')==old and s['km']==evidence.get('slot_km')]
        if len(matches)!=1 or type(new) is not int or not 0<new<=43200:return False
        matches[0]['limit']=new
        return True
    if field == 'slot_start' and isinstance(new, str):
        km = evidence['slot_km']
        relay = evidence.get('slot_relay')
        matches = [slot for slot in slots if slot_timestamp(slot, start) == old and km == slot['km']
                   and (evidence.get('slot_id') is None or slot.get('id')==evidence['slot_id'])
                   and (relay is None or is_relay_course(slot) == relay)]
        try:
            change = datetime.strptime(new, '%Y-%m-%d %H:%M')
        except ValueError:
            return False
        day = change.date().isoformat()
        if len(matches) != 1 or not start <= day <= matches[0].get('end', end) <= end:
            return False
        matches[0].update(date=day, time=change.strftime('%H:%M'))
        return True
    return False


def propose_approved(state, fresh, baselines, races_text, details):
    rows = races_text.splitlines()
    by_id = {int(row.split('|', 1)[0]): index for index, row in enumerate(rows)
             if row and not row.startswith('#')}
    names = {race['id']: name for name, race in baselines.items()}
    proposed, blocked = [], []
    occupied = {}
    for key in sorted(fresh):
        item = state['entries'][key]
        if item['status'] != 'approved':
            continue
        race_id = item['race_id']
        if item['category'] != 'change' or not item['proposal_evidence'] or item['field'] not in PATCHABLE:
            blocked.append(key)
            continue
        name = names[race_id]
        field = item['field']
        field_group = 'course' if field in ('km', 'distances_km') else 'schedule' if field in ('date_range', 'slot_start') else field
        current_groups = occupied.setdefault(race_id, set())
        per_slot=field in ('slot_start','time_limit_min','price_until') or (field=='km' and item['proposal_evidence'].get('slot_id') is not None)
        if ((field_group in current_groups and not per_slot)
                or (field=='km' and 'distances_km' in current_groups)
                or (field == 'slot_start' and 'date_range' in current_groups)):
            blocked.append(key)
            continue
        columns = rows[by_id[race_id]].split('|')
        detail = details.get(name, {})
        if not apply_field(item, columns, detail, baselines[name]):
            blocked.append(key)
            continue
        current_groups.update((field_group, field))
        rows[by_id[race_id]] = '|'.join(columns)
        if detail:
            details[name] = detail
        evidence = item['proposal_evidence']
        proposed.append({
            'id': key, 'race': name, 'field': item['field'], 'subject': item['subject'],
            'old': item['current'], 'new': item['proposed'], 'url': evidence['url'],
        })
    return '\n'.join(rows) + '\n', proposed, blocked
