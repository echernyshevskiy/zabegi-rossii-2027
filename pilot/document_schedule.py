"""Extract reviewable schedule facts from explicitly scoped regulation text."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

from pilot.check_sources import ROOT, Source, make_field, extract_date


def profiles():
    return json.loads((ROOT/'pilot/document_schedules.json').read_text(encoding='utf-8'))


def signature(profile):
    code=Path(__file__).read_text(encoding='utf-8-sig').replace('\r\n','\n').encode()
    courses=(ROOT/'pilot/document_courses.py').read_text(encoding='utf-8-sig').replace('\r\n','\n').encode()
    return sha256(code+courses+json.dumps(profile,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def baseline_signature(race):
    return sha256(json.dumps([race['dates'],race['slots']],sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def definitions(baselines):
    names={str(r['id']):n for n,r in baselines.items()}
    return tuple(Source(f'regulation-schedule-{rid}',names[rid],p['url'],'text/plain',None,
                        ('date_range',)+(('slot_start',) if p.get('times') else ())
                        +tuple(sorted({r['field'] for r in p.get('course_facts',[]) if r['field']!='distance_bound_km'}))
                        +(('distances_km',) if p.get('adult_lineup') else ()))
                 for rid,p in profiles().items() if rid in names)


def observations(report):
    return [*report['sources'],*report.get('document_schedules',[]),*report.get('document_facts',[])]


def dates(value):
    value=' '.join(value.split()).strip(' .;')
    if re.fullmatch(r'\d{1,2}\.\d{1,2}\.20\d{2}',value):
        day=datetime.strptime(value,'%d.%m.%Y').date()
        if day.year!=2027:raise ValueError('Сезон даты не 2027')
        return [day.isoformat()]*2
    return extract_date(value,expected_year=2027)


def matches(pattern,text):
    return list(re.finditer(pattern,text,re.I))


def extract_schedule(text,race,profile,page_starts=()):
    # Keep source offsets through whitespace normalization for page evidence.
    tokens=list(re.finditer(r'\S+',text));parts=[];offsets=[]
    for token in tokens:
        if parts:parts.append(' ');offsets.append(token.start())
        parts.append(token[0]);offsets.extend(range(token.start(),token.end()))
    normalized=''.join(parts)
    result=dict(rule_signature=signature(profile),baseline_signature=baseline_signature(race),fields=[],issues=[])
    def proof(match):
        start,end=match.span();fragment=normalized[start:end]
        offset=offsets[start] if start<len(offsets) else 0
        page=sum(offset>=value for value in page_starts) if page_starts else None
        return dict(fragment=fragment[:500],page=page,
                    evidence=(f'с. {page}: ' if page else '')+fragment[:180])
    def unique(pattern,group):
        found=matches(pattern,normalized)
        if not found:raise ValueError('Не найден проверенный фрагмент')
        values={m[group] for m in found}
        if len(values)!=1:raise ValueError('Противоречивые значения в проверенном разделе')
        return found[0]
    try:
        day_matches=[unique(pattern,'date') for pattern in profile['dates']]
        intervals=[dates(m['date']) for m in day_matches]
        if len(intervals)==1:event_days=intervals[0]
        else:
            if any(a[0]!=a[1] for a in intervals):raise ValueError('Неоднозначные части программы')
            event_days=[min(a[0] for a in intervals),max(a[1] for a in intervals)]
        field=make_field('date_range',event_days,race['dates'],' / '.join(proof(m)['evidence'] for m in day_matches))
        field.update(proof(day_matches[0]));field['evidence']=' / '.join(proof(m)['evidence'] for m in day_matches)
        result['fields'].append(field)
    except (ValueError,KeyError) as error:
        result['issues'].append(dict(field='date_range',reason=str(error)))
        return result
    for rule in profile.get('times',[]):
        day_text=None
        try:
            slots=[s for s in race['slots'] if s['id']==rule['slot_id']]
            if len(slots)!=1:raise ValueError('Постоянный номер дистанции не найден')
            slot=slots[0]
            if any(slot.get(k,'adult' if k=='audience' else '')!=v for k,v in rule['identity'].items()):
                raise ValueError('Изменилась привязка дистанции')
            scope=normalized
            if rule.get('block'):
                block=unique(rule['block'],'body');scope=block['body']
                block_start=block.start('body')
                day_text=block['date']
                if not re.search(r'20\d{2}',day_text):day_text+=' '+event_days[0][:4]
                day_range=dates(day_text)
                if day_range[0]!=day_range[1]:raise ValueError('Для старта нужен один явный день')
                day=day_range[0]
            elif event_days[0]==event_days[1]:day=event_days[0];block_start=0
            else:raise ValueError('У времени нет однозначного дня')
            found=matches(rule['pattern'],scope)
            if not found:raise ValueError('Не найдено время старта')
            stamps=set()
            for match in found:
                hour,minute=map(int,re.split('[:.]',match['time']))
                if not 0<=hour<=23 or not 0<=minute<=59 or (hour==minute==0):
                    raise ValueError('Полночь/24:00 требует отдельной проверки')
                stamps.add(f'{day} {hour:02}:{minute:02}')
            if len(stamps)!=1:raise ValueError('Несколько времён/волн старта')
            if not event_days[0]<=day<=event_days[1]:raise ValueError('Старт вне программы события')
            value=stamps.pop();old=f"{slot.get('date',race['dates'][0])} {slot['time']}" if slot.get('time') else None
            subject=slot.get('name') or f"{slot['km']:g} км"
            field=make_field('slot_start',value,old,'',subject)
            if old is None:field['decision']='candidate'
            m=found[0];start=block_start+m.start();end=block_start+m.end()
            fragment=normalized[start:end];offset=offsets[start]
            page=sum(offset>=v for v in page_starts) if page_starts else None
            field.update(slot_code=rule.get('code',f"course-{slot['id']}"),slot_id=slot['id'],slot_km=slot['km'],
                         slot_audience=slot.get('audience','adult'),slot_relay='эстафет' in subject.casefold(),
                         page=page,fragment=fragment[:500],evidence=(f'с. {page}: ' if page else '')+fragment[:180])
            result['fields'].append(field)
        except (ValueError,KeyError,TypeError) as error:
            result['issues'].append(dict(field='slot_start',slot_id=rule['slot_id'],reason=str(error),fragment=day_text))
    from pilot.document_courses import course_fields
    fields,issues=course_fields(normalized,race,profile,proof)
    result['fields'].extend(fields);result['issues'].extend(issues)
    return result


def attach(report,state,baselines,verified):
    from pilot.document_monitor import document_key
    from pilot.check_sources import configured_sources
    configured={s.key:s for s in configured_sources(baselines)}
    report['document_schedules']=[]
    byid={str(v['id']):dict(v,name=n) for n,v in baselines.items()}
    for rid,profile in profiles().items():
        if rid not in byid:continue
        row=state['races'].get(rid,{});key=document_key(profile['url']);info=row.get('latest',{}).get(key,{})
        schedule=info.get('schedule',{});origin=row.get('origins',{}).get(profile['source'],{})
        source_result=next((s for s in report['sources'] if s['source']==profile['source']),{})
        source=configured.get(profile['source'])
        linked=any(document_key(link['url'])==key for f in source_result.get('fields',[])
                   if f['field']=='regulation_links' and f['decision']=='observed_only' for link in f['observed'])
        valid=(source is not None and source.race==byid[rid]['name'] and source_result.get('url')==source.url
               and source_result.get('race')==source.race and linked and info.get('validation')=='valid' and (rid,key) in verified and key in origin and 'error' not in source_result
               and schedule.get('rule_signature')==signature(profile)
               and schedule.get('document_edition')==info.get('edition')
               and schedule.get('baseline_signature')==baseline_signature(byid[rid]))
        result=dict(source=f'regulation-schedule-{rid}',race=byid[rid]['name'],url=profile['url'],
                    checked_at=info.get('checked_at',row.get('last_seen',report.get('document_checked_at'))),
                    fields=[],issues=schedule.get('issues',[]))
        if valid:
            result.update(fields=schedule['fields'],document_edition=info['edition'],extractor_signature=signature(profile))
            result['blocked_fields']=sorted({i['field'] for i in schedule.get('issues',[])})
            if 'date_range' in result['blocked_fields']:result['blocked_fields'].append('slot_start')
            if result['issues']:
                evidence='; '.join(i['reason']+(f' ({i["fragment"]})' if i.get('fragment') else '') for i in result['issues'])
                result['fields']=[*result['fields'],make_field('schedule_review',{'needs_review':result['issues']},{},evidence)]
        else:result['error']='Текущий документ, ссылка организатора или результат извлечения не подтверждены'
        report['document_schedules'].append(result)
    rows=report['document_schedules']
    report['schedule_summary']=dict(sources=len(rows),unavailable=sum('error' in r for r in rows),
        dates=sum(f['field']=='date_range' for r in rows for f in r['fields']),
        starts=sum(f['field']=='slot_start' for r in rows for f in r['fields']),
        lengths=sum(f['field']=='km' for r in rows for f in r['fields']),
        adult_lineups=sum(f['field']=='distances_km' for r in rows for f in r['fields']),
        bounds=sum(f['field']=='distance_bound_km' for r in rows for f in r['fields']),
        limits=sum(f['field']=='time_limit_min' for r in rows for f in r['fields']),
        issues=sum(len(r['issues']) for r in rows))
    state['summary']['schedule']=report['schedule_summary']
