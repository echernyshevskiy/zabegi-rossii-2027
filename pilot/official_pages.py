"""Read scoped facts from reviewed organiser page layouts, without guessing lengths."""

from datetime import datetime
import json
import re

from bs4 import BeautifulSoup


def page_prices(page, baseline, rule, current_season, today):
    """Текущая цена из проверенного блока цен организатора.

    `row` — регулярное выражение одной строки тарифа с группами `from`/`through` (необязательны,
    формат ДД.ММ.ГГГГ, обе даты включительно) и группами цен, которые `columns` сопоставляет
    постоянным номерам дистанций. Берётся период, в который попадает сегодняшний день; если таких
    несколько (опечатка в годе у организатора), действует начавшийся последним — как в любой
    лесенке цен. Разные значения у него или ни одного периода — вопрос, а не цена.
    """
    from pilot.check_sources import make_field, unavailable_field, visible_text, price_change_needs_review
    from pilot.course_identity import slot_by_id
    from work.course_data import is_relay_course
    slots={group:slot_by_id(baseline,sid) for group,sid in rule['columns'].items()}
    if not current_season:
        return [unavailable_field('price_rub','Сначала нужно подтвердить сезон события',(slot or {}).get('name',group))
                for group,slot in slots.items()]
    texts=[visible_text(node) for node in page.select(rule['selector'])]
    blocks=[]
    for text in texts:
        if rule.get('start'):
            if text.count(rule['start'])!=1:continue
            text=text.split(rule['start'],1)[1]
        ends=[rule['end']] if isinstance(rule.get('end'),str) else rule.get('end') or []
        text=text[:min([text.index(end) for end in ends if end in text],default=len(text))]
        blocks.append(text)
    fields=[]
    if len(blocks)!=1:
        return [unavailable_field('price_rub','Блок цен отсутствует или повторяется',(slot or {}).get('name',group)) for group,slot in slots.items()]
    rows=[]
    for match in re.finditer(rule['row'],blocks[0]):
        try:
            start=datetime.strptime(match['from'],'%d.%m.%Y').date().isoformat() if 'from' in match.groupdict() else None
            end=datetime.strptime(match['through'],'%d.%m.%Y').date().isoformat() if 'through' in match.groupdict() else None
        except ValueError:
            continue
        if start and end and start>end:continue
        rows.append((start,end,match))
    for group,slot in slots.items():
        if slot is None:
            fields.append(unavailable_field('price_rub','Постоянный номер дистанции из реестра не найден',group));continue
        current=[(start,end,int(re.sub(r'\D','',m[group]))) for start,end,m in rows
                 if (not start or start<=today) and (not end or today<=end)]
        latest=max((s or '' for s,_,_ in current),default='')
        current=[row for row in current if (row[0] or '')==latest]
        values={price for _,_,price in current}
        subject=slot.get('name') or f"{slot['km']:g} км"
        bound=dict(slot_id=slot['id'],slot_km=slot['km'],slot_relay=is_relay_course(slot),slot_audience=slot.get('audience','adult'))
        if len(values)!=1:
            fields.append(dict(unavailable_field('price_rub','На сегодня нет одного действующего тарифа',subject),**bound));continue
        price=values.pop()
        start=max((s for s,_,_ in current if s),default=None);end=min((e for _,e,_ in current if e),default=None)
        proof=f"{price} ₽" + (f" с {start}" if start else '') + (f" по {end}" if end else '')
        fields.append(dict(make_field('price_rub',price,slot.get('price'),proof,subject,
                                      review=price_change_needs_review(slot.get('price'),price)),
                           valid_from=start,valid_through=end,**bound))
    return fields


def page_button(page, rule, prices):
    """Кнопка регистрации доказывает открытую продажу только вместе с тарифом, действующим сегодня.

    Бывает, что кнопку оставляют на странице после закрытия, а цены публикуют до открытия. Поэтому
    нужны и одна кнопка с точной ссылкой на площадку, и период цен, в который попадает сегодня.
    """
    from pilot.check_sources import displayed, visible_text
    links={node.get('href','') for node in page.select(rule['selector'])
           if visible_text(node)==rule['text'] and displayed(node)}
    if len(links)!=1 or not re.fullmatch(rule['href'],next(iter(links))):return None
    active=[f for f in prices if f['field']=='price_rub' and f['decision']!='review' and f.get('valid_from') and f.get('valid_through')]
    return f"«{rule['text']}» {links.pop()}; тариф {active[0]['evidence']}" if active else None


def registration_form(page, rule, prices, today, dates):
    from pilot.check_sources import displayed, extract_date, visible_text

    forms = [form for form in page.select(rule['selector']) if displayed(form)]
    if len(forms) != 1:
        return None
    form = forms[0]
    controls = [node for node in form.select(rule['submit']) if displayed(node)
                and not node.has_attr('disabled') and node.get('aria-disabled') != 'true']
    if len(controls) != 1:
        return None
    statements = [re.fullmatch(rule['deadline_pattern'], visible_text(node), re.I)
                  for node in page.select(rule['deadline_selector'])]
    matches = [match for match in statements if match]
    if len(matches) != 1:
        return None
    deadline, _ = extract_date(matches[0]['date'], expected_year=2027)
    active = any(f['decision'] != 'review' and f.get('valid_from') and f.get('valid_through') for f in prices)
    if active and today < deadline <= dates[0]:
        return f'Действующая форма с тарифом и сроком предварительной записи {deadline}'
    return None


def card_matches(page, rule):
    """Карточка дистанции на странице организатора: заголовок под её постоянным кодом остался прежним.

    Правило `card` (`selector`, `pattern`) защищает привязку по коду карточки площадки: если организатор
    подставил под тот же код другую дистанцию, время не читается.
    """
    from pilot.check_sources import visible_text
    card=rule.get('card')
    if not card:
        return True
    titles=[visible_text(node) for node in page.select(card['selector'])]
    return len(titles)==1 and re.fullmatch(card['pattern'],titles[0],re.I|re.S) is not None


def page_starts(page, baseline, rules, dates):
    """Время старта из строк расписания: `day` — заголовок дня, `pattern` — строка именно этой дистанции.

    Если в `pattern` есть группа `date` (в ней год 2027: «22 мая 2027»), день берётся из самой строки, а
    не из заголовка дня; такая строка принадлежит одной карточке дистанции (`card`) и называет её длину.
    """
    from pilot.check_sources import extract_date, make_field, unavailable_field, visible_text
    from pilot.course_identity import slot_by_id
    fields=[]
    for rule in rules:
        slot=slot_by_id(baseline,rule['id'])
        if slot is None:
            fields.append(unavailable_field('slot_start','Постоянный номер дистанции из реестра не найден'));continue
        subject=slot.get('name') or f"{slot['km']:g} км"
        day,found=dates[0] if dates[0]==dates[1] else None,set()
        for node in page.select(rule['selector']) if card_matches(page,rule) else ():
            text=visible_text(node)
            if heading:=re.fullmatch(r'(?:понедельник|вторник|среда|четверг|пятница|суббота|воскресенье), (\d{1,2} [а-яё]+)',text,re.I):
                day=extract_date(heading[1]+' 2027',expected_year=2027)[0]
            elif match:=re.fullmatch(rule['pattern'],text,re.I|re.S):
                own=extract_date(match['date'],expected_year=2027)[0] if 'date' in match.groupdict() else day
                # В карточке одна строка старта с датой: вторая («волна», «этап») — уже не простой случай.
                if 'date' in match.groupdict() and len(re.findall(r'\bстарт\s+\d{1,2}\s+[а-яё]+\s+20\d\d',text,re.I))!=1:continue
                if own:found.add(f"{own} {int(match['time'][:-3]):02d}:{match['time'][-2:]}")
        if len(found)!=1 or not dates[0]<=next(iter(found))[:10]<=dates[1]:
            fields.append(dict(unavailable_field('slot_start','Старт дистанции не найден в расписании однозначно',subject),slot_id=slot['id'],slot_km=slot['km']))
            continue
        value=found.pop()
        old=f"{slot.get('date',baseline['dates'][0])} {slot['time']}" if slot.get('time') else None
        fields.append(dict(make_field('slot_start',value,old,f'Расписание организатора: {value}',subject),slot_id=slot['id'],slot_km=slot['km']))
    return fields


def parse_page(data, baseline, *, event, today=None):
    from pilot.check_sources import SourceError, extract_date, make_field, unavailable_field, visible_text
    page=BeautifulSoup(data,'html.parser')
    for tag in page.select('script,style,template,noscript'):
        tag.decompose()
    identity=event['identity']
    labels={visible_text(node) for node in page.select(identity['selector'])}
    if not any(re.fullmatch(identity['pattern'],label,re.I) for label in labels):
        raise SourceError('Organiser page identity does not match the reviewed event')
    fields=[]; current_season=False
    if today is None:
        from pilot.check_sources import MOSCOW
        today=datetime.now(MOSCOW).date().isoformat()
    if rule:=event.get('date'):
        values=set();proofs=[]
        for node in page.select(rule['selector']):
            text=visible_text(node)
            for match in re.finditer(rule['pattern'],text,re.I):
                value=match['date']
                if rule.get('year_from_identity'):
                    if not any(re.search(r'\b2027\b',label) for label in labels):
                        raise SourceError('Date without year requires a current-season event heading')
                    value+=' 2027'
                try:
                    if re.fullmatch(r'\d{2}\.\d{2}\.\d{4}',value):
                        day=datetime.strptime(value,'%d.%m.%Y').date()
                        if day.year!=2027:raise ValueError('Different season')
                        dates=(day.isoformat(),)*2
                    else:
                        dates=tuple(extract_date(value,expected_year=2027))
                        if first:=match.groupdict().get('first'):  # «17 апреля - 18 апреля 2027»
                            dates=(extract_date(first+' 2027',expected_year=2027)[0],dates[1])
                            if dates[0]>dates[1]:raise ValueError('Invalid event date range')
                    values.add(dates);proofs.append(match.group())
                except ValueError as error:
                    raise SourceError(f'Invalid organiser event date: {error}') from error
        if len(values)==1:
            current_season=True
            dates=list(values.pop())
            if event.get('date_scope')=='programme_header':
                fields.append(unavailable_field('date_range','Заголовок показывает один день; полная многодневная программа требует отдельной сверки'))
            else:
                fields.append(make_field('date_range',dates,baseline['dates'],proofs[0],
                                         review=event.get('secondary',False)))
        else:
            fields.append(unavailable_field('date_range','Дата отсутствует либо выбранный блок содержит противоречивые даты'))
    prices=[field for rule in event.get('prices',[]) for field in page_prices(page,baseline,rule,current_season,today)]
    if rule:=event.get('registration'):
        if not current_season:
            fields.append(unavailable_field('registration','Сначала нужно подтвердить сезон события'))
            return fields
        texts=[visible_text(node).casefold() for node in page.select(rule['selector'])]
        states=set()
        registration_unpublished = False
        for text in texts:
            if re.search(r'регистрация(?:[^.!?«»]|«[^»]+»){0,160}закрыта по достижению лимита участников',text):
                states.add('soldout')
            elif re.search(r'\bрегистрация\s+закрыта\b',text):states.add('closed')
            elif re.search(r'\bрегистрация\s+открыта\b',text):states.add('open')
            if re.search(r'\bрегистрация\s+(?:ещ[её] не открыта|скоро откроется)\b', text):
                registration_unpublished = True
        if len(states)==1 and not registration_unpublished:
            fields.append(make_field('registration',states.pop(),baseline.get('state'),'Явное состояние в блоке регистрации организатора'))
        elif not states and registration_unpublished:
            fields.append(dict(unavailable_field('registration','Организатор сообщает, что регистрация ещё не открыта'), not_published=True))
        elif not states and rule.get('button') and (proof:=page_button(page,rule['button'],prices)):
            fields.append(make_field('registration','open',baseline.get('state'),proof))
        elif not states and rule.get('form') and (proof:=registration_form(page,rule['form'],prices,today,dates)):
            fields.append(dict(make_field('registration','open',baseline.get('state'),proof),explicit=True))
        else:
            fields.append(unavailable_field('registration','Нет однозначного явного статуса; ссылка на регистрацию не доказывает наличие мест'))
    fields.extend(prices)
    # Строка старта с собственной датой («22 мая 2027») доказывает сезон сама; остальные ждут даты события.
    if event.get('starts') and (current_season or all(r.get('dated') for r in event['starts'])):
        fields.extend(page_starts(page,baseline,event['starts'],dates if current_season else baseline['dates']))
    if selector:=event.get('document_selector'):
        from pilot.document_links import page_links
        links={r['url']:r for node in page.select(selector) for r in page_links(str(node),event['url'])}
        fields.append(make_field('regulation_links',sorted(links.values(),key=lambda r:r['url']),None,'Положение в блоке конкретного этапа'))
    if current_season:
        statuses=[visible_text(node) for node in page.select('.event-status, .race-status, [data-event-status]')]
        if any(re.fullmatch(r'(?:забег|старт|соревнование) отмен[её]н[оа]?\.?',text,re.I) for text in statuses):
            fields.append(dict(make_field('cancellation',True,baseline.get('cancelled',False),'Прямое сообщение организатора об отмене старта'),explicit=True))
    return fields


def parse_hero_city(data,baseline,*,event):
    from pilot.check_sources import SourceError, make_field
    payload=json.loads(data)
    rows=[r for r in payload.get('values',[]) if r.get('public_id')==event['public_id']
          and r.get('event_public_id')==event['public_id']
          and r.get('event_type',{}).get('public_id')==event['type']
          and r.get('event',{}).get('title')==event['title']]
    if len(rows)!=1:raise SourceError('Hero League event identity is missing or ambiguous')
    row=rows[0]
    if row.get('public') is not True or row.get('event',{}).get('enabled') is not True:
        raise SourceError('Hero League event is not public and enabled')
    day=datetime.fromisoformat(row['start_time']).date()
    if day.year!=2027:raise SourceError('Hero League event belongs to another season')
    # hide_start_time is respected. Registration dates alone do not prove that
    # a particular running format is on sale or still has slots.
    return [make_field('date_range',[day.isoformat()]*2,baseline['dates'],'Дата события в публичном API Лиги Героев')]


def parse_hero_formats(data, baseline, *, event, now=None):
    from pilot.check_sources import SourceError

    try:
        return hero_format_fields(json.loads(data), baseline, event, now)
    except (KeyError, TypeError, AttributeError) as error:
        raise SourceError('Hero League format schema changed') from error


def hero_format_fields(payload, baseline, event, now):
    from pilot.check_sources import MOSCOW, SourceError, inventory_field, make_field, unavailable_field
    from pilot.commercial import course, price_fields
    from pilot.registration_status import aggregate, window

    city = payload['city']
    code = event['city_code']
    day = datetime.fromisoformat(city['start_time']).date().isoformat()
    if (city['public_id'] != code or city['event_public_id'] != event['event_code']
            or city['city']['name_ru'] != event['city'] or city.get('public') is not True
            or city.get('external_url') or [day, day] != baseline['dates'] or not day.startswith('2027-')):
        raise SourceError('Hero League format event identity changed')
    now = now or datetime.now(MOSCOW)
    today = now.astimezone(MOSCOW).date()
    first, last = (datetime.fromisoformat(city[k]).date() for k in
                   ('registration_open', 'registration_close'))
    rows = payload['values']
    codes = [row['public_id'] for row in rows]
    if len(set(codes)) != len(codes) or not first <= last <= datetime.fromisoformat(day).date():
        raise SourceError('Hero League format codes or registration window are inconsistent')
    timing = window(city['registration_open'], city['registration_close'], now)
    observations, states, tickets = [], [], []
    for row in rows:
        if (row['event_city']['public_id'] != code or row['event_public_id'] != event['event_code']
                or datetime.fromisoformat(row['start_time']).date().isoformat() != day):
            raise SourceError('Hero League format belongs to a different event')
        distances = row['distances']
        if (row.get('enabled') is not True or row.get('hidden') is not False or len(distances) != 1
                or distances[0]['sport']['name'] != 'Бег'):
            continue
        metres = distances[0]['distance']
        if type(metres) is not int or metres <= 0:
            raise SourceError('Hero League running distance is malformed')
        format_timing = window(row.get('registration_open') or city['registration_open'],
                               row.get('registration_close') or city['registration_close'], now)
        remaining = row.get('tickets_left', {}).get('athlete')
        state = next((v for v in ('closed', 'planned') if v in (timing, format_timing)), None)
        if (timing == format_timing == 'active' and row.get('registration') is True
                and type(remaining) is int and remaining >= 0):
            state = 'open' if remaining else 'soldout'
        states.append(dict(code=row['public_id'], state=state))
        rule = event.get('bindings', {}).get(row['public_id'])
        if (not rule or rule['metres'] != metres or rule['title'] != row['title']
                or ('min_age' in rule and (row.get('age_min') != rule['min_age'] or row.get('age_max') is not None))):
            continue
        if event.get('course_proof'):
            # The API has admission ages, without an audience or a separate age-group ticket.
            tickets.append(dict(code=row['public_id'], name=row['title'], km=rule['km'], date=day,
                                relay=False, audience='unknown',
                                variants=[dict(code=row['public_id'], name=row['title'])]))
        if state != 'open':
            continue
        slot = course(row['title'], rule['km'], baseline, sid=rule['id'])
        if slot and event.get('course_proof') and (
                slot.get('name') != row['title'] or slot.get('minAge') != rule['min_age']
                or slot.get('sourceBinding') != dict(source=f"heroleague-formats-{baseline['id']}",
                    url=f'https://heroleague.ru/api/event_format/event/{code}', code=row['public_id'])):
            continue
        price = row.get('price')
        if (slot and row.get('currency', 'RUB') == 'RUB' and type(price) in (float, int)
                and 0 <= price <= 100_000_000 and float(price).is_integer()
                and any(price == tariff.get('price') for tariff in row.get('prices', []))):
            observations.append((slot, int(price), {}))
    state = aggregate(states)
    status = (dict(make_field('registration', state, baseline.get('state'),
                              'Публичные форматы Лиги Героев: разрешение продажи и остаток слотов'),
                   explicit=True) if state else
              unavailable_field('registration', 'Действующие слоты Лиги Героев не подтверждены'))
    proof = []
    if event.get('course_proof'):
        from pilot.course_identity import bind_inventory
        if tickets:
            proof.append(bind_inventory(inventory_field(tickets), baseline, admitted=True))
        legals = (city.get('info') or {}).get('legals')
        links = [dict(url='https://heroleague.ru' + legals, label='Положение Лиги Героев')] if (
            isinstance(legals, str) and re.fullmatch(r'/uploads/[\w-]+\.(?:docx|pdf)', legals)) else []
        proof.append(make_field('regulation_links', links, None, 'Положение указанного города Лиги Героев'))
    if not event.get('bindings'):
        return [status]
    if observations:
        fees = price_fields(observations, baseline, today=today,
                            proof='Текущий публичный тариф Лиги Героев для точного кода бегового формата')
    elif timing == 'planned' and all(row.get('price') is None for row in rows):
        fees = [dict(unavailable_field('price_rub', 'Тарифы ещё не опубликованы'), not_published=True)]
    else:
        fees = [unavailable_field('price_rub', 'Нет однозначных тарифов для связанных беговых форматов')]
    return [status, *fees, *proof]
