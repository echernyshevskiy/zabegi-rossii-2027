"""Read the exact event embedded by TopList; reject schema drift and mixed pages."""

import json
from math import isfinite
from urllib.parse import urlsplit


def read_event(page, url, event):
    node=page.select_one('script#__NUXT_DATA__[type="application/json"]')
    if node is None:
        return None
    pool=json.loads(node.string or '')
    if not isinstance(pool,list) or len(pool)>100000:
        raise ValueError('Unsupported TopList hydration table')
    def value(ref):
        if type(ref) is not int or not 0 <= ref < len(pool):
            raise ValueError('Invalid TopList hydration reference')
        return pool[ref]
    slug=urlsplit(url).path.rstrip('/').rsplit('/',1)[-1]
    candidates=[row for row in pool if isinstance(row,dict) and 'distances' in row
                and 'slug' in row and value(row['slug'])==slug]
    if len(candidates)!=1:
        raise ValueError('TopList embedded event identity is ambiguous')
    data={key:value(candidates[0][key]) for key in
          ('id','name','slug','beginDate','endDate','isRegistrationOpen','distances')}
    if (data['name']!=event['name'] or data['beginDate']!=event['startDate'][:10]
            or data['endDate']!=event['endDate'][:10] or type(data['id']) is not int):
        raise ValueError('TopList structured event differs from displayed event')
    if not isinstance(data['distances'],list) or not data['distances']:
        raise ValueError('TopList embedded courses are empty')
    courses=[]
    for ref in data['distances']:
        raw=value(ref)
        if not isinstance(raw,dict):
            raise ValueError('Malformed TopList course')
        course={key:value(raw[key]) for key in
                ('id','length','distanceDate','isRegistrationOpen','slotNumber','registrationsCount')}
        if (type(course['id']) is not int or type(course['length']) not in (int,float)
                or not isfinite(course['length']) or not 0<course['length']<=1000
                or not data['beginDate']<=course['distanceDate']<=data['endDate']):
            raise ValueError('Invalid TopList course identity, distance or date')
        courses.append(course)
    if len({c['id'] for c in courses})!=len(courses):
        raise ValueError('Duplicate TopList course identifier')
    data['distances']=courses
    return data
