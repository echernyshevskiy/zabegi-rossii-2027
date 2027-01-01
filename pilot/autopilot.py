"""Stage 1 policy: resolve sources once for publication, review and validation.

Rank 1 is primary, rank 2 is an aggregator, documents are auxiliary (rank 3).
Historical version-1 plans retain their original, stricter policy for replay.
"""
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
from urllib.parse import urlsplit

from pilot.ascent import MAX_ASCENT
from pilot.auto_apply import digest, identity, value_key, rollback_blocks, trusted_url, read_in_run
from pilot import start_tolerance
from pilot import night_start

MAX_RUN=60
MAX_RACE=15
# Поля одной дистанции, которые автоматика меняет: цена (вместе с её сроком), время старта, лимит.
FACTS_PER_COURSE=3


def race_limit(group):
    """Лимит фактов на старт за прогон: не меньше MAX_RACE, а у крупных — по одному обновлению
    каждого поля каждой взрослой дистанции плюс регистрация (решение владельца 15.12.2026)."""
    courses=max((c.get('race_courses') or 0 for c in group),default=0)
    return max(MAX_RACE,FACTS_PER_COURSE*courses+1)


def adult_courses(race):
    """Число взрослых дистанций — только если оно поднимает лимит (иначе ключ не пишется в правку)."""
    count=sum(1 for s in race.get('slots',[]) if s.get('audience')!='kids')
    return count if FACTS_PER_COURSE*count+1>MAX_RACE else None
FIELDS={'tariff_schedule','registration','price_rub','price_until','slot_start','time_limit_min','date_range','course_addition','source_notes','cancellation','race_addition','ascent_m','registration_deadline'}
# Поля-дополнения: не вытесняют цены, статусы, даты и время, а занимают только свободное место в лимитах.
FILLERS=frozenset({'ascent_m','registration_deadline'})
EVENT_FIELDS=frozenset({'registration','date_range','cancellation','registration_deadline'})


def at(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None:raise ValueError('Missing source timezone')
    return result


# Агрегаторы: их сведения — второй ранг, а не первоисточник (и не первая страница профиля reviewed_pages).
AGGREGATOR_HOSTS=frozenset({'toplist.run','probeg.org','marathonec.ru'})


def source_rank(key,url,registry):
    host=(urlsplit(url).hostname or '').removeprefix('www.')
    if key.startswith('regulation-') or key=='rules':return 3
    if host in AGGREGATOR_HOSTS or key.startswith(('toplist','probeg','marathonec')):return 2
    if key.startswith(('tariffs-','new-race-','official-commerce-','limetime-commerce-')):return 1
    from pilot.auto_apply_replay import role
    kind=role(key,registry)
    if kind in ('registration','organizer') or key.startswith(('runningcommunity-','heroleague-','programme-','announcement-','card-')):return 1
    if kind in ('secondary','discovery'):return 2
    return 0


def best_evidence(evidence):
    usable=[e for e in evidence if (e.get('rank') in (1,2) or e.get('rank')==3 and e.get('document_verified')) and not any(e.get(k) for k in ('unavailable','suspicious','service'))
            and e.get('decision')!='review' and trusted_url(e.get('url',''))]
    if not usable:return []
    # Лимит из программы площадки не перебивает положение: при расхождении ни то ни другое не берём.
    documents=[e for e in evidence if e.get('rank')==3 and not e.get('unavailable')]
    programme=[e for e in usable if e.get('programme_limit')]
    if any(p['value']!=d['value'] for p in programme for d in documents):
        return programme+[d for d in documents if trusted_url(d.get('url',''))]
    rank=min(e['rank'] for e in usable)
    return [e for e in usable if e['rank']==rank]


def choice_value(value, field):
    if field == 'tariff_schedule' and isinstance(value, list):
        # A tariff's link is provenance. Compare the amount and the period.
        return [{k: v for k, v in period.items() if k != 'url'} for period in value]
    return value


def tolerant_start(peers, field):
    """Время старта: расхождение до 30 минут в один день — берём самое раннее (решение владельца 22.12.2026).

    Служебное время площадки сюда не доходит: best_evidence его уже отбросил. Возвращает пары того же
    ранга с самым ранним временем и описание выбора либо None, когда допуск не применим."""
    if field != 'slot_start':
        return None
    values = [e['value'] for e in peers]
    chosen = start_tolerance.earliest(values)
    if chosen is None:
        return None
    return [e for e in peers if e['value'] == chosen], dict(
        rule=start_tolerance.RULE, chosen=chosen, reason=start_tolerance.explain(values, chosen),
        considered=sorted(({'source': e['source'], 'url': e['url'], 'value': e['value']} for e in peers),
                          key=lambda row: (row['value'], row['source'], row['url'])))


def choose(evidence, *, field=None):
    peers = best_evidence(evidence)
    if not peers:
        return None, False
    note = None
    if len({digest(choice_value(e['value'], field)) for e in peers}) > 1:
        tolerated = tolerant_start(peers, field)
        if tolerated is None:
            return None, True
        peers, note = tolerated
    # Prefer explicit evidence, then choose a stable source and proof independently of transport order.
    proof = max(peers, key=lambda e: (
        bool(e.get('explicit')), e['source'], e['url'],
        digest({k: v for k, v in e.items() if k != 'checked_at'}),
        at(e['checked_at']),
    ))
    return (dict(proof, tolerance=note) if note else proof), False


def describe_conflict(peers):
    observations = sorted({(e['source'], e['url'], json.dumps(e['value'], ensure_ascii=False, sort_keys=True))
                           for e in peers})
    head = ('Программа на площадке расходится с положением: ' if len({e.get('rank') for e in peers}) > 1
            else 'Источники одного ранга расходятся: ')
    return head + '; '.join(
        f'{value} ({source}, {url})' for source, url, value in observations
    )


def bind(field,race,result):
    from pilot.auto_apply_replay import stable_slot
    return stable_slot(result,field,race)


def unread_sources(report,races,registry):
    """Источники первого и второго ранга, которые в этом прогоне не прочитались, по названию старта."""
    unread=defaultdict(set)
    for result in report.get('sources',[]):
        if result.get('race') in races and 'error' in result and source_rank(result['source'],result['url'],registry) in (1,2):
            unread[result['race']].add(result['source'])
    return unread


def normalize(report,races,registry,documents=None,*,include_confirmed=False):
    groups={};inventory=[]
    unread=unread_sources(report,races,registry)
    for result in [*report.get('sources',[]),*report.get('document_schedules',[]),*report.get('document_facts',[])]:
        race=races.get(result.get('race'))
        if not race:continue
        from pilot.course_identity import bind_result
        result=bind_result(result,race)
        rank=source_rank(result['source'],result['url'],registry)
        auxiliary=False
        if rank==3:
            from pilot.document_facts import support
            auxiliary=support(result,report,registry,race)
        for f in result.get('fields',[]):
            field=f['field']
            if field=='course_inventory' and rank in (1,2) and 'error' not in result and f.get('decision')!='review':
                inventory.append((result,race,f));continue
            if field not in FIELDS-{'course_addition','source_notes'}:continue
            if field=='ascent_m' and not f.get('platform_ascent'):continue  # набор из положения — только через редактора
            sid,slot=bind(f,race,result)
            from pilot.scope_policy import field_out_of_scope
            if field_out_of_scope(field,slot):
                # Детское время не сверяется с площадками; исключение — положение,
                # сверенное человеком: тот же файл и свежая ссылка на него.
                from pilot.document_facts import reviewed
                if not (field=='slot_start' and auxiliary and reviewed(result,registry,race)):continue
            if field in EVENT_FIELDS:sid=None
            key=json.dumps([race['id'],field,sid]) if sid is not None or field in EVENT_FIELDS else json.dumps([race['id'],field,'unbound',f.get('slot_km'),f.get('subject')])
            old=(slot.get({'price_rub':'price','price_until':'priceUntil','time_limit_min':'limit','ascent_m':'ascent'}.get(field,'')) if slot else f.get('baseline'))
            if field=='ascent_m' and old is not None:continue  # записанный набор не заменяется
            if field=='slot_start' and slot:old=f"{slot.get('date',race['dates'][0])} {slot['time']}" if slot.get('time') else None
            if field=='registration':old=race.get('state')
            if field=='date_range':old=race['dates']
            if field=='cancellation':old=race.get('cancelled',False)
            if field=='registration_deadline':
                saved=race.get('registration_deadline') or {}
                old=dict(date=saved['date'],time=saved.get('time')) if saved.get('date') else None
            proof=dict(source=result['source'],url=(result.get('companion_url') or result['url']) if field in ('price_rub','price_until','tariff_schedule') else result['url'],rank=rank,role='primary' if rank==1 else 'aggregator' if rank==2 else 'document',
                value=f['observed'],checked_at=result['checked_at'],updated_at=f.get('updated_at') or result.get('source_updated_at'),
                decision=f.get('decision'),identity_error=f.get('identity_error'),binding_verified=slot is not None,slot_km=f.get('slot_km'),
                unavailable='error' in result,suspicious=bool(f.get('suspicious')),fragment=f.get('fragment') or f.get('evidence',''),
                explicit=f.get('explicit',True),valid_from=f.get('valid_from'),valid_through=f.get('valid_through'),
                tariff_verified=f.get('tariff_verified',False),document_verified=auxiliary and field in ('slot_start','time_limit_min'),
                clears=bool(f.get('clears')))
            if f.get('programme_limit'):proof['programme_limit']=True
            if f.get('price_until'):proof['price_until']=f['price_until']  # ступень расписания цен
            if field=='registration' and rank==1:
                from pilot.auto_apply_replay import explicit_status
                proof['explicit']=bool(f.get('explicit') or explicit_status(result,f) or result['source'].startswith('official-'))
            if field=='slot_start':
                rules=registry.get('service_times',{}).get(str(race['id']),{})
                from pilot.review_queue import slot_code
                platform_placeholder = (f['observed'] in rules.get('values', [])
                                        and ('slots' not in rules or slot_code(f) in rules['slots'])
                                        and not (auxiliary and rules.get('platform_only') is True))
                proof['service'] = (isinstance(f['observed'], str) and f['observed'].endswith(' 00:00')
                                    or platform_placeholder or len(f.get('shared_start_ids', [])) > 1)
            group=groups.setdefault(key,dict(policy_version=2,race=result['race'],race_id=race['id'],field=field,
                start=race['dates'][0],end=race['dates'][1],slot_id=sid,binding_verified=slot is not None,
                subject=f.get('subject','event'),old=old,evidence=[]))
            if adult_courses(race):group['race_courses']=adult_courses(race)
            if field=='registration_deadline':
                group['old_source']=(race.get('registration_deadline') or {}).get('source')
                # Срок, внесённый вручную и закрывающий запись в тот же миг, — не расхождение: ничего не пишем.
                from pilot.registration_deadline import same_moment
                if old and not group['old_source'] and f['observed'] and same_moment(old,f['observed']):group['old']=f['observed']
            if field=='slot_start' and slot:
                group['slot_day']=slot.get('date',race['dates'][0])
                if isinstance(f['observed'],str) and night_start.night(f['observed'][11:]):
                    group['night_reasons']={**group.get('night_reasons',{}),f['observed']:night_start.reason(
                        race['id'],slot,f['observed'],night_start.doubtful_kids_days(race['id'],race['slots'],race['dates'][0]))}
            if field=='slot_start' and unread.get(result['race']):group['unread_sources']=sorted(unread[result['race']])
            group['evidence'].append(proof)
            from pilot.scope_policy import PRICE_LADDER_FIELDS
            if 'tariff_schedule' not in PRICE_LADDER_FIELDS and field=='price_rub' and sid is not None and rank in (1,2) and (f.get('valid_from') or f.get('valid_through')):
                schedule_key=json.dumps([race['id'],'tariff_schedule',sid])
                period=dict(price=f['observed'],url=result['url'])
                if f.get('valid_from'):period['from']=f['valid_from']
                if f.get('valid_through'):period['through']=f['valid_through']
                schedule=groups.setdefault(schedule_key,dict(group,field='tariff_schedule',old=slot.get('tariffs',[]),evidence=[dict(proof,value=[])]))
                entries=[e for e in schedule['evidence'] if e['source']==result['source']]
                if not entries:
                    schedule['evidence'].append(dict(proof,value=[]));entries=[schedule['evidence'][-1]]
                if period not in entries[0]['value']:entries[0]['value'].append(period)
                entries[0]['value'].sort(key=lambda p:(p.get('from',''),p.get('through',''),p['price']))
    # Inventory uses stable codes, never changed lengths or ambiguous identity as a new course.
    from pilot.course_matching import validated
    from pilot.ascent import row_value
    from pilot.scope_policy import not_our_distance
    next_ids={r['id']:max((s['id'] for s in [*r.get('slots',[]),*r.get('retiredSlots',[])]),default=0)+1 for r in races.values()}
    seen=set();inventory_races=set()
    for result,race,f in sorted(inventory,key=lambda x:(x[0]['checked_at'],x[0]['source']),reverse=True):
        if source_rank(result['source'],result['url'],registry)!=1 or race['id'] in inventory_races:continue
        try:records=validated(f['observed'])
        except ValueError:continue
        inventory_races.add(race['id'])
        for row in records:
            if row.get('catalog_id') is not None or row.get('mapping_changed') or row.get('exclude_from_catalogue') or row.get('audience') not in ('adult','kids') or row.get('km') is None:continue
            if not_our_distance(row.get('name')):continue
            from pilot.course_identity import native_slot_id
            if native_slot_id(dict(race,_binding_source=result['source'],_binding_url=result['url']),row['code']) is not None:continue
            if any(s.get('sourceBinding',{}).get('url')==result['url'] and s.get('sourceBinding',{}).get('code') in {v['code'] for v in row['variants']} for s in race.get('slots',[])):continue
            day=row.get('date')
            if not day and race['dates'][0]==race['dates'][1]:day=race['dates'][0]
            if not day or not race['dates'][0]<=day<=race['dates'][1]:continue
            retired=race.get('retiredSlots',[])
            if any(s.get('sourceBinding',{})==dict(source=result['source'],url=result['url'],code=row['code']) and s.get('km')==row['km'] and s.get('name')==row['name'] and s.get('date',day)==day for s in retired):continue
            if any([row['km'],row['name']] in s.get('legacyKeys',[]) for s in [*race.get('slots',[]),*retired]):continue
            token=(race['id'],result['url'],row['code'])
            if token in seen:continue
            seen.add(token);sid=next_ids[race['id']];next_ids[race['id']]+=1
            slot=dict(id=sid,km=row['km'],name=row['name'],date=day,legacyKeys=[[row['km'],row['name']]],sourceBinding=dict(source=result['source'],url=result['url'],code=row['code']))
            if type(row.get('min_age')) is int and 0 <= row['min_age'] <= 100:
                slot['minAge'] = row['min_age']
            if row['audience']=='kids':slot['audience']='kids'
            elif (ascent:=row_value(row,f.get('ascents'))) is not None:slot['ascent']=ascent
            if row.get('relay'):slot['disciplineCode']='run-relay'
            proof=dict(source=result['source'],url=result['url'],rank=source_rank(result['source'],result['url'],registry),
                       role='primary',value=slot,checked_at=result['checked_at'],decision='candidate',binding_verified=True,source_code=row['code'])
            groups['addition:'+str(token)]=dict(policy_version=2,race=result['race'],race_id=race['id'],field='course_addition',start=race['dates'][0],end=race['dates'][1],slot_id=sid,binding_verified=True,subject=row['name'],old=None,evidence=[proof])
    changes=[]
    for group in groups.values():
        if group['field']=='price_rub':
            day=report.get('day')
            group['evidence']=[e for e in group['evidence'] if not day or (not e.get('valid_from') or e['valid_from']<=day) and (not e.get('valid_through') or e['valid_through']>=day)]
        proof,conflict=choose(group['evidence'], field=group['field'])
        if conflict and group['field'] in FILLERS:continue  # без вопросов и пометок: поле остаётся прежним
        if conflict:
            changes.append(dict(group, new=group['old'], selected=None, conflict=True))
            continue
        if not proof:
            proof=next((e for e in group['evidence'] if e.get('identity_error')),None)
        if not proof:continue
        group.update(new=proof['value'],selected=proof,conflict=conflict)
        if group['field']=='price_rub' and proof.get('price_until'):group['price_until']=proof['price_until']
        if include_confirmed or group['old']!=group['new'] or conflict:changes.append(group)
    return changes,{}


def reason(change,*,day,blocked):
    if isinstance(day,str):day=date.fromisoformat(day)
    field=change['field'];new=change['new']
    if field not in FIELDS:return 'Поле не поддерживается автоматикой'
    proof,conflict=choose(change.get('evidence',[]), field=field)
    if conflict:return describe_conflict(best_evidence(change['evidence']))
    if value_key(change) in blocked:return 'Это значение откатили; источник ещё не изменил его'
    if proof is None:return 'Нет однозначного источника'
    if proof['value']!=new:return 'Предложение не совпадает с выбранным источником'
    try:
        if not read_in_run(proof['checked_at'],day):return 'Источник не проверен в день прогона'
    except (KeyError,ValueError,TypeError):return 'Не подтверждено время источника'
    if field=='race_addition':
        if proof['rank']!=1:return 'Новый старт требует первоисточника'
        try:
            from pilot.new_races import rules
            meta=new['detail']['newRaceSource']
            if meta['owner'] or meta['rules_digest']!=digest(rules()) or change['old'] is not None:return 'Неверная новая карточка'
        except (KeyError,ValueError,TypeError):return 'Неверная новая карточка'
    if field=='source_notes':return None
    if field=='registration_deadline':
        from pilot.registration_deadline import change_reason
        return change_reason(change,proof,day)
    if field in {'tariff_schedule','price_rub','price_until','slot_start','time_limit_min','course_addition','ascent_m'} and (type(change.get('slot_id')) is not int or not change.get('binding_verified')):return 'Нет точной привязки дистанции'
    if field=='ascent_m':
        if change['old'] is not None:return 'Записанный набор не заменяется автоматически'
        if type(new) is not int or not 0<new<=MAX_ASCENT:return 'Неверный набор высоты'
    if field=='registration' and (new not in {'open','closed','planned','soldout'} or not proof.get('explicit')):return 'Нет явного статуса регистрации'
    if field=='cancellation' and (new is not True or proof['rank']!=1 or not proof.get('explicit')):return 'Отмена требует прямого первичного подтверждения'
    if field=='price_rub':
        if type(new) is not int or new<0:return 'Неверная цена'
        if proof.get('valid_from') and proof['valid_from']>day.isoformat():return 'Тариф ещё не действует; сохраняется расписание'
        if proof.get('valid_through') and proof['valid_through']<day.isoformat():return 'Тариф уже истёк'
    if field=='tariff_schedule':
        if not isinstance(new,list) or not new:return 'Нет опубликованного расписания тарифов'
        for period in new:
            try:
                first=period.get('from') or day.isoformat();last=period.get('through') or change['end']
                if type(period['price']) is not int or period['price']<0 or date.fromisoformat(first)>date.fromisoformat(last) or last>change['end']:return 'Неверный тарифный период'
            except (KeyError,ValueError,TypeError):return 'Неверный тарифный период'
    if field=='price_until':
        try:
            if date.fromisoformat(new)<day or new>change['end']:return 'Срок цены вне периода'
        except (ValueError,TypeError):return 'Неверный срок цены'
    if field=='time_limit_min' and (type(new) is not int or not 0<new<=43200):return 'Неверный лимит'
    if field=='slot_start':
        try:
            stamp=datetime.strptime(new,'%Y-%m-%d %H:%M')
            if not change['start']<=stamp.date().isoformat()<=change['end']:return 'Время вне программы'
            # День дистанции входит в её привязку (course_bindings): перенос на другой день программы
            # меняет, какую дистанцию узнаёт сборщик, поэтому только через проверку (15.12.2026, Пермь).
            if change.get('slot_day') and stamp.date().isoformat()!=change['slot_day']:return 'Смена дня дистанции — через проверку'
            if not proof.get('document_verified') and (doubt:=change.get('night_reasons',{}).get(new)):return doubt
            # Нет качания: время, на котором держалось более раннее значение, не поднимается до позднего,
            # пока источник этого значения не прочитан (решение владельца 22.12.2026).
            if change.get('unread_sources') and start_tolerance.later_within(change['old'],new):
                return 'Источник с более ранним временем не прочитан: опубликованное время не поднимается'
        except (ValueError,TypeError):return 'Неверное время'
    if field=='date_range':
        try:
            if len(new)!=2 or any(date.fromisoformat(d).year!=2027 for d in new) or new[0]>new[1]:return 'Неверная дата'
        except (ValueError,TypeError):return 'Неверная дата'
    if field=='course_addition':
        if proof['rank']!=1:return 'Новая дистанция требует первоисточника'
        if date.fromisoformat(change['start'])-day<=timedelta(days=14):return 'До старта не больше 14 дней'
        if not isinstance(new,dict) or new.get('id')!=change['slot_id']:return 'Неверная новая дистанция'
    return None


def classify(changes,*,day,auto_apply='off',history=()):
    blocked=rollback_blocks(history);automatic=[];owner=[];executor=[];alerts=[]
    for original in changes:
        c=deepcopy(original)
        proof, conflict = choose(c.get('evidence', []), field=c['field'])
        if conflict:
            executor.append(dict(c, new=c['old'], selected=None, conflict=True,
                                 reason=describe_conflict(best_evidence(c['evidence']))))
            continue
        if c['old']==c['new']:continue
        why=reason(c,day=day,blocked=blocked)
        if not why and auto_apply!='on':why='AUTO_APPLY выключен или неизвестен'
        if why:executor.append(dict(c,reason=why));continue
        c['selected']=proof
        if c['field']=='price_rub':
            old=c['old'];c['sharp_price']=bool(c['new']==0 or type(old) is int and (old==0 and c['new']>0 or old>0 and (c['new']>2*old or c['new']*2<old)))
        automatic.append(c)
    bundles = defaultdict(list)
    for c in automatic:
        bundles[c['race_id'], c['field'] == 'source_notes'].append(c)

    def priority(group):
        first = group[0]
        new_race = any(c['field'] == 'race_addition' for c in group)
        return (first['field'] == 'source_notes', all(c['field'] in FILLERS for c in group), not new_race,
                first['race_id'] if new_race else 0,
                not any(c.get('tier_a') for c in group), first['start'], first['race_id'])

    selected = []
    # Keep each race's facts together, with its notes competing only for any capacity left.
    ordered = sorted(bundles.values(), key=priority)
    for group in ordered:
        # One course tariff is one business fact: schedule, amount and expiry travel atomically.
        # Набор высоты и срок приёма заявок не вытесняют цены, статусы, даты и время: они занимают только
        # свободное место в обоих лимитах.
        ascents=[c for c in group if c['field'] in FILLERS]
        core=[c for c in group if c['field'] not in FILLERS]
        facts={(c.get('slot_id'), 'tariff' if c['field'] in ('price_rub','price_until','tariff_schedule') else c['field']) for c in core if c['field']!='source_notes'}
        if len(facts)>race_limit(group):
            why=f'Превышен лимит {race_limit(group)} фактов на один старт'
            alerts.append(why);executor.extend(dict(c,reason=why) for c in group)
        elif len(selected)+len(core)>MAX_RUN:
            executor.extend(dict(c, reason=f'Следующая партия: лимит {MAX_RUN} правок за прогон',
                                 deferred_by_run_limit=True) for c in group)
        else:
            room=max(0,min(race_limit(group)-len(facts), MAX_RUN-len(selected)-len(core)))
            selected.extend(core+ascents[:room])
            executor.extend(dict(c, reason='Следующая партия: набор высоты и срок приёма заявок ждут свободного места в лимите',
                                 deferred_by_run_limit=True) for c in ascents[room:])
    automatic=selected
    return dict(automatic=automatic,owner=owner,executor=executor,alerts=alerts,applied=0,mode='preview',policy_version=2)


def annotate(changes,report,races,state,day,tier_ids=()):
    """Persistent conflicts and reversible public notes; failures never imply cancellation."""
    from pilot.course_matching import validated
    state.setdefault('conflicts',{});notes={n:deepcopy(r.get('autopilotNotes',{})) for n,r in races.items()};owner=[];active=set()
    for c in changes:
        key=digest(identity(c));note_key=c['field']+':'+str(c.get('slot_id') or 'event')
        proof,conflict=choose(c['evidence'], field=c['field'])
        if not (proof or conflict):continue
        notes[c['race']].pop(note_key,None)
        if c['field'] in FILLERS:continue
        if conflict:
            active.add(key)
            entry=state['conflicts'].setdefault(key,dict(first_seen=day,race_id=c['race_id']))
            entry['last_seen']=day
            peers = best_evidence(c['evidence'])
            notes[c['race']][note_key]=dict(kind='conflict',field=c['field'],slot_id=c.get('slot_id'),
                url=min(e['url'] for e in peers),observed=digest(sorted((e['source'],digest(e['value'])) for e in peers)))
            if peers[0]['rank']==1 and c['race_id'] in tier_ids and (date.fromisoformat(day)-date.fromisoformat(entry['first_seen'])).days>7:
                owner.append(dict(c, new=c['old'], selected=None, conflict=True, conflict_since=entry['first_seen'],
                                  reason=describe_conflict(peers)))
        elif proof['rank']==2:notes[c['race']][note_key]=dict(kind='aggregator',field=c['field'],slot_id=c.get('slot_id'),url=proof['url'],observed=digest(proof['value']))
    for key in list(state['conflicts']):
        # Only a fresh resolving observation clears an old conflict; network errors do not.
        if key not in active and any(digest(identity(c))==key for c in changes):del state['conflicts'][key]
    from pilot.check_sources import SOURCE_REGISTRY
    missing=defaultdict(list);event_checks=defaultdict(list)
    for result in report.get('sources',[]):
        name=result.get('race')
        if name not in races:continue
        rank=source_rank(result['source'],result['url'],SOURCE_REGISTRY)
        if rank not in (1,2):continue
        ticket_only = result.get('ticket_only', False)
        if '404' in str(result.get('error','')):
            if not ticket_only:
                event_checks[name].append((rank, False, result['url']))
            continue
        if 'error' in result:continue
        if not ticket_only:
            event_checks[name].append((rank,True,result['url']))
        for f in result.get('fields',[]):
            if f['field']!='course_inventory' or f.get('scope','running_courses')!='running_courses' or f.get('decision')=='review':continue
            try:records=[] if f['observed']==[] else validated(f['observed'])
            except ValueError:continue
            for s in races[name].get('slots',[]):
                if ticket_only and s['id'] not in f.get('tracked_ids', ()):
                    continue
                found=any(r.get('catalog_id')==s['id'] or s['id'] in [target['id'] for target in r.get('catalogue_group',[])] for r in records)
                missing[name,s['id']].append((rank,result['checked_at'],found,result['url']))
    for name,checks in event_checks.items():
        rank=min(c[0] for c in checks);best=[c for c in checks if c[0]==rank]
        if any(found for _,found,_ in best):notes[name].pop('missing:event',None)
        else:notes[name]['missing:event']=dict(kind='missing',field='event',slot_id=None,url=best[0][2])
    for (name,sid),checks in missing.items():
        key='missing:'+str(sid);rank=min(c[0] for c in checks)
        chosen=max((c for c in checks if c[0]==rank),key=lambda c:c[1])
        if chosen[2]:notes[name].pop(key,None)
        else:notes[name][key]=dict(kind='missing',field='course',slot_id=sid,url=chosen[3])
    unresolved={r['race_id']:r for r in report.get('executor_documents',[])}
    checked=set(report.get('executor_documents_checked',[]))
    for name,race in races.items():
        key='executor:document'
        if race['id'] in unresolved:
            task=unresolved[race['id']]
            if task.get('urls'):notes[name][key]=dict(kind='review',field='document',slot_id=None,url=task['urls'][0],observed=digest(task['subject']))
        elif race['id'] in checked:notes[name].pop(key,None)
    for name,marks in notes.items():
        old=races[name].get('autopilotNotes',{})
        if marks==old:continue
        proof=dict(source='derived-notes',rank=1,role='primary',url='https://github.com/echernyshevskiy/zabegi-rossii-2027',value=marks,checked_at=day+'T12:00:00+03:00',decision='candidate')
        changes.append(dict(policy_version=2,race=name,race_id=races[name]['id'],field='source_notes',old=old,new=marks,slot_id=None,subject='event',start=races[name]['dates'][0],end=races[name]['dates'][1],evidence=[proof]))
    for c in changes:c['tier_a']=c['race_id'] in tier_ids
    return changes,owner
