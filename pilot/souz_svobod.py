"""Read the organizer's active 3 km ticket for Golden Versta."""
import json

from pilot.check_sources import SourceError, inventory_field, unavailable_field
from pilot.commercial import price_fields
from pilot.course_identity import bind_inventory, slot_by_id


def parse(data, baseline, *, event):
    rows = json.loads(data)
    event_id = event['event_id']
    code = f'{event_id}:3km'
    if not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.get('eventId') != event_id for row in rows):
        raise SourceError('Состав билетов относится к другому событию')
    matches = [row for row in rows if row.get('id') == code or row.get('code') == '3km']
    if len(matches) != 1:
        raise SourceError('Билет 3 км не найден однозначно')
    row = matches[0]
    day = row.get('eventDate')
    min_age = row.get('minAge')
    if (row.get('id') != code or row.get('code') != '3km' or row.get('name') != '3 км'
            or row.get('isActive') is not True or day not in baseline['dates']
            or type(min_age) is not int or not 0 <= min_age <= 18 or row.get('maxAge') is not None):
        raise SourceError('Изменились дата, допуск или идентичность билета 3 км')
    record = dict(code=code, name='3 км', km=3, raw_km=3, date=day, relay=False,
                  audience='adult', catalog_id=None, min_age=min_age,
                  variants=[dict(code=code, name='3 км')])
    inventory = bind_inventory(inventory_field([record]), baseline, admitted=True)
    slot = slot_by_id(baseline, inventory['observed'][0].get('catalog_id'))
    if slot:
        inventory['tracked_ids'] = [slot['id']]
    amount = row.get('currentPrice')
    prices = price_fields([(slot, amount, {})], baseline, proof=f'Действующий билет {code}') if (
        slot and type(amount) is int and amount > 0) else [
        unavailable_field('price_rub', 'Нет действующей цены по привязанному билету 3 км')]
    return [inventory, *prices]
