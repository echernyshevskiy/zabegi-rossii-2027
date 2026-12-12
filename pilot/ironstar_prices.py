"""Anonymous IRONSTAR offers: bind SSR event, visible card and one adult 5 km slot."""
from datetime import datetime
import json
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
