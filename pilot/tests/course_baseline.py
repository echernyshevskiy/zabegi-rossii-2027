"""The catalogue state before the eighteen approved course facts in PR #16."""

from copy import deepcopy

# Race ID -> slot ID -> fields introduced by PR #16. Values guard against
# silently hiding a later, different edit in a test baseline.
APPROVED_FACTS = {
    26: {1: {"limit": 30}, 2: {"limit": 45}, 3: {"limit": 90}, 4: {"limit": 180}},
    49: {1: {"limit": 30}, 2: {"limit": 45}, 3: {"limit": 90}, 4: {"limit": 180}},
    65: {4: {"limit": 480}},
    67: {
        1: {"date": "2027-02-27", "time": "12:00"},
        2: {"date": "2027-02-27", "time": "11:45"},
        3: {"date": "2027-02-27", "time": "11:15"},
    },
    86: {
        1: {"date": "2027-01-23", "time": "20:00", "limit": 40},
        2: {"date": "2027-01-24", "time": "11:30", "limit": 120},
        3: {"date": "2027-01-24", "time": "11:00", "limit": 270},
    },
}


def before_approved_facts(baselines):
    """Return a stable pre-PR baseline for tests of discovery and validation."""
    previous = deepcopy(baselines)
    by_id = {race["id"]: race for race in previous.values()}
    for race_id, slots in APPROVED_FACTS.items():
        actual_slots = {slot["id"]: slot for slot in by_id[race_id]["slots"]}
        for slot_id, fields in slots.items():
            slot = actual_slots[slot_id]
            for field, approved_value in fields.items():
                if field in slot:
                    if slot[field] != approved_value:
                        raise AssertionError(
                            f"Unexpected {field} on race {race_id}, slot {slot_id}: {slot[field]!r}"
                        )
                    del slot[field]
    return previous
