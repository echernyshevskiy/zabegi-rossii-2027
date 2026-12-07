"""Match source courses without fuzzy length rounding or catalogue ID reassignment."""

from copy import deepcopy
from math import isfinite
from work.course_data import is_relay_course

IDENTITY=('name','km','raw_km','date','relay','audience','mapping_changed')


def validated(records):
    if not isinstance(records,list) or not records or len(records)>1000:
        raise ValueError('Empty or oversized course inventory')
    for row in records:
        if (not isinstance(row,dict) or not isinstance(row.get('code'),str) or not row['code']
                or not isinstance(row.get('name'),str) or not row['name']
                or (row.get('km') is not None and (type(row['km']) not in (int,float)
                    or not isfinite(row['km']) or not 0<row['km']<=1000))
                or type(row.get('relay')) is not bool
                or row.get('audience') not in ('adult','kids','unknown')
                or not isinstance(row.get('variants'),list) or not row['variants']):
            raise ValueError('Malformed course inventory entry')
        for variant in row['variants']:
            if not isinstance(variant,dict) or not isinstance(variant.get('code'),str) or not variant['code'] or not isinstance(variant.get('name'),str):
                raise ValueError('Malformed course purchase variant')
    if len({r['code'] for r in records})!=len(records):
        raise ValueError('Duplicate course identity')
    return sorted(deepcopy(records),key=lambda row:row['code'])


def compare(before,after):
    old={r['code']:r for r in before};new={r['code']:r for r in after}
    pairs=[];used=set()
    for code,row in old.items():
        variants={v['code'] for v in row['variants']}
        candidates=[other for other in new.values() if other['code'] not in used and
                    (other['code']==code or variants.intersection(v['code'] for v in other['variants']))]
        exact=[r for r in candidates if r['code']==code]
        if len(exact or candidates)==1:
            match=(exact or candidates)[0];pairs.append((row,match));used.add(match['code'])
    result={}
    added=[r for r in after if r['code'] not in used]
    removed=[r for r in before if r['code'] not in {a['code'] for a,b in pairs}]
    changed=[]
    for a,b in pairs:
        fields={k:{'before':a.get(k),'after':b.get(k)} for k in IDENTITY if
                (' '.join(a[k].split()).casefold()!= ' '.join(b[k].split()).casefold() if k=='name' else a.get(k)!=b.get(k))}
        av={v['code']:v['name'] for v in a['variants']};bv={v['code']:v['name'] for v in b['variants']}
        if {k:' '.join(v.split()).casefold() for k,v in av.items()}!={k:' '.join(v.split()).casefold() for k,v in bv.items()}:
            fields['purchase_variants']={'before':av,'after':bv}
        if fields:
            changed.append({'code':b['code'],'name':b['name'],'fields':fields})
    for key,value in [('added',added),('removed',removed),('changed',changed)]:
        if value:result[key]=value
    return result


def catalogue_gaps(records,race,scope,tracked):
    slots=race['slots'];used=set();unmapped=[];changed=[]
    for row in sorted(records,key=lambda r:(r.get('catalog_id') is None,r['audience']=='unknown',r['code'])):
        candidates=[s for s in slots if s['id'] not in used and (
            s['id']==row.get('catalog_id') if row.get('catalog_id') is not None else
            s['km']==row.get('km') and is_relay_course(s)==row['relay']
            and (row['audience']=='unknown' or s.get('audience','adult')==row['audience'])
            and (not s.get('date') or not row.get('date') or s['date']==row['date']))]
        if len(candidates)!=1:
            unmapped.append(row)
            continue
        slot=candidates[0];used.add(slot['id'])
        if row.get('mapping_changed') or (row.get('catalog_id') is not None and row.get('km') is not None and row['km']!=slot['km']):
            changed.append(dict(code=row['code'],catalog_id=slot['id'],catalog_km=slot['km'],source_km=row['km'],name=row['name']))
    result={}
    if scope=='running_courses' and unmapped:
        result['unlisted_courses']=unmapped
    missing=[dict(id=s['id'],km=s['km'],name=s.get('name',''),audience=s.get('audience','adult'))
             for s in slots if s['id'] in tracked and s['id'] not in used]
    if missing:result['not_found_in_source']=missing
    if changed:result['identity_or_length_changed']=changed
    return result


