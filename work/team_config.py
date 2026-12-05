"""Optional public endpoint. No participant keys or other secrets belong here."""

import json
import re


def load_team_config(path):
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict) or set(value) - {'endpoint'}:
        raise ValueError('team_config.json accepts only the public endpoint, never keys or salts')
    endpoint = value.get('endpoint', '')
    if endpoint in ('', None):
        return None
    if not isinstance(endpoint, str) or not re.fullmatch(r'https://script\.google\.com/macros/s/[\w-]+/exec', endpoint):
        raise ValueError('Team endpoint must be an HTTPS script.google.com /exec URL without query or fragment')
    return {'endpoint': endpoint}
