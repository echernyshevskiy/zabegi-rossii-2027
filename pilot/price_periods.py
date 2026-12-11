"""Connect verified tariff periods to prices without extending an old price."""

from datetime import date
from work.price_data import price_day


def active_period(field, today):
    try:
        end = price_day(field['valid_through'])
        start = price_day(field['valid_from']) if field.get('valid_from') else None
        return (start is None or start <= today) and today <= end
    except (KeyError, ValueError, TypeError):
        return False


def price_deadline_fields(fields, baseline, today):
    from pilot.check_sources import make_field
    result = list(fields)
    for field in fields:
        if (field['field'] != 'price_rub' or field['decision'] == 'review'
                or not active_period(field, today)):
            continue
        slots = [s for s in baseline.get('slots', []) if s['km'] == field.get('slot_km')
                 and type(field.get('slot_id')) is int and s['id'] == field['slot_id']]
        if len(slots) != 1:
            continue
        slot = slots[0]
        field.update(slot_id=slot['id'], tariff_verified=True)
        # A later tariff cannot extend the validity of a different old price.
        if slot.get('price') != field['observed']:
            continue
        result.append(dict(make_field('price_until', field['valid_through'], slot.get('priceUntil'),
            field['evidence'], field['subject']), slot_id=slot['id'], slot_km=slot['km'],
            price_rub=field['observed'], valid_from=field.get('valid_from'),
            valid_through=field['valid_through'], tariff_verified=True))
    return result


def tariff_price_fields(fields, baseline, today):
    from pilot.check_sources import make_field, price_change_needs_review
    result = list(fields)
    for field in fields:
        if field['field'] != 'tariff_rub' or not active_period(field, today):
            continue
        slots = [s for s in baseline.get('slots', []) if s['km'] == field['slot_km']
                 and type(field.get('slot_id')) is int and s['id'] == field['slot_id']]
        if len(slots) != 1:
            continue
        slot = slots[0]
        result.append(dict(make_field('price_rub', field['observed'], slot.get('price'),
            field['evidence'], field['subject'], review=price_change_needs_review(slot.get('price'), field['observed'])),
            slot_id=slot['id'], slot_km=slot['km'], valid_from=field.get('valid_from'),
            valid_through=field['valid_through'], tariff_verified=True))
    return price_deadline_fields(result, baseline, today)
