"""Course measurements and explicit durations; source labels never imply kilometres."""
import re
from decimal import Decimal,InvalidOperation
from pilot.check_sources import make_field


def number(value):
    result=Decimal(value.replace(',','.'))
    if not result.is_finite():raise ValueError('Нечисловое значение')
    return result


def minutes(value):
    value=value.strip()
    pattern=r'(\d+(?:[.,]\d+)?)\s*(час(?:а|ов)?|ч\.?|минут(?:а|ы)?|мин\.?)'
    parts=list(re.finditer(pattern,value,re.I))
    if not parts or re.sub(pattern,'',value,flags=re.I).strip(' ,;'):
        raise ValueError('Нет явной длительности в часах/минутах')
    total=sum(number(m[1])*(60 if m[2].casefold().startswith(('ч','час')) else 1) for m in parts)
    if total!=total.to_integral_value() or not 0<total<=43200:
        raise ValueError('Недопустимый лимит времени')
    return int(total)


def km_name_change(race_id,slot,km):
    """Only a reviewed measurement rule may correct its old numeric label."""
    from pilot.document_schedule import profiles
    rules=[r for r in profiles().get(str(race_id),{}).get('course_facts',[])
           if r['field']=='km' and r['slot_id']==slot['id'] and r.get('rename')]
    if not rules:return None
    if len(rules)!=1:raise ValueError('Неоднозначное правило названия дистанции')
    rule=rules[0];rename=rule['rename'];name=slot.get('name','')
    if (km!=rename['km'] or name not in (rename['from'],rename['to'])
            or (rule.get('identity_km') is not None and slot['km'] not in rule['identity_km'])
            or any(slot.get(k,'adult' if k=='audience' else '')!=v for k,v in rule['identity'].items())):
        raise ValueError('Изменились длина или привязка проверенного названия')
    return dict(old=name,new=rename['to']) if name!=rename['to'] else None


def course_fields(text,race,profile,proof):
    fields=[];issues=[]
    for rule in profile.get('course_facts',[]):
        field_name=rule['field']
        try:
            slots=[s for s in race['slots'] if s['id']==rule['slot_id']]
            if len(slots)!=1:raise ValueError('Постоянный номер дистанции не найден')
            slot=slots[0]
            if any(slot.get(k,'adult' if k=='audience' else '')!=v for k,v in rule['identity'].items()):
                raise ValueError('Изменилась привязка дистанции')
            if rule.get('identity_km') is not None and slot['km'] not in rule['identity_km']:
                raise ValueError('Изменилась проверенная длина привязки дистанции')
            found=list(re.finditer(rule['pattern'],text,re.I))
            if not found:raise ValueError('Не найден проверенный фрагмент дистанции')
            values=[]
            for m in found:
                if field_name=='time_limit_min':
                    if m.end('value')<len(text) and text[m.end('value')].isalpha():
                        raise ValueError('Единица длительности обрезана; число участников не является временем')
                    value=minutes(m['value'])
                elif field_name=='km':
                    value=number(m['value'])
                    if m.groupdict().get('metres') is not None:
                        metres=number(m['metres'])
                        if metres!=metres.to_integral_value() or not 0<=metres<1000:
                            raise ValueError('Неоднозначная дробная часть длины')
                        value+=metres/1000
                    value=float(value)
                    if not 0<value<=1000:raise ValueError('Недопустимая длина дистанции')
                elif field_name=='distance_bound_km':
                    value=dict(min=float(number(m['min'])) if m.groupdict().get('min') is not None else None,max=float(number(m['value'])))
                    if not 0<value['max']<=1000 or (value['min'] is not None and not 0<value['min']<=value['max']):
                        raise ValueError('Недопустимые границы дистанции')
                else:raise ValueError('Неподдерживаемое поле дистанции')
                values.append(value)
            if any(v!=values[0] for v in values):raise ValueError('Противоречивые значения дистанции')
            value=values[0];old=slot.get('limit') if field_name=='time_limit_min' else slot['km'] if field_name=='km' else None
            field=make_field(field_name,value,old,'',slot.get('name') or f"{slot['km']:g} км")
            if old is None and field_name!='distance_bound_km':field['decision']='candidate'
            field.update(proof(found[0]),slot_id=slot['id'],slot_km=slot['km'],slot_audience=slot.get('audience','adult'))
            if field_name=='km' and rule.get('rename'):
                field['name_change']=km_name_change(race['id'],slot,value)
            fields.append(field)
        except (ValueError,KeyError,TypeError,InvalidOperation) as error:
            issues.append(dict(field=field_name,slot_id=rule['slot_id'],reason=str(error)))
    if rule:=profile.get('adult_lineup'):
        try:
            if rule.get('scope')!='reviewed_adult_only':raise ValueError('Возрастная область списка не проверена')
            found=list(re.finditer(rule['pattern'],text,re.I))
            if not found:raise ValueError('Не найден список взрослых дистанций')
            values=[]
            for m in found:
                payload=m['values'].strip(' .;')
                # Only a verified adult-only numeric list. Unknown labels or child starts fail closed.
                if not re.fullmatch(r'\d+(?:[.,]\d+)?\s*(?:km|км)(?:\s*,\s*\d+(?:[.,]\d+)?\s*(?:km|км))*',payload,re.I):
                    raise ValueError('Состав списка изменился: нужны проверка возраста и привязок')
                lengths=[float(number(x)) for x in re.findall(r'(\d+(?:[.,]\d+)?)\s*(?:km|км)',payload,re.I)]
                if not lengths or any(not 0<v<=1000 for v in lengths) or len(set(lengths))!=len(lengths):
                    raise ValueError('Неоднозначный список дистанций')
                values.append(sorted(lengths))
            if any(v!=values[0] for v in values):raise ValueError('Разные списки взрослых дистанций')
            field=make_field('distances_km',values[0],race['distances'],'')
            field.update(proof(found[0]));fields.append(field)
        except (ValueError,KeyError,InvalidOperation) as error:
            issues.append(dict(field='distances_km',reason=str(error)))
    return fields,issues
