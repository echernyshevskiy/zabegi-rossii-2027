import re


RELAY_NAME = re.compile(r'\b(?:эстафет\w*|экиден\w*|relay)\b', re.I)


def is_relay_course(slot):
    return slot.get('disciplineCode') == 'run-relay' or bool(RELAY_NAME.search(slot.get('name') or ''))


def catalog_distances(raw_distances, slots):
    """Combine distances without details and detailed non-child courses."""
    plain = {float(km) for km in raw_distances.split(',') if km}
    detailed = {slot['km'] for slot in slots}
    if repeated := plain & detailed:
        raise ValueError(f'Distances in both races.txt and race_details.json: {sorted(repeated)}')
    return sorted(plain | {slot['km'] for slot in slots if slot.get('audience') != 'kids'})
