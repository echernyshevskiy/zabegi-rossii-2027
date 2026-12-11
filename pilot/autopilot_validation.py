"""Fresh validation shares the live source choice, including primary disagreements."""
from copy import deepcopy
from pilot.check_sources import SOURCE_REGISTRY
from pilot.autopilot import normalize,reason


def selected(report,baselines,name,field,sid=None,km=None):
    try:
        if field in {'price_rub','price_until','tariff_schedule','slot_start','time_limit_min','km'} and type(sid) is not int:return None
        changes,_=normalize(report,baselines,SOURCE_REGISTRY,include_confirmed=True)
        candidates=[c for c in changes if c['race']==name and c['field']==field and (sid is None or c['slot_id']==sid)]
        if km is not None:
            slots=[s for s in baselines[name]['slots'] if s['id']==sid]
            if len(slots)!=1 or slots[0]['km']!=km:return None
        if len(candidates)!=1:return None
        c=candidates[0];day=report.get('day') or c['selected']['checked_at'][:10]
        return c if reason(c,day=day,blocked=set()) is None else None
    except (KeyError,ValueError,TypeError):return None


def confirms(report,baselines,name,field,expected,sid=None,km=None):
    choice=selected(report,baselines,name,field,sid=sid,km=km)
    return choice is not None and choice['new']==expected
