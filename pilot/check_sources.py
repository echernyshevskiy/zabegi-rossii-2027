"""Compare first-party race sources and discover leads for editorial review."""

import argparse
import calendar
import csv
import hashlib
import gzip
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from functools import partial
from http.client import HTTPException, HTTPSConnection, IncompleteRead
from io import BytesIO
from pathlib import Path
from socket import EAI_AGAIN, gaierror
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PdfReadError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from work.course_data import catalog_distances, is_relay_course
from pilot.registration_status import text_status, rr_course, aggregate as registration_aggregate, myrace_state, description_text
from pilot.toplist_payload import read_event as read_toplist_event
from pilot.course_matching import catalogue_gaps, apply_reviews

SOURCE_REGISTRY = json.loads((ROOT / 'pilot/source_registry.json').read_text(encoding='utf-8'))
COURSE_REVIEWS = json.loads((ROOT / 'pilot/course_reviews.json').read_text(encoding='utf-8'))
MAX_BYTES = 5_000_000
# Положения — сканы и вёрстка: у страницы площадки предел прежний, у документа выше.
MAX_DOCUMENT_BYTES = 10_000_000
MOSCOW = timezone(timedelta(hours=3))
TEMPORARY_HTTP = {408, 429, 500, 502, 503, 504}
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ENGLISH_MONTHS = 'january february march april may june july august september october november december'.split()
DATE_PATTERN = rf'(?<!\d)(\d{{1,2}})(?:\s*[-–—]\s*\d{{1,2}})*\s+({"|".join(MONTHS)})\s+(\d{{4}})\b'
KM_PATTERN = re.compile(r'(\d+(?:[.,]\d+)?) (?:км|km)', re.I)
VIRTUAL_RUN = re.compile(r'\b(?:online|онлайн|виртуальн\w*)\b', re.I)
KITS = re.compile(r'\s*(?:\((?:слот\s+)?(?:с|без)\s+(?:футболк\w*|майк\w*)\)|'
                  r'(?:с|без)\s+(?:футболк\w*|майк\w*))\s*$', re.I)
ROAD_LENGTHS = {21.0975: 21.1, 42.195: 42.2}
GRUT_COURSES = (
    ('Suvorov Extreme 30K', r'\bSuvorov Extreme 30[КK]\b'),
    ('Hard Night 10K', r'\bHard Night 10[КK]\b'),
    ('Утренний забег', r'\bMorning Run 5[КK]\b'),
    ('Юниор Трэйл', r'\bTeen Trail Race 3[КK]\b'),
    ('FUN RUN', r'\bFUN RUN\b'),
    ('Спринт GRUT', r'\bSprint GRUT 5[КK]\b'),
    ('T100', r'\b[ТT]100\b'),
    ('T80', r'\b[ТT]80\b'),
    ('T50', r'\b[ТT]50\b'),
    ('T30', r'\b[ТT]30\b'),
    ('Летняя эстафета', r'\bЛетняя трейл[-– ]эстафета\b'),
    ('T20', r'\b[ТT]20\b'),
    ('T10', r'\b[ТT]10\b'),
)


class SourceError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        raise SourceError(f'HTTP {code}: redirect; source location needs review')


class ReadTimeoutConnection(HTTPSConnection):
    def __init__(self, *args, read_timeout, **kwargs):
        super().__init__(*args, **kwargs)
        self.read_timeout = read_timeout

    def connect(self):
        super().connect()
        self.sock.settimeout(self.read_timeout)


class ReadTimeoutHandler(HTTPSHandler):
    def __init__(self, read_timeout):
        super().__init__()
        self.read_timeout = read_timeout

    def https_open(self, request):
        return self.do_open(partial(ReadTimeoutConnection, read_timeout=self.read_timeout),
                            request, context=self._context)


def source_opener(source):
    return build_opener(NoRedirect(), ReadTimeoutHandler(source.timeout))


def normalize(value):
    return ' '.join(value.split())


def visible_text(node):
    if node is None:
        return ''
    return normalize(node.get_text(' ', strip=True))


def displayed(node):
    return all(not (p.has_attr('hidden') or p.get('aria-hidden') == 'true'
                    or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',p.get('style',''),re.I))
               for p in [node,*node.parents] if getattr(p,'attrs',None) is not None)


def course_audience(label):
    return 'kids' if re.search(r'\bдетск\w*|\bдети\b|\bkids?\b',label,re.I) else 'unknown'


def inventory_field(records, *, scope='running_courses', tracked_ids=()):
    if not records or len({r['code'] for r in records})!=len(records):
        raise SourceError('Course inventory is empty or has duplicate identities')
    return dict(make_field('course_inventory',records,None,'Опубликованные дистанции и варианты'),
                scope=scope,tracked_ids=sorted(set(tracked_ids)),schema=2)


def inventory_fields(field,baseline):
    from pilot.course_identity import bind_inventory
    field=bind_inventory(field,baseline)
    # Правило о дистанции, которой ещё нет в календаре, ждёт её добавления: раньше времени
    # оно только задавало бы лишний вопрос о привязке к несуществующему номеру.
    ids={slot.get('id') for slot in baseline.get('slots',[])}
    rules={code:rule for code,rule in COURSE_REVIEWS.get(str(baseline.get('id')), {}).items()
           if rule['set'].get('catalog_id') is None or rule['set']['catalog_id'] in ids}
    if rules:
        field['observed']=apply_reviews(field['observed'],rules)
        field['schema']=4 if any('catalogue_group' in r['set'] or r.get('conditions') for r in rules.values()) else 3
    fields=[field]
    if field['scope']!='running_courses' or not baseline.get('distances'):
        return fields
    if any('id' not in slot for slot in baseline.get('slots',[])):
        return fields
    gaps=catalogue_gaps(field['observed'],baseline,field['scope'],field['tracked_ids'])
    if (not gaps and all((r.get('km') is not None or r.get('exclude_from_catalogue')) and not r.get('mapping_changed') for r in field['observed'])
            and set(field['tracked_ids'])=={s.get('id') for s in baseline['slots']}
            and set(baseline['distances'])<={s['km'] for s in baseline['slots'] if s.get('audience')!='kids'}):
        fields.append(make_field('distances_km',baseline['distances'],baseline['distances'],
                                 'Полный опубликованный состав сопоставлен с календарём, включая детские старты и варианты'))
    else:
        fields.append(unavailable_field('distances_km','Состав площадки требует сверки; сохранён снимок изменений'))
    return fields


def myrace_inventory(page,baseline,event):
    heading=next((h for h in page.select('.event-details__title') if visible_text(h) in ('Активности','Activities')),None)
    block=heading.find_next_sibling('div') if heading else None
    if block is None or 'block-text' not in block.get('class',[]):
        raise SourceError('MyRace activity inventory is missing')
    groups=defaultdict(list)
    expected=myrace_activity_lengths(baseline,event.get('price_slots',{}),event.get('activity_ids'))
    expected_labels={label.casefold():km for label,km in expected.items()}
    for alias,canonical in event.get('activity_aliases',{}).items():
        if canonical not in expected:raise SourceError('Unbound MyRace activity alias')
        expected_labels[alias.casefold()]=expected[canonical]
    from pilot.course_identity import reviewed_slot
    tracked=set()
    for selector in expected:
        rule=event.get('activity_ids',{}).get(selector,{})
        slot=next((s for s in baseline['slots'] if s['id']==rule.get('id')),None) if rule else reviewed_slot(baseline,'price_rub',selector)
        if slot:tracked.add(slot['id'])
    tracked=sorted(tracked)
    for row in block.select('.event-details-amount'):
        cells=row.find_all('div',recursive=False)
        if len(cells)!=2:
            raise SourceError('MyRace activity inventory row is malformed')
        label=visible_text(cells[0])
        if not label:
            raise SourceError('MyRace activity label is empty')
        if VIRTUAL_RUN.search(label) or re.search(r'^(?:велогонка|велопробег|беговел|экскурсия|страховка|трансфер|мерч)\b',label,re.I):
            continue
        if event.get('inventory_exclude') and re.search(event['inventory_exclude'],label,re.I):
            continue
        name=KITS.sub('',label).strip()
        name=re.sub(r'\s*[-–—]\s*(?:мужчины|женщины|men|women)\b.*$','',name,flags=re.I).strip()
        canonical=event.get('activity_aliases',{}).get(label,label)
        binding=event.get('activity_ids',{}).get(canonical,{})
        slot=next((s for s in baseline['slots'] if s['id']==binding.get('id')),None) if binding else reviewed_slot(baseline,'price_rub',label)
        groups[slot['id'] if slot else None,name.casefold()].append(label)
    records=[]
    for (bound_id,code),variants in groups.items():
        if sum(key[1]==code for key in groups)>1:code+=f':course-{bound_id}'
        if len(variants)!=len(set(variants)):
            raise SourceError('Duplicate MyRace activity label')
        name=KITS.sub('',variants[0]).strip()
        name=re.sub(r'\s*[-–—]\s*(?:мужчины|женщины|men|women)\b.*$','',name,flags=re.I).strip()
        length=re.match(r'^(\d+(?:[.,]\d+)?)\s*(км|km|м|m)\b',name,re.I)
        km=float(length[1].replace(',','.'))/(1000 if length[2].casefold() in ('м','m') else 1) if length else None
        mapped={expected_labels[v.casefold()] for v in variants if v.casefold() in expected_labels}
        from pilot.course_identity import reviewed_slot
        selected=[]
        for variant in variants:
            canonical=event.get('activity_aliases',{}).get(variant,variant)
            binding=event.get('activity_ids',{}).get(canonical,{})
            slot=next((s for s in baseline['slots'] if s['id']==binding.get('id')),None) if binding else reviewed_slot(baseline,'price_rub',variant)
            if slot:selected.append(slot)
        ids={s['id'] for s in selected}
        mapped_id=selected[0]['id'] if len(ids)==1 else None
        raw_km=km
        if len(mapped)==1 and mapped_id is not None:
            km=next(iter(mapped))
        records.append(dict(code=code,name=name,km=km,raw_km=raw_km,date=None,relay=bool(re.search(r'эстафет|relay',name,re.I)),
                            audience=course_audience(name),catalog_id=mapped_id,
                            variants=[dict(code=v.casefold(),name=v) for v in sorted(variants)]))
    return inventory_field(records,scope='activities',tracked_ids=tracked)


def rr_inventory(slots,baseline,course_map,*,context=None):
    groups=defaultdict(list)
    def label(name,start):
        name=KITS.sub('',name).strip()
        name=re.sub(r'[.\s]*\bслот\s*$','',name,flags=re.I).strip()
        suffix=re.search(r'\s*[-–—]\s*(\d{1,2})\s+('+ '|'.join(MONTHS)+r')$',name,re.I)
        if suffix and int(suffix[1])==start.day and MONTHS.index(suffix[2].casefold())+1==start.month:
            name=name[:suffix.start()].strip()
        return normalize(name)
    for row,start,km in slots:
        bound_id=(course_map or {}).get(row['code'],{}).get('id',row.get('catalog_slot_id'))
        groups[bound_id,label(row['name'],start).casefold(),start.date(),km,is_relay_course(row)].append((row,start,km))
    logical=[]
    for variants in groups.values():
        if len(variants)>1 and sum(not KITS.search(r['name']) for r,_,_ in variants)<=1 and any(KITS.search(r['name']) for r,_,_ in variants):
            logical.append(variants)
        else:
            logical.extend([[item] for item in variants])
    records=[]
    for group in logical:
        row,start,km=min(group,key=lambda item:(bool(KITS.search(item[0]['name'])),item[0]['code']))
        name=label(row['name'],start)
        siblings=[r for r,_,_ in group]
        rules=[(r,(course_map or {}).get(r['code'])) for r in siblings if r['code'] in (course_map or {})]
        mapped_id=None;observed=km;mapping_changed=False
        for variant,rule in rules:
            mapped_id=rule['id']
            if variant['name'].strip()==rule['name'] and variant['distance']==rule['reported_km']:
                observed=rule.get('km',km)
            else:
                mapping_changed=True
        records.append(dict(code=row['code'],name=name,km=observed,raw_km=km,date=start.date().isoformat(),
                            relay=is_relay_course(row),audience=course_audience(name),catalog_id=mapped_id,
                            mapping_changed=mapping_changed,
                            variants=[dict(code=r['code'],name=r['name']) for r in sorted(siblings,key=lambda r:r['code'])],
                            registration_disabled={r['code']:r['disableRegistration']
                                if type(r.get('disableRegistration')) is bool else None for r in siblings},
                            **(context or {})))
    return inventory_field(records,tracked_ids=[s['id'] for s in baseline['slots'] if 'id' in s])


def rr_review_context(payload):
    description = payload.get('descriptionHtml')
    return dict(regulation_code=payload.get('termsFileCode'),
                programme_sha256=hashlib.sha256(description.encode('utf-8')).hexdigest()
                if isinstance(description, str) else None)


def extract_date(text, *, expected_year):
    matches = list(re.finditer(DATE_PATTERN, text.casefold()))
    if len(matches) != 1:
        raise SourceError('expected one date in the event header')
    match = matches[0]
    first, month, year = match.groups()
    if int(year) != expected_year:
        raise SourceError('the page is for a different season')
    days = re.findall(r'\d{1,2}', match[0].split(month)[0])
    first_date = date(int(year), MONTHS.index(month) + 1, int(first))
    last_date = date(int(year), MONTHS.index(month) + 1, int(days[-1]))
    if first_date > last_date:
        raise SourceError('invalid event date range')
    return [first_date.isoformat(), last_date.isoformat()]


def require_title(title, identity):
    clean = re.sub(r'[\W_]+', ' ', title.casefold()).strip()
    key = re.sub(r'[\W_]+', ' ', identity.casefold()).strip()
    if key not in clean:
        raise SourceError('event identity was not found')


def price_value(text):
    match = re.fullmatch(r'([0-9][0-9 ]*)\s*(?:₽|руб\.?)', normalize(text))
    if not match:
        raise SourceError('price is missing or has an unexpected currency/format')
    return int(match[1].replace(' ', ''))


def make_field(field, observed, baseline, proof, subject='event', *, review=False):
    if review:
        decision = 'review'
    elif baseline is None:
        decision = 'observed_only'
    else:
        decision = 'unchanged' if observed == baseline else 'candidate'
    return {'field': field, 'subject': subject, 'observed': observed,
            'baseline': baseline, 'decision': decision, 'evidence': normalize(proof)[:180]}


def price_change_needs_review(current, value):
    return current is not None and value != current and not (current <= value * 2 and value <= current * 2)


def check_price(text, baseline, km, subject, sid=None):
    from pilot.course_identity import slot_by_id,reviewed_slot
    value=price_value(text)
    slot=slot_by_id(baseline,sid) if sid is not None else reviewed_slot(baseline,'price_rub',subject)
    if slot is None or slot['km']!=km:
        return dict(make_field('price_rub',value,None,'Нет проверенной привязки билета к постоянному ID',subject,review=True),slot_km=km,slot_id=None,identity_error='Нет постоянного ID')
    current=slot.get('price');suspicious=price_change_needs_review(current,value)
    proof=f'{text} — изменение более чем вдвое или смена бесплатного взноса' if suspicious else text
    return dict(make_field('price_rub',value,current,proof,subject,review=suspicious),slot_km=km,slot_id=slot['id'])


def show_date(text, baseline):
    dates = extract_date(text, expected_year=2027)
    return make_field('date_range', dates, baseline['dates'], text)


def unavailable_field(field, error, subject='event'):
    return make_field(field, 'Данные не подтверждены', None, str(error), subject, review=True)


def myrace_dates(text, *, season=None):
    if season is not None and not re.search(r'\b\d{4}\b', text):
        if season != 2027:
            raise SourceError('MyRace date format or season is unsupported')
        text += f' {season}'
    months = dict(zip(ENGLISH_MONTHS, MONTHS))
    if any(word in text.casefold().split() for word in months):
        text = ' '.join(months.get(word, word) for word in text.casefold().split())
    month_pattern = '|'.join(MONTHS)
    cross_month = re.fullmatch(
        rf'(\d{{1,2}}) ({month_pattern})\s*[-–—]\s*(\d{{1,2}}) ({month_pattern}) (2027)', text.casefold(),
    )
    if cross_month:
        first, first_month, last, last_month, year = cross_month.groups()
        dates = [date(int(year), MONTHS.index(month) + 1, int(day)).isoformat()
                 for day, month in ((first, first_month), (last, last_month))]
        if dates[0] <= dates[1]:
            return dates
    if not re.fullmatch(DATE_PATTERN, text.casefold()):
        raise SourceError('MyRace date format or season is unsupported')
    return extract_date(text, expected_year=2027)


def myrace_header_dates(header):
    anchor = header.select_one('a.text-large')
    text = visible_text(anchor)
    link = urlsplit(anchor.get('href', '')) if anchor else urlsplit('')
    year = re.fullmatch(r'/take/(20\d{2})', link.path)
    season = None
    if year and (link.scheme, link.netloc) in {('', ''), ('https', 'myrace.info')} and not (link.query or link.fragment):
        season = int(year[1])
    dates = myrace_dates(text, season=season)
    evidence = f'{text} · сезон MyRace {season}' if season and not re.search(r'\b\d{4}\b', text) else text
    return dates, evidence


def parse_myrace(data, baseline, *, event=None, today=None):
    event = event or SOURCE_REGISTRY['myrace_events']['80']
    page = BeautifulSoup(data, 'html.parser')
    header = page.select_one('.event-header')
    if not header:
        raise SourceError('MyRace event header is missing')
    titles = header.select('.heading-huge, .heading-medium')
    if len(titles) != 1:
        raise SourceError('MyRace event title is missing or ambiguous')
    title = visible_text(titles[0])
    if race_name_key(title) != race_name_key(event['title']):
        raise SourceError('MyRace event identity does not match')
    ranges, date_text = myrace_header_dates(header)
    fields = []
    if event.get('date_scope') != 'programme':
        about = visible_text(page.select_one('.event-about'))
        announcements = re.findall(
            r'(?:встреча|забег|соревнования|мероприятие)\s+состо(?:ится|ятся)\s+'
            r'(\d{1,2}\s+[а-яё]+\s+20\d{2})', about, re.I)
        try:
            declared = [extract_date(text, expected_year=2027) for text in announcements]
            conflicting = any(days != ranges for days in declared)
        except SourceError:
            declared, conflicting = [], True
        if conflicting:
            fields.append(dict(unavailable_field('date_range',
                'Дата в шапке MyRace расходится с явной датой мероприятия в описании'),
                header_dates=ranges, description_dates=declared))
        else:
            fields.append(make_field('date_range', ranges, baseline['dates'], date_text))
    if 'price_slots' in event:
        try:
            fields.extend(myrace_prices(page, baseline, event['price_slots'],event.get('activity_ids'),event.get('activity_aliases')))
        except SourceError as error:
            fields.append(unavailable_field('price_rub', error))
    checkout = f"/checkout/start/{event['id']}"
    badges = [visible_text(node) for node in page.select('a.push-right, span.push-right, .event-header .badge, .event-status') if displayed(node)]
    states = {text_status(text) for text in badges} - {None}
    state, announced = myrace_state(states, description_text(page.select_one('.event-about')))
    if state:
        checked_day=(today or datetime.now(MOSCOW).date()).isoformat()
        if checked_day>ranges[1]:
            state='closed'
        if state=='open' and baseline.get('deadline') and checked_day>baseline['deadline']:
            fields.append(unavailable_field('registration','Площадка показывает открытую регистрацию после срока в календаре'))
        else:
            fields.append(make_field('registration', state, baseline.get('state'), announced or ' / '.join(badges)))
    elif len(states) > 1:
        fields.append(unavailable_field('registration', 'Противоречивые статусы регистрации в карточке'))
    if header.select_one(f'a[href="{checkout}"]'):
        fields.append(make_field('registration_signal', 'checkout_link', None, checkout))
    try:
        fields.append(myrace_inventory(page,baseline,event))
    except SourceError as error:
        fields.append(unavailable_field('course_inventory',error))
    return fields


def myrace_activity_lengths(baseline,expected,bindings=None):
    if bindings is None:return expected
    if set(bindings)!=set(expected) or len({b['id'] for b in bindings.values()})!=len(bindings):
        raise SourceError('Reviewed MyRace activity IDs are incomplete or repeated')
    result={}
    for label,rule in bindings.items():
        slots=[s for s in baseline['slots'] if s.get('id')==rule['id']]
        if (len(slots)!=1 or slots[0].get('audience','adult')!='adult' or slots[0].get('name','')!=rule['name']
                or slots[0]['km'] not in rule['lengths']):
            raise SourceError('Reviewed MyRace activity binding changed')
        result[label]=slots[0]['km']
    return result


def myrace_prices(page, baseline, expected,bindings=None,aliases=None):
    expected=myrace_activity_lengths(baseline,expected,bindings)
    distances = {label.casefold(): km for label, km in expected.items()}
    slots = Counter(slot['km'] for slot in baseline['slots'] if slot.get('audience') != 'kids')
    if not bindings and (any(slots[km] != 1 for km in distances.values()) or len(set(distances.values())) != len(distances)):
        raise SourceError('MyRace activity mapping no longer matches the catalog')
    cards = page.select('.event-details .event-details__title')
    activity_heading = next((card for card in cards if visible_text(card) in ('Активности','Activities')), None)
    block = activity_heading.find_next_sibling('div') if activity_heading else None
    if block is None or 'block-text' not in block.get('class', []):
        raise SourceError('MyRace activity prices are missing')
    prices = {}
    for row in block.select('.event-details-amount'):
        cells = row.find_all('div', recursive=False)
        if not cells:
            raise SourceError('MyRace activity row is empty')
        name, *amounts = cells
        label = visible_text(name)
        key = (aliases or {}).get(label,label).casefold()
        if key not in distances:
            continue
        if key in prices or len(amounts) != 1:
            raise SourceError(f'MyRace duplicate or malformed activity: {label}')
        text = visible_text(amounts[0])
        km = distances[key]
        binding=next((r for n,r in (bindings or {}).items() if n.casefold()==key),{})
        prices[key] = check_price(text, baseline, km, label,sid=binding.get('id'))
        from pilot.course_identity import reviewed_slot
        slot=reviewed_slot(baseline,'price_rub',label)
        if slot:prices[key]['slot_id']=slot['id']
        if bindings:
            rule=next(r for name,r in bindings.items() if name.casefold()==key)
            prices[key]['slot_id']=rule['id']
    if prices.keys() != distances.keys():
        raise SourceError('MyRace activity block is incomplete')
    return list(prices.values())


def tariff_period(label, previous_end, season):
    text = normalize(label).casefold()
    first = re.fullmatch(r'льготная стартовая стоимость: до (\d{2})/(\d{2}) включительно', text)
    if first and previous_end is None:
        return None, date(season - 1, int(first[2]), int(first[1]))
    year_end = re.fullmatch(r'до конца (\d{4}) г\.', text)
    if year_end and previous_end is not None:
        return previous_end + timedelta(days=1), date(int(year_end[1]), 12, 31)
    months = 'январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split()
    pattern = '|'.join(months)
    period = re.fullmatch(rf'({pattern})(?:[-–]({pattern}))? (\d{{4}}) г\.(?: \(до (\d{{2}})\.(\d{{2}})\))?', text)
    if not period:
        raise SourceError('Unsupported tariff period')
    first_month, last_month, year, cutoff_day, cutoff_month = period.groups()
    year = int(year)
    first_month = months.index(first_month) + 1
    last_month = months.index(last_month) + 1 if last_month else first_month
    start = date(year, first_month, 1)
    end = date(year, last_month, calendar.monthrange(year, last_month)[1])
    if cutoff_day:
        cutoff = date(year, int(cutoff_month), int(cutoff_day))
        if not start <= cutoff <= end:
            raise SourceError('Tariff cutoff is outside its period')
        end = cutoff
    return start, end


def parse_tariff_schedule(data, baseline, *, event, today=None):
    today = today or datetime.now(MOSCOW).date()
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page), event['title'])
    labels = list(event['price_slots'])
    tables = [table for table in page.select('table') if table.select_one('tr')
              and [visible_text(cell) for cell in table.select_one('tr').find_all(['td', 'th'], recursive=False)][1:]
              == labels + ['kids']]
    if len(tables) != 1:
        raise SourceError('Tariff table cannot be identified uniquely')
    periods = []
    previous_end = None
    for row in tables[0].select('tr')[1:]:
        cells = [visible_text(cell) for cell in row.find_all(['td', 'th'], recursive=False)]
        if len(cells) != len(labels) + 2:
            raise SourceError('Tariff row is incomplete')
        start, end = tariff_period(cells[0], previous_end, SOURCE_REGISTRY['season'])
        if (end.year not in (SOURCE_REGISTRY['season'] - 1, SOURCE_REGISTRY['season'])
                or (start and start > end)
                or (previous_end and start != previous_end + timedelta(days=1))):
            raise SourceError('Tariff periods overlap or have a gap')
        prices = [int(text.replace(' ', '')) if re.fullmatch(r'\d[\d ]*', text) else None
                  for text in cells[1:]]
        if any(value is None or value <= 0 for value in prices):
            raise SourceError('Tariff price is missing or invalid')
        periods.append((start, end, prices, cells[0]))
        previous_end = end
    active = [period for period in periods if (period[0] is None or period[0] <= today) and today <= period[1]]
    if len(active) != 1:
        raise SourceError('No unique tariff applies on the check date')
    start, end, prices, proof = active[0]
    fields = [dict(make_field('tariff_rub', price, None, proof, label), slot_km=event['price_slots'][label],
                 valid_from=start.isoformat() if start else None, valid_through=end.isoformat())
            for label, price in zip(labels, prices)]
    from pilot.course_identity import reviewed_slot
    for field in fields:
        slot=reviewed_slot(baseline,'price_rub',field['subject'])
        if slot:field['slot_id']=slot['id']
    for sid in event.get('tariff_kids', []):
        slot = next(s for s in baseline['slots'] if s['id'] == sid and s.get('audience') == 'kids')
        fields.append(dict(make_field('tariff_rub', prices[-1], None, proof, slot.get('name', 'Детский старт')),
            slot_km=slot['km'], slot_id=sid, valid_from=start.isoformat() if start else None,
            valid_through=end.isoformat()))
    from pilot.price_periods import tariff_price_fields
    return tariff_price_fields(fields, baseline, today)


def parse_russiarunning(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), 'Арктический марафон 2027')
    fields = [show_date(visible_text(page.select_one('.event-date')), baseline)]
    rows = page.select('.distance-registration table.registration tr.info')
    try:
        fields.extend(arctic_prices(rows, baseline))
    except SourceError as error:
        fields.append(unavailable_field('price_rub', error))
    try:
        records=[]
        for row in rows:
            name=visible_text(row.select_one('td .event-name'))
            match=re.fullmatch(r'(\d+(?:[.,]\d+)?) (км|м)',name)
            if not match:
                raise SourceError('RussiaRunning course table is malformed')
            km=float(match[1].replace(',','.'))/(1000 if match[2]=='м' else 1)
            link=row.select_one('.action-button a[href]')
            code=urlsplit(link['href']).path if link else name.casefold()
            records.append(dict(code=code,name=name,km=ROAD_LENGTHS.get(km,km),date=baseline['dates'][0],
                                relay=False,audience=course_audience(name),catalog_id=None,variants=[dict(code=code,name=name)]))
        fields.extend(inventory_fields(inventory_field(records,tracked_ids=[s['id'] for s in baseline.get('slots',[]) if 'id' in s]),baseline))
    except SourceError as error:
        fields.append(unavailable_field('course_inventory',error))
    register_actions = offline_actions = 0
    for row in rows:
        action = row.select_one('.action-button a[href]')
        route = urlsplit(action['href']) if action else None
        if route and route.scheme == 'https' and route.netloc == 'russiarunning.com' and re.fullmatch(
            r'/ArcticMarathon_2027/[^/]+/Register', route.path
        ):
            register_actions += 1
        if row.select_one('.action-button [onclick*="offlineRegistration"], '
                          '.action-button [data-target="#offlineRegistrationModal"]'):
            offline_actions += 1
    proof = f'{register_actions} online distance links; {offline_actions} offline actions'
    signal = 'online_links' if register_actions else 'no_online_links'
    fields.append(make_field('registration_signal', signal, None, proof,
                             review=not register_actions or bool(offline_actions)))
    return fields


def arctic_prices(rows, baseline):
    prices = {}
    for row in rows:
        name = visible_text(row.select_one('td .event-name'))
        match = re.fullmatch(r'(\d+(?:[.,]\d+)?) (км|м)', name)
        if not match:
            raise SourceError('RussiaRunning distance could not be identified')
        value = float(match[1].replace(',', '.'))
        km = value / 1000 if match[2] == 'м' else value
        # The catalog abbreviates the two certified road lengths.
        slot_km = ROAD_LENGTHS.get(km, km)
        if slot_km in prices:
            raise SourceError('RussiaRunning duplicated a distance; price match is ambiguous')
        price = visible_text(row.select_one('td.text-center span.main-color'))
        prices[slot_km] = check_price(price, baseline, slot_km, name)
    if not prices or not baseline['prices'].keys() <= prices.keys():
        raise SourceError('RussiaRunning distance table is incomplete')
    return list(prices.values())


def published_datetime(value):
    if not isinstance(value, str) or 'T' not in value:
        raise SourceError('RussiaRunning timestamp is missing')
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError as error:
        raise SourceError('RussiaRunning timestamp is invalid') from error


def russiarunning_slots(payload, dates, course_map=None):
    rows = payload.get('races')
    if not isinstance(rows, list) or not rows:
        raise SourceError('RussiaRunning slot list is missing')
    slots = []
    codes = set()
    for row in rows:
        if not isinstance(row, dict):
            raise SourceError('RussiaRunning slot is malformed')
        name = row.get('name')
        if isinstance(name,str) and re.search(r'^\s*(?:трансфер|получение стартового пакета|выдача стартовых пакетов|заезд на колясках)\b',name,re.I):
            continue
        discipline = row.get('disciplineCode')
        if (discipline not in ('run', 'trail', 'run-relay') or row.get('isVirtualRace') is True
                or (isinstance(name, str) and VIRTUAL_RUN.search(name))):
            continue
        km, code = (row.get(key) for key in ('distance', 'code'))
        unknown_relay_length = discipline == 'run-relay' and km == 0
        if (type(km) not in (int, float) or (not 0 < km <= 1000 and not unknown_relay_length) or not isinstance(code, str)
                or not code or code in codes or not isinstance(name, str) or not name.strip()):
            raise SourceError('RussiaRunning slot identity or distance is ambiguous')
        start = published_datetime(row.get('raceDate'))
        if not dates[0] <= start.date().isoformat() <= dates[1]:
            raise SourceError('RussiaRunning slot date is outside the event range')
        codes.add(code)
        # Some road cards report a half marathon to three decimal places.
        road_half = (discipline == 'run' and km == 21.097
                     and re.search(r'полумарафон|\b21[.,]0975?\s*км\b', name, re.I))
        length = None if unknown_relay_length else 21.1 if road_half else ROAD_LENGTHS.get(km, km)
        rule = (course_map or {}).get(code)
        if rule:
            if name.strip() != rule['name'] or km != rule['reported_km']:
                raise SourceError('Reviewed platform course changed its name or reported distance')
            length = rule.get('km', length)
            row = dict(row, catalog_slot_id=rule['id'])
        slots.append((row, start, length))
    if not slots:
        raise SourceError('RussiaRunning lists no in-person running slots')
    return slots


def russiarunning_lineup_change(slots, known_slots, catalog_distances):
    detailed = {slot['km'] for slot in known_slots}
    from pilot import scope_policy
    known_slots = scope_policy.composition_slots(known_slots)
    known = Counter((slot['km'], is_relay_course(slot)) for slot in known_slots)
    known.update((km, False) for km in catalog_distances if km not in detailed)
    missing = known - Counter((km, is_relay_course(row)) for row, _, km in slots)
    if missing:
        labels = [f"{km:g}{' (эстафета)' if relay else ''}" for km, relay in sorted(missing)]
        return 'Среди слотов отсутствуют дистанции или варианты из календаря, км: ' + ', '.join(labels)
    known_repeated = Counter((slot['km'], is_relay_course(slot), slot['date']) for slot in known_slots
                             if known[slot['km'], is_relay_course(slot)] > 1 and slot.get('date'))
    observed_days = Counter((km, is_relay_course(row), start.date().isoformat()) for row, start, km in slots)
    if known_repeated - observed_days:
        return 'Повторяющиеся дистанции не совпадают с календарём по дням'
    return None


def russiarunning_course_starts(slots):
    groups = defaultdict(list)
    for item in slots:
        row, start, km = item
        label = KITS.sub('', row['name']).strip()
        groups[row.get('catalog_slot_id'), race_name_key(label), start, km, is_relay_course(row)].append((item, bool(KITS.search(row['name']))))
    starts = []
    for group in groups.values():
        plain_count = sum(not kit for _, kit in group)
        if len(group) > 1 and plain_count <= 1 and any(kit for _, kit in group):
            # A kit changes the purchase options, while an identical course and time describe one start.
            chosen, _ = min(group, key=lambda entry: (
                entry[0][0].get('hideRaceDate') is True, entry[1], entry[0][0]['code']))
            starts.append(chosen)
        else:
            starts.extend(item for item, _ in group)
    return starts


def russiarunning_start_times(slots, baseline):
    field_name = 'slot_start'
    known_slots = baseline['slots']
    matching_days = Counter((km, is_relay_course(row), start.date().isoformat()) for row, start, km in slots)
    slots_by_length = Counter((km, is_relay_course(row)) for row, _, km in slots)
    repeated = Counter(slot['km'] for slot in known_slots)
    published_groups = defaultdict(set)
    for row, at, km in slots:
        if row.get('hideRaceDate') is not True and row.get('catalog_slot_id') is not None:
            published_groups[km, at].add(row['catalog_slot_id'])
    shared = {key: sorted(ids) for key, ids in published_groups.items() if len(ids) > 1}
    fields = []
    for row, start, km in slots:
        if km is None or row.get('hideRaceDate') is True:
            continue
        relay = is_relay_course(row)
        day = start.date().isoformat()
        bound_id = row.get('catalog_slot_id')
        possible = [slot for slot in known_slots if type(bound_id) is int and slot['id']==bound_id and slot['km'] == km and is_relay_course(slot) == relay]
        if bound_id is not None:
            possible = [slot for slot in possible if slot.get('id') == bound_id
                        and slot.get('date') in (None, day)]
        if (repeated[km] > 1 and bound_id is None) or (bound_id is not None and len(possible) != 1):
            candidates = [slot['id'] for slot in known_slots if slot['km'] == km and 'id' in slot]
            fields.append(dict(make_field('course_binding',
                dict(platform_code=row['code'], name=row['name'], date=day, km=km,
                     relay=relay, candidate_ids=candidates), None,
                f"Код {row['code']}; кандидаты: {', '.join(map(str, candidates))}", row['name'], review=True),
                slot_code=row['code'], slot_km=km, binding_candidates=candidates))
            continue
        same_day = [slot for slot in possible if slot.get('date') == day]
        match = same_day or possible
        old = match[0] if len(match) == 1 else {}
        ambiguous = bool(old.get('time')) and (matching_days[km, relay, day] if same_day
                                               else slots_by_length[km, relay]) != 1
        if bound_id is not None:
            ambiguous = len({at for other, at, _ in slots if other.get('catalog_slot_id') == bound_id}) != 1
        known = f"{old.get('date', baseline['dates'][0])} {old['time']}" if old.get('time') else None
        proof = f"{row['code']}: {row['distance']} км, raceDate={row['raceDate']}"
        timestamp = start.isoformat(' ', timespec='minutes')
        fields.append(dict(make_field(field_name, timestamp, known, proof, row['name'],
                                      review=ambiguous or (len(match) > 1 and any(slot.get('time') for slot in match))
                                      or start.time() == datetime.min.time()),
                           slot_code=row['code'], slot_km=km, slot_relay=relay,
                           slot_id=old.get('id'), shared_start_ids=shared.get((km, start), [])))
    return fields or [unavailable_field(field_name, 'Платформа не показывает время стартов')]


def russiarunning_registration_window(slots, *, incomplete_lineup):
    windows = []
    try:
        for row, start, _ in slots:
            opens = published_datetime(row.get('registrationOpenDate'))
            closes = published_datetime(row.get('registrationCloseDate'))
            if not opens <= closes <= start:
                raise SourceError('RussiaRunning slot has an inconsistent registration window')
            windows.append((opens, closes))
    except SourceError as error:
        return unavailable_field('registration_window', error)
    first = min(opens for opens, _ in windows).date().isoformat()
    last = max(closes for _, closes in windows).date().isoformat()
    proof = f'{len(slots)} очных слотов'
    if incomplete_lineup:
        proof = f'Сроки только по опубликованным слотам ({proof}). Состав дистанций требует сверки'
    return make_field('registration_window', [first, last], None, proof, review=bool(incomplete_lineup))


def russiarunning_deadline(slots, registrations, baseline, payload, *, now):
    """Срок приёма заявок для календаря: общий срок взрослых дистанций (`pilot/registration_deadline.py`).

    Поля нет, если общий срок поставить нельзя: сайт тогда ничего не показывает и ничего не закрывает.
    Исключение — запись, которую организатор открыл снова: ранее прочитанный срок уже прошёл, а
    взрослая дистанция открыта, и нового общего срока нет; тогда устаревший срок снимается."""
    from pilot import registration_deadline as rule
    moment = now.astimezone(timezone.utc).replace(tzinfo=None)
    value, why = rule.derive(slots, baseline, platform=rule.platform_offset(payload), now=moment)
    if value is not None:
        adult = sum(rule.slot_kind(row, km, baseline) == 'adult' for row, _, km in slots)
        return [dict(make_field('registration_deadline', value, None,
                                f'{adult} взрослых слотов: registrationCloseDate, время площадки — UTC'), explicit=True)]
    saved = baseline.get('registration_deadline') or {}
    old, source = ({'date': saved['date'], 'time': saved.get('time')} if saved.get('date') else None), saved.get('source')
    reopened = any(state['state'] == 'open' and rule.slot_kind(row, km, baseline) == 'adult'
                   for (row, _, km), state in zip(slots, registrations))
    zone = rule.site_offset(baseline)
    if old and source and reopened and rule.moment(old) <= moment + zone:
        return [dict(make_field('registration_deadline', None, None,
                                f'Запись открыта, прежний срок прошёл, нового общего срока нет: {why}'),
                     explicit=True, clears=True)]
    return []


def parse_russiarunning_api(data, baseline, *, code, course_map=None, now=None):
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get('code') != code:
        raise SourceError('RussiaRunning event code does not match')
    dates = [published_datetime(payload.get(key)).date().isoformat() for key in ('beginDate', 'endDate')]
    if any(not day.startswith('2027-') for day in dates) or dates[0] > dates[1]:
        raise SourceError('RussiaRunning event dates are inconsistent with the season')
    fields = [make_field('date_range', dates, baseline['dates'], f'{code}: beginDate / endDate')]
    if payload.get('isCancelled') is True or payload.get('isCanceled') is True:
        fields.append(dict(make_field('cancellation',True,baseline.get('cancelled',False),'Явная отмена события в API площадки'),explicit=True))
    from pilot.document_links import rr_link
    fields.append(make_field('regulation_links',rr_link(payload),None,'Ссылки на положения в ответе площадки'))
    document = reviewed_regulations().get(str(baseline.get('id')), {})
    expected = document.get('url', '')
    expected_code = re.search(r'/file/([^/]+)/', expected)
    if expected_code:
        current_code, filename = payload.get('termsFileCode'), payload.get('termsFilePath')
        if (not isinstance(current_code, str) or not re.fullmatch(r'[0-9a-fA-F-]{36}', current_code)
                or not isinstance(filename, str) or not filename):
            fields.append(unavailable_field('regulation_link', 'Платформа не показывает ссылку на текущее положение'))
        else:
            current = (expected if current_code.casefold() == expected_code[1].casefold()
                       else f'https://reg.russiarunning.com/file/{current_code}/{quote(filename, safe="")}/download')
            fields.append(make_field('regulation_link', current, expected, 'Ссылка на текущее положение на площадке'))
    try:
        context=rr_review_context(payload)
        fields.extend(inventory_fields(rr_inventory(russiarunning_slots(payload,dates),baseline,course_map,context=context),baseline))
        slots = russiarunning_slots(payload, dates, course_map)
        reviewed_inventory=next(f['observed'] for f in fields if f['field']=='course_inventory')
        excluded={v['code'] for row in reviewed_inventory
                  if row.get('exclude_from_catalogue') and not row.get('mapping_changed')
                  for v in row['variants']}
        for row,_,_ in slots:
            ids={r.get('catalog_id') for r in reviewed_inventory if not r.get('mapping_changed') and any(v['code']==row['code'] for v in r['variants'])}-{None}
            if row.get('catalog_slot_id') is None and len(ids)==1:row['catalog_slot_id']=ids.pop()
        slots=[item for item in slots if item[0]['code'] not in excluded]
        if not slots:
            raise SourceError('No in-person running slots remain after reviewed exclusions')
    except SourceError as error:
        return fields + [unavailable_field(name, error)
                         for name in ('slot_start', 'registration_window', 'registration')]

    starts = russiarunning_course_starts(slots)
    fields.extend(russiarunning_start_times(starts, baseline))
    # The inventory already checks every permanent catalogue ID, with exact
    # reviewed identities (e.g. a paired race or a nominal carnival distance).
    # Raw numeric counters must not contradict that complete reconciliation.
    inventory_complete = any(f['field'] == 'distances_km' and f['decision'] == 'unchanged' for f in fields)
    lineup_change = (None if inventory_complete else
                     russiarunning_lineup_change(starts, baseline['slots'], baseline.get('distances', ())))
    registration_window=russiarunning_registration_window(slots, incomplete_lineup=lineup_change)
    fields.append(registration_window)
    if lineup_change:
        fields.append(unavailable_field('slot_start', lineup_change))
        fields.append(unavailable_field('registration', lineup_change))
        return fields
    lineup = 'Слоты календаря найдены на площадке'
    fields.append(dict(make_field('lineup', lineup, lineup, lineup), matched_distances=baseline.get('distances', [])))

    now = now or datetime.now(timezone.utc)
    registrations = [dict(code=row['code'],name=row['name'],km=km,state=rr_course(row,now)[0],reason=rr_course(row,now)[1],
                          opens=row.get('registrationOpenDate'),closes=row.get('registrationCloseDate'))
                     for row, _, km in slots]
    if registration_window['decision']=='review':
        for row in registrations:
            if row['state']=='open':
                row.update(state=None,reason='Сроки регистрации противоречат программе площадки')
    else:
        fields.extend(russiarunning_deadline(slots,registrations,baseline,payload,now=now))
    state = registration_aggregate(registrations)
    if state:
        count=sum(row['state']==state for row in registrations)
        fields.append(dict(make_field('registration', state, baseline.get('state'),
                                      f'Проверены сроки, разрешение регистрации и лимиты; {state}: {count}/{len(slots)} слотов'),
                           course_states=registrations))
    else:
        available = sum(row.get('isParticipantLimitReached') is False and row.get('disableRegistration') is False
                        and row.get('hideAvailabilityParticipantsCount') is not True
                        and type(row.get('availableRegistrationsCount')) is int and row['availableRegistrationsCount'] > 0
                        and km is not None for row, _, km in slots)
        signal = 'available_slots' if available else 'no_verified_availability'
        hidden = sum(row.get('hideAvailabilityParticipantsCount') is True for row, _, _ in slots)
        proof = f'Места показаны на {available} из {len(slots)} дистанций'
        if hidden:
            proof += f'. Остаток мест скрыт у {hidden} из {len(slots)} слотов'
        fields.append(dict(make_field('registration_signal', signal, None, proof,
                                      review=not available),course_states=registrations))
    return fields


def parse_kazan(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), 'СберПрайм Казанский марафон 2027')
    fields = [show_date(visible_text(page.select_one('.event-date')), baseline)]
    labels = [visible_text(node) for node in page.select('.distance-registration table.registration tr.info .event-name')]
    lengths = [match[0] for label in labels if (match := KM_PATTERN.match(label))]
    if len(lengths) != len(labels) or not lengths:
        return fields + [unavailable_field('distances_km', 'Таблица дистанций Казанского марафона неполна')]
    return fields + [compare_distance_list(lengths, baseline, provider='RussiaRunning / Kazan')]


def grut_page_date(page, baseline):
    require_title(visible_text(page.select_one('#about .story-text')), 'Golden Ring Ultra-Trail 100')
    return show_date(visible_text(page.select_one('#about .story-left h2')), baseline)


def parse_grut_mirror(data, baseline):
    return [grut_page_date(BeautifulSoup(data, 'html.parser'), baseline)]


def parse_grut_page(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    fields = [grut_page_date(page, baseline)]
    block = ' '.join(visible_text(node) for node in page.select('#reg .reg:not([hidden])'))
    soldout = re.search(r'регистрация.{0,90}закрыта по достижению лимит[^!?.]*', block, re.I)
    open_now = re.search(r'регистрация открыта', block, re.I)
    if bool(soldout) != bool(open_now):
        proof = (soldout or open_now)[0]
        fields.append(make_field('registration', 'soldout' if soldout else 'open', baseline['state'], proof))
    else:
        fields.append(make_field('registration_signal', 'ambiguous' if soldout else 'missing', None,
                                 block or 'Registration section not found', review=True))
    return fields


def parse_grut_rules(data, baseline):
    reader = PdfReader(BytesIO(data), strict=True)
    if len(reader.pages) < 2:
        raise SourceError('GRUT regulations are truncated')
    # The December 2026 edition loses almost every space with pypdf's font-based width.
    first = normalize(reader.pages[0].extract_text(space_width=200.0))
    require_title(first[:200], 'Golden Ring Ultra Trail 100')
    date_heading = re.search(r'Дата мероприятия:\s*([^\.]{5,70}?года)', first)
    fields = [show_date(date_heading[1] if date_heading else '', baseline)]
    text = first + ' ' + normalize(reader.pages[1].extract_text(space_width=200.0))
    fields.extend(grut_course_fields(text, baseline, fields[0]['observed']))
    return fields


def grut_program(text, dates):
    section = re.search(r'3\.1\.\s*Дата проведения:\s*[^.]+?года\s+(.*?)\s*3\.2\.', text)
    if not section:
        return []
    heading = rf'(?<!\d)(\d{{1,2}} (?:{"|".join(MONTHS)}) \d{{4}} года)\b'
    blocks = re.split(heading, section[1], flags=re.I)
    rows = []
    for date_text, programme in zip(blocks[1::2], blocks[2::2]):
        try:
            day = extract_date(date_text, expected_year=2027)[0]
        except ValueError:
            continue
        if not dates[0] <= day <= dates[1]:
            continue
        for row in re.finditer(r'(?<!\d)([01]\d|2[0-3]):([0-5]\d)\s*[-–—]\s*'
                               r'(.+?)(?=\s+\d{2}:\d{2}\s*[-–—]|$)', programme):
            rows.append((row[3], f'{day} {row[1]}:{row[2]}', row[0]))
    return rows


def grut_course_fields(text, baseline, dates):
    section = re.search(r'3\.3\.\s*Дистанции:\s*(.*?)\s*4\.\s*Руководство', text)
    lengths = re.findall(r'(?:^|;\s*)([^;]+?)\s+[-–—]\s+(\d+(?:[.,]\d+)?)\s*км'
                         r'(?:,\s*набор\s+(\d+)\s*м)?(?=\s*[.;]|\s*$)', section[1] if section else '')
    programme = grut_program(text, dates)
    fields = []
    for name, alias in GRUT_COURSES:
        slots = [slot for slot in baseline['slots']
                 if (label := slot.get('name', '')) == name or label.startswith(name + ' ·')]
        if len(slots) != 1:
            continue
        slot = slots[0]
        observed = [(label, float(km.replace(',', '.')), int(ascent) if ascent else None)
                    for label, km, ascent in lengths if re.search(alias, label, re.I)]
        if len(observed) == 1 and 0 < observed[0][1] <= 1000:
            label, km, ascent = observed[0]
            proof = f'{label} — {km:g} км'
            fields.append(make_field('km', km, slot['km'], proof, name))
            if ascent is not None:
                fields.append(make_field('ascent_m', ascent, slot.get('ascent'), f'{proof}, набор {ascent} м', name))
            elif 'ascent' in slot:
                fields.append(unavailable_field('ascent_m', 'В строке положения нет набора высоты', name))
        else:
            fields.append(unavailable_field('km', 'Дистанция не найдена однозначно в положении', name))
            if 'ascent' in slot:
                fields.append(unavailable_field('ascent_m', 'Строка дистанции не найдена однозначно в положении', name))
        if name == 'FUN RUN':  # The rules give several age-group starts, and the catalog has one combined entry.
            continue
        starts = [(value, proof) for label, value, proof in programme if re.search(alias, label, re.I)]
        if len(starts) != 1:
            fields.append(unavailable_field('slot_start', 'Старт не найден однозначно в программе положения', name))
            continue
        value, proof = starts[0]
        old = f"{slot.get('date', baseline['dates'][0])} {slot['time']}" if slot.get('time') else None
        fields.append(dict(make_field('slot_start', value, old, proof, name),
                           slot_km=slot['km'], slot_relay=is_relay_course(slot)))
    return fields


def compare_distance_list(labels, baseline, *, provider):
    observed = set()
    for label in labels:
        match = KM_PATTERN.fullmatch(label)
        if match:
            observed.add(float(match[1].replace(',', '.')))
    if not observed:
        raise SourceError(f'{provider} individual distances could not be found')
    return make_field('distances_km', sorted(observed), baseline['distances'] or None, ' / '.join(labels))


def parse_html_programme(data, baseline, *, event):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.title), event['title'])
    if event.get('profile'):
        from pilot.document_schedule import extract_schedule
        # Без `date_selector` общей строки дат на странице нет: дни называет само расписание (`profile.dates`).
        days = page.select(event['date_selector']) if event.get('date_selector') else None
        if event.get('schedule_heading'):
            headings = [h for h in page.select('h2') if visible_text(h) == event['schedule_heading']]
            schedules = [h.parent for h in headings]
        else:
            schedules = page.select(event['schedule_selector'])
        if (days is not None and len(days) != 1) or len(schedules) != 1:
            raise SourceError('Programme date/section is missing or ambiguous')
        for marker in event.get('identity_markers', []):
            require_title(visible_text(page), marker)
        text = visible_text(schedules[0])
        if days is not None:
            text = 'Даты события: '+visible_text(days[0])+' Программа события: '+text
        if event.get('single_day_rows'):
            from pilot.document_schedule import dates as programme_dates
            declared = re.findall(r'\b\d{2}\.\d{2}\.20\d{2}\b',visible_text(schedules[0]))
            header_days = programme_dates(visible_text(days[0]))
            if not declared or header_days[0] != header_days[1] or any(programme_dates(d) != header_days for d in declared):
                raise SourceError('Programme rows conflict with the event day')
        profile = dict(event['profile'], url=event['url'])
        if days is not None:
            profile['dates'] = [r'Даты события:\s*(?P<date>.*?)\s+Программа события:']
        parsed = extract_schedule(text, baseline, profile)
        fields = parsed['fields']
        if event.get('move_single_day_courses') and not parsed['issues']:
            times = {str(f['slot_id']):f['observed'][11:] for f in fields
                     if f['field'] == 'slot_start' and isinstance(f['observed'],str)}
            for field in fields:
                if field['field'] == 'date_range':
                    field.update(move_single_day_courses=True,shift_times=times)
        for issue in parsed['issues']:
            fields.append(dict(unavailable_field(issue['field'], issue['reason']), slot_id=issue.get('slot_id')))
        return fields
    marker = event.get('marker', 'Предварительное Расписание')
    sections = [node for node in page.select('.t-rec') if marker in visible_text(node)]
    if len(sections) != 1:
        raise SourceError('Programme section is missing or ambiguous')
    text = visible_text(sections[0])
    if until := event.get('until'):
        text = text.split(until)[0]  # в том же блоке бывает программа другого старта (пивная миля)
    require_title(text, event.get('section_identity', event['title']))
    dates = extract_date(text, expected_year=SOURCE_REGISTRY['season'])
    if dates[0] != dates[1]:
        raise SourceError('Programme has more than one competition day')
    fields = [make_field('date_range', dates, baseline['dates'], text)]
    entries = re.findall(r'(\d{1,2}:\d{2})\s*[-–—]\s*(.*?)(?=(?:—\s*)?\d{1,2}:\d{2}\s*[-–—]|$)', text)
    for code, rule in event['courses'].items():
        slots = [slot for slot in baseline['slots'] if slot['id'] == rule['id']]
        if len(slots) != 1:
            raise SourceError('Programme course no longer matches a permanent distance')
        slot = slots[0]
        matches = [(dates[0] + ' ' + time, label) for time, label in entries
                   if re.match(rule['pattern'], label, re.I)]
        if not matches:
            fields.append(unavailable_field('slot_start', 'Старт не найден в программе', slot.get('name', code)))
            continue
        old = f"{slot.get('date', baseline['dates'][0])} {slot['time']}" if slot.get('time') else None
        times = sorted({value for value, _ in matches})
        if len(times) > 1:
            fields.append(dict(make_field('start_waves', times, None, 'Несколько возрастных волн', code),
                               slot_code=code, slot_km=slot['km']))
        fields.append(dict(make_field('slot_start', times[0] if len(times) == 1 else None, old,
                                      ' / '.join(label for _, label in matches), slot.get('name', code),
                                      review=len(times) > 1 and old is not None),
                           slot_code=code, slot_km=slot['km'], slot_relay=is_relay_course(slot),
                           slot_audience=slot.get('audience', 'adult')))
    return fields


def parse_api_programme(data, baseline, *, event):
    from pilot.document_schedule import extract_schedule
    payload = json.loads(data)
    if payload.get('code') != event['code']:
        raise SourceError('Programme event code does not match')
    require_title(payload.get('title', ''), event['title'])
    dates = [published_datetime(payload[key]).date().isoformat() for key in ('beginDate','endDate')]
    if dates[0] != dates[1] or not dates[0].startswith('2027-'):
        raise SourceError('Programme requires a single confirmed day in 2027')
    # Программа обычно в programHtml; у части городов расписание лежит в другом поле (`field`) и дата без года.
    text = visible_text(BeautifulSoup(payload.get(event.get('field', 'programHtml')) or '', 'html.parser'))
    found = list(re.finditer(event['date_pattern'], text, re.I))
    if len(found) == 1 and not re.search(r'20\d{2}', found[0]['date']):
        # Год берётся из дат события, которые уже проверены выше; шаблон даты допускает и запись с годом.
        text = text[:found[0].end('date')] + ' ' + dates[0][:4] + text[found[0].end('date'):]
        found = list(re.finditer(event['date_pattern'], text, re.I))
    if len(found) != 1 or extract_date(found[0]['date'], expected_year=2027) != dates:
        raise SourceError('Programme date conflicts with event date or is missing')
    profile = dict(event['profile'], dates=[event['date_pattern']])
    parsed = extract_schedule(text, baseline, profile)
    fields = parsed['fields']
    for issue in parsed['issues']:
        fields.append(dict(unavailable_field(issue['field'],issue['reason']),slot_id=issue.get('slot_id')))
    return fields


def parse_toplist(data, baseline, *, url, today=None, course_ids=None):
    from pilot.ascent import published as published_ascent
    today = today or datetime.now(MOSCOW).date()
    page = BeautifulSoup(data, 'html.parser')
    events = []
    for node in page.select('script[type="application/ld+json"]'):
        value = json.loads(node.string or '')
        if isinstance(value, dict) and value.get('@type') == 'Event':
            events.append(value)
    if len(events) != 1 or event_url_key(events[0].get('url')) != event_url_key(url):
        raise SourceError('TopList event identity is missing or ambiguous')
    event = events[0]
    if (not isinstance(event.get('name'), str) or not event['name'].strip()
            or any(not isinstance(event.get(key), str) for key in ('startDate', 'endDate'))):
        raise SourceError('TopList event name or dates are malformed')
    require_title(visible_text(page.title), event['name'])
    dates = [date.fromisoformat(event[key][:10]).isoformat() for key in ('startDate', 'endDate')]
    if dates[0] > dates[1] or any(not value.startswith('2027-') for value in dates):
        raise SourceError('TopList event belongs to another season or has invalid dates')
    date_observation = make_field('date_range', dates, baseline['dates'], f"TopList {event['name']}")
    reviewed = SOURCE_REGISTRY.get('toplist_date_reviews', {}).get(str(baseline.get('id')))
    if (reviewed and url == reviewed['url'] and dates == reviewed['observed']
            and baseline['dates'] == reviewed['catalogue']):
        date_observation.update(decision='review', evidence=reviewed['reason'])
    fields = [date_observation]
    cards = page.select('.race-distance-card')
    embedded = embedded_error = None
    try:
        embedded = read_toplist_event(page, url, event, nonrunning_options=
            SOURCE_REGISTRY.get('toplist_nonrunning_options', {}).get(str(baseline.get('id')), ()))
    except (ValueError, KeyError, TypeError) as error:
        embedded_error = error
    tickets = embedded['distances'] if embedded and len(cards) == len(embedded['distances']) else []
    amounts = [];future_tariffs=[]
    for index, card in enumerate(cards):
        label = visible_text(card.select_one('.race-distance-card__title'))
        match = re.match(r'^(\d+(?:[.,]\d+)?)\s*км\b', label, re.I)
        amount = visible_text(card.select_one('.distance-registration-card__price'))
        if not match or not amount:
            continue
        km = float(match[1].replace(',', '.'))
        from pilot.course_identity import reviewed_slot
        from pilot.course_identity import slot_by_id
        target=slot_by_id(baseline,course_ids[label]) if course_ids and label in course_ids else reviewed_slot(baseline,'price_rub',label)
        if target is None and tickets:
            ticket = tickets[index]
            if not ticket.get('nonrunning') and ticket['length'] == km:
                target = reviewed_slot(baseline, 'price_rub', label, observed={
                    'code': str(ticket['id']), 'km': km, 'date': ticket['distanceDate'],
                })
        elif target and target['km'] != km:
            target = None
        if target is None:
            continue
        try:
            field = check_price(amount, baseline, target['km'], label, sid=target['id'])
        except SourceError:
            # A donation minimum or malformed price must not discard the
            # independently verified event identity, dates and course inventory.
            field = dict(unavailable_field('price_rub',
                f'Цена «{amount}» не подтверждает точный обязательный взнос'),
                subject=label, slot_km=target['km'], slot_id=target['id'])
            amounts.append(field)
            continue
        try:
            future_dates = [];future_amounts=[]
            for notice in card.select('.distance-price-notice__item'):
                notice_text = visible_text(notice)
                next_price = re.fullmatch(r'С (\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s*[—–-]\s*(\d[\d ]*) ₽', notice_text)
                if not next_price:
                    raise SourceError('Unsupported future tariff format')
                day, month, year, price = next_price.groups()
                event_day = date.fromisoformat(dates[0])
                year = int(year) if year else event_day.year - (int(month) > event_day.month)
                changes_on = date(year, int(month), int(day))
                if changes_on <= today or changes_on > event_day:
                    raise SourceError('Displayed current price conflicts with its tariff change date')
                future_dates.append(changes_on);future_amounts.append((changes_on,int(price.replace(' ',''))))
            if future_dates:
                field['valid_through'] = (min(future_dates) - timedelta(days=1)).isoformat()
                if len(set(future_dates))!=len(future_dates):raise SourceError('Repeated future tariff date')
                future_amounts.sort()
                for i,(on,amount) in enumerate(future_amounts):
                    period=dict(valid_from=on.isoformat(),tariff_verified=True,slot_id=target['id'],slot_km=target['km'])
                    if i+1<len(future_amounts):period['valid_through']=(future_amounts[i+1][0]-timedelta(days=1)).isoformat()
                    future_tariffs.append(dict(make_field('price_rub',amount,target.get('price'),f'Объявленный тариф TopList с {on.isoformat()}',label),**period))
        except (SourceError, ValueError) as error:
            field.update(decision='review', evidence=normalize(str(error)))
        amounts.append(field)
    if len({field['slot_km'] for field in amounts}) != len(amounts):
        fields.append(unavailable_field('price_rub', 'TopList has duplicate distances with different purchase options'))
    else:
        fields.extend(amounts);fields.extend(future_tariffs)
    unpublished = False
    try:
        if embedded_error is not None:
            raise embedded_error
        if embedded:
            states=[]
            for course in embedded['distances']:
                if course.get('nonrunning'):continue
                limit,count=course['slotNumber'],course['registrationsCount']
                flag=course['isRegistrationOpen'];global_flag=embedded['isRegistrationOpen']
                valid_flags=type(flag) in (int,bool) and flag in (0,1) and type(global_flag) in (int,bool) and global_flag in (0,1)
                valid_count=type(limit) is int and type(count) is int and limit>=0 and count>=0
                state=('closed' if today.isoformat()>dates[1] else
                       'soldout' if valid_count and limit>0 and count>=limit else
                       'open' if valid_flags and flag==global_flag==1 else
                       None)
                states.append(dict(code=str(course['id']),km=course['length'],state=state))
            state=registration_aggregate(states)
            if state:
                fields.append(dict(make_field('registration',state,baseline.get('state'),
                                              'Статусы регистрации и лимиты слотов в данных TopList'),course_states=states))
            if len(cards)!=len(embedded['distances']):
                raise SourceError('TopList course cards do not match embedded identities')
            # The event's offer settings are independent of how distance
            # lengths are rounded for display in the inventory below.
            flag = embedded['isRegistrationOpen']
            courses = [c for c in embedded['distances'] if not c.get('nonrunning')]
            unpublished = (not state and today.isoformat() < dates[0]
                           and type(flag) in (int, bool) and flag == 0 and courses
                           and all(c.get('offer_unpublished') for c in courses)
                           and not page.select('.distance-registration-card__price, .distance-price-notice__item'))
            if unpublished:
                proof = 'TopList: запись выключена, цены и тарифы ещё не опубликованы'
                fields.extend(dict(unavailable_field(field, proof), not_published=True)
                              for field in ('registration', 'price_rub'))
            elif not state:
                fields.append(unavailable_field('registration','Регистрация недоступна: причина и дата открытия не подтверждены'))
            inventory=[];ascents={}
            for course,card in zip(embedded['distances'],cards):
                if course.get('nonrunning'):continue
                label=visible_text(card.select_one('.race-distance-card__title'))
                ascents[str(course['id'])]=published_ascent(label,course.get('climb'))
                length=re.match(r'^(\d+(?:[.,]\d+)?)\s*км\b',label,re.I)
                if not length or float(length[1].replace(',','.'))!=course['length']:
                    raise SourceError('TopList displayed course length differs from embedded course')
                inventory.append(dict(code=str(course['id']),name=label,km=course['length'],date=course['distanceDate'],
                                      relay=bool(re.search(r'эстафет|relay',label,re.I)),audience=course_audience(label),
                                      catalog_id=(course_ids or {}).get(str(course['id'])),variants=[dict(code=str(course['id']),name=label)]))
            snapshot=inventory_field(inventory,tracked_ids=[s['id'] for s in baseline['slots'] if 'id' in s])
            excluded=[dict(code=str(c['id']),name=c['nonrunning_label'],reason='donation_without_participation')
                      for c in embedded['distances'] if c.get('nonrunning')]
            if excluded:snapshot['excluded_nonrunning']=excluded
            snapshot['ascents']=ascents
            fields.extend(inventory_fields(snapshot,baseline))
    except (ValueError,KeyError,TypeError) as error:
        name = 'course_inventory' if unpublished else 'registration'
        fields.append(unavailable_field(name,error))
    from pilot.price_periods import price_deadline_fields
    return price_deadline_fields(fields, baseline, today)


def parse_hard_calendar(data, baseline, *, title):
    from pilot.document_links import page_links
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.title), 'HARD TRAIL 2027')
    labels = page.find_all(string=lambda value: value and normalize(value) == title)
    dates = set();links={}
    for label in labels:
        for parent in list(label.parents)[:8]:
            try:
                value = extract_date(visible_text(parent), expected_year=2027)
            except SourceError:
                continue
            dates.add(tuple(value))
            for link in page_links(str(parent),'https://hardadventure.ru/hardtrail2027'):links[link['url']]=link
            break
    if len(dates) != 1:
        raise SourceError('HARD TRAIL calendar card is missing or ambiguous')
    return [make_field('date_range', list(dates.pop()), baseline['dates'], title),
            make_field('regulation_links',sorted(links.values(),key=lambda r:r['url']),None,'Ссылки в карточке выбранного этапа')]


def parse_season_watch(data, baseline, *, title, url, aliases=()):
    page = BeautifulSoup(data, 'html.parser')
    # Организатор может писать имя в заголовке по-разному: «ЗЕЛРАН» и «ZELRUN 2027».
    heading = visible_text(page.title)
    require_title(heading, next((name for name in aliases if name.casefold() in heading.casefold()), title))
    candidates = [visible_text(page.title)]
    candidates.extend(visible_text(node) for node in page.select('h1,h2,h3,.tn-atom')
                      if len(visible_text(node)) < 100)
    # Между словом и годом бывает короткое имя серии: «сезон OBT 2027» (Open Band, 18.12.2026).
    pattern = rf'\b(?:сезон|календарь|забеги|трейлы)\s+(?:(?-i:[A-ZА-ЯЁ]{{2,5}})\s+)?{SOURCE_REGISTRY["season"]}\b'
    proof = next((text for text in candidates if re.search(pattern, text, re.I)), '')
    if str(SOURCE_REGISTRY['season']) in candidates[0]:
        proof = candidates[0]
    return [make_field('season_announcement', {'announced': bool(proof), 'organizer': title,
                                              'season': SOURCE_REGISTRY['season'], 'url': url},
                       None, proof or 'Анонс сезона не найден в заголовке или календаре организатора')]


def parse_wildtrail(data, baseline):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.title), 'Dagestan Wild Trail')
    heading = page.select_one('h1.tn-atom')
    title = visible_text(heading)
    require_title(title, 'Гуниб')
    fields = [show_date(title, baseline)]
    markers = ('/dwt/unikda100', '/dwt/extreme')
    sections = []
    for marker in markers:
        anchor = page.select_one(f'a[href$="{marker}"]')
        section = anchor.find_parent(class_='t-rec') if anchor else None
        sections.append(section)
    if sections[0] is None or sections[0] is not sections[1]:
        raise SourceError('Wild Trail distance card section could not be identified')
    labels = [normalize(text) for node in sections[0].select('.tn-atom') for text in node.stripped_strings]
    distances = [label for label in labels if KM_PATTERN.fullmatch(label)]
    fields.append(compare_distance_list(distances, baseline, provider='Wild Trail'))
    hero = heading.find_parent(class_='t-rec')
    actions = visible_text(hero)
    opens = bool(re.search(r'\bрегистрация открыта\b', actions, re.I))
    closes = bool(re.search(r'\bрегистрация закрыта\b', actions, re.I))
    if opens != closes:
        fields.append(make_field('registration', 'open' if opens else 'closed', baseline['state'],
                                 'Регистрация открыта' if opens else 'Регистрация закрыта'))
    else:
        fields.append(make_field('registration_signal', 'ambiguous' if opens else 'missing', None,
                                 'Wild Trail event header', review=True))
    return fields


MOSCOW_MARATHON_TITLES = ('Московский марафон', 'СберПрайм Московский марафон', 'The Moscow marathon',
                          'Sberprime Moscow marathon', 'Moscow marathon')


def community_dates(card):
    day = visible_text(card.select_one('.marathon-tiles-item__day'))
    month = visible_text(card.select_one('.marathon-tiles-item__month')).casefold()
    russian_month = MONTHS[ENGLISH_MONTHS.index(month)] if month in ENGLISH_MONTHS else month
    return extract_date(f'{day} {russian_month} 2027', expected_year=2027)


def community_card(page, titles, occurrence=None):
    """Карточка выбранного старта в календаре runc.run и её раскрывающаяся панель."""
    names = {race_name_key(name) for name in titles}
    matching = [card for card in page.select('.marathon-tiles-item')
                if race_name_key(visible_text(card.select_one('.marathon-tiles-item__name'))) in names
                and visible_text(card.select_one('.marathon-tiles-item__year')) == '2027']
    if len(matching) != (2 if occurrence is not None else 1):
        raise SourceError('Running Community calendar has an unexpected number of cards for this event in 2027')
    if occurrence is not None:
        matching.sort(key=community_dates)
        # Disambiguate the spring and autumn editions even if one of the dates changes.
        if (community_dates(matching[0])[0] >= '2027-07-01' or
                community_dates(matching[1])[0] < '2027-07-01'):
            raise SourceError('Running Community spring and autumn editions are ambiguous')
    card = matching[occurrence or 0]
    target = card.get('href', '')
    panel = page.select_one(target) if re.fullmatch(r'#marathonItem\d+', target) else None
    if panel is not None and race_name_key(visible_text(panel.select_one('.big-slider-item__info-name'))) not in names:
        panel = None
    return card, panel


def parse_runningcommunity(data, baseline, *, titles=MOSCOW_MARATHON_TITLES, occurrence=None, distances=True):
    from pilot.document_links import page_links
    page = BeautifulSoup(data, 'html.parser')
    names = {race_name_key(name) for name in titles}
    card, panel = community_card(page, titles, occurrence)
    fields = [make_field('date_range', community_dates(card), baseline['dates'], 'Календарь Бегового сообщества')]
    documents=make_field('regulation_links',[],None,'Положение выбранного события Бегового сообщества')
    target = card.get('href', '')
    if not re.fullmatch(r'#marathonItem\d+', target):
        return fields + ([unavailable_field('distances_km', 'Running Community details panel link is missing')] if distances else [])+[documents]
    if panel is not None and race_name_key(visible_text(panel.select_one('.big-slider-item__info-name'))) in names:
        documents['observed']=page_links(str(panel),COMMUNITY_URL)
    if distances:
        if panel is None or race_name_key(visible_text(panel.select_one('.big-slider-item__info-name'))) not in names:
            fields.append(unavailable_field('distances_km', 'Running Community details panel identity does not match'))
        else:
            labels = [label.strip() for item in panel.select('.distances__item')
                      for label in visible_text(item).split('•')]
            fields.append(compare_distance_list(labels, baseline, provider='Running Community')
                          if any(KM_PATTERN.fullmatch(label) for label in labels)
                          else unavailable_field('distances_km', 'Running Community lists no exact distances'))
    badge = visible_text(card.select_one('.marathon-tiles-item__badge'))
    if badge:
        fields.append(make_field('registration_signal', badge, None, badge))
    return fields+[documents]


def parse_heroleague(data, baseline, *, city='Ижевск', code=None):
    payload = json.loads(data)
    rows = payload.get('values') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise SourceError('Hero League city list is missing')
    entries = [row for row in rows if isinstance(row, dict) and row.get('event_public_id') == 'zabeg2027'
               and row.get('public') is True and isinstance(row.get('city'), dict)
               and row['city'].get('name_ru') == city]
    if len(entries) != 1:
        raise SourceError(f'Hero League needs exactly one public {city} entry for 2027')
    entry = entries[0]
    subject = entry.get('public_id', '')
    if not isinstance(subject, str) or not re.fullmatch(r'zabeg2027_\d+(?:_\d+)?', subject) or (code and subject != code):
        raise SourceError(f'Hero League {city} event identifier is missing or has changed')
    keys = ('start_time', 'registration_open', 'registration_close')
    if not all(isinstance(entry.get(key), str) and entry[key] for key in keys):
        raise SourceError('Hero League dates or registration window are missing')
    start, opens, closes = (datetime.fromisoformat(entry[key]).date() for key in keys)
    if start.year != 2027 or not opens <= closes <= start:
        raise SourceError('Hero League dates are inconsistent with the selected season')
    dates = [start.isoformat()] * 2
    return [
        make_field('date_range', dates, baseline['dates'], f'{subject}: start_time={entry["start_time"]}'),
        make_field('registration_window', [opens.isoformat(), closes.isoformat()], None,
                   f'{subject}: registration_open={entry["registration_open"]}; registration_close={entry["registration_close"]}'),
    ]


MARATHONEC_URL = 'https://marathonec.ru/calendar-beg/'
MYRACE_URL = 'https://myrace.info/'
COMMUNITY_URL = 'https://runc.run/'
HERO_CITIES_URL = 'https://xn--80acghh.xn--p1ai/cities.json'
from pilot.calendar_discovery import URLS as CALENDAR_URLS

DISCOVERY_SOURCES = {'marathonec', 'myrace-index', 'watch-openband', 'watch-zelrun', *CALENDAR_URLS}


def race_name_key(name):
    text = re.sub(r'\b2027\b', '', name.casefold().replace('ё', 'е'))
    return re.sub(r'[\W_]+', ' ', text).strip()


def location_key(name):
    aliases = SOURCE_REGISTRY['location_aliases']
    return ' '.join(aliases.get(word, word) for word in race_name_key(name).split())


def event_url_key(value):
    if not value:
        return None
    url = urlsplit(value)
    host = (url.hostname or '').removeprefix('www.')
    path = url.path.rstrip('/')
    if host in {'reg.russiarunning.com', 'events.run-rus.com', 'russiarunning.com'} and path.startswith('/event/'):
        return ('russiarunning', path.casefold(), '')
    return (host, path, url.query)


def parse_myrace_index(data, baselines):
    from pilot.myrace_calendar import cards, read_calendar
    page, season_routes = read_calendar(data)
    known_links = {event_url_key(url) for baseline in baselines.values() for url in baseline['links'] if url}
    known_codes = {event['id'] for event in SOURCE_REGISTRY['myrace_events'].values()}
    fields, seen = [], set()
    season_cards = 0
    for href, raw_date, name, place, kind in cards(page):
        route = re.fullmatch(r'/events/(\d+)', href)
        if route is None:
            continue
        try:
            season = 2027 if href in season_routes else None
            day, _ = myrace_dates(raw_date, season=season)
        except ValueError:
            continue
        season_cards += 1
        kind = normalize(kind).casefold()
        category = {'бег': 'shosse', 'running': 'shosse', 'road running':'shosse',
                    'трейл': 'trejl', 'trail': 'trejl', 'trail running':'trejl'}.get(kind)
        name, place = normalize(name), normalize(place)
        if not category or not name or not place or VIRTUAL_RUN.search(name):
            continue
        if re.search(r'абонемент|каникросс|с питомцем|кыргызстан|киргизия', name.casefold()):
            continue
        code = int(route[1])
        link = urljoin(MYRACE_URL, href)
        if code in seen or code in known_codes or event_url_key(link) in known_links:
            continue
        seen.add(code)
        title, place_key = race_name_key(name), location_key(place)
        matches = [(key, race) for key, race in baselines.items()
                   if race_name_key(key) == title and place_key and f' {place_key} ' in f" {location_key(race['place'])} "]
        named = [key for key in baselines if race_name_key(key) == title]
        matched = matches[0][1] if len(matches) == 1 else None
        if matched and matched['dates'][0] <= day <= matched['dates'][1]:
            continue
        lead = dict(date=day, name=name, place=place, distances='', categories=[category], link=link,
                    possible_matches=named, category='date_conflict' if matched else 'ambiguous' if named else 'new',
                    race_id=matched['id'] if matched else None)
        fields.append(make_field('race_lead', lead, None, f'{raw_date} · {name} · {place}'))
    if not season_cards:
        raise SourceError('MyRace calendar has no dated cards for 2027')
    return fields


def parse_marathonec(data, baselines):
    soup = BeautifulSoup(data, 'html.parser')
    header = next((row for row in soup.select('table tr') if
                   [visible_text(cell).casefold() for cell in row.find_all(['th', 'td'], recursive=False)[:4]]
                   == ['дата', 'название забега', 'дистанции', 'город']), None)
    if header is None:
        raise SourceError('Marathonec calendar table is missing')

    known = []
    for name, baseline in baselines.items():
        urls = {event_url_key(url) for url in baseline['links'] if url}
        known.append((name, race_name_key(name), location_key(baseline['place']), baseline['dates'], urls))
    url_counts = Counter(url for *_, urls in known for url in urls)
    aliases = {event_url_key(url): race_id for url, race_id in SOURCE_REGISTRY['discovery_aliases'].items()}

    findings = []
    seen = set()
    season_rows = 0
    for row in header.find_parent('table').find_all('tr'):
        cells = row.find_all('td', recursive=False)
        if len(cells) < 9:
            continue
        raw_date, name, distances, place = map(visible_text, cells[:4])
        if not re.fullmatch(r'\d{2}/\d{2}/2027', raw_date):
            continue
        day, month, year = map(int, raw_date.split('/'))
        try:
            day_key = date(year, month, day).isoformat()
        except ValueError:
            continue
        categories = set(visible_text(cells[8]).split()) & {'shosse', 'trejl'}
        title = race_name_key(name)
        place_key = location_key(place)
        if not categories or not title or not place_key or place_key == 'вся россия':
            continue
        season_rows += 1
        anchor = cells[1].find('a', href=True)
        try:
            link = urljoin(MARATHONEC_URL, anchor['href']) if anchor else ''
            parsed = urlsplit(link)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
                link = ''
        except ValueError:
            link = ''
        link_key = event_url_key(link)
        entry = (day_key, title, place_key)
        if entry in seen:
            continue
        seen.add(entry)
        possible = []
        verified_id = aliases.get(link_key)
        for existing_name, existing, location, dates, urls in known:
            same_location = f' {place_key} ' in f' {location} '
            matching_name = title == existing or (len(title.split()) > 1 and f' {title} ' in f' {existing} ')
            race_id = baselines[existing_name]['id']
            same_link = verified_id == race_id or (link_key in urls and url_counts[link_key] == 1)
            strong = matching_name and same_location
            if same_link or strong or (title == existing and len(title.split()) >= 3):
                rank = 3 if verified_id == race_id else 2 if same_link else 1 if strong else 0
                possible.append((existing_name, dates, rank))
        top_rank = max((rank for _, _, rank in possible), default=0)
        strong_matches = [(candidate, dates) for candidate, dates, rank in possible if rank == top_rank and rank > 0]
        confirmed = strong_matches[0] if len(strong_matches) == 1 else None
        if confirmed and confirmed[1][0] <= day_key <= confirmed[1][1]:
            continue
        observed = {'date': day_key, 'name': name, 'place': place, 'distances': distances,
                    'categories': sorted(categories), 'link': link,
                    'possible_matches': [existing for existing, _, _ in possible],
                    'category': 'date_conflict' if confirmed else 'ambiguous' if possible else 'new',
                    'race_id': baselines[confirmed[0]]['id'] if confirmed else None}
        findings.append(make_field('race_lead', observed, None, f'{raw_date} · {name} · {place}'))
    if not season_rows:
        raise SourceError('Marathonec calendar has no running rows for 2027')
    return findings


@dataclass(frozen=True)
class Source:
    key: str
    race: str | None
    url: str
    media_type: str
    parse: Callable[[bytes, dict], list[dict]]
    checks: tuple[str, ...]
    timeout: int = 20
    fallback: 'Source | None' = None
    connect_timeout: int | None = None
    companion: 'Source | Callable[[bytes], Source] | None' = None
    extra_media_types: tuple[str, ...] = ()
    # Сверенная карточка: что из фрагментов профиля не найдено на странице (pilot/abroad_card.py).
    card: Callable[[bytes], dict] | None = None
    ticket_only: bool = False


def parse_registration_page(data, baseline, *, identity):
    page = BeautifulSoup(data, 'html.parser')
    require_title(visible_text(page.select_one('#sub-header h1')), identity)
    return [show_date(visible_text(page.select_one('.event-date')), baseline)]


def russiarunning_api_source(key, race, code, html_identity=None, course_map=None):
    url = f'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode={code}'
    fallback = Source(key, race, f'https://events.run-rus.com/event/{code}', 'text/html',
                      partial(parse_registration_page, identity=html_identity), ('date_range',)) if html_identity else None
    return Source(key, race, url, 'application/json', partial(parse_russiarunning_api, code=code, course_map=course_map),
                  ('date_range', 'lineup','distances_km', 'slot_start', 'registration_window', 'registration_deadline', 'registration','course_inventory'), fallback=fallback)


def reviewed_regulations():
    documents = dict(SOURCE_REGISTRY['regulations'])
    documents.update({key: rule['document'] for key, rule in SOURCE_REGISTRY['service_times'].items() if 'document' in rule})
    return documents


def parse_reviewed_regulation(data, baseline, *, document):
    digest = hashlib.sha256(data).hexdigest()
    revision = make_field('regulation_revision', digest, document['sha256'], 'SHA-256 положения')
    if revision['decision'] != 'unchanged':
        return [revision]
    fields = [revision]
    if dates := document.get('dates'):
        fields.append(make_field('date_range', dates, baseline['dates'], 'Даты сверены по неизменившейся редакции положения 2027'))
    if distances := document.get('distances_km'):
        fields.append(make_field('distances_km', distances, baseline['distances'],
                                 'Сверено по списку дистанций в положении 2027 года'))
    for fact in document['facts']:
        value = fact['value']
        measurement = fact['field'] == 'km'
        duration = fact['field'] == 'time_limit_min'  # минуты: день, как и у длины, записан отдельно
        day = fact['date'] if measurement or duration else value[:10]
        slots = [slot for slot in baseline['slots']
                 if type(fact.get('slot_id')) is int and slot['id']==fact['slot_id']
                 and slot['km'] in (fact['km'], fact.get('previous_km')) and slot.get('date', baseline['dates'][0]) == day
                 and ('audience' not in fact or slot.get('audience', 'adult') == fact['audience'])
                 and all(slot.get(key) == expected for key, expected in fact.get('identity', {}).items())]
        slot = slots[0] if len(slots) == 1 else None
        if (fact.get('identity') and not slot) or (measurement and not fact.get('identity')):
            continue
        known = None
        if measurement:
            known = slot['km']
        elif duration:
            known = slot.get('limit') if slot else None
        elif slot and slot.get('time'):
            known = f"{day} {slot['time']}"
        fields.append(dict(make_field(fact['field'], value, known, fact.get('evidence', 'Сверено по программе положения 2027 года'),
                                      f"{fact['km']:g} км"), slot_code=fact['slot'], slot_km=slot['km'] if slot else fact['km'],
                           slot_audience=fact.get('audience'), slot_id=fact.get('slot_id')))
        if len(slots)==1 and known is None and fact['field'] in ('slot_start','time_limit_min'):
            fields[-1]['decision']='candidate'
    if document.get('additions'):
        from pilot.course_additions import reviewed_sequence
        for slot, _, proof, old in reviewed_sequence(baseline):
            fields.append(dict(make_field('course_addition', slot, old, proof, slot['name']),
                               decision='candidate' if old is None else 'unchanged',
                               slot_id=slot['id'], slot_code=f"course-{slot['id']}", slot_km=slot['km']))
    return fields


SOURCES = (
    Source('myrace', 'City Trail 1 Izmailovo', 'https://myrace.info/events/2234', 'text/html', parse_myrace,
           ('date_range', 'price_rub', 'registration','course_inventory')),
    Source('russiarunning', 'Арктический марафон', 'https://events.run-rus.com/event/ArcticMarathon_2027',
           'text/html', parse_russiarunning, ('date_range','distances_km', 'price_rub', 'registration','course_inventory')),
    Source('grut', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/grut/ru', 'text/html', parse_grut_page,
           ('date_range', 'registration'), timeout=30, connect_timeout=15,
           fallback=Source('grut', 'Golden Ring Ultra Trail 100', 'https://video.goldenultra.ru/grut/',
                           'text/html', parse_grut_mirror, ('date_range',), timeout=30, connect_timeout=15)),
    Source('rules', 'Golden Ring Ultra Trail 100', 'https://goldenultra.ru/files/regulations/grut_regulation.pdf',
           'application/pdf', parse_grut_rules, ('date_range', 'km', 'ascent_m', 'slot_start'), timeout=30, connect_timeout=15),
    Source('wildtrail', 'Dagestan Wild Trail', 'https://wildtrail.ru/dwt/', 'text/html', parse_wildtrail,
           ('date_range', 'distances_km', 'registration')),
    Source('runningcommunity', 'СберПрайм Московский марафон', COMMUNITY_URL, 'text/html', parse_runningcommunity,
           ('date_range', 'distances_km', 'registration')),
    Source('heroleague-cities', 'ЗаБег.РФ · Ижевск', HERO_CITIES_URL,
           'application/json', parse_heroleague, ('date_range', 'registration_window')),
    Source('russiarunning-kazan', 'СберПрайм Казанский марафон', 'https://events.run-rus.com/event/kazanmarathon2027',
           'text/html', parse_kazan, ('date_range', 'distances_km')),
    Source('marathonec', None, MARATHONEC_URL, 'text/html', parse_marathonec, ()),
    Source('myrace-index', None, urljoin(MYRACE_URL, 'events'), 'text/html', parse_myrace_index, ()),
)


def baseline_deadline(detail):
    """Срок приёма заявок из карточки: дата, часы и площадка, с которой его прочитала автоматика."""
    if not detail.get('deadline'):
        return None
    return dict(date=detail['deadline'], time=detail.get('deadlineTime') or None, source=detail.get('deadlineSource'))


def load_baselines():
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    result = {}
    with (ROOT / 'work/races.txt').open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.reader(stream, delimiter='|', quoting=csv.QUOTE_NONE):
            if not row or row[0].startswith('#'):
                continue
            race_id, start, end, region, _, _, _, _, name, place, _, distances, _, evidence, *site = row
            detail = details.get(name, {})
            if detail.get('retiredRace'):continue
            slots = detail.get('slots', [])
            result[name] = {'id': int(race_id), 'dates': ['2027-' + start, '2027-' + (end or start)], 'slots': slots,
                            'distances': catalog_distances(distances, slots),
                            'prices': {slot['km']: slot['price'] for slot in slots if 'price' in slot},
                            'region': region, 'utc_offset': detail.get('utcOffset'),
                            **({'currency': detail['currency']} if region.startswith('W-') and 'currency' in detail else {}),
                            'registration_deadline': baseline_deadline(detail),
                            'state': detail.get('state'), 'cancelled': detail.get('cancelled',False), 'autopilotNotes': detail.get('autopilotNotes',{}), 'place': place, 'source_place': detail.get('newRaceSource',{}).get('route',{}).get('place'), 'registration_check': detail.get('registrationCheck'),
                            'regulation_url': detail.get('regulationUrl'),
                            'links': [evidence, *site, detail.get('regUrl'), detail.get('dataUrl'), detail.get('profile')]}
    return result


def official_race(key):
    """Номер старта из ключа official_events: «13» или «13-5km», если у дистанций свои страницы."""
    return int(key.split('-', 1)[0])


def configured_sources(baselines):
    from pilot.calendar_discovery import parse as parse_calendar
    from pilot.official_pages import parse_page, parse_hero_city, parse_hero_formats
    from pilot.document_links import parse_document_page
    names = {race['id']: name for name, race in baselines.items()}
    russiarunning = (
        russiarunning_api_source(event.get('key', f'russiarunning-{key}'), names[int(key)], event['code'],
                                event.get('html_identity'), event.get('course_map'))
        for key, event in SOURCE_REGISTRY['platform_events'].items() if int(key) in names
    )
    from pilot.course_additions import page_sources
    regulations = (
        Source(f'regulation-{key}', names[int(key)], document['url'], document.get('media_type', 'application/pdf'),
               partial(parse_reviewed_regulation, document=document),
               ('regulation_revision',) + (('distances_km',) if 'distances_km' in document else ())
               + (('date_range',) if 'dates' in document else ())
               + (('km',) if any(f['field']=='km' for f in document['facts']) else ())
               + (('time_limit_min',) if any(f['field']=='time_limit_min' for f in document['facts']) else ())
               + (('course_addition',) if document.get('additions') else ()), timeout=document.get('timeout',20))
        for key, document in reviewed_regulations().items() if int(key) in names
    )
    myrace = (
        Source(f'myrace-{key}', names[int(key)], urljoin(MYRACE_URL, f"events/{event['id']}"), 'text/html',
               partial(parse_myrace, event=event),
               (() if event.get('date_scope') == 'programme' else ('date_range',))
               + (('price_rub',) if 'price_slots' in event else ()) + ('registration','course_inventory'))
        for key, event in SOURCE_REGISTRY['myrace_events'].items() if int(key) in names and key != '80'
    )
    community = (
        Source(f'runningcommunity-{key}', names[int(key)], COMMUNITY_URL, 'text/html',
               partial(parse_runningcommunity, **event),
               ('date_range', 'distances_km') if event.get('distances', True) else ('date_range',))
        for key, event in SOURCE_REGISTRY['community_events'].items() if int(key) in names
    )
    hero_cities = (
        Source(f'heroleague-{key}', names[int(key)], HERO_CITIES_URL, 'application/json',
               partial(parse_heroleague, **event), ('date_range', 'registration_window'))
        for key, event in SOURCE_REGISTRY['heroleague_events'].items() if int(key) in names
    )
    tariffs = (
        Source(f'tariffs-{key}', names[int(key)], url, 'text/html',
               partial(parse_tariff_schedule, event=SOURCE_REGISTRY['myrace_events'][key]), ('tariff_rub','price_rub','price_until'))
        for key, url in SOURCE_REGISTRY.get('tariff_sources', {}).items() if int(key) in names
    )
    programmes = (
        Source(f'programme-{key}', names[int(key)], event['url'], 'text/html',
               partial(parse_html_programme, event=event), ('date_range', 'slot_start'))
        for key, event in SOURCE_REGISTRY.get('html_programmes', {}).items() if int(key) in names
    )
    api_programmes = (
        Source(f'programme-api-{key}',names[int(key)],
               f"https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode={event['code']}",
               'application/json',partial(parse_api_programme,event=event),('date_range','slot_start'))
        for key,event in SOURCE_REGISTRY.get('api_programmes',{}).items() if int(key) in names
    )
    toplist = []
    for name, baseline in baselines.items():
        urls = {link for link in baseline['links'] if link and urlsplit(link).hostname == 'toplist.run'
                and urlsplit(link).path.startswith('/race/')}
        if len(urls) == 1:
            url = urls.pop()
            toplist.append(Source(f"toplist-{baseline['id']}", name, url, 'text/html',
                                  partial(parse_toplist, url=url),
                                  ('date_range','distances_km','registration','course_inventory') + (('price_rub',) if baseline['prices'] or
                                   baseline['id'] in SOURCE_REGISTRY.get('toplist_price_events', []) else ())))
    hard_calendar = (
        Source(f'hardcalendar-{key}', names[int(key)], 'https://hardadventure.ru/hardtrail2027', 'text/html',
               partial(parse_hard_calendar, title=title), ('date_range',))
        for key, title in SOURCE_REGISTRY.get('hard_calendar', {}).items() if int(key) in names
    )
    watches = (
        Source(f'watch-{key}', None, event['url'], 'text/html',
               partial(parse_season_watch, **event), ('season_announcement',))
        for key, event in SOURCE_REGISTRY.get('season_watches', {}).items()
    )
    official = (
        Source(f'official-{key}',names[official_race(key)],event['url'],'text/html',partial(parse_page,event=event),
               (('date_range',) if 'date' in event else ()) + (('registration',) if 'registration' in event else ())
               + (('price_rub',) if event.get('prices') else ())
               + (('slot_start',) if event.get('starts') else ()),
               timeout=event.get('timeout',30),connect_timeout=15)
        for key,event in SOURCE_REGISTRY.get('official_events',{}).items() if official_race(key) in names
    )
    hero_api = (
        Source(f'heroleague-api-{key}',names[int(key)],event['url'],'application/json',
               partial(parse_hero_city,event=event),('date_range',))
        for key,event in SOURCE_REGISTRY.get('hero_api_events',{}).items() if int(key) in names
    )
    hero_formats = (
        Source(f'heroleague-formats-{key}', names[int(key)],
               f"https://heroleague.ru/api/event_format/event/{event['city_code']}", 'application/json',
               partial(parse_hero_formats, event=event),
               ('registration',) + (('price_rub',) if event.get('bindings') else ())
               + (('course_inventory', 'regulation_links') if event.get('course_proof') else ()))
        for key, event in SOURCE_REGISTRY.get('heroleague_formats', {}).items() if int(key) in names
    )
    document_pages=(
        Source(f'document-page-{key}',names[int(key)],event['url'],'text/html',
               partial(parse_document_page,event=event),('regulation_links',),timeout=40,connect_timeout=15)
        for key,event in SOURCE_REGISTRY.get('document_pages',{}).items() if int(key) in names
    )
    from pilot.race_additions import definitions as announcement_definitions
    from pilot.new_race_sources import definitions as new_definitions
    from pilot.commercial import definitions as commercial_definitions
    from pilot.regplace import definitions as regplace_definitions
    from pilot.runc_pages import definitions as runc_definitions
    from pilot.start_programme import definitions as programme_start_definitions
    calendars = (Source(key, None, url, 'application/json' if key == 'zabeg-index' else 'text/html',
                        partial(parse_calendar, key=key), (), timeout=60, connect_timeout=15)
                 for key, url in CALENDAR_URLS.items())
    return (*SOURCES, *calendars, *russiarunning, *regulations, *page_sources(names), *myrace, *community, *hero_cities, *tariffs, *programmes,
            *api_programmes, *toplist, *hard_calendar, *watches, *official, *hero_api, *hero_formats, *document_pages,
            *announcement_definitions(baselines),*new_definitions(baselines),*commercial_definitions(baselines),
            *regplace_definitions(baselines),*runc_definitions(baselines),
            *programme_start_definitions(baselines))


from pilot.source_transport import HostCooldown, Transport, batches as transport_batches

TRANSPORT = Transport()


def size_limit(source):
    if source.key.startswith('card-'):
        from pilot.abroad_additions import LIMIT
        return LIMIT
    # Карточки grom.place несут картинки прямо в странице (до 4,6 МБ, 23.12.2026).
    if urlsplit(source.url).hostname == 'grom.place':
        return max(MAX_BYTES, 8_000_000)
    return MAX_DOCUMENT_BYTES if source.key.startswith('regulation-') else MAX_BYTES


def fetch_remote(source, opener):
    limit = size_limit(source)
    accepted_types = {source.media_type, *source.extra_media_types}
    if source.media_type in ('application/pdf', 'application/msword',
                             'application/vnd.openxmlformats-officedocument.wordprocessingml.document'):
        accepted_types.add('application/octet-stream')
    request = Request(source.url, headers={'User-Agent': 'ZabegiRossii2027SourceCheck/0.1',
                                           'Accept': ', '.join(sorted(accepted_types))})
    if source.key in CALENDAR_URLS:
        request.add_header('Accept-Encoding', 'gzip')
        request.add_header('Accept-Language', 'ru-RU,ru;q=0.9')
    elif urlsplit(source.url).hostname == 'grom.place':
        request.add_header('Accept-Encoding', 'gzip')
    if urlsplit(source.url).hostname == 'myrace.info':
        request.add_header('Accept-Language', 'en-US,en;q=0.9')
    for attempt in range(2):
        try:
            from contextlib import ExitStack
            with ExitStack() as stack:
                stack.enter_context(TRANSPORT.request(source.url, temporary=is_temporary))
                reader = stack.enter_context(opener.open(request, timeout=source.connect_timeout or source.timeout))
                media_type = reader.headers.get_content_type()
                if reader.status != 200 or media_type not in accepted_types:
                    raise SourceError(f'unexpected HTTP {reader.status} or content type {media_type}')
                data = reader.read(limit + 1)
                content_length = reader.headers.get('Content-Length')
                if content_length and content_length.isdecimal() and len(data) <= limit:
                    expected = int(content_length)
                    if len(data) < expected:
                        raise IncompleteRead(data, expected - len(data))
                if reader.headers.get('Content-Encoding') == 'gzip':
                    try:
                        with gzip.GzipFile(fileobj=BytesIO(data)) as compressed:
                            data=compressed.read(limit+1)
                    except (OSError,EOFError) as error:
                        raise SourceError('Invalid or truncated gzip response') from error
                return data
        except (URLError, OSError, IncompleteRead) as error:
            if isinstance(error, HostCooldown):
                if not attempt and TRANSPORT.recover(source.url):continue
                raise
            if isinstance(error, HTTPError):
                error.close()
                if error.code == 429:
                    raise
            if attempt or not is_temporary(error):
                raise
        time.sleep(3)


def fetch_card(source):
    """Остальные страницы сверенной карточки читаются так же, как при проверке PR (abroad_additions):
    тот же запрос, иначе сайт может отдать другой язык или вид страницы. Перенаправление у зарубежного
    профиля — ошибка, как и у первой страницы; у российского (выгрузка Google Docs) переход разрешён."""
    from pilot.abroad_additions import reader
    from pilot.race_additions import profiles
    read = reader(profiles()[source.key.split('-')[1]])
    for attempt in range(2):
        try:
            with TRANSPORT.request(source.url, temporary=is_temporary):
                return read(source.url)
        except (URLError, OSError, IncompleteRead) as error:
            if attempt or not is_temporary(error):
                raise
        time.sleep(3)


def fetch(source, opener, fixture_dir):
    if fixture_dir is not None:
        with (fixture_dir / (source.key + '.source')).open('rb') as reader:
            data = reader.read(size_limit(source) + 1)
    elif source.key.startswith('card-'):
        data = fetch_card(source)
    else:
        data = fetch_remote(source, opener)
        if source.key == 'myrace-index':
            from pilot.myrace_calendar import collect
            data = collect(data, lambda url: fetch_remote(replace(source,url=url),opener),max_bytes=MAX_BYTES)
        elif source.key in {'firstbegovoy-index', 'probeg-index'}:
            from pilot.calendar_discovery import collect
            data = collect(source.key, data, lambda url: fetch_remote(replace(source,url=url),opener), max_bytes=MAX_BYTES)
    if not data.strip() or len(data) > size_limit(source):
        raise SourceError('empty response or resource exceeds size limit')
    if source.media_type == 'application/pdf' and not data.startswith(b'%PDF-'):
        raise SourceError('response is not a PDF')
    if source.media_type == 'application/msword' and not data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
        raise SourceError('response is not a legacy Word document')
    if source.media_type == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' and not data.startswith(b'PK'):
        raise SourceError('response is not a DOCX')
    return data


def is_temporary(error):
    if isinstance(error, HostCooldown):
        return True
    if isinstance(error, HTTPError):
        return error.code in TEMPORARY_HTTP
    if isinstance(error, URLError):
        return is_temporary(error.reason)
    if isinstance(error, gaierror):
        return error.errno == EAI_AGAIN
    return isinstance(error, (TimeoutError, ConnectionError, IncompleteRead))


def evidence_url(source, result):
    if source.fallback and result.get('evidence_url') == source.fallback.url:
        return source.fallback.url
    return source.url


def source_checks(source, result):
    decisions = {}
    fields = defaultdict(list)
    for item in result.get('fields', ()):
        fields[item['field']].append(item['decision'])
    for field in source.checks:
        matches = fields[field]
        if field == 'slot_start' and fields['course_binding']:
            matches = matches + fields['course_binding']
        signal = fields['registration_signal'] if field == 'registration' and not matches else ()
        if 'error' in result:
            decisions[field] = 'error'
        elif 'review' in matches or 'review' in signal:
            decisions[field] = 'review'
        elif matches:
            decisions[field] = 'observed'
        else:
            decisions[field] = 'signal' if signal else 'missing'
    return decisions


def snapshot_signature():
    paths = ('work/races.txt', 'work/race_details.json', 'work/course_data.py',
             'pilot/source_registry.json', 'pilot/check_sources.py', 'pilot/official_pages.py', 'pilot/runc_pages.py', 'pilot/regplace.py', 'pilot/grom.py',
             'pilot/race_additions.py','pilot/race_additions.json','pilot/price_steps.py','pilot/abroad_card.py','pilot/foreign_commerce.py','pilot/reviewed_additions.py','pilot/late_season_sources.py','pilot/calendar_discovery.py',
             'pilot/discovery_groups.py','pilot/review_queue.py','pilot/night_start.py',
             'pilot/discovery_primary.py','pilot/zabeg_series.py',
             'pilot/source_transport.py','pilot/ascent.py','pilot/programme_limit.py','pilot/registration_deadline.py','pilot/start_programme.py','pilot/course_identity.py','pilot/course_bindings.json','pilot/course_key_aliases.json','pilot/proposal_validation.py',
             'pilot/primary_platforms.py','pilot/commercial.py','pilot/ironstar_prices.py','pilot/commercial_sources.json','pilot/tier_monitor.py','pilot/organizer_priorities.json','work/organizers.json','pilot/new_race_sources.py','pilot/candidate_cards.py','pilot/new_race_rules.json','pilot/new_race_cleanup.py','pilot/place_regions.json',
             'pilot/course_matching.py', 'pilot/course_reviews.json', 'pilot/document_links.py', 'pilot/document_monitor.py',
             'pilot/document_schedule.py','pilot/document_facts.py','pilot/executor_review.py','pilot/document_courses.py','pilot/document_schedules.json','requirements-pilot.txt')
    return hashlib.sha256(b''.join(hashlib.sha256((ROOT / path).read_bytes()).digest() for path in paths)).hexdigest()


def recovery_sources(previous, source_list, *, day, snapshot, input_kind):
    if (not isinstance(previous, dict) or previous.get('trigger') != 'morning' or previous.get('day') != day
            or previous.get('snapshot') != snapshot or previous.get('input') != input_kind):
        return None
    entries = previous.get('sources')
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        return None
    expected = {(source.key, source.url, source.race) for source in source_list}
    identities = {(item.get('source'), item.get('url'), item.get('race')) for item in entries}
    if (identities != expected or len(entries) != len(expected)
            or not all(isinstance(item.get('checked_at'), str) and isinstance(item.get('checks'), dict)
                       and item.get('status') in ('observed', 'partial', 'error')
                       and (isinstance(item.get('fields'), list) or isinstance(item.get('error'), str))
                       for item in entries)):
        return None
    return {item['source']: item for item in entries}


SOURCE_EXCEPTIONS = (ValueError, HTTPException, URLError, OSError, PdfReadError)


def read_card(source, opener, fixture_dir, data):
    """Пропавшие фрагменты карточки; страницу с пропажей читаем ещё раз (сайт мог отдать другую)."""
    result = source.card(data)
    if not result['missing']:
        return result
    try:
        if fixture_dir is None:
            time.sleep(3)
        from pilot.abroad_card import merge_reads
        return merge_reads(result, source.card(fetch(source, opener, fixture_dir)))
    except SOURCE_EXCEPTIONS:
        return result


def check_source(source, baseline, fixture_dir, *, shared=None):
    if source.race is not None:baseline=dict(baseline,_binding_source=source.key,_binding_url=source.url)
    result = {'source': source.key, 'race': source.race, 'url': source.url,
              'checked_at': datetime.now(timezone.utc).isoformat()}
    if source.ticket_only:
        result['ticket_only'] = True
    opener = source_opener(source)
    started = time.monotonic()
    stage = 'download'
    try:
        data = shared.result() if shared is not None else fetch(source, opener, fixture_dir)
        result['download_seconds'] = round(time.monotonic() - started, 3)
        result['sha256'] = hashlib.sha256(data).hexdigest()
        stage = 'parse'
        if source.card:
            result['card'] = read_card(source, opener, fixture_dir, data)
        if source.companion:
            stage='companion'
            paired=source.companion(data) if callable(source.companion) else source.companion
            companion=None
            while paired:
                result['companion_url']=paired.url
                companion=fetch(paired,source_opener(paired),fixture_dir)
                result['companion']=dict(url=paired.url,sha256=hashlib.sha256(companion).hexdigest())
                if not paired.companion:
                    break
                paired=paired.companion(companion)
                companion=None
            if companion is None:
                result.pop('companion_url',None)
                result.pop('companion',None)
            stage='parse'
            result['fields']=source.parse(data,baseline,companion=companion)
        else:
            result['fields'] = source.parse(data, baseline)
        if source.race is not None:
            from pilot.course_identity import bind_result
            result=bind_result(result,baseline)
            from pilot.ascent import fields as ascent_fields
            result['fields'].extend(ascent_fields(result,baseline))
            from pilot import programme_limit
            if source.url.startswith(programme_limit.API):
                result['fields'].extend(programme_limit.fields(data,result,baseline))
        if (any(f['field'] == 'course_addition' for f in result['fields'])
                or (source.key.startswith('regulation-') and any(f['field']=='regulation_revision' for f in result['fields']))):
            result['document_edition'] = result['sha256']
        # Страница программы читается только ради времени старта: ссылки на положения с неё не собираются.
        if (source.race is not None and source.media_type=='text/html' and not source.key.startswith(('programme-start-', 'card-'))
                and not any(f['field']=='regulation_links' for f in result['fields'])):
            from pilot.document_links import page_links
            exclusions=SOURCE_REGISTRY.get('document_link_exclusions',{}).get(str(baseline['id']),[])
            result['fields'].append(make_field('regulation_links',page_links(data,source.url,excluded_prefixes=exclusions),None,
                                               'Явно подписанные ссылки на положения'))
    except SOURCE_EXCEPTIONS as error:
        result['error_phase'] = stage
        result['error'] = normalize(str(error))[:240]
        result['retryable'] = is_temporary(error)
        if isinstance(error, HostCooldown):
            result.update(deferred=True, retry_after_seconds=error.retry_after_seconds)
        if source.fallback and fixture_dir is None:
            try:
                fallback = source.fallback
                fallback_started = time.monotonic()
                data = fetch(fallback, source_opener(fallback), fixture_dir)
                result['fallback_download_seconds'] = round(time.monotonic() - fallback_started, 3)
                fields = fallback.parse(data, baseline)
                result.update(fields=fields, evidence_url=fallback.url, sha256=hashlib.sha256(data).hexdigest(),
                              primary_error=result.pop('error'))
            except SOURCE_EXCEPTIONS as fallback_error:
                result['fallback_error'] = normalize(str(fallback_error))[:240]
                result['retryable'] |= is_temporary(fallback_error)
    result['elapsed_seconds'] = round(time.monotonic() - started, 3)
    result['checks'] = source_checks(source, result)
    result['status'] = ('error' if 'error' in result else
                        'partial' if result.get('primary_error')
                        or any(value not in ('observed', 'signal') for value in result['checks'].values())
                        else 'observed')
    return result


def check_group(sources, baselines, fixture_dir):
    shared = None
    if len(sources) > 1:
        shared = Future()
        try:
            shared.set_result(fetch(sources[0], source_opener(sources[0]), fixture_dir))
        except SOURCE_EXCEPTIONS as error:
            shared.set_exception(error)
    return [check_source(source, baselines if source.race is None else baselines[source.race], fixture_dir,
                         shared=shared) for source in sources]


def invalidate_superseded_documents(results, baselines, sources):
    changed = {str(baselines[result['race']]['id']) for result in results if result.get('race') in baselines
               for field in result.get('fields', ()) if field['field'] == 'regulation_link'
               and field['decision'] in ('candidate', 'review')}
    configured = {source.key: source for source in sources}
    for result in results:
        if result['source'].removeprefix('regulation-') in changed and result['source'].startswith('regulation-'):
            result['regulation_current'] = False
            if 'error' in result:
                continue
            result['fields'] = [unavailable_field('regulation_revision', 'Текущая ссылка на положение требует повторной сверки')]
            result['checks'] = source_checks(configured[result['source']], result)
            result['status'] = 'partial'


def run(fixture_dir=None, *, previous=None, trigger='manual', now=None):
    baselines = load_baselines()
    from pilot.registration_deadline import site_offset
    from pilot.tier_monitor import prioritize, fetch_team_priority
    scan_time = now or datetime.now(timezone.utc)
    # Keep the full catalogue for matching discovery results and identifying
    # future reschedules. Only event-specific polling stops at local midnight.
    archived = {name for name, race in baselines.items()
                if (fixture_dir is None or now is not None) and race['dates'][-1] <
                (scan_time.astimezone(timezone.utc) + site_offset(race)).date().isoformat()}
    if fixture_dir is None:
        print('Приоритет отметок команды:', fetch_team_priority())
    sources = prioritize(configured_sources(baselines),baselines)
    sources = [source for source in sources if source.race not in archived]
    day = scan_time.astimezone(MOSCOW).date().isoformat()
    snapshot = snapshot_signature()
    input_kind = 'fixtures' if fixture_dir else 'live'
    morning = None  # Full checks never reuse a report from another run.
    selected = [source for source in sources if morning is None or morning[source.key].get('retryable') is True]

    groups = defaultdict(list)
    for source in selected:
        key = source.key if fixture_dir is not None else (source.url, source.media_type, source.extra_media_types,
                                                         source.key.startswith('card-'))
        groups[key].append(source)
    TRANSPORT.reset()
    scheduled = transport_batches(groups.values()) if fixture_dir is None else [[group] for group in groups.values()]
    def check_batch(batch):
        return [result for group in batch for result in check_group(group, baselines, fixture_dir)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        checked_batches = executor.map(check_batch, scheduled)
        observed = {result['source']: result for batch in checked_batches for result in batch}
    results = []
    for source in sources:
        current = observed.get(source.key)
        saved = morning.get(source.key) if morning else None
        if current is None:
            results.append(dict(saved, reused=True))
        elif 'error' in current and saved and 'error' not in saved:
            results.append(dict(saved, reused=True, evening_error=current['error'], evening_checked_at=current['checked_at']))
        else:
            results.append(current)
    if archived or fixture_dir is None:
        # Discovery can still report a move into the future. Suppress leads
        # for earlier dates once they are over even in UTC−12.
        earliest_day = (scan_time.astimezone(timezone.utc) - timedelta(hours=12)).date().isoformat()
        for result in results:
            if result['race'] is None and 'fields' in result:
                result['fields'] = [field for field in result['fields'] if field['field'] != 'race_lead'
                                    or field['observed']['date'] >= earliest_day]
    invalidate_superseded_documents(results, baselines, sources)
    decisions = Counter(field['decision'] for result in results for field in result.get('fields', ())
                        if field['field']!='regulation_links')
    coverage = {
        'catalog_races': len(baselines),
        'archived_races': len(archived),
        'monitored_races': len({source.race for source in sources if source.race}),
        'source_status': dict(Counter(result['status'] for result in results)),
        'check_status': dict(Counter(status for result in results for status in result['checks'].values())),
        'registration_checks': dict(Counter(result['checks']['registration'] for result in results
                                            if 'registration' in result['checks'])),
    }
    failed = coverage['source_status'].get('error', 0)
    if not selected:
        status = 'skipped'
    elif failed == len(sources):
        status = 'failed'
    elif failed or any(result.get('primary_error') or result.get('evening_error') for result in results):
        status = 'partial'
    else:
        status = 'complete'
    recovery = 'selective' if morning is not None else 'full' if trigger == 'evening' else None
    return {'mode': 'compare_only', 'input': input_kind, 'sources': results, 'failed': failed, 'status': status,
            'workflow_event': os.environ.get('GITHUB_EVENT_NAME', 'local'),
            'trigger': trigger, 'day': day, 'snapshot': snapshot, 'recovery': recovery,
            'archived_race_ids': sorted(baselines[name]['id'] for name in archived),
            'attempted_sources': [source.key for source in selected],
            'reused_sources': [item['source'] for item in results if item.get('reused')],
            'decisions': dict(decisions), 'coverage': coverage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('.pilot/report.json'))
    parser.add_argument('--fixtures', type=Path, help='Read prepared samples instead of the network')
    parser.add_argument('--trigger', choices=('manual', 'scheduled'), default='manual')
    args = parser.parse_args()
    report = run(args.fixtures, trigger=args.trigger)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'failed': report['failed'], **report['decisions'], 'coverage': report['coverage']},
                     ensure_ascii=False))
    return report['status'] == 'failed'


if __name__ == '__main__':
    raise SystemExit(main())
