"""Bounded discovery, durable weekly numbers and reproducible complete additions."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta,date
import csv,json,re,os
from pathlib import Path
from pilot.auto_apply import digest,moscow_day
from pilot.discovery_primary import target,request
from pilot.candidate_cards import extract
from pilot import aggregator_links, calendar_duplicates, zabeg_series

from pilot.race_additions import next_race_id

IN_CALENDAR='Старт уже есть в календаре'
RULES=Path(__file__).with_name('new_race_rules.json')
# Серии, которые владелец решил не добавлять по дням (решение 18.12.2026). Вне new_race_rules.json:
# правка правил меняет rules_digest и ломает проверку уже добавленных карточек.
EXCLUDED_SERIES = {
    # На площадке «ФЕСТИВАЛЬ БЕГА _ ВЕРНЁМСЯ В НУЛЕВЫЕ _ 7 день», у ProBEG «Серия забегов «Фестиваль бега 2027» _ 7 день».
    r'фестиваль бега\b.*(?:\bнулевые|\b\d+\s*день\b)': 'Ежедневная серия «Фестиваль бега — вернёмся в нулевые» не добавляется по дням (решение владельца 18.12.2026)',
}


def excluded_series(*names):
    import re
    return next((reason for pattern, reason in EXCLUDED_SERIES.items()
                 if any(re.search(pattern, name or '', re.I) for name in names)), None)


def rules():
    value=json.loads(RULES.read_text(encoding='utf-8'))
    if value.get('version')!=1 or not 1<=value['max_additions_per_run']<=60 or not 1<=value['max_requests']<=100:raise ValueError('Invalid new-race rules')
    return value

def rows(text):return [r for r in csv.reader(text.lstrip('\ufeff').splitlines(),delimiter='|',quoting=csv.QUOTE_NONE) if r and not r[0].startswith('#')]

def event_identity(url):
    """Only event-specific platform URLs can establish identity without a title."""
    from urllib.parse import urlsplit,parse_qs
    from pilot.primary_platforms import route,reviewed_url
    if not isinstance(url,str) or not url:return None
    found=route(url)
    if found:
        return ('russiarunning',found['code'].casefold()) if found['provider']=='russiarunning' else (found['provider'],found['url'])
    parsed=urlsplit(url)
    if parsed.hostname=='reg.russiarunning.com' and parsed.path=='/api/events/detailedEvent' and reviewed_url(url):
        return ('russiarunning',parse_qs(parsed.query)['EventCode'][0].casefold())
    if (parsed.scheme=='https' and parsed.netloc=='iron-star.com' and not parsed.query and not parsed.fragment
            and re.fullmatch(r'/event/(?:manstar|ironlady)-[a-z0-9-]+-2027/?',parsed.path)):
        return ('ironstar',parsed.path.rstrip('/'))
    return None


def equivalent(card,row,detail=None):
    from pilot.check_sources import race_name_key,location_key
    detail=detail or {}
    card_keys={event_identity(card.get(k)) for k in ('source_url','regUrl','site')}-{None}
    urls=[*row[13:],detail.get('regUrl'),detail.get('newRaceSource',{}).get('route',{}).get('url')]
    existing_keys={event_identity(url) for url in urls}-{None}
    # Название в каталоге очищено (без года, заглавных, хвоста «город …»): сравниваем и исходное, и очищенное.
    names={race_name_key(card['name']),race_name_key(catalog_name(card))}
    from pilot.new_race_cleanup import place_name
    places={location_key(card['place']),location_key(place_name(card['place']))}
    return (bool(card_keys & existing_keys) or (race_name_key(row[8]) in names and location_key(row[9]) in places)
            # Один город серии источники называют по-разному: сверяются серия, город и дата.
            or zabeg_series.same_start([card['name']],card['place'],(card.get('dates') or [''])[0],row))


def same_days(card,row):
    """Сохранённая карточка могла устареть: без свежего чтения закрываем только при совпадении дней."""
    day=(card.get('dates') or [''])[0][5:]
    return row[1]<=day<=(row[2] or row[1])


def card_problems(card):
    """Почему карточку нельзя добавить автоматически (пустой список — можно).

    Неполная карточка не попадает на сайт: она уходит в недельный список с причиной.
    Организатор — частное лицо не мешает: сайт его имя не показывает.
    """
    from pilot.new_race_cleanup import place_name,place_problems,region_code
    problems=[]
    if not card.get('dates') or not all(card['dates']):problems.append('нет даты')
    if not place_name(card.get('place','')).strip():problems.append('нет места')
    elif region_code(card['place'])=='RU':problems.append('регион не определён по месту')
    if place_name(card.get('place','')).strip() and (odd:=place_problems(card['place'])):
        problems.append('место надо проверить: '+', '.join(odd))
    if not any(s.get('audience')=='adult' and 0<s.get('km',0)<=1000 for s in card.get('slots',[])):problems.append('нет взрослой дистанции')
    if not str(card.get('source_url','')).startswith('https://'):problems.append('нет ссылки на источник')
    return problems


def ensure_new(new,races,details):
    row=rows(new['row'])[0]
    card=dict(name=row[8],place=row[9],dates=['2027-'+row[1]],source_url=row[13],site=row[14] if len(row)>14 else '',regUrl=new['detail'].get('regUrl'))
    if any(equivalent(card,r,details.get(r[8],{})) for r in rows(races)):
        raise ValueError('Старт уже есть в календаре: совпал первоисточник или название и место')


def held_by_profile(existing_ids):
    """Старты с проверенным профилем страниц, чьи данные ещё не в каталоге (номер зарезервирован).

    Без этого автодобавление взяло бы тот же старт под следующим номером до PR с данными.
    """
    from pilot.race_additions import PAGE_PROVIDERS,profiles
    held={}
    for rid,profile in profiles().items():
        if profile.get('provider') not in PAGE_PROVIDERS or int(rid) in existing_ids:continue
        columns=profile['row'].split('|')
        for url in (profile.get('url'),profile['detail'].get('regUrl'),*columns[13:]):
            if identity:=event_identity(url):held[identity]=int(rid)
    return held


def allowed(card,config):
    if card['provider'] not in config['automatic_providers']+config['tier_a_providers']:return False
    if card['provider'] in config['tier_a_providers']:
        from pilot.owner_automation import priority_rows
        priority=json.loads(Path('pilot/organizer_priorities.json').read_text(encoding='utf-8'))
        existing=[dict(id=int(r[0]),name=r[8],organizer=r[10]) for r in rows(Path('work/races.txt').read_text(encoding='utf-8-sig'))]
        probe=dict(id=max(r['id'] for r in existing)+1,name=card['name'],organizer=card.get('organizer',''))
        return any(g['tier'] and any(r['id']==probe['id'] for r in g['races']) for g in priority_rows([*existing,probe],priority,strict=False))
    return card.get('source_rank')==1

def canonical_card(card):
    from hashlib import sha256
    card=deepcopy(card)
    # У форматов Лиги Героев свои коды дистанций; у страницы одного старта кода нет.
    hero=card.get('provider')=='zabeg' and all(zabeg_series.CODE.match(s.get('code','')) for s in card['slots'])
    if card.get('provider') in ('ironstar','zabeg') and not hero:
        if len(card['slots'])!=1:raise ValueError('Multi-course organizer page needs native course IDs')
        card['slots'][0]['code']='event-general'
    for row in card['slots']:
        if re.fullmatch(r'course:\d+',row.get('code','')):row['code']='label:'+sha256(row['name'].encode()).hexdigest()[:20]
    codes=[s.get('code') for s in card['slots']]
    if any(not isinstance(code,str) or not code for code in codes) or len(set(codes))!=len(codes):raise ValueError('Missing or duplicate native course identity')
    card['slots']=sorted(card['slots'],key=lambda row:row['code'])
    return card


def materialize(card,rid,day,route,*,owner=False,identity_version=2):
    from pilot import night_start
    if identity_version==2:card=canonical_card(card)
    elif identity_version!=1:raise ValueError('Unknown course identity version')
    config=rules()
    if not owner and not allowed(card,config):raise ValueError('Source is not eligible for automatic addition')
    if not any(s.get('audience')=='adult' and 0<s['km']<=1000 for s in card['slots']):raise ValueError('Adult running course missing')
    if any(re.search(p,card['name']+' '+card['place'],re.I) for p in config['exclude_patterns']):raise ValueError('Excluded format')
    first,last=card['dates']
    if not first<=last or any(date.fromisoformat(d).year!=config['season'] for d in (first,last)):raise ValueError('Wrong event season')
    def cell(value):
        value=str(value)
        if any(c in value for c in '|\r\n'):raise ValueError('Unsafe catalogue cell')
        return value
    from work.organizer_data import OrganizerRegistry
    from pilot.new_race_cleanup import common_platform_time,course_fields,organizer_name,place_name,region_code,tariff_name,tariff_variants
    # Известный реестру организатор — его короткое имя; неизвестный — без формы собственности и заглавных.
    org=' / '.join(e['name'] if not e['id'].startswith('name:') else organizer_name(e['name'])
                   for e in OrganizerRegistry.load().resolve(card.get('organizer','')))
    # Примечание не пишем: «известно — пишем, неизвестно — молчим». Регион — только по явному названию в месте.
    columns=[str(rid),first[5:],last[5:] if first!=last else '',region_code(card['place']),'','',card['kind'],'C',catalog_name(card),place_name(card['place']),org,'',
             '',card['source_url'],card['site']]
    variants=tariff_variants(card['slots'])
    dropped=sorted(code for codes in variants.values() for code in codes)
    shared_time=common_platform_time(card['slots'])
    slots=[]
    for sid,source in enumerate((s for s in card['slots'] if s['code'] not in dropped),1):
        slot={k:deepcopy(v) for k,v in source.items() if k not in ('code','audience')}
        if shared_time:slot.pop('time',None)
        slot.update(id=sid,legacyKeys=[[slot['km'],slot['name']]],sourceBinding=dict(source='new-race-'+str(rid),url=card['source_url'],code=source['code']))
        if source['audience']=='kids':slot['audience']='kids'
        # name — ключ для автоматики и календаря; на сайте показываем очищенный label.
        # Возраст из названия — в minAge/maxAge.
        shown=tariff_name(slot['name']) if source['code'] in variants else slot['name']
        slot.update(course_fields(shown,slot['km'],kids=source['audience']=='kids'))
        if shown!=slot['name']:slot.setdefault('label',shown)
        slots.append(slot)
    if len({(s['km'],s['name']) for s in slots})!=len(slots):raise ValueError('Ambiguous legacy course identity')
    night_start.hold_new(slots,first)  # ночное детское время — вопрос в очереди, а не публикация
    detail=dict(slots=slots,state=card['state'],regUrl=card['regUrl'],addedOn=day,newUntil=(date.fromisoformat(day)+timedelta(days=config['new_label_days'])).isoformat(),
        newRaceSource=dict(route=route,card_digest=digest(card),rules_digest=digest(config),owner=owner),useSlotDistances=True)
    if identity_version==2:detail['newRaceSource']['identity_version']=2
    # Ежедневная сверка не должна возвращать то, что при добавлении отброшено намеренно.
    if dropped:detail['newRaceSource']['dropped_variants']=dropped
    if shared_time:detail['newRaceSource']['platform_time_dropped']=True
    if card['source_rank']==2:detail['autopilotNotes']={'new-race':dict(kind='aggregator',field='event',slot_id=None,url=card['source_url'])}
    if card.get('regulation_links'):detail['regulationUrl']=card['regulation_links'][0]
    if place_name(card['place'])!=card['place']:detail['sourcePlace']=card['place']  # исходный адрес площадки — для проверки
    if detail['state']!='unknown':detail['registrationCheck']=dict(on=day,state=detail['state'],url=card['source_url'])
    return dict(row='|'.join(cell(c) for c in columns),detail=detail,distance_ids=list(range(1,len(slots)+1)))

def catalog_name(card):
    from pilot.new_race_cleanup import race_name
    return race_name(card['name'],card['place'])

def change(card,rid,day,route,checked_at,*,owner=False):
    card=canonical_card(card)
    new=materialize(card,rid,day,route,owner=owner)
    proof=dict(source='new-race-'+str(rid),rank=card['source_rank'],url=card['source_url'],checked_at=checked_at,value=new,decision='candidate')
    return dict(source_card=deepcopy(card),policy_version=2,race=catalog_name(card),race_id=rid,slot_id=None,subject='event',field='race_addition',old=None,new=new,
                start=card['dates'][0],end=card['dates'][1],evidence=[proof],selected=proof,tier_a=card['provider'] in rules()['tier_a_providers'])

def verify_card(new,rid,card,*,owner=False):
    detail=new['detail'];meta=detail['newRaceSource'];config=rules()
    if meta['rules_digest']!=digest(config) or meta['owner']!=owner:raise ValueError('Rules or owner consent changed')
    if card is not None and meta.get('identity_version',1)==2:card=canonical_card(card)
    if card is None or digest(card)!=meta['card_digest'] or materialize(card,rid,detail['addedOn'],meta['route'],owner=owner,identity_version=meta.get('identity_version',1))!=new:raise ValueError('Complete source card changed')
    return card


def verify(new,rid,*,fetch=request,owner=False):
    meta=new['detail']['newRaceSource']
    card=extract(fetch(meta['route']['url']),meta['route'],rules())
    return verify_card(new,rid,card,owner=owner)


def proposal_rows(proposals):
    """Заявки со ссылкой на знакомую площадку в формате строк очереди находок."""
    from pilot.calendar_discovery import dated
    rows = []
    for p in proposals:
        from pilot.proposal_queue import platform
        if not platform(p['source']):
            continue
        start = dated(p['date'])
        rows.append(dict(id='proposal:' + p['request_id'], revision=p['proposal_digest'], category='new',
                         field='date_range', status='pending', race=p['name'],
                         start=start or '',
                         proposal=dict(issue=p['issue'], request_id=p['request_id'],
                                       proposal_digest=p['proposal_digest']),
                         discovery_members=[dict(source='proposal', url=p['source'], name=p['name'],
                                                 place=p['place'], date=p['date'])]))
    return rows


def awaiting_merge(previous_auto,auto):
    """Новые старты последнего предложения, которое ещё не слито и не закрыто."""
    plan=auto.get('proposals',{}).get(previous_auto.get('current'),{})
    return set() if plan.get('outcome') else {c['race'] for c in plan.get('changes',[]) if c['field']=='race_addition'}


def calendar_identities(existing,details):
    """Адрес события на площадке → старты календаря, которые на нём уже записываются."""
    known={}
    for r in existing:
        detail=details.get(r[8],{})
        for url in [*r[13:],detail.get('regUrl'),detail.get('newRaceSource',{}).get('route',{}).get('url')]:
            if identity:=event_identity(url):known.setdefault(identity,[]).append(r)
    return known


def update(queue,previous,races,details,*,fetch=request,now=None,proposals=(),awaiting=(),pages=None):
    now=now or datetime.now(timezone.utc);stamp=now.isoformat();day=moscow_day(stamp).isoformat();config=rules()
    state=deepcopy(previous or dict(version=1,next_number=1,entries={}))
    existing=rows(races);rid=next_race_id(int(r[0]) for r in existing)-1;changes=[]
    candidates=[r for r in queue['entries'].values() if r.get('category') in ('new','ambiguous') and r.get('field')=='date_range' and (r.get('status')=='pending' or r['id'] in state['entries'])]
    # Заявки участников со ссылкой на знакомую площадку — те же правила, что у находок (16.12.2026).
    from_proposals=proposal_rows(proposals);candidates+=from_proposals
    # Закрытая или изменённая заявка больше не висит в недельном списке.
    for key in [k for k in state['entries'] if k.startswith('proposal:') and k not in {r['id'] for r in from_proposals}]:del state['entries'][key]
    for row in candidates:
        entry=state['entries'].setdefault(row['id'],dict(number=state['next_number'],id=row['id']))
        if entry['number']==state['next_number']:state['next_number']+=1
        entry.update(revision=row['revision'],race=row['race'],start=row['start'],place=row.get('discovery_members',[{}])[0].get('place',''),row=deepcopy(row))
    # Сливается только PR последнего прогона, поэтому старты из ещё не слитого предложения
    # перечитываются первыми и попадают в новое, а не ждут конца очереди чтения (22.12.2026).
    def waiting(r):
        entry=state['entries'][r['id']]
        return entry.get('disposition')=='automatic' and bool(entry.get('card')) and catalog_name(entry['card']) in awaiting
    selected=sorted(candidates,key=lambda r:(not waiting(r),state['entries'][r['id']].get('last_attempt',''),r['start'],r['id']))
    routes={};keys=[];official=None
    held=held_by_profile({int(r[0]) for r in existing})
    books=calendar_duplicates.catalogue(existing);matches={}
    def duplicate(entry,number):
        entry.update(disposition='closed',reason=IN_CALENDAR+(f': №{number}' if number else ''),duplicate_of=number)
        entry.pop('similar',None)
    # Карточка grom.place уже в каталоге: другая дата у агрегатора не делает старт новым.
    published={identity for r in existing for url in r[13:] if (identity:=event_identity(url)) and identity[0]=='grom'}
    def resolve(route):
        nonlocal official
        if official is None:
            # Список читается один раз за прогон; не ответил — все города серии ждут следующего.
            try:official=zabeg_series.listing(fetch(zabeg_series.LIST_URL)),None
            except Exception as error:official=None,'Официальный список серии не прочитан: '+str(error)[:120]
        if official[1]:raise ValueError(official[1])
        return zabeg_series.resolve(route,official[0])
    if pages:aggregator_links.collect(state['entries'],candidates,pages,day)
    known=calendar_identities(existing,details)
    for row in selected:
        entry=state['entries'][row['id']]
        entry['row']=row=dict(aggregator_links.with_links(entry['row'],entry))
        if row.get('start') and row['start']<day and entry.get('disposition')!='added':
            entry.update(disposition='closed',reason='Дата старта уже прошла');entry.pop('card',None);continue
        members=row.get('discovery_members',[])
        names=[row.get('race') or '',*(m.get('name') or '' for m in members)]
        entry.pop('similar',None);entry.pop('duplicate_of',None)
        if series:=next((r for m in members for r in existing if zabeg_series.same_start(names,m.get('place',''),row.get('start'),r)),None):
            duplicate(entry,int(series[0]));entry.pop('card',None);continue
        # «Уже в календаре» проверяется до ссылки на площадку и без неё (29.12.2026).
        match=matches[row['id']]=calendar_duplicates.find(row.get('race'),row.get('start'),entry['place'],books,
                                                          urls=[m.get('url') for m in members])
        certain=match.races[0] if match and match.level=='certain' else None
        if match and not certain:entry['similar']=calendar_duplicates.label(books,match.races)
        route=target(row)
        if route and route['provider']=='zabeg':
            try:route=resolve(route)
            except ValueError as error:
                if certain:duplicate(entry,certain)
                else:entry.update(disposition='weekly',reason=str(error))
                entry.pop('card',None);continue
        if reason:=excluded_series(row.get('race'),*(m.get('name') for m in row.get('discovery_members',[]))):
            entry.update(disposition='closed',reason=reason);continue
        # Связь с заявкой едет в newRaceSource.route: по ней сайт выдаёт подтверждение и задача закрывается.
        if route and row.get('proposal'):route=dict(route,proposal=deepcopy(row['proposal']))
        if route and (number:=held.get(event_identity(route.get('url')))) is not None:
            entry.update(disposition='closed',reason=f'Ждёт PR с данными по проверенному профилю №{number}');entry.pop('card',None);continue
        if route and route['provider']=='grom' and event_identity(route['url']) in published:
            duplicate(entry,certain);entry.pop('card',None);continue
        # То же событие площадки уже в календаре в эти дни — читать карточку незачем.
        if route and route['provider'] in ('russiarunning','myrace','racetime','regplace','grom','ironstar'):
            day_month=(row.get('start') or '')[5:]
            if number:=next((int(r[0]) for r in known.get(event_identity(route.get('url')),[])
                             if r[1]<=day_month<=(r[2] or r[1])),None):
                duplicate(entry,number);entry.pop('card',None);continue
        if route and route['provider']=='children':entry.update(disposition='closed',reason='Только детский старт');continue
        if route and route['provider'] in config['automatic_providers']+config['tier_a_providers'] and len(routes)<config['max_requests']:
            routes[row['id']]=route;keys.append(row['id'])
        # Карточка площадки, прочитанная раньше, совпадает с календарём и без свежего чтения.
        elif number:=certain or next((int(r[0]) for r in existing if entry.get('card') and same_days(entry['card'],r)
                                      and equivalent(entry['card'],r,details.get(r[8],{}))),None):
            duplicate(entry,number)
        # Закрытое как повтор возвращается, если старт убрали из календаря или перенесли.
        elif entry.get('disposition') not in ('automatic','closed','added') or str(entry.get('reason','')).startswith(IN_CALENDAR):
            # Причина прошлой попытки чтения остаётся видна, пока старт ждёт следующей очереди (18.12.2026).
            reason=(NO_PLATFORM if not route or route['provider'] not in config['automatic_providers']+config['tier_a_providers']
                    else entry['reason'] if entry.get('last_attempt') and entry.get('reason') and not entry['reason'].startswith(IN_CALENDAR) else 'Полная карточка первоисточника пока не подтверждена')
            entry.update(disposition='weekly',reason=reason)
    def read(key):
        route=routes[key]
        try:return key,extract(fetch(route['url']),route,config,now),None
        except Exception as error:return key,None,str(error)
    with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(read,keys))
    results.sort(key=lambda item:(not (item[1] and item[1]['provider'] in config['tier_a_providers']),state['entries'][item[0]]['start'],item[0]))
    for key,card,error in results:
        entry=state['entries'][key];entry.update(last_attempt=stamp,route=routes[key])
        match=matches.get(key);certain=match.races[0] if match and match.level=='certain' else None
        if error:
            entry.pop('card',None)
            if certain:duplicate(entry,certain)
            else:entry.update(disposition='weekly',reason=error)
            continue
        entry['card']=card
        if reason:=excluded_series(card['name']):entry.update(disposition='closed',reason=reason);continue
        found=calendar_duplicates.find(card['name'],(card.get('dates') or [''])[0],card['place'],books,urls=[card.get('source_url')])
        listed=certain or (found.races[0] if found and found.level=='certain' else None)
        if routes[key].get('direct') and card['dates'][0]!=routes[key].get('date'):
            # Даты разошлись, но старт по названию, дню и месту уже в календаре.
            if listed:duplicate(entry,listed);continue
            where='официальным списком серии' if routes[key].get('series') else 'карточкой агрегатора'
            entry.update(disposition='weekly',reason='Дата на площадке расходится с '+where);continue
        same=next((int(r[0]) for r in existing if equivalent(card,r,details.get(r[8],{}))),None)
        if not same and found and found.level=='certain':same=found.races[0]
        # Название у агрегатора совпало с календарём однозначно, а площадка назвала тот же старт иначе.
        if not same and certain and card['dates'][0]==entry['start']:same=certain
        if same:duplicate(entry,same);continue
        if found:entry['similar']=calendar_duplicates.label(books,found.races)
        if any(equivalent(card,rows(c['new']['row'])[0],c['new']['detail']) for c in changes):entry.update(disposition='closed',reason='Повтор той же карточки');continue
        seen=state['entries'][key]['row']
        if not routes[key].get('series') and zabeg_series.MARKER.search(' '.join([card['name'],seen.get('race') or ''])):
            entry.update(disposition='weekly',reason=zabeg_series.NOT_OFFICIAL);continue
        if catalog_name(card) in details:entry.update(disposition='weekly',reason='Название занято: нужна точная привязка');continue
        if problems:=card_problems(card):entry.update(disposition='weekly',reason='Карточка неполная: '+', '.join(problems));continue
        if allowed(card,config) and len(changes)<config['max_additions_per_run']:
            try:proposed=change(card,rid+1,day,routes[key],stamp)
            except ValueError as error:
                entry.update(disposition='weekly',reason=str(error));continue
            rid+=1;changes.append(proposed);entry.update(disposition='automatic',reason='Полная карточка ранга 1')
        else:entry.update(disposition='weekly',reason='Следующая партия или источник вне автоматических критериев')
    for row in candidates:
        entry=state['entries'][row['id']]
        if row.get('race_id') is not None and not entry.get('card') and not entry.get('duplicate_of'):
            entry.update(disposition='weekly',reason='Неоднозначное сопоставление с существующим стартом; автоперенос без первоисточника запрещён')
        row.update(status='resolved',resolved_by='new-races-v1',new_race_disposition=entry.get('disposition','weekly'))
    from collections import Counter
    state.update(checked_at=stamp,counts=dict(Counter(e.get('disposition','weekly') for e in state['entries'].values())))
    return state,changes

NO_PLATFORM='Нет ссылки на знакомую площадку регистрации'


def shown_reason(entry):
    if not entry.get('similar'):return entry['reason']
    text='Похоже на '+entry['similar']
    return text if entry['reason']==NO_PLATFORM else text+'. '+entry['reason']


def grouped(entries):
    """Один новый старт из разных агрегаторов — одной строкой, номера остаются у каждого."""
    groups=[]
    for entry in entries:
        for group in groups:
            first=group[0]
            if shown_reason(first)==shown_reason(entry) and calendar_duplicates.same_find(first,entry):
                group.append(entry);break
        else:groups.append([entry])
    return groups


SECTIONS=(
    ('Прочитаны, но не добавлены','Здесь есть конкретная причина: неполная карточка, ошибка чтения или особый формат.'),
    ('Возможные повторы','Явные повторы сборщик закрывает сам. Это подсказки о менее похожих стартах; отвечать на них не нужно.'),
    ('Ждут ссылку на регистрацию','Делать ничего не нужно: сборщик дочитывает карточки агрегаторов и добавит старт, когда появится ссылка на площадку.'),
)


def section(entry):
    if entry.get('similar'):return 1
    return 2 if entry['reason']==NO_PLATFORM else 0


def render(state):
    from pilot.review_queue import table_cell,safe_link
    entries=sorted((e for e in state.get('entries',{}).values() if e.get('disposition')=='weekly'),key=lambda e:e['number'])
    lines=['# Найдено, не добавлено: '+str(len(entries)),'','Ответ в #41: `добавить 4, 7`. Номера постоянные; перед PR карточка проверяется заново.']
    groups=grouped(entries)
    for index,(title,intro) in enumerate(SECTIONS):
        chosen=[g for g in groups if section(g[0])==index]
        if not chosen:continue
        lines+=['','## '+title+': '+str(sum(len(g) for g in chosen)),'',intro,'','| № | Дата | Старт · место | Источник | Причина |','|---:|---|---|---|---|']
        for group in chosen:
            e=group[0]
            urls=sorted({m['url'] for item in group for m in item['row'].get('discovery_members',[])})
            links=' · '.join('[источник]('+safe_link(u)+')' for u in urls)
            numbers=', '.join(str(item['number']) for item in group)
            lines.append('| '+numbers+' | '+table_cell(e['start'])+' | '+table_cell(e['race']+' · '+e['place'])+' | '+links+' | '+table_cell(shown_reason(e))+' |')
    return '\n'.join(lines)+'\n'

def package_candidates(changes, additions, executor):
    """Reconsider capacity-deferred notes when the new starts change the package."""
    planned_notes = {c['race_id'] for c in changes if c['field'] == 'source_notes'}
    deferred_notes = {}
    remaining_executor = []
    for c in executor:
        if changes and c['field'] == 'source_notes' and c.get('deferred_by_run_limit'):
            if c['race_id'] not in planned_notes:
                deferred_notes[c['race_id']] = {
                    key: value for key, value in c.items() if key not in ('reason', 'deferred_by_run_limit')
                }
        else:
            remaining_executor.append(c)
    return [*changes, *additions, *deferred_notes.values()], remaining_executor


def prepare():
    from pilot.auto_apply_live import patch_data,plan_id,render_body,git
    from pilot.autopilot import classify
    folder=Path('.pilot')
    def load(name,default):
        p=folder/name;return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default
    queue=load('review-state.json',{});details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'));races=Path('work/races.txt').read_text(encoding='utf-8-sig')
    from pilot.proposal_queue import load as load_proposals
    auto=load('auto-state.json',{})
    state,additions=update(queue,load('previous-new-races.json',{}),races,details,proposals=load_proposals(folder/'proposals.json'),
                           awaiting=awaiting_merge(load('previous-auto-state.json',{}),auto),pages=request)
    old=auto.get('current');plan=auto.get('proposals',{}).get(old,{})
    candidates, earlier_executor = package_candidates(
        plan.get('changes', []), additions, load('auto-preview.json', {}).get('executor', [])
    )
    # День пакета — день прогона: карточки могли читать уже после полуночи.
    run_day=load('report.json',{}).get('day') or moscow_day(state['checked_at']).isoformat()
    preview=classify(candidates,day=run_day,auto_apply=os.environ.get('AUTO_APPLY','off'),history=auto.get('history',[]))
    from pilot.proposal_validation import partition,write_executor
    from pilot.check_sources import load_baselines
    accepted,refused=partition(load('report.json',{}),preview['automatic'],load_baselines(),details,races)
    preview['automatic']=accepted
    preview.setdefault('executor',[]).extend(earlier_executor)
    preview['executor'].extend(refused)
    write_executor(folder,preview['executor'])
    selected={c['race'] for c in preview['automatic'] if c['field']=='race_addition'}
    for entry in state['entries'].values():
        if entry.get('disposition')=='automatic' and (not entry.get('card') or catalog_name(entry['card']) not in selected):entry.update(disposition='weekly',reason='Автоприменение выключено или партия отложена')
    from collections import Counter
    state['counts']=dict(Counter(e['disposition'] for e in state['entries'].values()))
    auto['current']='';(folder/'auto-key.txt').unlink(missing_ok=True)
    if preview['automatic']:
        files=patch_data(preview['automatic'],details,races)
        plan=dict(base_sha=git('rev-parse','HEAD'),changes=preview['automatic'],files={p:digest(t) for p,t in files.items()})
        key=plan_id(plan)
        if not auto.get('proposals',{}).get(key,{}).get('outcome'):
            auto.setdefault('proposals',{})[key]=plan;auto['current']=key
            output=folder/'auto';output.mkdir(exist_ok=True)
            for p,t in files.items():(output/Path(p).name).write_text(t,encoding='utf-8')
            (output/'body.md').write_text(render_body(plan,os.environ.get('RUN_URL','')),encoding='utf-8');(folder/'auto-key.txt').write_text(key+'\n',encoding='ascii')
    for name,value in [('new-races.json',state),('review-state.json',queue),('auto-state.json',auto),('auto-preview.json',preview)]: (folder/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (folder/'new-races.md').write_text(render(state),encoding='utf-8')
    from pilot.review_queue import render_queue
    (folder/'review-queue.md').write_text(render_queue(queue)+'\n[Исполнителю: неподтверждённые правки](preflight-rejections.md)\n',encoding='utf-8')
    from pilot.queue_health import record
    record(folder,load('report.json',{}),queue,preview)
    from pilot.autopilot_metrics import record as record_metrics
    record_metrics(folder,queue)
    from pilot.owner_automation import generate
    generate(folder/'OWNER-AUTOMATION.md',enabled=os.environ.get('AUTO_APPLY','unknown'),saved=dict(queue=queue,new_races=state,auto_state=auto,tier_health=load('tier-health.json',{})))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:out.write('auto_id='+auto['current']+'\n')

if __name__=='__main__':prepare()
