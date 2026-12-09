"""Conservative grouping of new calendar leads, retaining their native queue IDs."""

from copy import deepcopy
import re


PREFIX = re.compile(r'^(?:(?:пробег|забег|трейловый|трейл|горный|ультрамарафон|фестиваль|трейлраннинга)\s+)+')
GENERIC = {'забег', 'пробег', 'марафон', 'полумарафон', 'трейл', 'бег', 'trail', 'ultra', 'race', 'run', 'marathon'}


def title_key(value):
    from pilot.check_sources import race_name_key
    value = PREFIX.sub('', race_name_key(value))
    return value.strip()


def place_key(value):
    from pilot.check_sources import location_key
    # Only explicit city/region components; no fuzzy geocoding or stemming.
    head, *explicit_regions = value.split('·')
    parts = [location_key(p) for p in head.split(',')]
    parts = [re.sub(r'^(?:г|город|пос|поселок|д|деревня|пгт) ', '', p) for p in parts if p]
    regions = [p for p in parts if re.search(r'область|\bкрай\b|республика|ская$', p)]
    cities = [p for p in parts if p not in regions]
    region = tuple(sorted({re.sub(r'\b(?:область|край|республика)\b', '', p).strip()
                           for p in regions + [location_key(p) for p in explicit_regions]}))
    return (cities[0] if cities else '', region, tuple(cities[1:]))


def compatible(left, right):
    """Exact distinctive name + date + explicit place, with no conflicting detail."""
    a, b = left['discovery_members'][0], right['discovery_members'][0]
    title = title_key(a['name'])
    if (a['date'] != b['date'] or title != title_key(b['name'])
            or a['source'] == b['source'] or len(set(title.split()) - GENERIC) < 2):
        return False
    city_a, region_a, detail_a = place_key(a['place'])
    city_b, region_b, detail_b = place_key(b['place'])
    if not city_a or city_a in ('локация уточняется', 'место уточняется', 'вся россия'):
        return False
    return (city_a == city_b and (not region_a or not region_b or region_a == region_b)
            and (not detail_a or not detail_b or detail_a == detail_b))


def consolidate(rows, previous=None, decisions=None):
    """Merge only complete compatible components; ambiguous bridges stay separate.

    Existing decisions are never migrated to another ID. Native IDs are retained
    as members, enabling stable lookup when a source disappears or reorders cards.
    """
    previous, decisions = previous or {}, decisions or {}
    rows = [(key, deepcopy(item)) for key, item in rows]
    protected_owners = {}
    for key, old in previous.items():
        if key in decisions or old.get('status') in ('approved', 'dismissed'):
            for member in old.get('discovery_members', []):
                protected_owners[member['id']] = key
    eligible, rest, protected_rows = {}, [], {}
    for key, item in rows:
        owner = protected_owners.get(key)
        if owner:
            if owner not in protected_rows:
                protected_rows[owner] = item
                item['discovery_members'] = deepcopy(previous[owner]['discovery_members'])
            else:
                protected_rows[owner]['observations'].extend(item['observations'])
            continue
        old = previous.get(key, {})
        protected = key in decisions or old.get('status') in ('approved', 'dismissed')
        if (item['category'] != 'new' or item.get('race_id') is not None
                or not item.get('discovery_members') or protected):
            rest.append((key, item))
        elif key in eligible:
            # A native URL used for different events is not evidence of identity.
            # Leave this case to classified_discoveries' collision separation.
            raise ValueError('Discovery grouping received a repeated native ID')
        else:
            eligible[key] = item
    rest.extend(protected_rows.items())
    keys = sorted(eligible)
    edges = {key: set() for key in keys}
    for i, key in enumerate(keys):
        for other in keys[i + 1:]:
            if compatible(eligible[key], eligible[other]):
                edges[key].add(other)
                edges[other].add(key)
    components, seen = [], set()
    for key in keys:
        if key in seen:
            continue
        component, todo = set(), [key]
        while todo:
            current = todo.pop()
            if current not in component:
                component.add(current)
                todo.extend(edges[current] - component)
        seen.update(component)
        if all(component - {member} <= edges[member] for member in component):
            components.append(sorted(component))
        else:
            components.extend([member] for member in sorted(component))

    # Previously grouped native IDs point to the original canonical ID. Prefer a
    # component containing that canonical ID if formerly matching sources split.
    owners = {}
    for key, old in previous.items():
        if old.get('duplicate_of') or old.get('category') != 'new':
            continue
        for member in old.get('discovery_members', []):
            owners[member['id']] = key
    components.sort(key=lambda group: (not any(owners.get(k, k) == k and k in previous for k in group), group))
    used = {key for key, _ in rest}
    for component in components:
        candidates = set(component)
        anchors = set()
        for old_key, old in previous.items():
            if (old_key in used or old.get('category') != 'new' or old.get('duplicate_of')
                    or old_key in decisions or old.get('status') in ('approved', 'dismissed')
                    or (old_key in eligible and old_key not in component)):
                continue
            if all(any(compatible(eligible[native], {'discovery_members': [member]})
                       for member in old.get('discovery_members', [])) for native in component):
                anchors.add(old_key)
        # An absent source can anchor identity without becoming fresh evidence.
        # Multiple plausible old records are an ambiguity, not a tie to break.
        if len(anchors) == 1:
            candidates.update(anchors)
        for native in component:
            owner = owners.get(native)
            if owner and owner not in used and (owner in component or owner not in eligible):
                old = previous[owner]
                # Never carry decisions or a previous date into a different lead.
                if (owner not in decisions and old.get('status') not in ('approved', 'dismissed')
                        and old.get('start') == eligible[native]['start']):
                    candidates.add(owner)
        candidates -= used
        canonical = min(candidates, key=lambda k: (
            0 if k in previous and not previous[k].get('duplicate_of') else 1,
            previous.get(k, {}).get('first_seen', '9999'), k))
        used.add(canonical)
        # Prefer canonical's current label; source ordering must not rename it.
        first = canonical if canonical in eligible and canonical in component else component[0]
        item = deepcopy(eligible[first])
        observations = [o for k in component for o in eligible[k]['observations']]
        item['observations'] = sorted(observations, key=lambda o: (o['source'], o['url'], o['value']))
        members = {m['id']: m for k in component for m in eligible[k]['discovery_members']}
        for member in previous.get(canonical, {}).get('discovery_members', []):
            # Keep historical aliases across an outage, but not an alias that
            # currently belongs to another (changed-date/location) component.
            if member['id'] not in eligible or member['id'] in component:
                members.setdefault(member['id'], member)
        item['discovery_members'] = [members[k] for k in sorted(members)]
        rest.append((canonical, item))
    return sorted(rest, key=lambda pair: pair[0])
