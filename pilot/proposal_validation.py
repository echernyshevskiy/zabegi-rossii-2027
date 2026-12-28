"""The collector and PR checks share the same independent validation functions."""
from copy import deepcopy
import json
from pathlib import Path


def failures(report,change,baselines):
    field=change['field'];name=change['race'];sid=change.get('slot_id')
    if field=='race_addition':
        from pilot.new_races import verify_card
        verify_card(change['new'],change['race_id'],change.get('source_card'))
        return []
    if field=='cancellation':
        from pilot.autopilot_validation import conflict_reason, selected
        choice = selected(report, baselines, name, field)
        conflict = conflict_reason(choice)
        return [] if choice is not None and not conflict and choice['new'] == change['new'] else [
            conflict or 'Отмена не подтверждена первоисточником'
        ]
    if field=='source_notes':
        # Зарубежная карточка проходит проверки PR только по профилю и расписанию цен: пометка сорвала бы весь пакет.
        from pilot.race_additions import profiles
        profile=profiles().get(str(change.get('race_id')),{})
        if profile.get('provider')=='reviewed_abroad' and profile['row'].split('|')[8]==name:
            return ['Зарубежная карточка меняется только по профилю и расписанию цен']
        return []  # Derived annotations, not source course facts.
    if name not in baselines:return ['Старт отсутствует в доверенной базе']
    race=baselines[name]
    if field in ('price_rub','price_until','tariff_schedule','slot_start','time_limit_min','km','ascent_m'):
        from pilot.course_identity import slot_by_id
        slot=slot_by_id(race,sid)
        if slot is None:return ['Нет постоянного ID дистанции']
    if field=='price_rub':
        from pilot.validate_draft_prices import validate
        return validate(report,[(name,sid,slot['km'],change['new'])],baselines)
    if field=='price_until':
        from pilot.autopilot_validation import conflict_reason, selected
        choice = selected(report, baselines, name, field, sid=sid)
        conflict = conflict_reason(choice)
        if conflict or choice is None or choice['new'] != change['new']:
            return [conflict or 'Срок цены не подтверждён по ID дистанции']
        from pilot.validate_draft_prices import validate_price_dates
        return validate_price_dates(report,[(name,sid,slot['km'],slot.get('price'),change['new'])],baselines)
    if field=='registration':
        from pilot.validate_draft_registration import validate
        return validate(report,[(name,change['new'])],baselines)
    if field=='registration_deadline':
        from pilot.validate_draft_registration import validate_deadlines
        proof=change.get('selected') or change['evidence'][0]
        return validate_deadlines(report,[(name,change['new'],proof['url'])],baselines)
    if field=='tariff_schedule':
        from pilot.validate_draft_prices import validate_tariffs
        return validate_tariffs(report, [(name, sid, change['new'])], baselines)
    if field in ('slot_start','time_limit_min','km','date_range','course_addition','ascent_m'):
        from pilot.validate_draft_courses import validate
        rows,_=validate(report,[dict(change,old=change['old'])],baselines)
        return rows
    return ['Неизвестное поле проверки']


def validate_files(report,baselines,before,races,files):
    """Validate the actual generated diff, including implicit price expiry changes."""
    from pilot.validate_draft_prices import changed_prices,changed_price_dates,validate,validate_price_dates,validate_tariffs
    from pilot.validate_draft_registration import changed_states,changed_deadlines,validate as registration,validate_deadlines
    from pilot.validate_draft_courses import catalogue,changed_fields,validate as courses
    after=json.loads(files['work/race_details.json'])
    errors=validate(report,changed_prices(before,after),baselines)+validate_price_dates(report,changed_price_dates(before,after),baselines)
    errors+=registration(report,changed_states(before,after),baselines)
    errors+=validate_deadlines(report,changed_deadlines(before,after),baselines)
    old=catalogue(races,before);new=catalogue(files.get('work/races.txt',races),after)
    changes=changed_fields(old,{rid:r for rid,r in new.items() if rid in old})
    errors+=courses(report,changes,baselines)[0]
    for name,d in after.items():
        if name not in before:continue
        old_slots={s['id']:s for s in before[name].get('slots',[])}
        for slot in d.get('slots',[]):
            if slot['id'] in old_slots and slot.get('tariffs',[])!=old_slots[slot['id']].get('tariffs',[]):
                errors+=validate_tariffs(report, [(name, slot['id'], slot.get('tariffs',[]))], baselines)
    return errors


def partition(report,changes,baselines,details,races):
    """Quarantine one unsupported fact without admitting it or dropping its peers."""
    from pilot.autopilot_validation import shared_choices
    with shared_choices(report,baselines):
        return _partition(report,changes,baselines,details,races)


def _partition(report,changes,baselines,details,races):
    from pilot.auto_apply_live import patch_data
    accepted=[];rejected=[]
    from pilot.new_races import rows
    from pilot.race_additions import next_race_id
    next_race = next_race_id(int(row[0]) for row in rows(races))
    for original in changes:
        c=deepcopy(original)
        try:
            if c['field']=='race_addition' and c['race_id']!=next_race:
                from pilot.new_races import change
                proof=c.get('selected') or c['evidence'][0]
                c=change(c['source_card'],next_race,report['day'],c['new']['detail']['newRaceSource']['route'],proof['checked_at'])
            problems=failures(report,c,baselines)
            if problems:raise ValueError('Нет подтверждения перед PR: '+str(problems))
            files=patch_data([*accepted,c],details,races)
            errors=validate_files(report,baselines,details,races,files)
            if errors:raise ValueError('Фактический патч не прошёл валидаторы PR: '+str(errors))
        except (ValueError,KeyError,TypeError) as error:
            rejected.append(dict(c,reason=str(error),preflight_rejected=True))
        else:
            accepted.append(c)
            if c['field']=='race_addition':next_race+=1
    return accepted,rejected


def write_executor(folder,rows):
    from pilot.review_queue import table_cell,safe_link
    from pilot.autopilot import best_evidence
    rows=[r for r in rows if r.get('conflict') or r.get('preflight_rejected')
          or any(e.get('identity_error') for e in r.get('evidence',[]))]
    folder=Path(folder)
    (folder/'preflight-rejections.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    lines=['# Не подтверждено перед автоматическим PR','', 'Эти правки исключены из пакета. Остальные подтверждённые правки не блокируются.','', '| Старт / ID | Поле | Причина | Источник |','|---|---|---|---|']
    for c in rows:
        if c.get('conflict'):
            links = sorted({(e['source'],safe_link(e['url'])) for e in best_evidence(c['evidence'])})
            sources = ' · '.join(f'[{table_cell(name)}]({url})' for name, url in links)
        else:
            proof=c.get('selected') or c.get('evidence',[{}])[0]
            sources = '[источник]('+safe_link(proof.get('url',''))+')'
        lines.append('| '+table_cell(c['race']+' / '+str(c.get('slot_id') or 'event'))+' | '+table_cell(c['field'])+' | '+table_cell(c['reason'])+' | '+sources+' |')
    (folder/'preflight-rejections.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
