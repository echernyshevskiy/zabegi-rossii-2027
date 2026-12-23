"""Persistent daily queue measurements; no missing-day or partial-scan success."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from pilot.auto_apply import moscow_day, read_in_run
from pilot.daily_digest import decision_inbox, timestamp

STAGE3_DAY = date(2026,12,8)
OBSERVATION_START = STAGE3_DAY+timedelta(days=14)


def measure(queue,report,*,files,baselines,automatic=(),in_progress=(),now=None):
    now = now or datetime.now(timezone.utc)
    day = moscow_day(now.isoformat()).isoformat()
    # Прогон, начатый до полуночи, измеряется своим днём: иначе следующий день остаётся неполным.
    if report.get('day') and read_in_run(now.isoformat(), report['day']):
        day = report['day']
    questions,executor,documents=decision_inbox(queue,day,files=files,baselines=baselines,
        failures=[s['url'] for s in report.get('sources',[]) if 'error' in s],
        automatic=automatic,in_progress=in_progress)
    pending=[r for r in queue['entries'].values() if r['status']=='pending']
    old,unknown=[],0
    for row in pending:
        try:
            age=(now-timestamp(row['first_seen'])).total_seconds()/86400
            if age<0:raise ValueError('Future first_seen')
            if age>14:old.append(row)
        except (KeyError,ValueError,TypeError):unknown+=1
    sources=Counter();labels={}
    for row in pending:
        sources.update({o['source'] for o in row.get('observations',[]) if o.get('source')})
        labels.update({o['source']:row['race'] for o in row.get('observations',[]) if o.get('source')})
    return dict(day=day,checked_at=now.isoformat(),pending=len(pending),ready=len(questions),
        executor=len(executor),documents=len(documents),older_than_14=len(old),unknown_age=unknown,
        complete=(report.get('input')=='live' and report.get('status')=='complete' and report.get('day')==day),
        source_errors=sum('error' in s for s in report.get('sources',[])),
        sources=dict(sources),source_labels=labels,old_sources=dict(Counter(o['source'] for r in old for o in r.get('observations',[]) if o.get('source'))),
        fields=dict(Counter(r['field'] for r in pending)))


def update(previous,sample):
    state=deepcopy(previous) if previous else dict(version=1,days={})
    if state.get('version')!=1 or not isinstance(state.get('days'),dict):
        raise ValueError('Неизвестный журнал размера очереди')
    day=sample['day'];date.fromisoformat(day)
    old=state['days'].get(day)
    if old:
        # An earlier bad measurement cannot disappear when the queue becomes
        # small later the same day. Out-of-order reruns also cannot erase it.
        combined=dict(sample if timestamp(sample['checked_at'])>=timestamp(old['checked_at']) else old)
        for key in ('ready','pending','older_than_14','unknown_age','source_errors'):
            combined[key]=max(old[key],sample[key])
        combined['complete']=old['complete'] and sample['complete']
        for key in ('sources','old_sources','fields'):
            combined[key]={k:max(old[key].get(k,0),sample[key].get(k,0)) for k in old[key].keys()|sample[key].keys()}
        combined['source_labels']={**old.get('source_labels',{}),**sample.get('source_labels',{})}
        sample=combined
    state['days'][day]=sample
    for key in sorted(state['days'])[:-120]:del state['days'][key]
    return state


def assessment(state,today):
    end=date.fromisoformat(today)
    days=[(end-timedelta(days=n)).isoformat() for n in range(14,0,-1)]
    readings=[state.get('days',{}).get(day) for day in days]
    eligible=all(date.fromisoformat(day)>=OBSERVATION_START for day in days)
    passing=lambda r: bool(r and r['complete'] and r['ready']<=15 and r['older_than_14']==0 and r['unknown_age']==0)
    return dict(observation_start=OBSERVATION_START.isoformat(),period=days,
                measured=sum(r is not None for r in readings),passing=sum(passing(r) for r in readings),
                complete=eligible and all(passing(r) for r in readings))


def describe(sample,state):
    from pilot.review_queue import FIELD_NAMES
    result=[f"Готовых вопросов владельцу до дневного ограничения: {sample['ready']}; "
            f"на разборе исполнителя: {sample['executor']}; документов: {sample['documents']}."]
    if sample['ready']>15 or sample['older_than_14']:
        result.append(f"Требует внимания исполнителя: очередь больше 15 — {'да' if sample['ready']>15 else 'нет'}; "
                      f"вопросов старше 14 суток — {sample['older_than_14']}.")
        leaders=sorted(sample['sources'].items(),key=lambda pair:(-pair[1],pair[0]))[:5]
        def source_name(source):
            for prefix,label in [('russiarunning-','RussiaRunning'),('myrace-','MyRace'),('toplist-','TopList'),('regplace-','REGPLACE'),
                                 ('programme-','Программа организатора'),('regulation-','Положение'),('tariffs-','Тарифы организатора')]:
                if source.startswith(prefix):
                    race=sample.get('source_labels',{}).get(source)
                    return (label+(' · '+race if race else '')).replace('@','@\u200b')
            return source.replace('@','@\u200b')
        result.append('Источники потока (вопросы с участием источника): '+', '.join(f'{source_name(s)}: {n}' for s,n in leaders)+'.')
        result.append('Типы вопросов: '+', '.join(f"{FIELD_NAMES.get(f,f)}: {n}" for f,n in sorted(sample['fields'].items()))+'.')
        result.append('Исполнителю нужно проверить повторяющиеся значения и правила разборщика; владельцу не предлагается отвечать на этот служебный блок.')
    if not sample['complete']:
        result.append('Сверка неполная: этот день не подтверждает устойчивость очереди.')
    if sample['unknown_age']:
        result.append(f"Возраст не подтверждён у {sample['unknown_age']} вопросов.")
    progress=assessment(state,sample['day'])
    if progress['complete']:
        result.append('Критерий этапа 5 подтверждён за 14 полных последовательных дней наблюдения.')
    else:
        result.append(f"Критерий этапа 5 пока не подтверждён: {progress['passing']}/14 успешных полных дней "
                      f"в последнем двухнедельном окне; зачёт наблюдения начинается {progress['observation_start']}.")
    return result


def record(folder,report,queue,preview):
    from pilot.owner_decisions import FILES
    from pilot.check_sources import ROOT,load_baselines
    path=folder/'previous-queue-health.json'
    previous=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    path_owner=folder/'previous-owner-state.json'
    owner=json.loads(path_owner.read_text(encoding='utf-8')) if path_owner.exists() else {}
    files={path:(ROOT/path).read_text(encoding='utf-8-sig') for path in FILES}
    baselines=load_baselines()
    sample=measure(queue,report,files=files,baselines=baselines,automatic=preview.get('automatic',[]),
        in_progress=[r for p in owner.get('proposals',{}).values() if p.get('outcome')=='open' for r in p['selected']])
    state=update(previous,sample)
    (folder/'queue-health.json').write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (folder/'queue-health.md').write_text('# Размер и ожидание очереди\n\n'+'\n\n'.join(describe(sample,state))+'\n',encoding='utf-8')
    return state
