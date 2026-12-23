"""Anonymous IRONSTAR offers: one adult 5 km slot (parse) or a multi-course programme (parse_multi)."""
from datetime import datetime
import json
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup


def parse(data,baseline,*,event,now=None):
    from pilot.discovery_primary import ironstar
    from pilot.check_sources import make_field,unavailable_field,price_value,MOSCOW
    from pilot.commercial import key,text
    # The catalogue may spell the place in full; compare with the organizer's own wording at admission.
    facts=ironstar(data,dict(url=event['url'],name=event['title'],place=baseline.get('source_place') or baseline['place']))
    if facts['dates']!=baseline['dates']:raise ValueError('IRONSTAR date differs from catalogue')
    slots=[s for s in baseline['slots'] if s.get('audience','adult')=='adult']
    if len(slots)!=1 or slots[0]['km']!=5:raise ValueError('IRONSTAR needs one exact adult 5 km course')
    page=BeautifulSoup(data,'html.parser');scripts=page.select('script#__NUXT_DATA__[type="application/json"]')
    if len(scripts)!=1:raise ValueError('IRONSTAR public event state missing or repeated')
    values=json.loads(scripts[0].get_text())
    if not isinstance(values,list) or len(values)>20000:raise ValueError('IRONSTAR public event state schema changed')
    def value(ref):
        if type(ref) is not int or not 0<=ref<len(values):raise ValueError('Invalid IRONSTAR state reference')
        return values[ref]
    def get(obj,key):
        if not isinstance(obj,dict) or key not in obj:raise ValueError('Missing IRONSTAR state field: '+key)
        return value(obj[key])
    events=[o for o in values if isinstance(o,dict) and '__typename' in o and get(o,'__typename')=='EventDetail'
            and 'url' in o and urljoin(event['url'],get(o,'url')).rstrip('/')==event['url'].rstrip('/')]
    if len(events)!=1:raise ValueError('IRONSTAR event state is ambiguous')
    obj=events[0]
    if key(get(obj,'title'))!=key(event['title']):raise ValueError('IRONSTAR SSR title changed')
    start=datetime.fromisoformat(get(obj,'date'))
    if start.tzinfo is None or start.date().isoformat()!=facts['dates'][0]:raise ValueError('IRONSTAR SSR date changed')
    offers=get(obj,'offers')
    if not isinstance(offers,list) or len(offers)>30:raise ValueError('IRONSTAR offer list changed')
    offers=[value(ref) for ref in offers]
    individual=[o for o in offers if get(o,'__typename')=='EventOffer' and get(o,'type')=='individual']
    if len(individual)!=1:raise ValueError('IRONSTAR individual ticket is missing or ambiguous')
    offer=individual[0]
    if (key(get(offer,'title'))!=key(event['title']) or get(offer,'members_min')!=1 or get(offer,'members_max')!=1):
        raise ValueError('IRONSTAR offer belongs to another event or team')
    amount=get(offer,'price')
    if get(amount,'__typename')!='Price' or get(amount,'currency')!='RUB' or get(amount,'product_currency')!='RUB':
        raise ValueError('IRONSTAR price currency changed')
    price=get(amount,'value')
    if type(price) is not int or not 0<=price<=100000000 or get(amount,'product_price')!=price:
        raise ValueError('IRONSTAR current public price is ambiguous')
    blocks=[b for b in page.select('.content-block-aside .event-short-card .event-prices > .block')
            if text(b.select_one('.title'))=='Индивидуальное']
    if len(blocks)!=1 or len(blocks[0].select('.price'))!=1 or price_value(text(blocks[0].select_one('.price')))!=price:
        raise ValueError('IRONSTAR visible and structured full prices differ')
    fields=[make_field('date_range',facts['dates'],baseline['dates'],'Официальная карточка и структура события IRONSTAR')]
    if get(offer,'available') is not True:
        return [*fields,unavailable_field('price_rub','Индивидуальный слот недоступен: текущий взнос не подтверждён'),unavailable_field('registration','Нет доступного индивидуального слота')]
    slot=slots[0]
    fields.append(dict(make_field('price_rub',price,slot.get('price'),'Полный публичный взнос IRONSTAR совпал с индивидуальным предложением и видимой карточкой',slot.get('name','5 км')),slot_id=slot['id'],slot_km=5,explicit=True))
    end=datetime.fromisoformat(get(obj,'registration_end'));now=now or datetime.now(MOSCOW)
    if end.tzinfo is None:raise ValueError('IRONSTAR registration end timezone missing')
    if get(obj,'open') is True and get(obj,'pre_registration') is False and now<end<=start:
        fields.append(dict(make_field('registration','open',baseline.get('state'),'Явные open=true и available=true того же события, срок регистрации не истёк'),explicit=True))
    else:fields.append(unavailable_field('registration','Структурированное состояние или срок не подтверждают открытую регистрацию'))
    return fields


def nuxt_event(data,url,title):
    """EventDetail выбранного события из публичного состояния страницы IRONSTAR."""
    from pilot.commercial import key
    page=BeautifulSoup(data,'html.parser');scripts=page.select('script#__NUXT_DATA__[type="application/json"]')
    if len(scripts)!=1:raise ValueError('IRONSTAR public event state missing or repeated')
    values=json.loads(scripts[0].get_text())
    if not isinstance(values,list) or len(values)>20000:raise ValueError('IRONSTAR public event state schema changed')
    def value(ref):
        if type(ref) is not int or not 0<=ref<len(values):raise ValueError('Invalid IRONSTAR state reference')
        return values[ref]
    def get(obj,name):
        if not isinstance(obj,dict) or name not in obj:raise ValueError('Missing IRONSTAR state field: '+name)
        return value(obj[name])
    events=[o for o in values if isinstance(o,dict) and '__typename' in o and get(o,'__typename')=='EventDetail'
            and 'url' in o and urljoin(url,get(o,'url')).rstrip('/')==url.rstrip('/')]
    if len(events)!=1:raise ValueError('IRONSTAR event state is ambiguous')
    if key(get(events[0],'title'))!=key(title):raise ValueError('IRONSTAR SSR title changed')
    return events[0],get,value


MULTI_COURSE=r'{name}\s+(\d{{2}})\.(\d{{2}})\.(\d{{4}})\s+(\d{{1,2}}:\d{{2}})\s*\|\s*(\d+(?:[.,]\d+)?)\s*км'
MULTI_LIMIT=r'{name}\s*[—–-]\s*(\d+)\s*час\w*(?:\s+(\d+)\s*мин\w*)?'


def parse_multi(data,baseline,*,event,now=None):
    """Многодистанционное событие IRONSTAR (первое — ROSA RUN 2027).

    Источник один — публичное состояние страницы: предложения (`offers`) дают цену и доступность
    каждой дистанции, описание (`text`) — день, время старта и длину в строке вида
    «ROSA PEAK 08.10.2027 14:00 | 7 км», раздел «ЛИМИТЫ ВРЕМЕНИ» — контрольное время.
    Соответствие «предложение → название дистанции в описании» задаётся в реестре
    (`commercial_sources.json`, `courses`); незнакомое предложение не превращается в дистанцию.
    """
    from html import unescape
    from pilot.check_sources import make_field,unavailable_field,MOSCOW,price_change_needs_review
    obj,get,value=nuxt_event(data,event['url'],event['title'])
    text=' '.join(unescape(BeautifulSoup(get(obj,'text') or '','html.parser').get_text(' ')).split())
    offers=[value(ref) for ref in get(obj,'offers')]
    individual={get(o,'title'):o for o in offers if get(o,'__typename')=='EventOffer' and get(o,'type')=='individual'}
    unknown=set(individual)-set(event['courses'])
    fields=[];records=[];days=[]
    if unknown:fields.append(unavailable_field('lineup','Новое предложение площадки без сопоставления: '+', '.join(sorted(unknown))))
    limits=text.split('ЛИМИТЫ ВРЕМЕНИ',1)[1] if text.count('ЛИМИТЫ ВРЕМЕНИ')==1 else ''
    for title,name in event['courses'].items():
        code='ironstar:'+title.casefold()
        offer=individual.get(title)
        found=re.findall(MULTI_COURSE.format(name=re.escape(name)),text)
        if offer is None or len(found)!=1:
            fields.append(unavailable_field('lineup',f'{name}: нет однозначного предложения или строки программы',name));continue
        day,month,year,clock,km=found[0]
        if year!='2027':raise ValueError('IRONSTAR programme season changed')
        day=f'{year}-{month}-{day}';km=float(km.replace(',','.'));km=int(km) if km==int(km) else km
        days.append(day)
        slot=next((s for s in baseline['slots'] if s.get('sourceBinding',{}).get('code')==code
                   and s['sourceBinding'].get('url','').rstrip('/')==event['url'].rstrip('/')),None)
        records.append(dict(code=code,name=name,km=km,date=day,relay=False,audience='adult',
                            catalog_id=slot.get('id') if slot and slot.get('date',day)==day else None,
                            variants=[dict(code=code,name=name)]))
        # Привязанную дистанцию определяет код предложения, поэтому уточнённая площадкой длина
        # не должна отрывать от неё цену и время: сама длина остаётся отдельным вопросом «km».
        bound=dict(slot_code=code,slot_km=slot['km'] if slot else km,slot_day=day,slot_relay=False,slot_audience='adult')
        if slot is not None:bound['slot_id']=slot['id']
        old=lambda k:slot.get(k) if slot else None
        fields.append(dict(make_field('km',km,old('km'),' '.join(found[0]),name),**bound))
        fields.append(dict(make_field('slot_start',f'{day} {clock}',f"{slot.get('date',day)} {slot['time']}" if slot and slot.get('time') else None,
                                      f'{name} {found[0][0]}.{month}.{year} {clock}',name),**bound))
        limit=re.findall(MULTI_LIMIT.format(name=re.escape(name)),limits)
        if len(limit)==1:
            minutes=int(limit[0][0])*60+int(limit[0][1] or 0)
            fields.append(dict(make_field('time_limit_min',minutes,old('limit'),f'Лимит {name}: {minutes} мин',name),**bound))
        amount=get(offer,'price')
        price=get(amount,'value')
        if (get(amount,'__typename')!='Price' or get(amount,'currency')!='RUB' or type(price) is not int
                or not 0<=price<=100000000 or get(amount,'product_price')!=price or get(offer,'members_max')!=1):
            fields.append(unavailable_field('price_rub','Цена предложения неоднозначна',name));continue
        if get(offer,'available') is not True:
            fields.append(dict(unavailable_field('price_rub','Предложение недоступно: текущий взнос не подтверждён',name),**bound));continue
        suspicious=price_change_needs_review(old('price'),price)
        fields.append(dict(make_field('price_rub',price,old('price'),f'{title}: {price} ₽ — предложение IRONSTAR',name,review=suspicious),**bound))
    if records:
        fields.append(dict(make_field('course_inventory',records,None,'Предложения и программа IRONSTAR'),scope='running_courses'))
    start=datetime.fromisoformat(get(obj,'date'))
    if start.tzinfo is None or start.date().isoformat()!=min(days,default=None):
        fields.append(unavailable_field('date_range','Дата события и программа дистанций расходятся'))
    else:
        fields.append(make_field('date_range',[min(days),max(days)],baseline['dates'],'Программа дистанций IRONSTAR'))
    end=datetime.fromisoformat(get(obj,'registration_end'));now=now or datetime.now(MOSCOW)
    if end.tzinfo is None:raise ValueError('IRONSTAR registration end timezone missing')
    available=any(get(individual[t],'available') is True for t in event['courses'] if t in individual)
    if get(obj,'open') is True and get(obj,'pre_registration') is False and available and now<end<=start:
        fields.append(dict(make_field('registration','open',baseline.get('state'),'Явные open=true, доступное предложение, срок регистрации не истёк'),explicit=True))
    else:fields.append(unavailable_field('registration','Структурированное состояние или срок не подтверждают открытую регистрацию'))
    return fields
