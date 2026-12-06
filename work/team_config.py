"""Optional public endpoint. No participant keys or other secrets belong here."""

import json
import re
from urllib.parse import urlsplit


def load_team_config(path):
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict) or set(value) - {'endpoint', 'feedbackUrl'}:
        raise ValueError('team_config.json accepts only public endpoint and feedbackUrl, never keys or salts')
    endpoint = value.get('endpoint', '')
    if endpoint in ('', None):
        return None
    if not isinstance(endpoint, str) or not re.fullmatch(r'https://script\.google\.com/macros/s/[\w-]+/exec', endpoint):
        raise ValueError('Team endpoint must be an HTTPS script.google.com /exec URL without query or fragment')
    result = {'endpoint': endpoint}
    feedback = value.get('feedbackUrl', '')
    if feedback not in ('', None):
        if not isinstance(feedback, str) or len(feedback) > 1000 or re.search(r'[\s<>"\x00-\x1f]', feedback):
            raise ValueError('Feedback link must be a public HTTPS URL')
        try:
            url = urlsplit(feedback)
            url.port  # Validate a supplied port as well as the hostname.
            if url.scheme != 'https' or not url.hostname or url.username or url.password or re.search(r'(?:[?#&])key=', feedback, re.I):
                raise ValueError('Feedback link must be a public HTTPS URL without credentials or participant keys')
        except (ValueError, UnicodeError) as error:
            raise ValueError('Feedback link must be a public HTTPS URL') from error
        result['feedbackUrl'] = feedback
    return result
