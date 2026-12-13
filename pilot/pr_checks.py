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


# Задание проверки данных, которое само выставляет три обязательных статуса.
VALIDATION_JOB = 'prices'
STATUSES = ('Current catalogue prices', 'Current registration status', 'Current schedule and course facts')


def stamp(row):
    return max(str(row.get(k) or '') for k in ('completedAt', 'startedAt', 'createdAt'))


def only_superseded_validation_failed(pr):
    """Красное только у старого запуска проверки данных, а её свежие статусы зелёные.

    Перепроверка после правки main идёт от main и пишет статусы прямо в PR,
    а отметка задания `prices` в PR остаётся от первой неудачной попытки.
    Статусы сначала ставятся в pending и зелёными бывают только по итогу полной
    проверки, поэтому новые зелёные статусы надёжнее старой красной отметки.
    """
    if failed(pr) != [VALIDATION_JOB]:
        return False
    rows = pr.get('statusCheckRollup') or []
    job = max((stamp(r) for r in rows if (r.get('name') or r.get('context')) == VALIDATION_JOB), default='')
    current = states(pr)
    for name in STATUSES:
        latest = max((stamp(r) for r in rows if (r.get('name') or r.get('context')) == name), default='')
        if current.get(name) != {'SUCCESS'} or not latest or latest <= job:
            return False
    return True

