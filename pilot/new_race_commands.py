"""Owner numbers refer only to an actually published weekly snapshot."""
from copy import deepcopy
from datetime import datetime,timezone
import re,json
from pilot.auto_apply import digest,moscow_day

from pilot.race_additions import next_race_id

def select(text,posted,created_at,read_state):
    from pilot.review_transport import trusted_comment
    from pilot.daily_digest import timestamp
    match=re.fullmatch(r'\s*добавить\s+(\d+(?:\s*,\s*\d+)*)\s*',text,re.I)
    if not match:raise ValueError('Команда: добавить 4, 7')
    candidates=[p for p in posted if trusted_comment(p) and timestamp(p['created_at'])<=timestamp(created_at) and re.search(r'<!-- new-races-list:([0-9a-f]{40}) -->',p['body'])]
    if not candidates:raise ValueError('Нет опубликованного недельного списка до этого ответа')
    latest=max(candidates,key=lambda p:timestamp(p['created_at']))
    sha=re.search(r'<!-- new-races-list:([0-9a-f]{40}) -->',latest['body'])[1]
    state=read_state(sha);result=[]
    for number in dict.fromkeys(int(n) for n in re.findall(r'\d+',match[1])):
        found=[e for e in state.get('entries',{}).values() if e['number']==number and e.get('disposition')=='weekly']
        if len(found)!=1:raise ValueError('Номер отсутствует в последнем опубликованном недельном списке')
        entry=deepcopy(found[0]);entry['list_sha']=sha;result.append(entry)
    return result

def fresh(entries,files,*,fetch=None,now=None):
    from pilot.new_races import rows,target,request,extract,rules,change,equivalent
    from pilot import zabeg_series
    if len(entries)>rules()['max_additions_per_run']:raise ValueError('Слишком большая партия: разделите команду на несколько ответов')
    now=now or datetime.now(timezone.utc);stamp=now.isoformat();day=moscow_day(stamp).isoformat();catalog=rows(files['work/races.txt']);details=json.loads(files['work/race_details.json'].lstrip('\ufeff'))
    rid=next_race_id(int(r[0]) for r in catalog)-1;selected=[];names=set(details)
    for entry in entries:
        row=entry['row'];route=target(row)
        if not route:
            urls=[m for m in row.get('discovery_members',[]) if re.fullmatch(r'https://probeg\.org/event/[1-9][0-9]*/',m['url'])]
            if len(urls)!=1:raise ValueError('Нет поддерживаемой полной карточки для этого номера')
            route=dict(provider='probeg',url=urls[0]['url'],name=urls[0]['name'],place=urls[0]['place'])
        if route['provider']=='zabeg':
            route=zabeg_series.resolve(route,zabeg_series.listing((fetch or request)(zabeg_series.LIST_URL)))
        card=extract((fetch or request)(route['url']),route,rules(),now)
        if card['dates'][0]!=row['start']:raise ValueError('Дата изменилась после недельного списка')
        if card['name'] in names or any(equivalent(card,r,details.get(r[8],{})) for r in catalog):raise ValueError('Этот старт уже есть в календаре или выбран дважды')
        names.add(card['name']);rid+=1;c=change(card,rid,day,route,stamp,owner=True)
        c.update(id='new-race:'+str(entry['number']),revision=digest([entry['revision'],card]),category='new',current=None,proposed=c['new'],observations=c['evidence'],proposal_evidence=c['evidence'][0],list_sha=entry['list_sha'])
        selected.append(c)
    return selected

def build(selected,files):
    from pilot.autopilot_data import patch
    changes=[dict(r,old=None,new=r['proposed']) for r in selected]
    details=json.loads(files['work/race_details.json'].lstrip('\ufeff'));registry=json.loads(files['work/distance_ids.json'].lstrip('\ufeff'))
    for c in changes:
        if not c['new']['detail']['newRaceSource']['owner']:raise ValueError('Missing explicit addition consent')
    return dict(files,**patch(changes,details,files['work/races.txt'],registry)),changes
