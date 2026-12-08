"""Validate inclusive calendar dates attached to published prices."""

from datetime import date
import re
from urllib.parse import urlsplit


def price_day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('priceUntil must be an ISO date YYYY-MM-DD')
    return date.fromisoformat(value)


def validate_price_dates(detail, name, event_end):
    for slot in detail.get('slots', []):
        if 'priceUntil' not in slot:
            continue
        try:
            through = price_day(slot['priceUntil'])
            if 'price' not in slot or through > price_day(event_end):
                raise ValueError('priceUntil requires a price and cannot follow the event')
            if 'priceSource' in slot:
                if not isinstance(slot['priceSource'], str):
                    raise ValueError('priceSource must be a public HTTPS URL')
                source = urlsplit(slot['priceSource'])
                if source.scheme != 'https' or not source.hostname or source.username or source.password:
                    raise ValueError('priceSource must be a public HTTPS URL')
        except (ValueError, TypeError) as error:
            raise ValueError(f'{name}, distance {slot.get("id")}: {error}') from error
