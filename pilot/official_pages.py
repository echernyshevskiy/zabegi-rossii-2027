"""Read scoped facts from reviewed organiser page layouts, without guessing lengths."""

from datetime import datetime
import json
import re

from bs4 import BeautifulSoup


def parse_page(data, baseline, *, event):
    from pilot.check_sources import SourceError, extract_date, make_field, unavailable_field, visible_text
    page=BeautifulSoup(data,'html.parser')
    for tag in page.select('script,style,template,noscript'):
        tag.decompose()
    identity=event['identity']
    labels={visible_text(node) for node in page.select(identity['selector'])}
    if not any(re.fullmatch(identity['pattern'],label,re.I) for label in labels):
        raise SourceError('Organiser page identity does not match the reviewed event')
    fields=[]; current_season=False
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
    if rule:=event.get('registration'):
        if not current_season:
            fields.append(unavailable_field('registration','Сначала нужно подтвердить сезон события'))
            return fields
        texts=[visible_text(node).casefold() for node in page.select(rule['selector'])]
        states=set()
        for text in texts:
            if re.search(r'регистрация[^.!?]{0,160}закрыта по достижению лимита участников',text):
                states.add('soldout')
            elif re.search(r'\bрегистрация\s+закрыта\b',text):states.add('closed')
            elif re.search(r'\bрегистрация\s+открыта\b',text):states.add('open')
        if len(states)==1:
            fields.append(make_field('registration',states.pop(),baseline.get('state'),'Явное состояние в блоке регистрации организатора'))
        else:
            fields.append(unavailable_field('registration','Нет однозначного явного статуса; ссылка на регистрацию не доказывает наличие мест'))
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
