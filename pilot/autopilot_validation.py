"""Fresh validation shares the live source choice, including primary disagreements."""
from copy import deepcopy
from pilot.check_sources import SOURCE_REGISTRY
from pilot.autopilot import normalize,reason


def confirms(report,baselines,name,field,expected,sid=None,km=None):
    try:
        changes,_=normalize(report,baselines,SOURCE_REGISTRY,include_confirmed=True)
        candidates=[c for c in changes if c['race']==name and c['field']==field and (sid is None or c['slot_id']==sid)]
        if km is not None:
            ids={s['id'] for s in baselines[name]['slots'] if s['km']==km}
            if len(ids)!=1:return False
            candidates=[c for c in candidates if c['slot_id'] in ids]
        if len(candidates)!=1:return False
        c=candidates[0]
        day=report.get('day') or c['selected']['checked_at'][:10]
        return c['new']==expected and reason(c,day=day,blocked=set()) is None
    except (KeyError,ValueError,TypeError):return False
