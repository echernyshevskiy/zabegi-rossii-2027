"""Optional read-only projection of confirmed fields onto the current catalogue."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .course_data import is_relay_course
else:
    from course_data import is_relay_course

MOSCOW=timezone(timedelta(hours=3))


def load_freshness(path):
    if not path:
        return None
    try:
        path=Path(path)
        if path.stat().st_size>20_000_000:return None
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        if type(data.get('version')) is not int or data['version']!=1 or not isinstance(data.get('fields'),dict):return None
        return data
    except (OSError,ValueError,TypeError,AttributeError):
        return None


def at(value):
    parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None:raise ValueError('Missing timezone')
    return parsed.astimezone(timezone.utc)


def bind(row,race):
    slots=race.get('detail',{}).get('slots',[])
    if row.get('slot_id') is not None and type(row['slot_id']) is not int:return None
    if type(row.get('slot_km')) not in (int,float) or row['slot_km']<=0:return None
    if type(row.get('slot_id')) is int:
        candidates=[s for s in slots if s['id']==row['slot_id'] and s['km']==row.get('slot_km')]
    else:
        candidates=[s for s in slots if s['km']==row.get('slot_km')]
        # A legacy kilometre match is insufficient if there are repeated
        # distances, even when one old label happens to look familiar.
        if len(candidates)!=1:return None
    candidates=[s for s in candidates
        if (row.get('slot_relay') is None or is_relay_course(s)==row['slot_relay'])
        and (row.get('slot_audience') is None or s.get('audience','adult')==row['slot_audience'])
        and (row.get('slot_day') is None or s.get('date',race['start'])==row['slot_day'])]
    return candidates[0] if len(candidates)==1 else None


def project_freshness(records,ledger,now=None):
    if ledger is None:return
    now=now or datetime.now(timezone.utc)
    by_id={r['id']:r for r in records};groups={}
    for row in ledger['fields'].values():
        try:
            if not isinstance(row,dict) or type(row.get('race_id')) is not int:continue
            race=by_id.get(row['race_id']);field=row.get('field')
            if race is None or field not in ('price_rub','slot_start'):continue
            if type(row.get('rank')) is not int or not 1<=row['rank']<=3 or not isinstance(row.get('source'),str):continue
            url=urlsplit(row['url'])
            if url.scheme!='https' or not url.hostname or url.username or url.password:continue
            slot=bind(row,race)
            if not slot:continue
            current=slot.get('price') if field=='price_rub' else (
                slot.get('date',race['start'])+' '+slot['time'] if slot.get('time') else None)
            if current is None:continue
            observed=row.get('last_observed') or {}
            stamp=at(observed['at'])
            if stamp>now:continue
            confirmed=row.get('last_confirmed') or {}
            good=None
            if confirmed.get('value')==current and type(confirmed.get('value'))==type(current):
                good=at(confirmed['at'])
                if good>stamp or good>now:good=None
            groups.setdefault((race['id'],field,slot['id']),[]).append(
                dict(rank=row['rank'],source=row['source'],good=good,
                     matches=observed.get('value')==current and type(observed.get('value'))==type(current)))
        except (KeyError,ValueError,TypeError,AttributeError):
            continue
    for race in records:
        checks={'price':{},'start':{}}
        for slot in race.get('detail',{}).get('slots',[]):
            for field,key in [('price_rub','price'),('slot_start','start')]:
                rows=groups.get((race['id'],field,slot['id']),[])
                rank=max((r['rank'] for r in rows),default=0)
                strong=[r for r in rows if r['rank']==rank]
                confirmed=[r for r in strong if r['good']]
                conflict=any(not r['matches'] for r in strong)
                if not confirmed:continue
                latest=max(confirmed,key=lambda r:r['good'])
                checks[key][str(slot['id'])]=dict(on=latest['good'].astimezone(MOSCOW).date().isoformat(),
                    regulation=latest['source'].startswith('regulation-'),uncertain=conflict)
        race['fieldChecks']=checks
