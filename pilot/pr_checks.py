"""Use the latest run of each check; old red attempts are not current failures."""
from collections import defaultdict


def states(pr):
    groups=defaultdict(list)
    for row in pr.get('statusCheckRollup') or []:
        name=row.get('name') or row.get('context') or 'unknown'
        stamp=max(str(row.get(k) or '') for k in ('completedAt','startedAt','createdAt'))
        state=row.get('conclusion') if row.get('status')=='COMPLETED' or row.get('conclusion') else row.get('state') or row.get('status')
        groups[name].append((stamp,state))
    return {name:{state for stamp,state in rows if stamp==max(t for t,_ in rows)} for name,rows in groups.items()}


def failed(pr):
    bad={'FAILURE','ERROR','CANCELLED','TIMED_OUT','ACTION_REQUIRED','STALE'}
    return sorted(name for name,current in states(pr).items() if current & bad)
