"""Read the exact event embedded by TopList; reject schema drift and mixed pages."""

import json
from math import isfinite
from urllib.parse import urlsplit


def read_event(page, url, event, *, nonrunning_options=()):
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
    cards=page.select('.race-distance-card')
    for index,ref in enumerate(data['distances']):
        raw=value(ref)
        if not isinstance(raw,dict):
            raise ValueError('Malformed TopList course')
        course={key:value(raw[key]) for key in
                ('id','length','distanceDate','isRegistrationOpen','slotNumber','registrationsCount')}
        if (type(course['id']) is not int or type(course['length']) not in (int,float)
                or not isfinite(course['length'])
                or not data['beginDate']<=course['distanceDate']<=data['endDate']):
            raise ValueError('Invalid TopList course identity, distance or date')
        # These explicit sentinel values are how TopList represents an offer
        # that has not been published. Missing or changed keys prove nothing.
        if {'slotPrice', 'slotPriceScenario', 'isArbitrarySlotPrice'} <= raw.keys():
            tariff = value(raw['slotPriceScenario'])
            price = value(raw['slotPrice'])
            arbitrary = value(raw['isArbitrarySlotPrice'])
            course['offer_unpublished'] = (
                type(price) is int and price == -1
                and type(arbitrary) in (int, bool) and arbitrary == 0
                and isinstance(tariff, dict) and {'type', 'scenarios'} <= tariff.keys()
                and value(tariff['type']) is None and value(tariff['scenarios']) == []
                and type(course['isRegistrationOpen']) in (int, bool) and course['isRegistrationOpen'] == 0
                and type(course['slotNumber']) is int and course['slotNumber'] == 0
                and (course['registrationsCount'] is None
                     or type(course['registrationsCount']) is int and course['registrationsCount'] == 0)
            )
        if 'climb' in raw:
            course['climb']=value(raw['climb'])
        reviewed=[rule for rule in nonrunning_options if rule['course_id']==course['id']]
        if reviewed:
            if len(reviewed)!=1:
                raise ValueError('Ambiguous TopList non-running option review')
            rule=reviewed[0]
            node=cards[index].select_one('.race-distance-card__title') if len(cards)==len(data['distances']) else None
            label=' '.join(node.get_text(' ',strip=True).split()) if node else ''
            if (data['id']!=rule['event_id'] or slug!=rule['event_slug'] or course['length']!=0
                    or course['distanceDate']!=rule['date'] or label!=rule['label']
                    or any(value(raw[key])!=rule[key] for key in ('description','slug','climb','isArbitrarySlotPrice'))):
                raise ValueError('Reviewed TopList non-running option changed')
            course.update(nonrunning=True,nonrunning_label=label)
        if not 0<course['length']<=1000 and not course.get('nonrunning'):
            raise ValueError('Invalid TopList course distance')
        courses.append(course)
    if len({c['id'] for c in courses})!=len(courses):
        raise ValueError('Duplicate TopList course identifier')
    data['distances']=courses
    return data
