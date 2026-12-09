"""Explicitly reviewed platform cards; no inference of new editorial profiles."""
import hashlib
import json
from datetime import datetime, timezone

from pilot.discovery_primary import fingerprint
from pilot.primary_platforms import russiarunning


def inspect(data, profile):
    primary = profile['primary']
    if primary['provider'] != 'russiarunning':
        raise ValueError('Unknown reviewed platform')
    facts = russiarunning(data, primary)
    payload = json.loads(data)
    courses = payload.get('races', [])
    selected = []
    for course in profile['reviewed_courses']:
        matches = [row for row in courses if row.get('code') == course['code']]
        if len(matches) != 1:
            raise ValueError('Reviewed course missing or repeated')
        row = matches[0]
        if (row.get('name') != course['name'] or row.get('distance') != course['reported_km']
                or row.get('disciplineCode') != 'run' or row.get('isVirtualRace') is not False):
            raise ValueError('Reviewed course identity or format changed')
        selected.append(row)
    # Full advertised lineup and the published description/programme are
    # reviewed too: a new or renamed service/online ticket needs a new review.
    proof = dict(facts=facts, courses=[{key: row.get(key) for key in
                 ('code', 'name', 'distance', 'disciplineCode', 'isVirtualRace')} for row in courses],
                 description=hashlib.sha256((payload.get('descriptionHtml') or '').encode()).hexdigest(),
                 programme=hashlib.sha256((payload.get('programHtml') or '').encode()).hexdigest())
    return facts, proof, selected


def observed(data, profile, *, now=None):
    from pilot.registration_status import rr_course, aggregate
    facts, proof, selected = inspect(data, profile)
    if fingerprint(facts) != profile['facts_sha256'] or fingerprint(proof) != profile['review_sha256']:
        raise ValueError('Reviewed platform content changed; editorial review required')
    state = 'unknown'
    if selected:
        now = now or datetime.now(timezone.utc)
        state = aggregate([dict(state=rr_course(row, now)[0]) for row in selected]) or 'unknown'
    return facts, state


def confirm(profile, *, fetch=None):
    from pilot.discovery_primary import request
    from pilot.document_monitor import download
    from urllib.parse import urlsplit
    data = (fetch or request)(profile['url'])
    facts, state = observed(data, profile)
    if state != profile['detail']['state']:
        raise ValueError('Current registration differs from the reviewed addition')
    for document in profile.get('documents', []):
        raw = fetch(document['url']) if fetch else download(document['url'], {urlsplit(document['url']).hostname})[0]
        if hashlib.sha256(raw).hexdigest() != document['sha256']:
            raise ValueError('Reviewed regulation changed; editorial review required')
    return dict(facts=facts, state=state, facts_sha256=profile['facts_sha256'],
                review_sha256=profile['review_sha256'])
