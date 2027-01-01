"""Public course prices: exact identity, stable IDs and explicit tariff periods."""
from collections import defaultdict
from datetime import date,datetime,timedelta
from functools import partial
import json,re
from pathlib import Path
from urllib.parse import urlsplit,unquote
from bs4 import BeautifulSoup

CONFIG=Path(__file__).with_name('commercial_sources.json')
def config():return json.loads(CONFIG.read_text(encoding='utf-8'))
def text(node):return ' '.join(node.get_text(' ',strip=True).split()) if node else ''
def key(value):
    from pilot.check_sources import race_name_key
    return race_name_key(value)

def course(label,km,baseline,*,sid=None):
    from work.course_data import is_relay_course
    from pilot.course_identity import reviewed_slot,slot_by_id
    slot=slot_by_id(baseline,sid) if sid is not None else reviewed_slot(baseline,'price_rub',label)
    slots=[slot] if slot else []
    if len(slots)!=1:return None
    slot=slots[0]
    if km is not None and slot['km']!=km:return None
    if is_relay_course(slot) and not re.search(r'за команду|за эстафету|per team',label,re.I):return None
    if re.search(r'детск|\bkids?\b',label,re.I) and slot.get('audience')!='kids':return None
    return slot

def periods(value):
    """Only fully specified dates. Never infer a year from a price or month."""
    found=re.findall(r'\b(?:20\d{2}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]20\d{2})\b',value)
    if len(found)!=2:raise ValueError('Tariff needs two explicit dates')
    def day(raw):return date.fromisoformat(raw) if '-' in raw else datetime.strptime(raw.replace('/','.'),'%d.%m.%Y').date()
    first,last=map(day,found)
    if first>last:raise ValueError('Inverted tariff period')
    return first.isoformat(),last.isoformat()

def matrix(page,baseline,bindings=None):
    """Dated price matrices with individually named course columns."""
    from pilot.check_sources import price_value
    observations=[]
    for table in page.select('table'):
        rows=table.select('tr')
        if len(rows)<2:continue
        headers=[text(n) for n in rows[0].find_all(['th','td'],recursive=False)]
        mapped=[course(h,None,baseline,sid=(bindings or {}).get(h)) for h in headers[1:]]
        if not mapped or any(s is None for s in mapped):continue
        if len({s['id'] for s in mapped})!=len(mapped):continue
        seen=[]
        for row in rows[1:]:
            cells=[text(n) for n in row.find_all(['td','th'],recursive=False)]
            if len(cells)!=len(headers):raise ValueError('Incomplete dated tariff matrix')
            first,last=periods(cells[0])
            if last>baseline['dates'][1] or any(first<=end and start<=last for start,end in seen):raise ValueError('Overlapping or out-of-season tariffs')
            seen.append((first,last))
            for slot,amount in zip(mapped,cells[1:]):observations.append((slot,price_value(amount),dict(valid_from=first,valid_through=last)))
    return observations

def price_fields(observations,baseline,*,proof,today=None):
    from pilot.check_sources import make_field,unavailable_field
    groups=defaultdict(list)
    for slot,amount,period in observations:groups[slot['id']].append((slot,amount,period))
    result=[]
    for sid,rows in groups.items():
        current=[row for row in rows if not row[2]]
        if len({amount for _,amount,_ in current})>1:
            result.append(dict(unavailable_field('price_rub','Несколько цен для одного ID; вариант комплекта не выбран'),slot_id=sid));continue
        unique={}
        for slot,amount,period in rows:unique[(amount,json.dumps(period,sort_keys=True))]=(slot,amount,period)
        for slot,amount,period in unique.values():
            result.append(dict(make_field('price_rub',amount,slot.get('price'),proof,slot.get('name') or str(slot['km'])+' км'),slot_id=sid,slot_km=slot['km'],explicit=True,tariff_verified=bool(period),**period))
    from pilot.price_periods import price_deadline_fields
    from pilot.check_sources import MOSCOW
    result=price_deadline_fields(result,baseline,today or datetime.now(MOSCOW).date())
    return result or [dict(unavailable_field('price_rub','Нет опубликованных однозначных цен дистанций'),not_published=True)]

def parse_rr(data,baseline,*,event):
    from pilot.check_sources import price_value,show_date,ROAD_LENGTHS
    page=BeautifulSoup(data,'html.parser')
    if key(text(page.select_one('#sub-header h1')))!=key(event['title']):raise ValueError('Registration title changed')
    date_field=show_date(text(page.select_one('.event-date')),baseline)
    observations=[];states=[]
    for row in page.select('.distance-registration table.registration tr.info'):
        label=text(row.select_one('.event-name'));heading=text(row.select_one('td.text-left h4'))
        if not re.search(r'Бег|Трейл|Run|Trail',heading,re.I) or re.search(r'виртуальн|онлайн|online|пожертв',label,re.I):continue
        m=re.search(r'(\d+(?:[.,]\d+)?)\s*(км|km|м)\b',heading,re.I)
        km=float(m[1].replace(',','.'))/(1000 if m[2]=='м' else 1) if m else None
        km=ROAD_LENGTHS.get(km,km)
        anchor=row.select_one('.action-button a[href]');code=None
        if anchor:
            url=urlsplit(anchor['href']);parts=url.path.strip('/').split('/')
            if url.hostname not in ('russiarunning.com','reg.russiarunning.com',*event.get('registration_hosts',[])) or url.scheme!='https' or url.username or url.password or len(parts)!=3 or parts[0]!=event['code'] or parts[2].lower()!='register':raise ValueError('Course action belongs to another event')
            code=unquote(parts[1])
        rule=event.get('course_map',{}).get(code,{})
        if rule:
            if rule['reported_km']!=km or key(rule['name'])!=key(label):continue
            km=rule.get('km',km)
        slot=course(label,km,baseline,sid=rule.get('id'))
        if slot is None:continue
        cells=row.select('td.text-center');prices=[n for cell in cells if re.search(r'Стоимость|Cost|Price',text(cell.select_one('h4')),re.I) for n in cell.select('span.main-color')]
        if len(prices)==1:
            amount=text(prices[0])
            try:amount=0 if amount.casefold()=='бесплатно' else price_value(amount)
            except ValueError:continue
            observations.append((slot,amount,{}))
        availability=' '.join(text(cell) for cell in cells if re.search(r'Свободных мест|Available',text(cell.select_one('h4')),re.I)).casefold()
        if anchor and re.search(r'есть места|[1-9]\d*\s*мест',availability):states.append('open')
    observations+=matrix(page,baseline)
    fields=price_fields(observations,baseline,proof='Опубликованная стоимость конкретного билета RussiaRunning')
    # The API remains the primary status reader. HTML only confirms explicit controls.
    if states:
        from pilot.check_sources import make_field
        fields.append(dict(make_field('registration','open',baseline.get('state'),'Есть места и действующая ссылка регистрации дистанции'),explicit=True))
    return [date_field,*fields]

def parse_myrace(data,baseline,*,event,today=None):
    from pilot.check_sources import myrace_dates,price_value,make_field
    from pilot.registration_status import text_status
    page=BeautifulSoup(data,'html.parser');header=page.select_one('.event-header');titles=header.select('.heading-huge,.heading-medium') if header else []
    if len(titles)!=1 or key(text(titles[0]))!=key(event['title']):raise ValueError('MyRace identity changed')
    dates=myrace_dates(text(header.select_one('a.text-large')))
    if event.get('required_course_text') and not re.search(event['required_course_text'],text(page),re.I):raise ValueError('Explicit course-length binding disappeared')
    heading=next((h for h in page.select('.event-details__title') if text(h) in ('Активности','Activities')),None)
    block=heading.find_next_sibling('div') if heading else None
    if block is None:raise ValueError('Activity table missing')
    observations=[]
    for row in block.select('.event-details-amount'):
        cells=row.find_all('div',recursive=False)
        if len(cells)!=2:raise ValueError('Malformed activity amount row')
        label=text(cells[0]);rule=event.get('bindings',{}).get(label)
        if rule is None:continue
        slot=course(label,rule['km'],baseline,sid=rule['id'])
        if slot is None or slot.get('name')!=rule['name']:raise ValueError('Bound course identity changed')
        try:amount=price_value(text(cells[1]))
        except ValueError:continue
        observations.append((slot,amount,{}))
    observations+=matrix(page,baseline)
    fields=price_fields(observations,baseline,proof='Именная активность и её опубликованный взнос MyRace')
    states={text_status(text(n)) for n in page.select('a.push-right,span.push-right,.event-header .badge,.event-status')} - {None}
    from pilot.registration_status import myrace_state,description_text
    state,announced=myrace_state(states,description_text(page.select_one('.event-about')))
    if state:
        from pilot.check_sources import MOSCOW,unavailable_field
        today=today or datetime.now(MOSCOW).date()
        if today.isoformat()>dates[1]:state='closed'
        if state=='open' and baseline.get('deadline') and today.isoformat()>baseline['deadline']:fields.append(unavailable_field('registration','Открытая регистрация противоречит опубликованному сроку календаря'))
        else:fields.append(dict(make_field('registration',state,baseline.get('state'),announced or 'Явный статус MyRace'),explicit=True))
    return fields

def rr_zero_tariff(price):
    return (price.get('PriceRuleType') == 0 and not price.get('PricePeriods')
            and price.get('HasCommission') is False
            and all(type(price.get(k)) in (int, float) and price[k] == 0
                    for k in ('Price', 'BasePrice')))


def rr_free_confirmations(profile, metadata, records, prices, baseline):
    """Только подтверждение уже записанного нуля по проверенному описанию."""
    from pilot.check_sources import unavailable_field

    # Ограничение льготы может находиться и за пределами блока стоимости.
    if not profile or not records or records[0].get('programme_sha256') != profile['programme_sha256']:
        return []
    ids = [r.get('id') for r in metadata['races']]
    if not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        return []
    lines = list(BeautifulSoup(metadata['descriptionHtml'], 'html.parser').stripped_strings)
    heading = 'Стоимость участия:'
    if lines.count(heading) != 1:
        return []
    start = lines.index(heading) + 1
    statements = lines[start:start + len(profile['courses'])]
    result = []
    for rule in profile['courses']:
        sid, km = rule['id'], rule['km']
        statement = f'{km} км – бесплатно'
        slot = course(statement, km, baseline, sid=sid)
        if not slot or slot.get('price') != 0 or statement not in statements:
            continue
        # Требуем полный набор проверенных вариантов, включая все возрасты.
        codes = set(rule['codes'])
        rows = [r for r in metadata['races'] if r.get('distance') == km]
        mapped = {r['code'] for r in records if r.get('catalog_id') == sid
                  and r.get('reviewed_original') and not r.get('mapping_changed')}
        if (mapped != codes or {r.get('code') for r in rows} != codes or len(rows) != len(codes)
                or any(r.get('disableRegistration') is not True for r in rows)):
            continue
        if not all(rr_zero_tariff(prices.get(r['id'], {})) for r in rows):
            result.append(dict(unavailable_field('price_rub', 'Тарифы билетов не подтверждают бесплатность из описания'),
                               slot_id=sid, slot_km=km))
            continue
        proof = f'Описание организатора RussiaRunning, «Стоимость участия»: {statement}. Регистрация билетов отключена.'
        result.extend(price_fields([(slot, 0, {})], baseline, proof=proof))
    return result


def parse_rr_api(data,baseline,*,event,companion,now=None):
    from pilot.check_sources import parse_russiarunning_api,KITS,make_field,unavailable_field
    from pilot.course_identity import bind_inventory,slot_by_id
    from pilot.platform_routes import route
    from work.course_data import is_relay_course
    metadata=json.loads(companion)
    if metadata.get('id')!=event['event_id'] or metadata.get('code')!=event['code']:raise ValueError('Price event identity changed')
    # This call validates every observed day, course code and reviewed override.
    api_fields=parse_russiarunning_api(companion,baseline,code=event['code'],course_map=event.get('course_map'),now=now)
    inventories=[f for f in api_fields if f['field']=='course_inventory' and isinstance(f['observed'],list)]
    if len(inventories)!=1:raise ValueError('Fresh course identity is unavailable')
    payload=json.loads(data)
    if not isinstance(payload,list):raise ValueError('Invalid public price response')
    if any(not isinstance(b,dict) for b in payload):raise ValueError('Malformed price batch')
    batches=[b for b in payload if b.get('EventId')==metadata['id']]
    if len(batches)!=1:raise ValueError('Missing or repeated price event')
    prices=batches[0].get('RacePrices')
    if not isinstance(prices,list) or any(not isinstance(p,dict) or not isinstance(p.get('RaceId'),str) for p in prices) or len({p.get('RaceId') for p in prices})!=len(prices):raise ValueError('Missing or repeated price course')
    if any(type(p.get('PriceRuleType')) is not int or p['PriceRuleType'] not in range(8) for p in prices):raise ValueError('Public price rule schema changed')
    by_id={p['RaceId']:p for p in prices};by_code={r['code']:r for r in metadata['races']}
    canonical = route(f"https://reg.russiarunning.com/event/{event['code']}")
    bound_ids = defaultdict(set)
    if canonical:
        # Both readers fetch the same event metadata. An exact source binding
        # still identifies the ticket when the API has no adult/child label.
        source_names = {f"new-race-{baseline.get('id')}", f"russiarunning-commerce-{baseline.get('id')}"}
        bindings = [s.get('sourceBinding', {}) for s in baseline['slots']]
        for source in {b['source'] for b in bindings if b.get('source') in source_names
                       and b.get('url') == canonical['url']}:
            bound = bind_inventory(inventories[0], dict(
                baseline, _binding_source=source, _binding_url=canonical['url']), admitted=True)['observed']
            for record in bound:
                slot = slot_by_id(baseline, record.get('catalog_id'))
                if slot and slot.get('sourceBinding') == dict(source=source, url=canonical['url'], code=record['code']):
                    bound_ids[record['code']].add(slot['id'])
    observations=[]
    def amount(value):
        if type(value) not in (float,int) or not 0<=value<=100_000_000 or not float(value).is_integer():raise ValueError('Unsupported ruble amount')
        return int(value)
    bindings = event.get('price_bindings', {})
    for record in inventories[0]['observed']:
        if record.get('mapping_changed') or record.get('exclude_from_catalogue') or record.get('km') is None:continue
        # Inventory groups shirt variants into one course. A reviewed binding
        # names the exact basic ticket whose price represents that course.
        matches = [v['code'] for v in record.get('variants', ()) if v['code'] in bindings]
        if len(matches) > 1:
            continue
        code = matches[0] if matches else record['code']
        rule = bindings.get(code)
        row = by_code.get(code)
        if row is None or row.get('isVirtualRace') is True or row.get('disableRegistration') is True:continue
        if rule:
            if row['id'] != code or row['name'] != rule['ticket'] or row['distance'] != rule['km']:
                continue
        elif KITS.search(row['name']):
            continue
        price=by_id.get(row['id'])
        if price is None:continue
        ids = bound_ids[code] | ({rule['id']} if rule else set())
        if len(ids) > 1 or (ids and record.get('catalog_id') not in (None, *ids)):
            continue
        slot=course(record['name'],record['km'],baseline,
                    sid=record.get('catalog_id') or next(iter(ids),None))
        if slot is None or (rule and slot.get('name') != rule['name']):continue
        if re.search(r'командн|эстафет|\bteam\b|\brelay\b',row['name'],re.I) and not is_relay_course(slot):continue
        # Personal discounts, user-dependent and arbitrary cart rules are not an anonymous public tariff.
        if price.get('PriceRuleType') not in (0,1,4,5):continue
        current=amount(price['Price']);periods=[]
        for period in price.get('PricePeriods') or []:
            if period.get('RuleType')!=4:continue
            first,last=(datetime.fromisoformat(period[k].replace('Z','+00:00')) for k in ('FromDate','ToDate'))
            # Source UI prints inclusive calendar dates. Do not claim a whole day at a midday boundary.
            if first.time().replace(tzinfo=None)!=datetime.min.time() or last.strftime('%H:%M')!='23:59':continue
            first,last=first.date().isoformat(),last.date().isoformat()
            if first>last or last>baseline['dates'][1] or any(first<=p['valid_through'] and p['valid_from']<=last for _,_,p in periods):raise ValueError('Invalid or overlapping dated tariffs')
            periods.append((slot,amount(period['Price']),dict(valid_from=first,valid_through=last)))
        if periods:
            from pilot.check_sources import MOSCOW
            today=(now or datetime.now(MOSCOW)).astimezone(MOSCOW).date().isoformat()
            active=[a for _,a,p in periods if p['valid_from']<=today<=p['valid_through']]
            if active and active!=[current]:raise ValueError('Current price conflicts with dated tariff')
            observations.extend(periods)
            if not active:observations.append((slot,current,{}))
        else:observations.append((slot,current,{}))
    free = rr_free_confirmations(event.get('free_courses'), metadata, inventories[0]['observed'], by_id, baseline)
    if observations or not free:
        api_fields.extend(price_fields(observations,baseline,proof='Публичная цена физлица RussiaRunning; UUID билета проверен свежим описанием события'))
    return [*api_fields, *free]


def golden_tariffs(body,first,last):
    """Индивидуальные взносы страницы goldenultra.ru: [(первый день, последний день, текст списка)].

    Кроме взноса без даты организатор публикует «Размер регистрационного взноса с ДД месяц ГГГГ
    года составляет». Первый и последний день окна регистрации неполные и в сроки не входят.
    Корпоративные блоки пропускаются. Всё, что нельзя прочитать однозначно, — ValueError: вопрос.
    """
    from pilot.check_sources import MONTHS
    dated=r'\s+с\s+(\d{1,2})\s+([а-яё]+)\s+(20\d{2})\s*(?:года|г\.)'
    heading=r'Размер\s+регистрационного\s+взноса'
    month='(?:'+'|'.join(MONTHS)+r')\b'
    since=r'\b(?:с|со|после)\s+\d{1,2}(?:\s+'+month+r'|[./]\d{1,2})'
    amount=r'[-–—:]\s*\d[\d ]*\s*(?:руб|р\b|₽)'
    company=(r'(?:'+dated+r')?\s+для\s+юридических\s+лиц(?:\s+и\s+Индивидуальных\s+Предпринимателей)?'
             r'(?:'+dated+r')?\s+составляет')
    known=[]
    mentions=[m.start() for m in re.finditer(heading,body,re.I)]
    blocks={}
    for index,at in enumerate(mentions):
        chunk=body[at:mentions[index+1] if index+1<len(mentions) else len(body)]
        tail=re.sub('^'+heading,'',chunk,flags=re.I)
        offset=at+len(chunk)-len(tail)
        if match:=re.match(company,tail,re.I):
            known.append((at,offset+match.end()));continue
        match=re.match(r'(?:'+dated+r')?\s+составляет\s*:?',tail,re.I)
        if not match:
            if re.search(r'\b(?:с|со|после)\s+\d|'+month+'|'+amount,tail[:160],re.I):raise ValueError('Заголовок взноса не распознан')
            continue
        known.append((at,offset+match.end()))
        if match[1]:
            if match[2].lower() not in MONTHS:raise ValueError('Дата взноса не читается')
            start=date(int(match[3]),MONTHS.index(match[2].lower())+1,int(match[1]))
            if not first<start<last:raise ValueError('Дата взноса вне окна регистрации')
        else:start=first+timedelta(days=1)
        if start in blocks:raise ValueError('Два взноса с одной даты')
        block=re.split(r'При регистрации на Экспо|При наличии свободных|Заявки на участие',tail[match.end():],maxsplit=1,flags=re.I)[0]
        blocks[start]=block
    # Ступень другими словами («С 28 декабря стоимость участия: …») где угодно на странице,
    # в том числе после Экспо и корпоративных цен: дата вне распознанного заголовка и список сумм.
    for found in re.finditer(since,body,re.I):
        if any(a<=found.start()<b for a,b in known):continue
        after=re.split(heading,body[found.start():found.end()+160],maxsplit=1,flags=re.I)[0]
        if re.search(amount,after,re.I):raise ValueError('Есть цена с даты вне распознанного заголовка')
    starts=sorted(blocks)
    ends=[day-timedelta(days=1) for day in [*starts[1:],last]]
    return [(start,end,blocks[start]) for start,end in zip(starts,ends)]


def parse_golden(data,baseline,*,event,today=None):
    from pilot.check_sources import make_field,unavailable_field,MONTHS,MOSCOW
    from pilot.official_pages import parse_page
    from pilot.check_sources import SOURCE_REGISTRY
    fields=parse_page(data,baseline,event=SOURCE_REGISTRY['official_events'][str(baseline['id'])])
    if not any(f['field']=='date_range' and f.get('decision')!='review' for f in fields):raise ValueError('Organizer season is not confirmed')
    page=BeautifulSoup(data,'html.parser')
    blocks = page.select(event['fee_selector']) if 'fee_selector' in event else [page]
    if len(blocks) != 1:
        return [*fields, unavailable_field('price_rub', 'Блок регистрационных взносов не найден однозначно')]
    body=text(blocks[0])
    separator = r'\s*:?' if 'fee_selector' in event else r'\s*:'
    parts=re.split(r'Размер регистрационного взноса составляет'+separator,body,maxsplit=1,flags=re.I)
    if len(parts)!=2:
        pending = any(f['field']=='registration' and f.get('not_published') for f in fields)
        fee = unavailable_field('price_rub', 'Раздел действующих регистрационных взносов отсутствует')
        if pending:
            fee['not_published'] = True
        return [*fields, fee]
    # Окно регистрации стоит до первого взноса, даже если ступень напечатана раньше основного блока.
    opening=re.search(r'Размер регистрационного взноса(?:\s+с\s+\d{1,2}\s+[а-яё]+\s+20\d{2}\s*(?:года|г\.))?\s+составляет',body,re.I)
    preceding=body[:opening.start() if opening else len(parts[0])][-700:]
    dates=re.findall(r'(\d{1,2})\s+('+'|'.join(MONTHS)+r')\s+(20\d{2})',preceding,re.I)
    if len(dates)<2:raise ValueError('Explicit registration-price window missing')
    def day(value):return date(int(value[2]),MONTHS.index(value[1].lower())+1,int(value[0]))
    first,last=day(dates[-2]),day(dates[-1]);today=today or datetime.now(MOSCOW).date()
    if first>last or last.isoformat()>baseline['dates'][1]:raise ValueError('Registration tariff window conflicts with event')
    if not first<today<last:return [*fields,dict(unavailable_field('price_rub','Нет действующего опубликованного тарифа на полный день'),not_published=True)]
    try:
        tariffs=[]
        for start,end,block in golden_tariffs(body,first,last):
            rows={}
            for match in re.finditer(r'(.+?)\s*[-–—]\s*(\d[\d ]*)\s*руб\.?',block,re.I):
                label=match[1].strip();amount=int(match[2].replace(' ',''));matches=[rule for rule in event['bindings'] if re.fullmatch(rule['pattern'],label,re.I)]
                if len(matches)!=1:continue
                rule=matches[0];slot=course(label,rule['km'],baseline,sid=rule['id'])
                if slot is None or slot.get('name')!=rule['name']:raise ValueError('Organizer course binding changed')
                if rows.setdefault(slot['id'],(slot,amount))[1]!=amount:raise ValueError('Две суммы одной дистанции в одном списке взносов')
            tariffs.append((start,end,rows))
        if len({frozenset(rows) for _,_,rows in tariffs})!=1:raise ValueError('В списках взносов разные наборы дистанций')
    except ValueError as error:
        if str(error)=='Organizer course binding changed':raise
        fields.append(unavailable_field('price_rub',f'Взносы организатора читаются неоднозначно: {error}'))
    else:
        # Только действующая сегодня ступень: будущую цену на сайт не берём.
        start,end,rows=next(t for t in tariffs if t[0]<=today<=t[1])
        period=dict(valid_from=start.isoformat(),valid_through=end.isoformat())
        if not rows:
            fields.append(unavailable_field('price_rub', 'Действующий тариф есть, но цены дистанций не подтверждены'))
        else:
            fields+=price_fields([(slot,amount,period) for slot,amount in rows.values()],baseline,today=today,
                                 proof='Опубликованный индивидуальный взнос организатора; корпоративный и Экспо-тарифы исключены')
    if relay := event.get('team_fee'):
        blocks = page.select(relay['selector'])
        block = text(blocks[0]) if len(blocks) == 1 else ''
        amounts = re.findall(relay['pattern'], block, re.I)
        slot = course('взнос за команду', relay['km'], baseline, sid=relay['id'])
        if (slot is not None and slot.get('name') == relay['name'] and len(amounts) == 1
                and relay['course_text'] in block):
            period = dict(valid_from=(first+timedelta(days=1)).isoformat(),
                          valid_through=(last-timedelta(days=1)).isoformat())
            fields += price_fields([(slot, int(amounts[0].replace(' ', '')), period)], baseline,
                                   proof='Опубликованный взнос за команду физических лиц')
        else:
            fields.append(unavailable_field('price_rub', 'Взнос за эстафетную команду не подтверждён'))
    if re.search(r'регистрация\s+открыта',body,re.I) and not any(re.search(r'20(?!27)\d{2}',a['href']) for a in page.select('a[href*="register-slot"]')):
        fields.append(dict(make_field('registration','open',baseline.get('state'),'Явное открытие регистрации организатором в текущем периоде'),explicit=True))
    return fields


def parse_limetime(data,baseline,*,event):
    from pilot.check_sources import make_field,price_value,ROAD_LENGTHS
    page=BeautifulSoup(data,'html.parser');blocks=[]
    for script in page.select('script[type="application/ld+json"]'):
        value=json.loads(script.get_text())
        if isinstance(value,dict) and value.get('@type')=='SportsEvent':blocks.append(value)
    if len(blocks)!=1:raise ValueError('Ambiguous Limetime event')
    obj=blocks[0]
    if obj.get('url')!=event['url'] or key(obj.get('name',''))!=key(event['title']) or key(text(page.select_one('h1')))!=key(event['title']):raise ValueError('Limetime identity changed')
    first=datetime.fromisoformat(obj['startDate']).date()
    if first.year!=2027 or obj.get('location',{}).get('address',{}).get('addressCountry')!='RU':raise ValueError('Limetime season or place changed')
    if obj.get('eventAttendanceMode')!='https://schema.org/OfflineEventAttendanceMode' or obj.get('eventStatus')!='https://schema.org/EventScheduled':raise ValueError('Event is no longer scheduled in person')
    dates=None
    if obj.get('endDate'):dates=[first.isoformat(),datetime.fromisoformat(obj['endDate']).date().isoformat()]
    elif baseline['dates'][0]==baseline['dates'][1]:dates=[first.isoformat()]*2
    observations=[]
    for node in page.select('li'):
        label=text(node)
        if re.search(r'эстафет|сап\b|роллер|ходьба|проживан|пожертв|трансфер',label,re.I):continue
        match=re.fullmatch(r'(.+?)\s+[—–-]\s+(\d[\d ]*)\s*₽',label)
        if not match:continue
        label=match[1];alias=event.get('aliases',{}).get(label)
        m=re.search(r'(?<!\d)(\d+(?:[.,]\d+)?)\s*(км|м|метров)\b',label,re.I)
        km=float(m[1].replace(',','.'))/(1000 if m[2]!='км' else 1) if m else None
        km=alias if alias is not None else ROAD_LENGTHS.get(km,km)
        rule=event.get('bindings',{}).get(label,{})
        slot=course(label,km,baseline,sid=rule.get('id')) if rule and rule.get('km')==km else None
        if slot and slot.get('name')!=rule.get('name'):slot=None
        if slot:observations.append((slot,int(match[2].replace(' ','')),{}))
    observations+=matrix(page,baseline)
    fields=price_fields(observations,baseline,proof='Именная строка регистрации Limetime; минимум AggregateOffer не распределяется по дистанциям')
    offer=obj.get('offers',{});state={'https://schema.org/InStock':'open','https://schema.org/SoldOut':'soldout','https://schema.org/OutOfStock':'closed','https://schema.org/PreOrder':'planned'}.get(offer.get('availability'))
    if state:fields.append(dict(make_field('registration',state,baseline.get('state'),'Явная доступность регистрации конкретного события Limetime'),explicit=True))
    if dates:fields.append(make_field('date_range',dates,baseline['dates'],'Явная дата конкретного события Limetime'))
    return fields


def parse_grom(data, baseline, *, event, today=None):
    from pilot.check_sources import MOSCOW, displayed, extract_date, make_field, race_name_key, unavailable_field

    page = BeautifulSoup(data, 'html.parser')
    title = text(page.select_one('.competitions__title'))
    # Подключённый сам старт называется в каталоге без года сезона.
    if (race_name_key(title) != race_name_key(event['title'])) if event.get('auto') else (title != event['title']):
        raise ValueError('Grom event identity changed')
    dates = extract_date(text(page.select_one('.competitions__date')), expected_year=2027)
    if dates != baseline['dates']:
        raise ValueError('Grom event date differs from the catalogue')
    deadline = text(page.select_one('.information-modal__registration-date'))
    match = re.fullmatch(r'до (\d{1,2} [а-яё]+ (202[67])) года', deadline, re.I)
    if not match:
        return [unavailable_field('registration', 'Срок подачи заявок Grom отсутствует или неоднозначен')]
    end, _ = extract_date(match[1], expected_year=int(match[2]))
    today = today or datetime.now(MOSCOW).date()
    active = {a.get('href') for a in page.select('a[data-button-registration="registration-active"]')
              if displayed(a) and a.get('aria-disabled') != 'true' and text(a) == 'Регистрация'}
    expected = event.get('registration_url')
    if expected is None and len(active) == 1:
        slug = event['url'].rsplit('/', 1)[1]
        link = next(iter(active)) or ''
        if re.fullmatch(r'https://grom\.place/competition/registration/\d+-' + re.escape(slug), link):
            expected = link
    if today.isoformat() >= end or active != {expected}:
        return [unavailable_field('registration', 'Действующая форма регистрации Grom не подтверждена')]
    fields = [dict(make_field('registration', 'open', baseline.get('state'),
                              'Действующая форма регистрации Grom и опубликованный срок подачи заявок'),
                   explicit=True)]
    if event.get('prices'):
        fields += grom_prices(data, baseline, url=event['url'])
    return fields


def grom_prices(data, baseline, *, url):
    from pilot.check_sources import check_price, unavailable_field
    from pilot.grom import read

    fields = []
    for row in read(data, url)['courses']:
        known = [slot for slot in baseline['slots']
                 if slot.get('audience', 'adult') == 'adult' and slot['km'] == row['km'] and slot.get('name') == row['name']]
        if len(known) != 1:
            continue
        if row['price'] is None:
            if 'price' in known[0]:
                fields.append(dict(unavailable_field('price_rub', 'Grom: действующая ступень цены не определяется по странице'),
                                   subject=row['name'], slot_km=row['km'], slot_id=known[0]['id']))
            continue
        field = check_price(f"{row['price']} ₽", baseline, row['km'], row['name'], sid=known[0]['id'])
        if field['decision'] != 'review':
            field['evidence'] = 'Grom: действующая цена дистанции без сервисного сбора'
        fields.append(field)
    return fields


def parse_toplist_public(data,baseline,*,event):
    from pilot.check_sources import parse_toplist,unavailable_field
    fields=parse_toplist(data,baseline,url=event['url'])
    for field in fields:
        if field['field']=='price_rub' and type(field.get('observed')) is int and field['observed']>=0 and 'изменение более чем вдвое или смена бесплатного взноса' in field.get('evidence',''):
            field['decision']='candidate'
        if field['field']=='price_rub' and field.get('slot_id') is None:
            from pilot.course_identity import reviewed_slot
            slot=reviewed_slot(baseline,'price_rub',field['subject'])
            if slot:field['slot_id']=slot['id']
    for field in ('price_rub', 'registration'):
        if not any(f['field']==field for f in fields):
            fields.append(unavailable_field(field, 'TopList: нет однозначных данных коммерческого блока'))
    return fields


def krasmarafon_catalogue(data, *, event, key, race):
    from pilot.check_sources import Source

    page = BeautifulSoup(data, 'html.parser')
    block = page.select_one(f"#rec{event['record']}")
    identity = f"recid:'{event['record']}',storepart:'{event['part']}'"
    if not block or sum(identity in s.get_text() for s in block.select('script')) != 1:
        raise ValueError('Красмарафон: на странице изменился каталог билетов')
    url = f"https://store.tildaapi.com/api/getproductslist/?storepartuid={event['part']}"
    # Tilda serves this public JSON endpoint as text/html.
    return Source(key+'-catalogue', race, url, 'application/json', None, (), timeout=25, connect_timeout=10,
                  extra_media_types=('text/html',))


def parse_krasmarafon(data, baseline, *, event, companion=None, today=None):
    from pilot.check_sources import MOSCOW, SOURCE_REGISTRY, displayed, make_field, unavailable_field
    from pilot.official_pages import parse_page

    today = today or datetime.now(MOSCOW).date()
    page_rule = event.get('page') or SOURCE_REGISTRY['official_events'][str(baseline['id'])]
    dates = parse_page(data, baseline, event=page_rule)[0]
    if dates['decision'] == 'review' or dates['observed'] != baseline['dates']:
        raise ValueError('Красмарафон: дата или сезон события изменились')
    if today.isoformat() >= baseline['dates'][0]:
        return [unavailable_field('registration', 'Наступила дата старта, наличие онлайн-слотов не подтверждено')]
    if selector := event.get('soldout_button'):
        page = BeautifulSoup(data, 'html.parser')
        buttons = [node for node in page.select(selector) if displayed(node)]
        if len(buttons) == 1 and re.fullmatch(r'мест нет(?:\s*:\()?', text(buttons[0]), re.I):
            return [dict(make_field('registration', 'soldout', baseline.get('state'),
                                    'Красмарафон: в шапке текущего события указано «МЕСТ НЕТ»'),
                         explicit=True)]
        return [unavailable_field('registration', 'Текущий статус в шапке события не подтверждён')]
    payload = json.loads(companion)
    if not isinstance(payload, dict) or payload.get('partuid') != event['part']:
        raise ValueError('Красмарафон: каталог относится к другому событию')
    products = payload.get('products')
    if (not isinstance(products, list) or any(not isinstance(p, dict) or type(p.get('uid')) is not int for p in products)
            or payload.get('total') != len(products) or payload.get('nextslice')
            or len({p.get('uid') for p in products}) != len(products)):
        raise ValueError('Красмарафон: список билетов неполон или неоднозначен')
    observations = []
    for product in products:
        rule = event['bindings'].get(str(product.get('uid')))
        if not rule or rule['title'] != product.get('title'):
            continue
        product_url = product.get('url')
        if not isinstance(product_url, str):
            continue
        url = urlsplit(product_url)
        event_url = urlsplit(event['url'])
        if (url.scheme != 'https' or url.netloc.removeprefix('www.') != event_url.netloc.removeprefix('www.')
                or not url.path.startswith(f"{event_url.path}/tproduct/{event['record']}-{product['uid']}-")):
            continue
        slot = course(rule['title'], rule['km'], baseline, sid=rule['id'])
        editions = product.get('editions')
        if not isinstance(editions, list) or any(not isinstance(e, dict) for e in editions):
            continue
        regular = [e for e in editions if e.get('Выберите категорию') == 'Основная категория'
                   or (len(editions) == 1 and 'Выберите категорию' not in e and e.get('uid') == product['uid'])]
        if slot is None or len(regular) != 1 or regular[0].get('sku') != rule['sku']:
            continue
        stock, amount = (regular[0].get(k) for k in ('quantity', 'price'))
        # A present empty quantity represents unlimited stock in Tilda.
        available = isinstance(stock, str) and (stock == '' or (re.fullmatch(r'[0-9]{1,9}', stock) and int(stock) > 0))
        if available and isinstance(amount, str) and re.fullmatch(r'[0-9]{1,9}(?: [0-9]{3}){0,2}\.0{2,4}', amount):
            observations.append((slot, int(amount.split('.')[0].replace(' ', '')), {}))
    if not observations:
        fee = unavailable_field('price_rub', 'Нет подтверждённых тарифов основной категории')
        if not products:
            fee['not_published'] = True
        return [fee, unavailable_field('registration', 'Нет проверенных билетов основной категории в наличии')]
    status = dict(make_field('registration', 'open', baseline.get('state'),
                             'Беговые билеты основной категории есть в публичном каталоге'), explicit=True)
    return [status, *price_fields(observations, baseline, today=today,
                                 proof='Текущий тариф основной категории из публичного каталога Красмарафона')]


def rr_prices(data,*,event,key,race):
    from pilot.check_sources import Source
    payload=json.loads(data);identifier=payload.get('id','')
    if payload.get('code')!=event['code'] or not re.fullmatch(r'[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}',identifier):raise ValueError('Invalid price-event identity')
    return Source(key+'-prices',race,'https://reg.russiarunning.com/api/EventPrice/getPersonalPrices?eventIds='+identifier,'application/json',lambda data,baseline:[],(),timeout=25,connect_timeout=10)

def parse_rr_fresh(data,baseline,*,event,companion,now=None):
    metadata=json.loads(data)
    return parse_rr_api(companion,baseline,event=dict(event,event_id=metadata['id']),companion=data,now=now)

def definitions(baselines):
    from pilot.check_sources import Source,SOURCE_REGISTRY
    from pilot.primary_platforms import route
    definitions=dict(config()['events'])
    # Newly admitted platform cards join the same reader without another code PR.
    for name,baseline in baselines.items():
        rid=str(baseline['id'])
        if rid in definitions and definitions[rid]['provider'].startswith('russiarunning'):continue
        found={r['code']:r for u in baseline.get('links',[]) if u and (r:=route(u)) and r['provider']=='russiarunning'}
        if len(found)==1:
            record=next(iter(found.values()));definitions[rid]=dict(provider='russiarunning',code=record['code'],course_map=SOURCE_REGISTRY['platform_events'].get(rid,{}).get('course_map',{}))
        if rid not in definitions:
            urls={u.rstrip('/') for u in baseline.get('links',[]) if u and re.fullmatch(r'https://iron-star\.com/event/(?:manstar|ironlady)-[a-z0-9-]+-2027/?',u)}
            if len(urls)==1:definitions[rid]=dict(provider='ironstar',url=urls.pop(),title=name)
        if rid not in definitions:
            from pilot.grom import event_url
            if url:=event_url(baseline.get('links',[])):definitions[rid]=dict(provider='grom',url=url,title=name,auto=True,prices=True)
        if rid not in definitions:
            urls={u.rstrip('/') for u in baseline.get('links',[]) if u and re.fullmatch(r'https://(?:www\.)?toplist\.run/race/[A-Za-z0-9_-]+/?',u)}
            if len(urls)==1:definitions[rid]=dict(provider='toplist',url=urls.pop())
    names={str(r['id']):name for name,r in baselines.items()};result=[]
    for rid,event in definitions.items():
        if rid not in names:continue
        provider=event['provider'];key_name=('russiarunning' if provider.startswith('russiarunning') else 'myrace' if provider=='myrace' else 'limetime' if provider=='limetime' else 'toplist' if provider=='toplist' else 'official')+'-commerce-'+rid
        if provider=='russiarunning':
            url='https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode='+event['code']
            paired=partial(rr_prices,event=event,key=key_name,race=names[rid])
            result.append(Source(key_name,names[rid],url,'application/json',partial(parse_rr_fresh,event=event),('price_rub','registration','course_inventory'),timeout=25,connect_timeout=10,companion=paired))
        elif provider=='russiarunning_html':
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_rr,event=event),('price_rub','registration'),timeout=25,connect_timeout=10))
        elif provider=='toplist':
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_toplist_public,event=event),('price_rub','registration','course_inventory'),timeout=25,connect_timeout=10))
        elif provider=='krasmarafon':
            button_only = 'soldout_button' in event
            paired = None if button_only else partial(krasmarafon_catalogue, event=event, key=key_name, race=names[rid])
            checks = ('registration',) if button_only else ('price_rub', 'registration')
            result.append(Source(key_name,names[rid],event['url'],'text/html',
                                 partial(parse_krasmarafon,event=event),checks,
                                 timeout=25,connect_timeout=10,companion=paired))
        elif provider=='limetime':
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_limetime,event=event),('price_rub','registration')+(('date_range',) if baselines[names[rid]]['dates'][0]==baselines[names[rid]]['dates'][1] else ()),timeout=25,connect_timeout=10))
        elif provider=='aurora':
            from pilot.aurora_prices import parse as parse_aurora, price_feed
            paired = partial(price_feed, key=key_name, race=names[rid])
            result.append(Source(key_name, names[rid], event['url'], 'text/html',
                                 partial(parse_aurora, event=event), ('price_rub',),
                                 timeout=25, connect_timeout=10, companion=paired))
        elif provider=='grom':
            result.append(Source(key_name,names[rid],event['url'],'text/html',
                                 partial(parse_grom,event=event),('registration',)+(('price_rub',) if event.get('prices') else ()),
                                 timeout=25,connect_timeout=10))
        elif provider=='ironstar':
            from pilot.ironstar_prices import parse as parse_ironstar
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_ironstar,event=event),('price_rub','registration','date_range'),timeout=30,connect_timeout=10))
        elif provider=='ironstar_multi':
            from pilot.ironstar_prices import parse_multi
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_multi,event=event),
                                 ('price_rub','registration','date_range','slot_start','time_limit_min','km','course_inventory'),timeout=30,connect_timeout=10))
        elif provider=='golden':
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_golden,event=event),('price_rub','registration'),timeout=60,connect_timeout=15))
        else:
            result.append(Source(key_name,names[rid],event['url'],'text/html',partial(parse_myrace,event=event),('price_rub','registration'),timeout=25,connect_timeout=10))
    from pilot.souz_svobod import parse as parse_souz_svobod
    for rid, event in config().get('souz_svobod_events', {}).items():
        if rid in names:
            url = f"https://souz-svobod.ru/api/distances?event_id={event['event_id']}"
            result.append(Source(f'official-commerce-{rid}', names[rid], url, 'application/json',
                                 partial(parse_souz_svobod, event=event), ('course_inventory', 'price_rub'),
                                 ticket_only=True))
    return result
