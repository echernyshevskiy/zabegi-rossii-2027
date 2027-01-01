"""Complete candidate cards from bounded, identity-checked public layouts."""
from datetime import datetime,timezone
import json,re
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup


def clean(value):return ' '.join(str(value or '').split())


def audience(name,km,rules,max_age=None):
    if re.search(r'детск|\bдети\b|\bkids?\b|девоч|мальчик',name,re.I) or type(max_age) is int and max_age<18:return 'kids'
    if re.search(r'взросл|\b18\s*\+|мужчин|женщин',name,re.I) or km>=rules['minimum_general_adult_km']:return 'adult'
    return 'unknown'


def length(name):
    if re.search(r'\b(?:час\w*|минут\w*|сутк\w*)\b',name,re.I):return None
    if re.fullmatch(r'марафон(?:\s*\([^)]*\))?',name,re.I):return 42.2
    if re.fullmatch(r'полумарафон(?:\s*\([^)]*\))?',name,re.I):return 21.1
    m=re.search(r'(?<!\d)(\d+(?:[.,]\d+)?)\s*(км|km|м)\b',name,re.I)
    if not m:return None
    km=float(m[1].replace(',','.'))/(1000 if m[2].lower()=='м' else 1)
    return km if 0<km<=1000 else None


def kind(name,discipline='',description=''):
    if re.search(r'сити.?трейл|city.?trail',name,re.I):return 'C'
    if discipline in ('trail','trailrun','trail_running') or re.search(r'трейл|trail',name,re.I):return 'T'
    if re.search(r'шоссейн|асфальт|road race',name,re.I):return 'A'
    # Явная строка организатора «Покрытие – асфальт и брусчатка»; по месту покрытие не угадываем.
    from pilot.surface import surface_kind
    return surface_kind(description) or 'U'


def rub(value,currency):
    if currency not in ('RUB','RUR','₽','руб'):return None
    if type(value) in (int,float) and value>=0 and float(value).is_integer():return int(value)
    if isinstance(value,str) and re.fullmatch(r'\d+(?:[.,]0+)?',value):return int(float(value.replace(',','.')))
    return None


# Площадка указала не ту длину; сверено с сайтом организатора и подтверждено владельцем.
LENGTH_FIXES={('FESTIVALULTRA1002027','602e7ade-f755-489e-ac53-f4f3a08dfc70'):21}  # «ПОЛЫНЬ 21 КМ»: 25 → 21


def russiarunning(data,route,rules,now):
    from pilot.surface import rr_text
    from pilot.primary_platforms import russiarunning as core
    from pilot.check_sources import russiarunning_slots,russiarunning_course_starts
    from pilot.registration_status import rr_course,aggregate
    from pilot.scope_policy import not_our_distance
    facts=core(data,route);payload=json.loads(data);slots=[];states=[]
    if any(re.search(p,clean(payload.get('eventAddress')),re.I) for p in rules['exclude_patterns']):raise ValueError('Excluded registration venue')
    for row,start,km in sorted(russiarunning_course_starts(russiarunning_slots(payload,facts['dates'])),key=lambda x:x[0]['code']):
        if km is None or not_our_distance(row['name']) or re.search(r'пожертв|не бегу|трансфер|стартов\w* пакет|часов\w* бег|бег.*час|все\s+этапы|весь\s+сезон|абонемент',row['name'],re.I):continue
        km=LENGTH_FIXES.get((route['code'],row['code']),km)
        who=audience(row['name'],km,rules,row.get('maximumAge',row.get('maxAge')))
        if who=='unknown':continue
        slot=dict(code=row['code'],km=km,name=clean(row['name']),date=start.date().isoformat(),audience=who)
        if row.get('disciplineCode')=='run-relay':slot['disciplineCode']='run-relay'
        if row.get('hideRaceDate') is False and start.strftime('%H:%M')!='00:00':slot['time']=start.strftime('%H:%M')
        price=rub(row.get('participationPrice',row.get('price')),row.get('priceCurrency',payload.get('priceCurrency')))
        if row.get('showParticipationPrice') is True and price is not None:slot['price']=price
        slots.append(slot)
        if who=='adult':states.append(dict(state=rr_course(row,now)[0]))
    return dict(facts,provider='russiarunning',source_url=route['url'],source_rank=1,
                regUrl='https://reg.russiarunning.com/event/'+route['code'],site='https://reg.russiarunning.com/event/'+route['code'],
                kind=kind(facts['name'],payload.get('disciplineCode'),rr_text(payload)),slots=slots,state=aggregate(states) or 'unknown')


def racetime(data,route,rules,now):
    from pilot.primary_platforms import racetime as core
    from pilot.registration_status import text_status
    facts=core(data,route);page=BeautifulSoup(data,'html.parser')
    event=next(json.loads(s.get_text()) for s in page.select('script[type="application/ld+json"]') if isinstance(json.loads(s.get_text()),dict) and json.loads(s.get_text()).get('@type')=='SportsEvent')
    venue=clean(event.get('location',{}).get('name'))
    if any(re.search(p,venue,re.I) for p in rules['exclude_patterns']):raise ValueError('Excluded registration venue')
    if facts['dates'][0]!=facts['dates'][1]:raise ValueError('Multi-day event needs explicit course days')
    meta=page.select_one('meta[name="description"]');text=meta.get('content','') if meta else ''
    match=re.search(r'Дистанции:\s*(.*?)(?:\.\s*Регистрац|Регистрац|$)',text,re.I)
    # «21,1 км» — десятичная запятая, не разделитель (18.12.2026).
    labels=[clean(x) for x in re.split(r';|,(?!\d)|\s+и\s+',match[1])] if match else []
    rows=[]
    # An explicit ticket row supplies its own label and amount; aggregate minimum prices do not.
    for node in page.select('[data-distance], .distance-card, .race-distance, .ticket-card'):
        label=clean(node.get('data-distance') or node.get_text(' ',strip=True));km=length(label)
        if km is not None:rows.append((label,km,node))
    # «15K», «7К» у Racetime — километры (18.12.2026).
    def racetime_length(label):return length(re.sub(r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*[KК]\b',r'\1 км',label))
    if not rows:rows=[(clean(label),racetime_length(label),None) for label in labels if racetime_length(label) is not None]
    slots=[];seen=set()
    for label,km,node in rows:
        if km in seen:continue
        who=audience(label,km,rules)
        if who=='unknown':continue
        seen.add(km);slot=dict(code='distance:'+str(km),km=km,name=label,date=facts['dates'][0],audience=who)
        if node is not None:
            amount=node.select_one('[itemprop="price"]');currency=node.select_one('[itemprop="priceCurrency"]')
            price=rub(amount.get('content') or amount.get_text() if amount else None,currency.get('content') or currency.get_text() if currency else None)
            if price is not None:slot['price']=price
        slots.append(slot)
    states={text_status(clean(n.get_text(' ',strip=True))) for n in page.select('.event-status,.registration-status,.alert')} - {None}
    state=next(iter(states)) if len(states)==1 else 'unknown'
    if not states:
        offer=event.get('offers',{})
        state={'https://schema.org/InStock':'open','https://schema.org/SoldOut':'soldout','https://schema.org/OutOfStock':'closed','https://schema.org/PreOrder':'planned'}.get(offer.get('availability'),'unknown') if isinstance(offer,dict) else 'unknown'
    return dict(facts,provider='racetime',source_url=route['url'],source_rank=1,regUrl=route['url'],site=route['url'],kind=kind(facts['name']),slots=slots,state=state)


def myrace(data,route,rules,now):
    from pilot.check_sources import myrace_dates,myrace_inventory,visible_text
    from pilot.primary_platforms import identity
    from pilot.registration_status import text_status
    page=BeautifulSoup(data,'html.parser');header=page.select_one('.event-header')
    if header is None:raise ValueError('MyRace event header missing')
    headings=header.select('.heading-huge,.heading-medium')
    if len(headings)!=1:raise ValueError('MyRace heading ambiguous')
    name=visible_text(headings[0]);dates=myrace_dates(visible_text(header.select_one('a.text-large')))
    if dates[0]!=dates[1]:raise ValueError('Multi-day event needs explicit course days')
    place=visible_text(header.select_one('.event-location,[itemprop="location"],a[href*="maps"]'))
    place=identity(name,place,route)
    baseline=dict(slots=[],distances=[],dates=dates)
    records=myrace_inventory(page,baseline,dict(price_slots={}))['observed'];slots=[]
    amounts={}
    for row in page.select('.event-details-amount'):
        cells=row.find_all('div',recursive=False)
        if len(cells)==2:
            try:
                from pilot.check_sources import price_value
                amounts[visible_text(cells[0])]=price_value(visible_text(cells[1]))
            except ValueError:pass
    for record in records:
        km=record.get('km')
        if km is None:continue
        who=audience(record['name'],km,rules)
        if who=='unknown':continue
        s=dict(code=record['code'],km=km,name=record['name'],date=dates[0],audience=who)
        prices={amounts[v['name']] for v in record['variants'] if v['name'] in amounts}
        if len(prices)==1:s['price']=prices.pop()
        slots.append(s)
    states={text_status(visible_text(n)) for n in page.select('a.push-right,span.push-right,.event-header .badge,.event-status')} - {None}
    from pilot.registration_status import myrace_state,description_text
    state=myrace_state(states,description_text(page.select_one('.event-about')))[0] if len(states)<=1 else None
    return dict(name=name,dates=dates,place=place,organizer='',regulation_links=[],provider='myrace',source_url=route['url'],source_rank=1,
                regUrl=route['url'],site=route['url'],kind=kind(name),slots=slots,state=state or 'unknown')


def organizer(data,route,rules,now):
    from pilot.discovery_primary import ironstar,zabeg
    facts=(ironstar if route['provider']=='ironstar' else zabeg)(data,route)
    distances=facts.get('distances_km',[])
    if route['provider']=='zabeg':
        payload=json.loads(data)
        matching=[r for r in payload['values'] if r.get('city',{}).get('name_ru')==facts['place'] and r.get('event_public_id')=='zabeg2027']
        published=matching[0].get('distances',[]) if len(matching)==1 else []
        distances=[float(k) for k in published if type(k) in (int,float) and 0<k<=1000]
    slots=[dict(code='km:'+str(km),km=km,name=f'{km:g} км',date=facts['dates'][0],audience='adult') for km in distances if km>=rules['minimum_general_adult_km']]
    public=route['url'] if route['provider']=='ironstar' else 'https://забег.рф/'+facts['place']
    return dict(facts,provider=route['provider'],source_url=route['url'],source_rank=1,regUrl=public,site=public,kind=kind(facts['name']),slots=slots,state='unknown')


def probeg(data,route,rules,now):
    from pilot.primary_platforms import identity
    from pilot.calendar_discovery import dated
    page=BeautifulSoup(data,'html.parser');events=[]
    for script in page.select('script[type="application/ld+json"]'):
        try:
            item=json.loads(script.get_text())
            if isinstance(item,dict) and item.get('@type') in ('SportsEvent','Event'):events.append(item)
        except ValueError:continue
    if len(events)!=1:
        hero=page.select_one('section.event-hero');headings=hero.select('h1') if hero else []
        if len(headings)!=1:raise ValueError('Aggregator card has no unambiguous event hero')
        fields={}
        for row in hero.select('dl.event-info > .event-info-row'):
            label=row.select_one('dt');value=row.select_one('dd')
            if label and value:
                key=label.get_text(' ',strip=True)
                if key in fields:raise ValueError('Repeated aggregator field')
                fields[key]=value
        name=clean(headings[0].get_text(' ',strip=True));place=clean(fields['Где'].get_text(' ',strip=True))
        identity(name,place,route);day=dated(fields['Когда'].get_text(' ',strip=True).split(',',1)[0])
        if not day:raise ValueError('Aggregator date missing')
        venue=clean(fields.get('Тип забега').get_text(' ',strip=True)) if fields.get('Тип забега') else ''
        if any(re.search(p,venue,re.I) for p in rules['exclude_patterns']):raise ValueError('Excluded aggregator venue')
        slots=[]
        for node in hero.select('.event-info-races:not(.docs) li'):
            label=clean(node.get_text(' ',strip=True));km=length(label)
            who=audience(label,km,rules) if km is not None else 'unknown'
            if who!='unknown':slots.append(dict(code='course:'+str(len(slots)+1),km=km,name=label,date=day,audience=who))
        def link(label):
            found=[a['href'] for a in hero.select('.event-info-links a[href]') if a.get_text(' ',strip=True).startswith(label) and a['href'].startswith('https://')]
            return found[0] if len(found)==1 else route['url']
        return dict(name=name,dates=[day,day],place=place,organizer='',regulation_links=[],provider='probeg',source_url=route['url'],source_rank=2,regUrl=link('Регистрация'),site=link('Официальный сайт'),kind='A' if venue=='шоссе' else kind(name),slots=slots,state='unknown')
    event=events[0];name=clean(event.get('name'));location=event.get('location',{});place=clean(location.get('name')) if isinstance(location,dict) else clean(location)
    identity(name,place,route);day=dated(event.get('startDate','').split('T')[0])
    if not day:raise ValueError('Aggregator date missing')
    text=clean(event.get('description'))
    labels=re.findall(r'\d+(?:[.,]\d+)?\s*(?:км|km)\b',text,re.I);slots=[]
    for label in dict.fromkeys(labels):
        km=length(label)
        if km is not None and km>=rules['minimum_general_adult_km']:slots.append(dict(code='km:'+str(km),km=km,name=label,date=day,audience='adult'))
    return dict(name=name,dates=[day,day],place=place,organizer='',regulation_links=[],provider='probeg',source_url=route['url'],source_rank=2,regUrl=route['url'],site=route['url'],kind=kind(name),slots=slots,state='unknown')


def regplace_max_age(limits,season):
    """Верхний возраст из «Ограничения» reg.place: «до 10 лет», «от 11 до 14 лет», «c 2017 по 2025 г. р.»."""
    if m:=re.search(r'\bдо\s+(\d{1,2})\s+лет',limits):return int(m[1])
    if m:=re.search(r'\b[cс]\s+(\d{4})\s+по\s+\d{4}\s*г',limits):return season-int(m[1])
    return None


def regplace(data,route,rules,now):
    """Карточка события reg.place (18.12.2026). Код дистанции — race_id площадки из кнопки выбора."""
    from pilot.primary_platforms import regplace as core
    from pilot.regplace import deadline,kilometres,text
    from pilot.registration_status import text_status
    facts=core(data,route);page=BeautifulSoup(data,'html.parser');intro=page.select_one('.event-page__intro')
    if facts['dates'][0]!=facts['dates'][1]:raise ValueError('Multi-day event needs explicit course days')
    cards=page.select('#races article.race-card');slots=[]
    for card in cards:
        title=text(card.select_one('.race-card__title'))
        button=card.select_one('a.race-card__button--primary[href]')
        code=re.search(r'[?&]race_id=(\d+)\b',button['href']) if button else None
        km=kilometres(card)
        if km is None:km=length(title)
        if not code or km is None or not 0<km<=1000:continue
        limits=text(card.select_one('.race-card__limits'))
        who=audience(title,km,rules,regplace_max_age(limits,rules['season']))
        if who=='unknown':continue
        slots.append(dict(code='race:'+code[1],km=km,name=title,date=facts['dates'][0],audience=who))
    url=route['url'];action=intro.select_one('.event-page__actions a.btn-cta[href]')
    closes=deadline(text(intro.select_one('.event-page__registration-note')))
    explicit={text_status(s) for s in intro.stripped_strings}-{None}
    can_register=(action is not None and text(action).startswith('Зарегистрироваться')
                  and action['href'] in (url+'/registration',url.removeprefix('https://reg.place')+'/registration')
                  and any('race-card--available' in c.get('class',[]) for c in cards))
    if can_register and not explicit and closes is not None and now<=closes:state='open'
    elif len(explicit)==1 and not can_register:state=explicit.pop()
    else:state='unknown'
    description=text(intro.select_one('.event-page__lead'))
    return dict(facts,provider='regplace',source_url=url,source_rank=1,regUrl=url,site=url,
                kind=kind(facts['name'],'',description),slots=slots,state=state)


def grom(data,route,rules,now):
    """Карточка события grom.place (23.12.2026). Код дистанции — disciplineIds из ссылки регистрации."""
    from pilot.grom import read
    from pilot.primary_platforms import grom as core
    facts=core(data,route);page=read(data,route['url']);slots=[]
    if facts['dates'][0]!=facts['dates'][1]:raise ValueError('Multi-day event needs explicit course days')
    for c in page['courses']:
        who=audience(c['name'],c['km'],rules,c['max_age'])
        if who=='unknown' and c['min_age'] is not None and c['min_age']>=18:who='adult'
        if who=='unknown':continue
        slot=dict(code=c['code'],km=c['km'],name=c['name'],date=facts['dates'][0],audience=who)
        if c['time']:slot['time']=c['time']
        if c['price'] is not None:slot['price']=c['price']
        if c['min_age'] is not None:slot['minAge']=c['min_age']
        if c['max_age'] is not None:slot['maxAge']=c['max_age']
        if c['relay']:slot['disciplineCode']='run-relay'
        # Женский старт не должен выглядеть обычной взрослой дистанцией.
        if c['sex']=='Ж' and who=='adult':slot['label']=f"{c['km']:g}".replace('.',',')+' км, женский старт'
        slots.append(slot)
    state='open' if page['registration'] and page['deadline'] and now.date().isoformat()<page['deadline'] else 'unknown'
    return dict(facts,provider='grom',source_url=route['url'],source_rank=1,regUrl=page['registration'] or route['url'],
                site=route['url'],kind=kind(facts['name']),slots=slots,state=state)


def extract(data,route,rules,now=None):
    now=now or datetime.now(timezone.utc)
    parser={'russiarunning':russiarunning,'racetime':racetime,'myrace':myrace,'ironstar':organizer,'zabeg':organizer,'probeg':probeg,'regplace':regplace,'grom':grom}.get(route['provider'])
    if parser is None:raise ValueError('Unsupported complete-card adapter')
    # Город ЗаБег.РФ из официального списка (20.12.2026): форматы Лиги Героев или площадка города.
    series=route.get('series')=='zabeg'
    if series and route['provider']=='zabeg':
        from pilot.zabeg_series import formats_card as parser
    card=parser(data,route,rules,now)
    if series:
        from pilot.zabeg_series import adjust
        card=adjust(card,route)
    from pilot.ascent import from_label
    from pilot.scope_policy import not_our_distance
    card['slots']=[s for s in card['slots'] if not not_our_distance(s['name'])]
    for slot in card['slots']:
        ascent=from_label(slot['name'])
        if ascent is not None and slot.get('audience')=='adult':slot['ascent']=ascent
    if not card['name'] or not card['place']:raise ValueError('Missing name or place')
    for text in [card['name'],card['place']]:
        if any(re.search(p,text,re.I) for p in rules['exclude_patterns']):raise ValueError('Excluded venue or virtual format')
    if not any(s.get('audience')=='adult' for s in card['slots']):raise ValueError('No explicit adult running distance')
    if any(datetime.fromisoformat(d).year!=rules['season'] for d in card['dates']):raise ValueError('Wrong season')
    if len({s['code'] for s in card['slots']})!=len(card['slots']):raise ValueError('Duplicate course identity')
    return card
