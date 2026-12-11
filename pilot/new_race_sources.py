"""Keep automatically admitted cards under the same live field checks."""
from functools import partial
from pathlib import Path
import json

def parse(data,baseline,*,route,identity_version=None):
    from pilot.candidate_cards import extract
    from pilot.new_races import rules
    from pilot.check_sources import make_field
    card=extract(data,route,rules())
    if (identity_version or baseline.get('newRaceSource',{}).get('identity_version'))==2:
        from pilot.new_races import canonical_card
        card=canonical_card(card)
    # Детские старты не входят в сводку дистанций каталога, поэтому и здесь сравниваем только взрослые.
    fields=[make_field('date_range',card['dates'],baseline['dates'],'Карточка первоисточника'),make_field('distances_km',sorted({s['km'] for s in card['slots'] if s.get('audience')!='kids'}),baseline['distances'],'Очные беговые дистанции')]
    if card['state']!='unknown':fields.append(dict(make_field('registration',card['state'],baseline.get('state'),'Явный статус площадки'),explicit=True))
    inventory=[]
    for s in card['slots']:
        bound=[b for b in baseline.get('slots',[]) if b.get('sourceBinding',{}).get('code')==s['code'] and b.get('sourceBinding',{}).get('url')==route['url']]
        matched=[b for b in bound if b['km']==s['km'] and b.get('name')==s['name'] and b.get('date',baseline['dates'][0])==s['date'] and b.get('audience','adult')==s['audience']]
        sid=matched[0]['id'] if len(matched)==1 else None
        inventory.append(dict(code=s['code'],name=s['name'],km=s['km'],date=s['date'],audience=s['audience'],mapping_changed=bool(bound and not matched),relay=s.get('disciplineCode')=='run-relay',variants=[dict(code=s['code'],name=s['name'])],**({'catalog_id':sid} if sid else {})))
        for key,field in [('price','price_rub'),('time','slot_start')]:
            if sid and key in s:
                observed=s[key] if key=='price' else s['date']+' '+s[key]
                old=matched[0].get(key)
                if key=='time' and old:old=matched[0].get('date',baseline['dates'][0])+' '+old
                fields.append(dict(make_field(field,observed,old,'Точная дистанция первоисточника'),slot_id=sid,slot_km=s['km'],subject=s['name'],explicit=True))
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
        if route['provider']=='russiarunning':checks+=('slot_start',)
        result.append(Source('new-race-'+str(rid),name,route['url'],'application/json' if route['provider'] in ('russiarunning','zabeg') else 'text/html',partial(parse,route=route,identity_version=d['newRaceSource'].get('identity_version',1)),checks))
    return result
