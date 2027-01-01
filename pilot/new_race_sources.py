"""Keep automatically admitted cards under the same live field checks."""
from functools import partial
from pathlib import Path
import json


def reviewed_russiarunning_rows(data, route, baseline):
    from pilot.check_sources import COURSE_REVIEWS, rr_inventory, rr_review_context, russiarunning_slots
    from pilot.course_identity import slot_by_id
    from pilot.course_matching import apply_reviews

    rules = {code: rule for code, rule in COURSE_REVIEWS.get(str(baseline['id']), {}).items()
             if rule.get('apply_to_native') is True}
    if route['provider'] != 'russiarunning' or not rules:
        return {}
    payload = json.loads(data)
    slots = russiarunning_slots(payload, baseline['dates'])
    records = rr_inventory(slots, baseline, None, context=rr_review_context(payload))['observed']
    reviewed = {}
    for row in apply_reviews(records, rules):
        if not row.get('reviewed_conditions') or row.get('mapping_changed'):
            continue
        slot = slot_by_id(baseline, row.get('catalog_id'))
        binding = dict(source=f"new-race-{baseline['id']}", url=route['url'], code=row['code'])
        if (slot and slot.get('sourceBinding') == binding and slot.get('name') == row['name']
                and slot['km'] in (row['km'], row['raw_km']) and slot.get('date', baseline['dates'][0]) == row['date']):
            reviewed[row['code']] = row
    return reviewed


def comparison_lengths(data, route, baseline, card, reviewed):
    from pilot.scope_policy import composition, composition_slots
    from work.course_data import is_relay_course

    rows = [dict(slot, relay=is_relay_course(slot)) for slot in card['slots']]
    observed = {reviewed.get(s['code'], s)['km'] for s in composition(rows)}
    known_slots = composition_slots(baseline.get('slots', []))
    detailed = {s['km'] for s in baseline.get('slots', [])}
    known = {s['km'] for s in known_slots} | (set(baseline['distances']) - detailed)
    if route['provider'] == 'russiarunning':
        from pilot.check_sources import normalize, russiarunning_slots
        # Admission excludes some short distances. A later explicit binding
        # proves the exact same course, including the ones added by an editor.
        raw = {r['code']: (normalize(r['name']), start.date().isoformat(), km)
               for r, start, km in russiarunning_slots(json.loads(data), baseline['dates'])}
        for slot in known_slots:
            binding = slot.get('sourceBinding', {})
            if (binding.get('url') == route['url'] and
                    raw.get(binding.get('code')) == (normalize(slot.get('name', '')),
                        slot.get('date', baseline['dates'][0]), slot['km'])):
                observed.add(slot['km'])
    return sorted(observed), sorted(known)


def reviewed_binding(record, bound, baseline, url):
    """Сверенная редактором привязка из course_bindings.json: площадка переименовала
    дистанцию, а название в календаре остаётся прежним ради отметок участников."""
    from pilot.course_identity import bindings, catalogue_matches

    entry = bindings().get(f"new-race-{baseline.get('id')}", {})
    if entry.get('race_id') != baseline.get('id') or entry.get('url') != url:
        return []
    rule = entry.get('inventory', {}).get(record['code'])
    if not rule or any(record.get(key) != value for key, value in rule['observed'].items()):
        return []
    return [slot for slot in bound if slot.get('id') == rule['id']
            and catalogue_matches(slot, rule['catalogue'], baseline)]


def parse(data,baseline,*,route,identity_version=None,added=None):
    from pilot.candidate_cards import extract
    from pilot.new_races import rules
    from pilot.check_sources import make_field
    from pilot.new_race_cleanup import common_platform_time
    added=added or baseline.get('newRaceSource',{})
    card=extract(data,route,rules())
    if (identity_version or added.get('identity_version'))==2:
        from pilot.new_races import canonical_card
        card=canonical_card(card)
    held_time=common_platform_time(card['slots']) if added.get('platform_time_dropped') else None
    card=dict(card,slots=[s for s in card['slots'] if s['code'] not in added.get('dropped_variants',())])
    reviewed = reviewed_russiarunning_rows(data, route, baseline)
    lengths, known_lengths = comparison_lengths(data, route, baseline, card, reviewed)
    fields=[make_field('date_range',card['dates'],baseline['dates'],'Карточка первоисточника'),make_field('distances_km',lengths,known_lengths,'Очные беговые дистанции')]
    if route['provider'] == 'russiarunning':
        from pilot.document_links import rr_link
        fields.append(make_field('regulation_links', rr_link(json.loads(data)), None, 'Ссылка площадки на положение'))
    if card['state']!='unknown':fields.append(dict(make_field('registration',card['state'],baseline.get('state'),'Явный статус площадки'),explicit=True))
    inventory=[]
    for s in card['slots']:
        review = reviewed.get(s['code'])
        bound=[b for b in baseline.get('slots',[]) if b.get('sourceBinding',{}).get('code')==s['code'] and b.get('sourceBinding',{}).get('url')==route['url']]
        reviewed_length = review['km'] if review else s['km']
        matched=[b for b in bound if b['km'] in (s['km'], reviewed_length) and b.get('name')==s['name'] and b.get('date',baseline['dates'][0])==s['date'] and b.get('audience','adult')==s['audience']]
        record=dict(code=s['code'],name=s['name'],km=s['km'],date=s['date'],audience=s['audience'],relay=s.get('disciplineCode')=='run-relay',variants=[dict(code=s['code'],name=s['name'])])
        matched=matched or reviewed_binding(record,bound,baseline,route['url'])
        sid=matched[0]['id'] if len(matched)==1 else None
        record['mapping_changed']=bool(bound and not matched)
        if sid:record['catalog_id']=sid
        if sid is not None and review and review['catalog_id']==sid:
            record['reviewed_catalogue'] = dict(km=reviewed_length, relay=review['relay'])
        inventory.append(record)
        for key,field in [('price','price_rub'),('time','slot_start')]:
            if sid and key in s and not (key=='time' and s[key]==held_time):
                observed=s[key] if key=='price' else s['date']+' '+s[key]
                old=matched[0].get(key)
                if key=='time' and old:old=matched[0].get('date',baseline['dates'][0])+' '+old
                fields.append(dict(make_field(field,observed,old,'Точная дистанция первоисточника'),slot_id=sid,slot_km=matched[0]['km'],subject=s['name'],explicit=True))
    fields.append(make_field('course_inventory',inventory,None,'Коды дистанций первоисточника'))
    return fields

def definitions(baselines):
    from pilot.check_sources import Source
    details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'));result=[]
    for name,b in baselines.items():
        d=details.get(name,{})
        if d.get('retiredRace') or not d.get('newRaceSource'):continue
        route=d['newRaceSource']['route'];rid=b['id']
        checks=('date_range','distances_km','course_inventory')
        if route['provider'] in ('russiarunning','racetime','myrace'):checks+=('registration','price_rub')
        if route['provider']=='zabeg' and route.get('series'):checks+=('registration','price_rub')
        if route['provider'] in ('russiarunning','grom'):checks+=('slot_start',)
        result.append(Source('new-race-'+str(rid),name,route['url'],'application/json' if route['provider'] in ('russiarunning','zabeg') else 'text/html',partial(parse,route=route,identity_version=d['newRaceSource'].get('identity_version',1),added=d['newRaceSource']),checks))
    return result
