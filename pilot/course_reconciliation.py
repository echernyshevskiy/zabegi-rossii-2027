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
    if any(before[code].get('catalog_id') != row.get('catalog_id')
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


def accepted_additions(changes, records, race, url):
    """Codes of added source courses which the calendar already holds, exactly bound."""
    current = {r['code']: r for r in records}
    accepted = set()
    for change in changes.get('added', []):
        row = current.get(change['code'], {})
        slots = [s for s in race['slots'] if s['id'] == row.get('catalog_id')]
        if (len(slots) != 1 or row.get('mapping_changed') or row.get('exclude_from_catalogue')
                or row.get('catalogue_group')
                or sum(r.get('catalog_id') == row['catalog_id'] for r in records) != 1):
            continue
        slot = slots[0]
        binding = slot.get('sourceBinding', {})
        if (binding.get('url') == url and binding.get('code') in {v['code'] for v in row['variants']}
                and row.get('km') == slot['km'] and row.get('name') == slot.get('name', '')
                and row.get('date') == slot.get('date', race['dates'][0])
                and row['relay'] == is_relay_course(slot)
                and row['audience'] in ('unknown', slot.get('audience', 'adult'))):
            accepted.add(row['code'])
    return accepted


def admitted_course_id(proposed, records, result, race):
    race_id = race['id']
    if result['source'] != f'russiarunning-commerce-{race_id}':
        return None
    code = proposed.get('platform_code')
    observed = [(row, variant) for row in records for variant in row['variants']
                if variant['code'] == code]
    if len(observed) != 1:
        return None
    row, variant = observed[0]
    # Admission stores new-race-N, a course added by hand stores this source.
    expected = [dict(source=source, url=result['url'], code=code)
                for source in (f'new-race-{race_id}', result['source'])]
    slots = [s for s in race['slots'] if s.get('sourceBinding') in expected]
    if len(slots) != 1 or row.get('mapping_changed') or row.get('exclude_from_catalogue'):
        return None
    slot = slots[0]
    if (row.get('catalogue_group') or row.get('catalog_id') not in (None, slot['id'])
            or slot['id'] not in proposed.get('candidate_ids', [])
            or row.get('raw_km') != slot['km'] or row['km'] != slot['km']
            or row['relay'] != is_relay_course(slot)
            or row.get('date') != slot.get('date', race['dates'][0])
            or row['audience'] not in ('unknown', slot.get('audience', 'adult'))
            or any(row.get(k) != proposed.get(k) for k in ('date', 'km', 'relay'))
            or ' '.join(variant['name'].split()) != ' '.join(proposed.get('name', '').split())
            or ' '.join(variant['name'].split()) != ' '.join(slot['name'].split())):
        return None
    return slot['id'], row


def reviewed_course_id(proposed, records, race):
    from pilot.check_sources import COURSE_REVIEWS
    from pilot.course_identity import slot_by_id

    code = proposed.get('platform_code')
    observed = [(row, variant) for row in records for variant in row['variants']
                if variant['code'] == code]
    if len(observed) != 1:
        return None
    row, variant = observed[0]
    rule = COURSE_REVIEWS.get(str(race['id']), {}).get(row['code'])
    if not rule or row.get('mapping_changed') or row.get('exclude_from_catalogue') or row.get('catalogue_group'):
        return None
    sid = rule['set'].get('catalog_id')
    slot = slot_by_id(race, sid)
    if (not slot or row.get('catalog_id') != sid or row.get('review_url') != rule['url']
            or row.get('reviewed_original') != rule['expected']
            or row.get('reviewed_conditions', {}) != rule.get('conditions', {})
            or row.get('raw_km') != proposed.get('km') or row['km'] != slot['km']
            or row['relay'] != is_relay_course(slot) or row['relay'] != proposed.get('relay')
            or row['audience'] not in ('unknown', slot.get('audience', 'adult'))
            or row.get('date') != slot.get('date', race['dates'][0]) or row.get('date') != proposed.get('date')
            or ' '.join(variant['name'].split()) != ' '.join(proposed.get('name', '').split())):
        return None
    return sid, row


def reviewed_exclusion(proposed, records, race):
    from pilot.check_sources import COURSE_REVIEWS

    code = proposed.get('platform_code')
    matches = [row for row in records if any(v['code'] == code for v in row['variants'])]
    if len(matches) != 1:
        return None
    row = matches[0]
    rule = COURSE_REVIEWS.get(str(race['id']), {}).get(row['code'], {})
    conditions = rule.get('conditions', {})
    disabled = conditions.get('registration_disabled', {})
    if (not row.get('exclude_from_catalogue') or row.get('mapping_changed') or row.get('catalog_id') is not None
            or rule.get('set') != {'exclude_from_catalogue': True} or disabled.get(code) is not True
            or not conditions.get('regulation_code') or not conditions.get('programme_sha256')
            or row.get('review_url') != rule.get('url') or row.get('reviewed_original') != rule['expected']
            or row.get('reviewed_conditions') != conditions or any(row.get(k) != v for k, v in conditions.items())
            or row.get('raw_km') != proposed.get('km') or any(row.get(k) != proposed.get(k) for k in ('date', 'relay'))
            or not any(v['code'] == code and v['name'].strip() == proposed.get('name') for v in row['variants'])):
        return None
    return row


def binding_resolution(item, result, race, *, explicit_only=False):
    """Require current native proof of a course mapping or reviewed exclusion."""
    evidence = item.get('observations', [])
    if (len(evidence) != 1 or 'error' in result
            or evidence[0]['source'] != result['source']
            or evidence[0]['url'] != result['url']
            or timestamp(result['checked_at']) < timestamp(evidence[0].get('checked_at', item['last_seen']))):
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
    proposed = item.get('proposed')
    if (set(tracked) != {s['id'] for s in race['slots']}
            or not isinstance(proposed, dict) or evidence[0]['value'] != proposed):
        return None
    admitted = admitted_course_id(proposed, records, result, race)
    confirmed = admitted or reviewed_course_id(proposed, records, race)
    if confirmed:
        sid, row = confirmed
        return dict(status='resolved', resolved_by='admitted-course-code' if admitted else 'reviewed-course-code',
                    resolved_course_id=sid,
                    last_seen=result['checked_at'], resolution_evidence=dict(
                        source=result['source'], url=result['url'], checked_at=result['checked_at'],
                        course=deepcopy(row)))
    excluded = reviewed_exclusion(proposed, records, race) if not result.get('reused') else None
    if excluded:
        return dict(status='resolved', resolved_by='reviewed-registration-option', resolved_course_id=None,
                    last_seen=result['checked_at'], resolution_evidence=dict(
                        source=result['source'], url=result['url'], checked_at=result['checked_at'],
                        course=deepcopy(excluded)))
    if explicit_only or catalogue_gaps(records, race, 'running_courses', tracked):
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
