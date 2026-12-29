"""Atomic data-only changes and inverse changes. No source fetching or GitHub writes."""
from copy import deepcopy
import csv
from io import StringIO
import json
from pilot.auto_apply import moscow_day

from pilot.race_additions import next_race_id

def value(details,change,races=None):
    d=details.get(change['race'],{});field=change['field']
    if field=='race_addition':
        if not d or d.get('retiredRace'):return None
        line=next((line for line in (races or '').splitlines() if line.startswith(str(change['race_id'])+'|')),None)
        if line is None:return None
        return dict(row=line,detail=d,distance_ids=[s['id'] for s in [*d.get('slots',[]),*d.get('retiredSlots',[])]])
    if field=='registration':return d.get('state')
    if field=='source_notes':return d.get('autopilotNotes',{})
    if field=='cancellation':return d.get('cancelled',False)
    if field=='registration_deadline':
        from pilot.registration_deadline import current
        return current(d)[0]
    if field=='date_range':
        if races:
            rows=[r for r in csv.reader(StringIO(races),delimiter='|',quoting=csv.QUOTE_NONE) if r and r[0]==str(change['race_id'])]
            if len(rows)!=1:raise ValueError('Неоднозначный ID старта')
            return ['2027-'+rows[0][1],'2027-'+(rows[0][2] or rows[0][1])]
        return d.get('eventDates',[change['start'],change['end']])
    slots=[s for s in d.get('slots',[]) if s.get('id')==change.get('slot_id')]
    if field=='course_addition':return slots[0] if len(slots)==1 else None
    if len(slots)!=1:return {'missing_or_ambiguous_course':True}
    s=slots[0]
    if field=='slot_start':return f"{s.get('date',change['start'])} {s['time']}" if s.get('time') else None
    if field=='tariff_schedule':return s.get('tariffs',[])
    return s.get({'tariff_schedule':'tariffs','price_rub':'price','price_until':'priceUntil','time_limit_min':'limit','ascent_m':'ascent'}[field])


def patch(changes,details,races,registry=None,*,rollback=False):
    original_details=details
    # Копируются только правящиеся карточки: копия всего каталога на каждую правку дорожала вместе с ним.
    details=dict(details);copied=set();lines=races.splitlines();registered=False
    registry=deepcopy(registry)
    for c in changes:
        retiring=rollback and c['field']=='race_addition' and c['new'] is None
        if retiring:
            current=original_details.get(c['race'],{});origin=(c['old'] or {}).get('detail',{}).get('newRaceSource')
            row=next((line for line in lines if line.startswith(str(c['race_id'])+'|')),None)
            if not origin or current.get('newRaceSource')!=origin or current.get('retiredRace') or row is None or row.split('|')[8]!=c['race']:raise ValueError('Не подтверждён первоначальный автоматический старт')
        elif value(original_details,c,races)!=c['old']:raise ValueError('Календарь изменился после подготовки правки')
        if c['race'] not in copied:
            if c['race'] in details:details[c['race']]=deepcopy(details[c['race']])
            copied.add(c['race'])
        d=details.setdefault(c['race'],{});field=c['field'];new=c['new'];proof=c.get('selected') or c['evidence'][0]
        if field=='race_addition':
            if new is None and rollback:
                d['retiredRace']=True;continue
            if c['race'] in original_details or any(line.startswith(str(c['race_id'])+'|') for line in lines):raise ValueError('Старт или постоянный ID уже есть')
            if registry is None:raise ValueError('Не прочитан реестр номеров')
            from pilot.new_races import ensure_new, rows
            catalogue_ids = (int(row[0]) for row in rows('\n'.join(lines)))
            if c['race_id'] != next_race_id(catalogue_ids):raise ValueError('Новый ID должен продолжать реестр')
            if new['row'].split('|')[8]!=c['race'] or new['distance_ids']!=[s['id'] for s in new['detail']['slots']]:raise ValueError('Карточка не совпадает с реестром')
            ensure_new(new,'\n'.join(lines),details)
            lines.append(new['row']);details[c['race']]=deepcopy(new['detail']);registry['races'][str(c['race_id'])]=new['distance_ids'];registered=True;continue
        if field=='source_notes':d['autopilotNotes']=deepcopy(new);continue
        if field=='registration_deadline':
            # deadlineSource отличает срок, прочитанный с площадки, от внесённого вручную: его проверяют перед слиянием.
            if new is None:
                for key in ('deadline','deadlineTime','deadlineSource'):d.pop(key,None)
            else:
                d['deadline']=new['date'];d['deadlineSource']=proof['url']
                if new['time']:d['deadlineTime']=new['time']
                else:d.pop('deadlineTime',None)
            continue
        if field=='cancellation':d['cancelled']=new;continue
        if field=='registration':
            d['state']=new
            if rollback:
                if c.get('restore_registration_check') is not None:d['registrationCheck']=deepcopy(c['restore_registration_check'])
                else:d.pop('registrationCheck',None)
                continue
            if proof.get('checked_at'):d['registrationCheck']=dict(on=moscow_day(proof['checked_at']).isoformat(),state=new,url=proof['url'])
            continue
        if field=='date_range':
            index=next(i for i,line in enumerate(lines) if line.startswith(str(c['race_id'])+'|'))
            columns=lines[index].split('|');old=c['old']
            # Preserve programme offsets for a whole-event move, including explicit slot days.
            from datetime import date,timedelta
            shift=(date.fromisoformat(new[0])-date.fromisoformat(old[0])).days
            if (date.fromisoformat(new[1])-date.fromisoformat(old[1])).days!=shift:raise ValueError('Изменение длительности программы требует привязки каждого дня')
            for s in d.get('slots',[]):
                for key in ('date','end'):
                    if s.get(key):s[key]=(date.fromisoformat(s[key])+timedelta(days=shift)).isoformat()
            if any(s.get('priceUntil',new[1])>new[1] for s in d.get('slots',[])) or d.get('deadline',new[1])>new[1]:raise ValueError('Новый день противоречит срокам')
            columns[1]=new[0][5:];columns[2]=new[1][5:] if new[1]!=new[0] else ''
            lines[index]='|'.join(columns);d['eventDates']=new;continue
        if field=='course_addition':
            if new is None and rollback:
                removed=next(s for s in d.get('slots',[]) if s['id']==c['slot_id'])
                d.setdefault('retiredSlots',[]).append(dict(deepcopy(removed),replacedBy=None,reason='Откат владельца'))
                d['slots']=[s for s in d['slots'] if s['id']!=c['slot_id']]
                continue
            from pilot.course_additions import register
            from pilot.catalog_patch import valid_km
            if registry is None:raise ValueError('Не прочитан реестр постоянных номеров')
            if not valid_km(new.get('km')) or new['id']!=c['slot_id'] or not c['start']<=new.get('date',c['start'])<=c['end']:raise ValueError('Неверная новая дистанция')
            if any(s.get('id')==new['id'] for s in d.get('slots',[])):raise ValueError('Постоянный ID уже занят')
            register(registry,c['race_id'],new['id']);registered=True
            d.setdefault('slots',[]).append(deepcopy(new));continue
        s=next(s for s in d.get('slots',[]) if s['id']==c['slot_id'])
        if field=='ascent_m':
            # ascentSource отличает значение с площадки от записанного редактором: его проверяют перед слиянием.
            if new is None:s.pop('ascent',None);s.pop('ascentSource',None)
            else:s.update(ascent=new,ascentSource=proof['url'])
            continue
        if field=='slot_start':
            if new is None and rollback:s.pop('time',None)
            else:
                day,time=new.split(' ')
                if not c['start']<=day<=c['end']:raise ValueError('День дистанции вне программы')
                s.update(date=day,time=time)
                s.pop('heldTime',None)  # задержанное ночное время (night_start) больше не нужно
        else:
            key={'tariff_schedule':'tariffs','price_rub':'price','price_until':'priceUntil','time_limit_min':'limit'}[field]
            if new is None:s.pop(key,None)
            else:s[key]=new
            if field in {'price_rub','price_until'}:
                if field=='price_until' and new:s['priceSource']=proof['url']
                if c.get('price_until'):s.update(priceUntil=c['price_until'],priceSource=proof['url'])
                elif field=='price_rub':s.pop('priceUntil',None);s.pop('priceSource',None)
                if rollback:
                    for key in ('priceUntil','priceSource'):
                        if key in c.get('restore_tariff',{}):s[key]=c['restore_tariff'][key]
                        else:s.pop(key,None)
    result={'work/race_details.json':json.dumps(details,ensure_ascii=False,indent=2)+'\n','work/races.txt':'\n'.join(lines)+'\n'}
    if registered:result['work/distance_ids.json']=json.dumps(registry,ensure_ascii=False,indent=2)+'\n'
    return result
