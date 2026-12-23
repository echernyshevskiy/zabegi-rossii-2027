"""Fresh validation shares the live source choice, including primary disagreements."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from pilot.auto_apply import moscow_day
from pilot.check_sources import SOURCE_REGISTRY
from pilot.autopilot import best_evidence,describe_conflict,normalize,reason


_batch=ContextVar('validation_batch',default=None)


@contextmanager
def shared_choices(report,baselines):
    """Разобрать один и тот же отчёт один раз на весь пакет правок.

    Действует только внутри блока и только для этих самых объектов: вызывающий код
    не меняет отчёт и базу до выхода. Снаружи каждая проверка разбирает отчёт заново.
    """
    token=_batch.set(dict(report=report,baselines=baselines))
    try:yield
    finally:_batch.reset(token)


def choices(report,baselines):
    batch=_batch.get()
    if batch is None or batch['report'] is not report or batch['baselines'] is not baselines:
        return normalize(report,baselines,SOURCE_REGISTRY,include_confirmed=True)[0]
    if 'changes' not in batch:
        # Неразборчивый отчёт не подтверждает ничего — так же, как при отдельной проверке.
        try:batch['changes']=normalize(report,baselines,SOURCE_REGISTRY,include_confirmed=True)[0]
        except (KeyError,ValueError,TypeError):batch['changes']=[]
    return batch['changes']


def selected(report,baselines,name,field,sid=None,km=None):
    return explained(report,baselines,name,field,sid=sid,km=km)[0]


def explained(report,baselines,name,field,sid=None,km=None):
    """(выбранное чтение, None) или (None, почему оно отклонено; None — подходящего чтения нет)."""
    try:
        if field in {'price_rub','price_until','tariff_schedule','slot_start','time_limit_min','km','ascent_m'} and type(sid) is not int:return None,None
        candidates=[c for c in choices(report,baselines) if c['race']==name and c['field']==field and (sid is None or c['slot_id']==sid)]
        if km is not None:
            slots=[s for s in baselines[name]['slots'] if s['id']==sid]
            if len(slots)!=1 or slots[0]['km']!=km:return None,None
        if len(candidates)!=1:return None,None
        c=deepcopy(candidates[0])
        if c['conflict']:
            return c,None
        # Время проверки записано по UTC, а «день прогона» — московский: срез даты с 00:00 до 03:00 врёт.
        day=report.get('day') or moscow_day(c['selected']['checked_at']).isoformat()
        why=reason(c,day=day,blocked=set())
        return (c,None) if why is None else (None,why)
    except (KeyError,ValueError,TypeError):return None,None


def confirms(report,baselines,name,field,expected,sid=None,km=None):
    choice=selected(report,baselines,name,field,sid=sid,km=km)
    return choice is not None and not choice['conflict'] and choice['new'] == expected


def conflict_reason(choice):
    if choice is not None and choice['conflict']:
        return describe_conflict(best_evidence(choice['evidence']))
    return None
