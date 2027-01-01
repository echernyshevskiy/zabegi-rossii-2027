"""Fresh schedule/course verification of PR data using only trusted main code."""
import argparse,csv,json,subprocess
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from io import StringIO
from pathlib import Path

from pilot.check_sources import MOSCOW,SOURCE_REGISTRY,configured_sources,load_baselines,check_group,reviewed_regulations,source_checks
from pilot.document_monitor import update as monitor_documents
from pilot.document_schedule import profiles,definitions as document_definitions,observations
from pilot.review_queue import role_rank,service_time_reason
from work.course_data import is_relay_course
from pilot.pr_validation import collect_with_retry, RECHECK

FIELDS={'slot_start','km','time_limit_min','date_range'}


def catalogue(text,details):
    rows={}
    for c in csv.reader(StringIO(text.lstrip('\ufeff')),delimiter='|',quoting=csv.QUOTE_NONE):
        if not c or c[0].startswith('#'):continue
        if len(c)<14:raise ValueError('Malformed race row')
        rid=int(c[0]);name=c[8]
        if rid in rows:raise ValueError('Duplicate race ID')
        slots=details.get(name,{}).get('slots',[])
        if any(type(s.get('id')) is not int or s['id']<=0 for s in slots) or len({s['id'] for s in slots})!=len(slots):
            raise ValueError(f'{rid}: missing or duplicate course ID')
        rows[rid]=dict(id=rid,name=name,dates=['2027-'+c[1],'2027-'+(c[2] or c[1])],slots=slots,retiredSlots=details.get(name,{}).get('retiredSlots',[]))
    return rows


def service_hour(rid,sid,value):
    """Общее время площадки, которое реестр main признаёт служебным, а положение не подтверждает."""
    rule=SOURCE_REGISTRY['service_times'].get(str(rid),{})
    if value not in rule.get('values',[]) or 'slots' in rule:return False
    facts=reviewed_regulations().get(str(rid),{}).get('facts',[])
    return not any(f['field']=='slot_start' and f.get('slot_id') in (None,sid) and f['value']==value for f in facts)


def start(slot,day):
    return f"{slot.get('date',day)} {slot['time']}" if slot.get('time') else None


def retirements(rid,old,new,old_slots,new_slots):
    """Снятие дистанции, которую площадка больше не показывает (18.12.2026).

    Номер и прежние ключи уходят в retiredSlots без изменений, с причиной и заменой (действующий номер
    или null). Сама пропажа кода подтверждается свежим чтением площадки в validate."""
    gone=set(old_slots)-set(new_slots)
    if not gone:return []
    known={s['id'] for s in old.get('retiredSlots',[])}
    if [s for s in old.get('retiredSlots',[])]!=[s for s in new.get('retiredSlots',[]) if s['id'] in known]:
        raise ValueError(f'{rid}: изменены прежние снятые дистанции')
    added={s['id']:s for s in new.get('retiredSlots',[]) if s['id'] not in known}
    if set(added)!=gone:raise ValueError(f'{rid}: удалены постоянные номера дистанций')
    changes=[]
    for sid in sorted(gone):
        slot,entry=old_slots[sid],added[sid]
        binding=slot.get('sourceBinding')
        if not isinstance(binding,dict) or not binding.get('code') or not binding.get('url'):
            raise ValueError(f'{rid}/{sid}: снять можно только дистанцию с кодом площадки')
        if {k:v for k,v in entry.items() if k not in ('replacedBy','reason')}!=slot:
            raise ValueError(f'{rid}/{sid}: снятая дистанция должна сохраниться без изменений')
        if not isinstance(entry.get('reason'),str) or not entry['reason'].strip():
            raise ValueError(f'{rid}/{sid}: нужна причина снятия')
        if entry.get('replacedBy') is not None and entry['replacedBy'] not in new_slots:
            raise ValueError(f'{rid}/{sid}: замена должна быть действующей дистанцией')
        if entry.get('replacedBy') is not None and entry['replacedBy'] not in old_slots:
            raise ValueError(f'{rid}/{sid}: замена должна уже быть в main')
        changes.append(dict(race_id=rid,slot_id=sid,field='course_retirement',old=slot,new=entry))
    return changes


def confirm_retirement(report,race,change):
    """Свежее чтение площадки: снятого кода нет, код замены есть.

    Формат вне проекта (scope_policy.not_our_distance) снимается без замены, даже пока площадка его показывает."""
    from pilot.scope_policy import not_our_distance
    binding=change['old']['sourceBinding']
    if change['new'].get('replacedBy') is None and not_our_distance(change['old'].get('name')):
        return dict(url=binding['url'],gone=binding['code'],outside_scope=True)
    codes=None
    for result in report.get('sources',[]):
        if result.get('source')!=binding.get('source') or result.get('url')!=binding['url'] or 'error' in result:continue
        for f in result.get('fields',[]):
            if f['field']=='course_inventory' and isinstance(f.get('observed'),list):
                codes={v['code'] for row in f['observed'] for v in [row,*row.get('variants',[])] if v.get('code')}
    if codes is None:raise ValueError('Нет свежего списка дистанций площадки')
    if binding['code'] in codes:raise ValueError('Площадка всё ещё показывает снимаемую дистанцию')
    replacement=change['new'].get('replacedBy')
    if replacement is not None:
        slot=next((s for s in race['slots'] if s['id']==replacement),None)
        other=(slot or {}).get('sourceBinding') or {}
        if other.get('url')!=binding['url'] or other.get('code') not in codes:
            raise ValueError('Площадка не показывает дистанцию-замену')
    return dict(url=binding['url'],gone=binding['code'],checked_at=next((r['checked_at'] for r in report.get('sources',[]) if r.get('url')==binding['url']),None))


def changed_fields(before,after):
    changes=[]
    if set(before)!=set(after):raise ValueError('Добавление/удаление стартов требует отдельного сопоставления источников')
    for rid,old in before.items():
        new=after[rid]
        old_slots={s['id']:s for s in old['slots']};new_slots={s['id']:s for s in new['slots']}
        retired_now=retirements(rid,old,new,old_slots,new_slots)
        changes+=retired_now
        old_slots={sid:s for sid,s in old_slots.items() if sid not in {c['slot_id'] for c in retired_now}}
        if set(new_slots)-set(old_slots):
            from pilot.course_additions import verify_slot
            existing=dict(deepcopy(old),dates=new['dates'])
            for sid in sorted(set(new_slots)-set(old_slots)):
                try:verify_slot(rid,new_slots[sid],existing)
                except ValueError:
                    from pilot.catalog_patch import valid_km
                    slot=new_slots[sid]
                    if not isinstance(slot.get('sourceBinding'),dict) or set(slot)-{'id','km','name','date','legacyKeys','sourceBinding','audience','relay','disciplineCode','ascent','minAge'}:raise
                    if sid!=max((s['id'] for s in [*existing['slots'],*existing.get('retiredSlots',[])]),default=0)+1 or not valid_km(slot.get('km')) or slot.get('audience','adult') not in ('adult','kids') or not new['dates'][0]<=slot.get('date',new['dates'][0])<=new['dates'][1]:raise
                changes.append(dict(race_id=rid,slot_id=sid,field='course_addition',old=None,new=new_slots[sid]))
                existing['slots'].append(new_slots[sid])
        pairs=[]
        if old['dates']!=new['dates']:pairs.append(('date_range',None,old['dates'],new['dates']))
        for sid,slot in old_slots.items():
            target=new_slots[sid]
            from pilot.document_courses import km_name_change
            rename=km_name_change(rid,slot,target['km']) if slot.get('name')!=target.get('name') else None
            if rename and (rename!=dict(old=slot.get('name',''),new=target.get('name','')) or slot['km']==target['km']):
                raise ValueError('Название изменено вне проверенной правки длины')
            if not {tuple(k) for k in slot.get('legacyKeys',[])} <= {tuple(k) for k in target.get('legacyKeys',[])}:
                raise ValueError(f'{rid}/{sid}: удалены ключи прежних отметок пользователей')
            for key in ('name','audience','nominalKm','relay'):
                if key=='name' and rename:continue
                if slot.get(key)!=target.get(key):raise ValueError(f'{rid}/{sid}: изменена идентичность дистанции ({key})')
            if slot.get('end')!=target.get('end'):raise ValueError(f'{rid}/{sid}: изменение дня окончания требует отдельной проверки')
            for field,a,b in [('km',slot['km'],target['km']),('time_limit_min',slot.get('limit'),target.get('limit')),
                              ('slot_start',start(slot,old['dates'][0]),start(target,new['dates'][0]))]:
                if a!=b:
                    if field=='slot_start' and old['dates']!=new['dates'] and slot.get('time')==target.get('time'):continue
                    pairs.append((field,sid,a,b))
            # Набор сверяется с площадкой, только когда записан как прочитанный с неё (ascentSource);
            # значения редактора по положениям идут обычной проверкой PR человеком.
            if target.get('ascentSource') and (slot.get('ascent'),slot.get('ascentSource'))!=(target.get('ascent'),target['ascentSource']):
                pairs.append(('ascent_m',sid,slot.get('ascent'),target.get('ascent')))
        for field,sid,a,b in pairs:
            if b is None and not (field=='slot_start' and service_hour(rid,sid,a)):raise ValueError(f'{rid}/{sid}: удаление {field} не подтверждается отсутствием ответа источника')
            if field=='km' and (type(b) not in (int,float) or not 0<b<=1000):raise ValueError('Invalid course length')
            if field=='time_limit_min' and (type(b) is not int or not 0<b<=43200):raise ValueError('Invalid duration')
            if field=='date_range':
                try:
                    days=[datetime.strptime(v,'%Y-%m-%d').date() for v in b]
                    if any(d.year!=2027 for d in days) or days[0]>days[1]:raise ValueError()
                except (ValueError,TypeError):raise ValueError('Invalid event dates')
            if field=='slot_start' and b is not None:
                try:
                    value=datetime.strptime(b,'%Y-%m-%d %H:%M')
                    if value.year!=2027 or not new['dates'][0]<=b[:10]<=new['dates'][1]:raise ValueError()
                except (ValueError,TypeError):raise ValueError('Invalid start timestamp')
            change=dict(race_id=rid,slot_id=sid,field=field,old=a,new=b)
            if field=='km' and old_slots[sid].get('name')!=new_slots[sid].get('name'):
                change['name_change']=dict(old=old_slots[sid].get('name',''),new=new_slots[sid].get('name',''))
            changes.append(change)
    return changes


def claims(source,change,race):
    field=change['field'];sid=change['slot_id']
    if source.key.startswith('regulation-schedule-'):
        profile=profiles().get(str(race['id']),{})
        if field=='date_range':return True
        rules=profile.get('times',[]) if field=='slot_start' else [r for r in profile.get('course_facts',[]) if r['field']==field]
        return any(r['slot_id']==sid for r in rules)
    if field in source.checks:return True
    doc=reviewed_regulations().get(str(race['id']),{})
    if source.key==f"regulation-{race['id']}" and sid is not None:
        slot=next(s for s in race['slots'] if s['id']==sid)
        return any(f['field']==field and f.get('slot_id')==sid and
                   (field!='slot_start' or f['value'][:10]==slot.get('date',race['dates'][0])) for f in doc.get('facts',[]))
    return False


def mapped_slot(field,race):
    from pilot.course_identity import field_slot
    slot=field_slot(field,race)
    return slot['id'] if slot else None


def validate(report,changes,baselines):
    sources={s.key:s for s in (*configured_sources(baselines),*document_definitions(baselines))}
    byid={r['id']:dict(r,name=n) for n,r in baselines.items()};failures=[];evidence=[]
    for change in changes:
        race=byid.get(change['race_id']);field=change['field'];sid=change['slot_id']
        if not race:
            failures.append(dict(change,reason='Старт отсутствует в доверенной базе main'));continue
        if field=='course_retirement':
            try:evidence.append(dict(change,observations=confirm_retirement(report,race,change)))
            except (ValueError,KeyError,TypeError) as error:failures.append(dict(change,reason=str(error)))
            continue
        reviewed_addition = False
        if field == 'course_addition':
            from pilot.course_additions import proposals, same
            reviewed_addition = any(same(slot, change['new']) for slot, _, _ in
                                    proposals(race['id'], report.get('day')))
        from pilot.autopilot_validation import conflict_reason, selected
        choice = None if reviewed_addition else selected(report, baselines, race['name'], field, sid=sid)
        if conflict := conflict_reason(choice):
            failures.append(dict(change,reason=conflict));continue
        if field=='ascent_m':
            slot=next((s for s in race['slots'] if s['id']==sid),None)
            if slot is None or change['old'] is not None or slot.get('ascent') is not None:
                failures.append(dict(change,reason='Записанный набор не заменяется; для ручной правки уберите ascentSource'))
            elif choice is None or choice['new']!=change['new']:
                failures.append(dict(change,reason='Набор не подтверждён свежим чтением площадки'))
            else:evidence.append(dict(change,policy_version=2))
            continue
        if field=='slot_start' and change['new'] is None:
            slot=next((s for s in race['slots'] if s['id']==sid),None)
            if slot is None or start(slot,race['dates'][0])!=change['old'] or not service_hour(race['id'],sid,change['old']):
                failures.append(dict(change,reason='Убрать можно только служебное время площадки из реестра main'))
            else:evidence.append(dict(change,service_hour=SOURCE_REGISTRY['service_times'][str(race['id'])]['reason']))
            continue
        if choice is not None:
            if choice['new']!=change['new']:
                failures.append(dict(change,reason='Правка расходится с выбранным доверенным источником'))
            else:evidence.append(dict(change,policy_version=2))
            continue
        if field in ('slot_start','time_limit_min') and 'document_facts' in report:
            failures.append(dict(change,reason='Нет свежего первичного или однозначного вспомогательного подтверждения по политике этапа 4'));continue
        if field=='course_addition':
            from pilot.course_additions import confirm
            try:
                if change['old'] is not None or change['new']['id']!=sid:raise ValueError('Неверная идентичность добавления')
                proof=confirm(report,race,change['new'])
            except (ValueError,KeyError,TypeError) as error:
                failures.append(dict(change,reason=str(error)))
            else:evidence.append(dict(change,observations=proof))
            continue
        if field=='date_range':current=race['dates']
        else:
            slot=next((s for s in race['slots'] if s['id']==sid),None)
            if slot is None:failures.append(dict(change,reason='Нет постоянного номера в main'));continue
            current=slot['km'] if field=='km' else slot.get('limit') if field=='time_limit_min' else start(slot,race['dates'][0])
        if current!=change['old']:
            failures.append(dict(change,reason='Значение в main изменилось; обновите ветку PR'));continue
        eligible=[s for s in sources.values() if s.race==race['name'] and claims(s,change,race)]
        rank=max((role_rank(field,s.key) for s in eligible),default=0)
        found=[];ambiguous=False
        for result in observations(report):
            source=sources.get(result['source'])
            if (source not in eligible or result.get('race')!=race['name'] or result.get('url')!=source.url
                    or role_rank(field,source.key)!=rank or 'error' in result or result.get('regulation_current') is False):continue
            if field == 'km' and source.key == f"regulation-{race['id']}":
                from pilot.document_facts import support
                if not support(result, report, SOURCE_REGISTRY, race):
                    continue
            if any(i['field']==field and (sid is None or i.get('slot_id') in (None,sid)) for i in result.get('issues',[])):ambiguous=True
            for f in result.get('fields',[]):
                from pilot.course_identity import bind_result
                f=next((bound for bound in bind_result(dict(result,fields=[f]),race)['fields']),f)
                if f['field']!=field or (sid is not None and mapped_slot(f,race)!=sid):continue
                if f.get('baseline')!=change['old']:continue
                if field=='km' and f.get('name_change')!=change.get('name_change'):
                    ambiguous=True;continue
                if f['decision']=='review':ambiguous=True;continue
                if f['decision'] not in ('unchanged','candidate','observed_only'):continue
                if field=='slot_start' and (service_time_reason(f,source.key,race['id'],{int(k) for k in reviewed_regulations()})
                    or (rank<2 and isinstance(f['observed'],str) and f['observed'].endswith(' 00:00'))):
                    ambiguous=True;continue
                found.append(dict(value=f['observed'],source=source.key,url=result['url'],checked_at=result['checked_at'],
                                  fragment=f.get('fragment') or f['evidence'],page=f.get('page'),document_edition=result.get('document_edition')))
        if rank<=0 or not found or ambiguous or any(v['value']!=change['new'] for v in found):
            from pilot.autopilot import describe_conflict
            from pilot.auto_apply import digest
            why = (describe_conflict(found) if len({digest(v['value']) for v in found}) > 1
                   else 'Нет однозначного свежего подтверждения старшего источника')
            failures.append(dict(change,reason=why,observations=found))
        else:evidence.append(dict(change,observations=found))
    return failures,evidence


def collect(changes,baselines):
    ids={c['race_id'] for c in changes};selected_bases={n:r for n,r in baselines.items() if r['id'] in ids}
    from pilot.autopilot import source_rank
    all_sources=list(configured_sources(baselines))
    def needs_document(s):
        # Служебные часы площадки ничего не подтверждают: тогда нужно положение, сверенное человеком.
        def claimed(other,c):
            return claims(other,c,selected_bases[s.race]) and not (c['field']=='slot_start' and str(c['race_id']) in SOURCE_REGISTRY['service_times'])
        return any(c['race_id']==selected_bases[s.race]['id'] and not any(other.race==s.race and source_rank(other.key,other.url,SOURCE_REGISTRY)==1 and claimed(other,c) for other in all_sources) for c in changes)
    selected=[s for s in all_sources if s.race in selected_bases and (source_rank(s.key,s.url,SOURCE_REGISTRY)!=3 or needs_document(s))]
    groups={}
    for source in selected:groups.setdefault((source.url,source.media_type),[]).append(source)
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches=pool.map(lambda group:check_group(group,selected_bases,None),groups.values())
        results=[r for batch in batches for r in batch]
    report=dict(sources=results,input='live',day=datetime.now(MOSCOW).date().isoformat(),
                status='partial' if any('error' in r or r.get('status')=='partial' for r in results) else 'complete',
                snapshot='pr-live-verification',trigger='manual',document_checked_at=datetime.now(timezone.utc).isoformat())
    # Monitor documents only where a changed fact actually uses a regulation.
    # Other event documents belong to the editorial queue, not this PR's proof.
    definitions=(*selected,*document_definitions(selected_bases))
    document_ids={c['race_id'] for c in changes if c['field']=='course_addition'}
    for name,race in selected_bases.items():
        if any(s.race==name and s.key.startswith('regulation-') and needs_document(s) and claims(s,c,race)
               for s in definitions for c in changes if c['race_id']==race['id'] and c['field']!='course_addition'):
            document_ids.add(race['id'])
    from pilot.autopilot_validation import confirms
    for c in changes:
        if c['field'] in ('slot_start','time_limit_min') and c['new'] is not None:
            name=next(n for n,r in selected_bases.items() if r['id']==c['race_id'])
            race=selected_bases[name]
            linked=bool(race.get('regulation_url')) or any(f['field']=='regulation_links' and f.get('observed') for r in results if r.get('race')==name for f in r.get('fields',[]))
            if linked and not confirms(report,selected_bases,name,c['field'],c['new'],sid=c['slot_id']):document_ids.add(c['race_id'])
    document_bases={n:r for n,r in selected_bases.items() if r['id'] in document_ids}
    documents=monitor_documents(report,document_bases,{}, {}) if document_bases else {}
    report['pr_documents']=list(documents.get('races',{}).values())
    return report


def read_catalogue(ref):
    def read(path):return subprocess.check_output(['git','show',f'{ref}:{path}']).decode('utf-8-sig')
    return catalogue(read('work/races.txt'),json.loads(read('work/race_details.json')))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--head',default='FETCH_HEAD')
    parser.add_argument('--output',type=Path,default=Path('.pilot/pr-course-verification.json'));args=parser.parse_args()
    head=subprocess.check_output(['git','rev-parse','--verify','--end-of-options',f'{args.head}^{{commit}}'],text=True).strip()
    from pilot.rollback import verify_head
    if verify_head(head):
        print('Подтверждён точный откат владельца');return
    base=subprocess.check_output(['git','merge-base','origin/main',head],text=True).strip()
    before,after=read_catalogue(base),read_catalogue(head)
    from pilot.race_additions import verify_structure,reviewed_updates,confirm as confirm_race
    additions=verify_structure(base,head,before,after)
    updates=reviewed_updates(base,head,before,{rid:r for rid,r in after.items() if rid in before})
    updated={u['race_id'] for u in updates}  # зарубежные: подтверждаются страницами профиля, а не российскими источниками
    changes=changed_fields({rid:r for rid,r in before.items() if rid not in updated},
                           {rid:r for rid,r in after.items() if rid in before and rid not in updated})
    from pilot.course_additions import verify_registry
    def registry(ref):
        return json.loads(subprocess.check_output(['git','show',f'{ref}:work/distance_ids.json']).decode('utf-8-sig'))
    target_registry=registry(head)
    for addition in additions:target_registry['races'].pop(str(addition['race_id']))
    base_registry=registry(base)
    for rid in updated:  # точное совпадение с профилем уже проверено в reviewed_updates
        target_registry['races'][str(rid)]=base_registry['races'][str(rid)]
    verify_registry(base_registry,target_registry,changes)
    if not changes and not additions and not updates:
        print('No dates, start times, course lengths or durations changed.');return
    baselines=load_baselines();report=collect_with_retry(lambda:collect(changes,baselines)) if changes else {}
    from pilot.autopilot_validation import shared_choices
    with shared_choices(report, baselines):
        failures,evidence=validate(report,changes,baselines)
    for addition in [*additions,*updates]:
        try:evidence.append(confirm_race(addition))
        except Exception as error:failures.append(dict(race_id=addition['race_id'],slot_id=None,field=addition['field'],reason=str(error)))
    changes += [{k:v for k,v in a.items() if k!='profile'} for a in [*additions,*updates]]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(dict(head=head,base=base,changes=changes,failures=failures,evidence=evidence,
                                         document_schedules=report.get('document_schedules',[]),document_facts=report.get('document_facts',[])),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if failures:raise ValueError('Даты и дистанции не подтверждены: '+'; '.join(f"{c['race_id']}/{c['slot_id']} {c['field']}: {c['reason']}" for c in failures)+'. '+RECHECK)
    print(f'Confirmed {len(evidence)} schedule/course changes against fresh trusted sources.')


if __name__=='__main__':main()
