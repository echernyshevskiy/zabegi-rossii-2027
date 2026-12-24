"""Durable document work list with a measured 15-minute budget and weekly retry.

The collector charges actual processing time. A manual review uses start/stop;
unclosed sessions are capped at 15 minutes and deferred, never called resolved.
No network requests or GitHub writes are performed by this module.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

BUDGET_SECONDS = 15 * 60
RETRY_DAYS = 7


def stamp(value):
    result = datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None: raise ValueError('Review time needs timezone')
    return result


def charge(entry, seconds, now):
    if not isinstance(seconds,(int,float)) or not 0 <= seconds < 86400: raise ValueError('Invalid measured review duration')
    entry['spent_seconds'] = min(BUDGET_SECONDS, entry.get('spent_seconds',0)+seconds)
    if entry['spent_seconds'] >= BUDGET_SECONDS:
        entry['review_after'] = (now+timedelta(days=RETRY_DAYS)).isoformat()
        entry['deferred_reason'] = 'За 15 минут вопрос не решён'
    return entry


def settle(entry, now):
    if started := entry.pop('started_at',None):
        elapsed = max(0,(now-stamp(started)).total_seconds())
        entry['last_manual_review']=dict(ended_at=now.isoformat(),seconds=entry.get('spent_seconds',0)+elapsed)
        remaining=max(0,BUDGET_SECONDS-entry.get('spent_seconds',0))
        # The deadline is based on the actual session, never a late collector.
        start = stamp(started)
        charge(entry,min(remaining,elapsed),min(now,start+timedelta(seconds=remaining)))
    return entry


def due(entry, now):
    if entry.get('started_at') and now-stamp(entry['started_at']) >= timedelta(seconds=max(0,BUDGET_SECONDS-entry.get('spent_seconds',0))): settle(entry,now)
    return not entry.get('review_after') or now >= stamp(entry['review_after'])


def new_cycle(entry, now):
    if entry.get('review_after') and now >= stamp(entry['review_after']):
        entry.setdefault('cycles',[]).append({k:entry[k] for k in ('spent_seconds','review_after','deferred_reason') if k in entry})
        entry['cycles'] = entry['cycles'][-12:]
        entry['spent_seconds'] = 0
        for key in ('review_after','deferred_reason','started_at'): entry.pop(key,None)


def tasks(report, documents, baselines):
    """Only fresh observations resolve a task; loss of a source does not."""
    from pilot.autopilot import source_rank
    from pilot.check_sources import SOURCE_REGISTRY
    from pilot.tier_monitor import tier_ids
    now=stamp(report.get('document_checked_at') or report.get('checked_at') or max((r['checked_at'] for r in report.get('sources',[])),default=datetime.now(timezone.utc).isoformat()))
    byid={str(b['id']):(name,b) for name,b in baselines.items()};tiers=tier_ids(baselines)
    output=[];checked=[]
    for rid,row in documents.get('races',{}).items():
        if rid not in byid: continue
        name,race=byid[rid];reasons=[];urls=set();observed=False
        work=row.setdefault('executor',dict(spent_seconds=0))
        # Only an expired session is settled automatically. Active work remains active.
        due(work,now)
        for info in row.get('latest',{}).values():
            urls.add(info['url'])
            fresh=info.get('checked_at')==report.get('document_checked_at')
            observed |= fresh
            if info.get('validation') not in ('valid','out_of_scope') and not info.get('diagnostic_only'):
                reasons.append(info.get('reason') or info.get('error') or info['validation'])
            for facts in (info.get('facts',{}),info.get('schedule',{})):
                reasons.extend(i['reason'] for i in facts.get('issues',[]))
        for result in [*report.get('document_facts',[]),*report.get('document_schedules',[])]:
            if result.get('race') != name: continue
            if result.get('error'): reasons.append(result['error'])
            for f in result.get('fields',[]):
                if f['field'] not in ('date_range','slot_start','time_limit_min','km','distances_km') or f.get('decision')=='review': continue
                values=[]
                for primary in report.get('sources',[]):
                    if primary.get('race')!=name or primary.get('error') or primary.get('reused') or source_rank(primary['source'],primary['url'],SOURCE_REGISTRY)!=1: continue
                    for p in primary.get('fields',[]):
                        if p['field']!=f['field'] or p.get('decision')=='review': continue
                        if f['field'] not in ('date_range','distances_km') and not (type(p.get('slot_id')) is int and p['slot_id']==f.get('slot_id')): continue
                        values.append(p['observed'])
                if values and any(v!=f['observed'] for v in values): reasons.append('Положение расходится с площадкой: '+f['field'])
        from collections import defaultdict
        alternatives=defaultdict(set)
        for result in [*report.get('document_facts',[]),*report.get('document_schedules',[])]:
            if result.get('race')!=name or result.get('error'):continue
            for f in result.get('fields',[]):
                if f['field'] in ('date_range','slot_start','time_limit_min','km') and f.get('decision')!='review':
                    alternatives[f['field'],f.get('slot_id')].add(json.dumps(f['observed'],sort_keys=True))
        if any(len(values)>1 for values in alternatives.values()):reasons.append('Положения расходятся между собой')
        if row.get('changes',{}).get('links_changed'): reasons.append('Текущая ссылка положения требует сверки')
        complete=observed and row.get('fully_checked',all(i.get('checked_at')==report.get('document_checked_at') for i in row.get('latest',{}).values()))
        if complete:checked.append(int(rid))
        if reasons:
            work['unresolved']=True
            work['reasons']=sorted(set(reasons));work['urls']=sorted(urls)
            work.setdefault('first_seen',now.isoformat())
        elif complete:
            work.update(unresolved=False,reasons=[])
            for key in ('review_after','deferred_reason','started_at'):work.pop(key,None)
            work['spent_seconds']=0
        if not work.get('unresolved'): continue
        output.append(dict(race_id=int(rid),race=name,start=race['dates'][0],tier_a=int(rid) in tiers,
            subject='; '.join(work.get('reasons',[])),urls=work.get('urls',[]),
            spent_seconds=round(work.get('spent_seconds',0),3),budget_seconds=BUDGET_SECONDS,
            review_after=work.get('review_after'),due=due(work,now),first_seen=work['first_seen']))
    output.sort(key=lambda r:(not r['due'],not r['tier_a'],r['start'],r['race_id']))
    from pilot.scope_policy import DOCUMENT_TASKS
    if not DOCUMENT_TASKS:output=[]  # положения — только запасной источник данных, без отдельных задач
    report['executor_documents']=output
    report['executor_documents_checked']=checked
    documents['executor_summary']=dict(pending=len(output),due=sum(r['due'] for r in output),deferred=sum(not r['due'] for r in output),owner_questions=0)
    return output


def route_queue(queue, report, baselines=None):
    """Keep old evidence and numbers while removing documents from owner decisions."""
    old=queue.get('executor_documents',[])
    checked=set(report.get('executor_documents_checked',[]))
    queue['executor_documents']=deepcopy(report.get('executor_documents',[]))
    current={t['race_id'] for t in queue['executor_documents']}
    queue['executor_documents'].extend(deepcopy(t) for t in old if t['race_id'] not in checked|current)
    routed=0
    for row in queue['entries'].values():
        if row['status']!='pending': continue
        observations=row.get('observations',[])
        document=row['field'] in ('regulation_changes','regulation_link','regulation_revision','schedule_review')
        # Новая дистанция читается только из положения, но это правка календаря: она остаётся в очереди.
        document |= (row['field']!='course_addition' and bool(observations)
                     and all(o.get('source','').startswith('regulation-') or o.get('source')=='rules' for o in observations))
        if document:
            row.update(status='resolved',resolved_by='executor-documents-stage4');routed+=1
            rid=row['race_id']
            if rid not in checked and not any(t['race_id']==rid for t in queue['executor_documents']):
                queue['executor_documents'].append(dict(race_id=rid,race=row['race'],subject='Сохранённый вопрос положения; требуется свежая проверка',
                    urls=sorted({o['url'] for o in observations if o.get('url')}),due=True,spent_seconds=0,budget_seconds=BUDGET_SECONDS,review_after=None))
    if baselines:
        from pilot.tier_monitor import tier_ids
        tiers=tier_ids(baselines);byid={b['id']:b for b in baselines.values()}
        for row in queue['executor_documents']:
            row['tier_a']=row['race_id'] in tiers
            row['start']=byid.get(row['race_id'],{}).get('dates',['9999'])[0]
        queue['executor_documents'].sort(key=lambda r:(not r.get('due',True),not r['tier_a'],r['start'],r['race_id']))
    report['executor_documents']=deepcopy(queue['executor_documents'])
    queue['executor_documents_routed']=routed
    return routed


def render(rows):
    from pilot.review_queue import table_cell, safe_link
    lines=['# Документы — недельный список исполнителя','',
        'Не вопросы владельцу. Порядок: доступные к разбору, уровень А, ближайший старт. На старт — 15 минут; затем уточнение у организатора и отсрочка на 7 суток.','',
        '| Старт | Причина | Затрачено, сек | Следующая проверка | Источник |','|---|---|---:|---|---|']
    for r in rows:
        links='; '.join(f'[документ]({safe_link(u)})' for u in r['urls'])
        lines.append(f"| {table_cell(r['race'])} | {table_cell(r['subject'])} | {r['spent_seconds']} | {table_cell(r.get('review_after') or 'Сейчас')} | {links} |")
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['start','stop'])
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--race-id',type=int,required=True)
    args=parser.parse_args();state=json.loads(args.state.read_text(encoding='utf-8'))
    entry=state['races'][str(args.race_id)].setdefault('executor',dict(spent_seconds=0));now=datetime.now(timezone.utc)
    if args.action=='start':
        if not entry.get('unresolved'): raise ValueError('Нет незавершённого вопроса для разбора')
        if not due(entry,now): raise ValueError('Вопрос отложен до '+entry['review_after'])
        new_cycle(entry,now)
        if entry.get('started_at'): raise ValueError('Разбор уже начат')
        entry['started_at']=now.isoformat()
        print('Остановиться не позже '+(now+timedelta(seconds=BUDGET_SECONDS-entry.get('spent_seconds',0))).isoformat())
    else: settle(entry,now)
    args.state.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
