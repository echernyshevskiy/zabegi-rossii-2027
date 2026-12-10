"""Close auxiliary questions only against explicit, current catalogue proof."""

from copy import deepcopy

from pilot.course_matching import catalogue_gaps, validated
from pilot.field_freshness import timestamp
from work.course_data import is_relay_course


def accepted_measurements(changes, reference, records, race, decisions):
    """An approved, merged length is no longer an outstanding inventory change."""
    if set(changes) != {'changed'} or not changes['changed']:
        return False
    before = {r['code']: r for r in reference}
    after = {r['code']: r for r in records}
    if before.keys() != after.keys():
        return False
    controls = ('catalogue_group', 'exclude_from_catalogue')
    if any(any(before[code].get(k) != row.get(k) for k in controls)
           for code, row in after.items()):
        return False
    changed_codes = {c['code'] for c in changes['changed']}
    if any(before[code].get('catalog_id') != row.get('catalog_id')
           and not (before[code].get('catalog_id') is None and code in changed_codes)
           for code, row in after.items()):
        return False
    for change in changes['changed']:
        fields = change['fields']
        if 'km' not in fields or set(fields) - {'km', 'raw_km'}:
            return False
        row = after[change['code']]
        sid = row.get('catalog_id')
        slots = [s for s in race['slots'] if s['id'] == sid]
        decision = decisions.get(f"{race['id']}:km:course-{sid}", {})
        if (type(sid) is not int or len(slots) != 1 or row.get('mapping_changed')
                or row.get('exclude_from_catalogue') or row.get('catalogue_group')
                or row['km'] != slots[0]['km']
                or (row.get('raw_km') is not None and row['raw_km'] != row['km'])
                or decision.get('outcome') != 'approve' or not decision.get('revision')
                or decision.get('value') != row['km']):
            return False
        # Missing raw kilometres represent derived catalogue metadata, as on
        # MyRace. A change from/to explicit source kilometres is still a question.
        if (before[row['code']].get('raw_km') is None) != (row.get('raw_km') is None):
            return False
    return True


def binding_resolution(item, result, race):
    """Absence of a binding warning is insufficient; require a full fresh map."""
    evidence = item.get('observations', [])
    if (len(evidence) != 1 or 'error' in result
            or evidence[0]['source'] != result['source']
            or evidence[0]['url'] != result['url']
            or timestamp(result['checked_at']) < timestamp(item['last_seen'])):
        return None
    fields = [f for f in result.get('fields', []) if f['field'] == 'course_inventory'
              and f['decision'] == 'observed_only']
    if len(fields) != 1 or fields[0].get('scope') != 'running_courses':
        return None
    field = fields[0]
    try:
        records = validated(field['observed'])
    except ValueError:
        return None
    tracked = field.get('tracked_ids', [])
    if (set(tracked) != {s['id'] for s in race['slots']}
            or catalogue_gaps(records, race, 'running_courses', tracked)):
        return None
    proposed = item.get('proposed')
    if not isinstance(proposed, dict) or evidence[0]['value'] != proposed:
        return None
    matches = [r for r in records if r['code'] == proposed.get('platform_code')]
    if len(matches) != 1:
        return None
    row = matches[0]
    sid = row.get('catalog_id')
    slots = [s for s in race['slots'] if s['id'] == sid]
    if (type(sid) is not int or len(slots) != 1 or row.get('mapping_changed')
            or row.get('exclude_from_catalogue') or row.get('catalogue_group')
            or sum(r.get('catalog_id') == sid for r in records) != 1):
        return None
    slot = slots[0]
    if (any(row.get(k) != proposed.get(k) for k in ('date', 'km', 'relay'))
            or ' '.join(row['name'].split()).casefold() != ' '.join(proposed.get('name', '').split()).casefold()
            or row['km'] != slot['km'] or row.get('raw_km') != row['km']
            or row['relay'] != is_relay_course(slot)
            or row.get('date') != slot.get('date', race['dates'][0])):
        return None
    return dict(status='resolved', resolved_by='fresh-course-mapping', resolved_course_id=sid,
                last_seen=result['checked_at'], resolution_evidence=dict(
                    source=result['source'], url=result['url'], checked_at=result['checked_at'],
                    course=deepcopy(row)))
