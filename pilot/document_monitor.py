"""Persist regulation links, editions and conservative event/season validation.

This monitor never replaces catalogue data. It extracts bounded observations;
publication policy and the weekly executor list handle the resulting facts.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from threading import local
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit, parse_qs, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
from zipfile import ZipFile

from bs4 import BeautifulSoup
from pypdf import PdfReader

from pilot.check_sources import (DATE_PATTERN, MAX_BYTES, MAX_DOCUMENT_BYTES, ROOT, SOURCE_REGISTRY, SOURCES, MOSCOW_MARATHON_TITLES, configured_sources,
                                 extract_date,
                                 TRANSPORT, is_temporary, make_field, reviewed_regulations, unavailable_field)
from pilot.source_transport import HostCooldown, batches as transport_batches
from pilot.document_links import clean_url
from pilot.review_queue import classify_field, fingerprint, safe_link, table_cell

MAX_PAGES=30
MAX_DOCUMENTS=120
CLOUD_HOSTS={'disk.yandex.ru','disk.360.yandex.ru','downloader.disk.yandex.ru','cloud-api.yandex.net',
             'docs.google.com','drive.google.com','drive.usercontent.google.com','vk.com'}
RR_HOSTS={'russiarunning.com','reg.russiarunning.com','events.run-rus.com'}


READ_BUDGET=local()


def remaining_seconds():
    deadline=getattr(READ_BUDGET,'deadline',None)
    remaining=20 if deadline is None else deadline-time.monotonic()
    if remaining<=0:raise ValueError('Исчерпан 15-минутный бюджет разбора')
    return min(20,remaining)


class TemporaryDocumentError(ValueError):
    pass


def compact(text):
    return ''.join(c for c in text.casefold().replace('ё','е') if c.isalnum())


def document_key(url):
    p=urlsplit(clean_url(url));host=p.hostname.removeprefix('www.')
    if host in RR_HOSTS:
        if match:=re.match(r'/file/([0-9a-f-]{36})/',p.path,re.I):return 'rr:'+match[1].casefold()
    if host in ('docs.google.com','drive.google.com'):
        if match:=re.search(r'/(?:document|file)/d/([\w-]+)',p.path):return 'google:'+match[1]
    if host in ('drive.google.com','drive.usercontent.google.com'):
        ids=parse_qs(p.query).get('id',[])
        if len(ids)==1 and re.fullmatch(r'[\w-]+',ids[0]):return 'google:'+ids[0]
    return urlunsplit(('https',host,p.path,p.query,''))


def allowed_url(url,hosts):
    p=urlsplit(clean_url(url));host=p.hostname
    ascii_host=host.encode('idna').decode('ascii')
    approved={h.encode('idna').decode('ascii') for h in hosts if h}
    reviewed_rr_alias=ascii_host in RR_HOSTS and bool(approved & RR_HOSTS)
    if (ascii_host not in approved and not reviewed_rr_alias and not any(ascii_host.endswith('.'+h.removeprefix('www.')) for h in approved)
            and ascii_host not in CLOUD_HOSTS and not ascii_host.endswith('.yandex.net')
            and not ascii_host.endswith('.googleusercontent.com') and not ascii_host.endswith('.userapi.com')):
        raise ValueError('New document host requires review')
    return urlunsplit((p.scheme,ascii_host,p.path,p.query,''))


class SafeRedirect(HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,request,fp,code,msg,headers,newurl):
        return super().redirect_request(request,fp,code,msg,headers,allowed_url(newurl,self.hosts))


def download(url,hosts):
    opener=build_opener(SafeRedirect(hosts))
    def read(target):
        target=allowed_url(target,hosts)
        with TRANSPORT.request(target,temporary=is_temporary), opener.open(Request(target,headers={'User-Agent':'PowerOfRunningCalendarRegulations/1.0'}),timeout=remaining_seconds()) as response:
            raw=response.read(MAX_DOCUMENT_BYTES+1)
            if not raw or len(raw)>MAX_DOCUMENT_BYTES:raise ValueError('Empty or oversized document')
            if response.headers.get('Content-Encoding')=='gzip':
                with gzip.GzipFile(fileobj=BytesIO(raw)) as compressed:raw=compressed.read(MAX_DOCUMENT_BYTES+1)
            if not raw or len(raw)>MAX_DOCUMENT_BYTES:raise ValueError('Empty or oversized decoded document')
            return raw,response.headers.get_content_type()
    parsed=urlsplit(url)
    if parsed.hostname in ('disk.yandex.ru','disk.360.yandex.ru') and re.match(r'/[id]/',parsed.path):
        raw,_=read('https://cloud-api.yandex.net/v1/disk/public/resources/download?public_key='+quote(url,safe=''))
        url=json.loads(raw)['href']
    elif parsed.hostname=='docs.google.com' and (match:=re.search(r'/document/d/([\w-]+)',parsed.path)):
        url=f'https://docs.google.com/document/d/{match[1]}/export?format=txt'
    elif parsed.hostname=='drive.google.com' and (match:=re.search(r'/file/d/([\w-]+)',parsed.path)):
        url=f'https://drive.usercontent.google.com/download?id={match[1]}&export=download'
    return read(url)


def extract(data,mime,*,include_pages=False):
    if data.startswith(b'%PDF-'):
        pdf=PdfReader(BytesIO(data))
        if pdf.is_encrypted and not pdf.decrypt(''):raise ValueError('Password-protected regulation requires manual reading')
        texts=[]
        for page in pdf.pages[:MAX_PAGES]:
            remaining_seconds()
            texts.append(page.extract_text(extraction_mode='layout') or '')
        text='\n'.join(texts)
        extra=dict(format='pdf',pages=len(pdf.pages),extracted_pages=min(MAX_PAGES,len(pdf.pages)))
        if include_pages:
            starts=[];offset=0
            for value in texts:starts.append(offset);offset+=len(value)+1
            extra['_page_starts']=starts
        return text,extra
    if data.startswith(b'PK'):
        with ZipFile(BytesIO(data)) as archive:
            info=archive.getinfo('word/document.xml')
            if info.file_size>2_000_000:raise ValueError('Oversized Word XML')
            root=ElementTree.fromstring(archive.read(info))
            text='\n'.join(''.join(node.itertext()) for node in root.iter() if node.tag.endswith('}p'))
        return text,dict(format='docx')
    if data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
        if not shutil.which('antiword'):raise ValueError('Legacy DOC reader is unavailable')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'rules.doc';path.write_bytes(data)
            text=subprocess.run(['antiword','-m','UTF-8.txt',str(path)],capture_output=True,check=True,timeout=remaining_seconds()).stdout.decode('utf-8')
        return text,dict(format='doc')
    if mime=='text/html' or data.lstrip().lower().startswith((b'<!doctype html',b'<html')):
        page=BeautifulSoup(data,'html.parser')
        for node in page.select('script,style,template,noscript,nav,footer'):node.decompose()
        text=page.get_text(' ',strip=True)
        if len(text)<1500 and re.search(r'bad gateway|service unavailable|temporarily unavailable|\b50[234]\b',text,re.I):
            raise TemporaryDocumentError('Server returned a temporary HTML error instead of a regulation')
        links=sorted((a['href'],' '.join(a.get_text(' ',strip=True).split())) for a in page.select('a[href]')
                     if not a['href'].startswith(('#','mailto:','tel:')))
        return text,dict(format='html',links_sha256=fingerprint(links))
    if mime=='text/plain':return data.decode('utf-8-sig'),dict(format='text')
    raise ValueError('Unsupported document format; response is not a regulation')


def aliases_for(race,baselines):
    aliases=[race['name']]
    aliases.extend(SOURCE_REGISTRY.get('community_events',{}).get(str(race['id']),{}).get('titles',[]))
    if any(s.key=='runningcommunity' and s.race==race['name'] for s in SOURCES):aliases.extend(MOSCOW_MARATHON_TITLES)
    event=SOURCE_REGISTRY.get('myrace_events',{}).get(str(race['id']),{})
    if event.get('title'):aliases.append(event['title'])
    quoted=re.findall(r'[«"]([^»"]+)[»"]',race['name'])
    for label in quoted:
        # A quoted series name shared by several events is not event identity.
        if len(compact(label))>=6 and sum(label.casefold() in n.casefold() for n in baselines)==1:
            aliases.append(label)
    result=[compact(re.sub(r'20\d{2}','',a)) for a in aliases if len(compact(re.sub(r'20\d{2}','',a)))>=6]
    result.extend(compact(re.sub(r'20\d{2}','',a)) for a in SOURCE_REGISTRY.get('document_identity',{}).get(str(race['id']),{}).get('aliases',[])
                  if len(compact(re.sub(r'20\d{2}','',a)))>=6)
    return result


def validate(text,aliases):
    if len(compact(text))<80:return dict(validation='needs_ocr',reason='Нет достаточного читаемого текста; скан не подтверждён')
    if 'положениеоприобретенииабонементов' in compact(text[:1000]):
        return dict(validation='out_of_scope',reason='Регламент абонементов серии, не положение отдельного забега')
    if 'положениеочленстве' in compact(text[:1000]):
        return dict(validation='out_of_scope',reason='Положение о членстве в организации, не положение отдельного забега')
    header=' '.join(text.split())[:12000];chars=[];positions=[]
    if not re.search(r'положен|регламент|правила|regulations?|\brules\b|условия\s+участия',header[:4000],re.I):
        return dict(validation='regulation_unconfirmed',reason='В начале документа не найден заголовок положения или правил')
    for i,c in enumerate(header.casefold().replace('ё','е')):
        if c.isalnum():chars.append(c);positions.append(i)
    joined=''.join(chars)
    real_year_positions={i for match in re.finditer(r'(?<!\d)20\d{2}(?!\d)',header) for i in range(match.start(),match.end())}
    year_indices={i for i,p in enumerate(positions) if p in real_year_positions}
    identity=''.join(c for i,c in enumerate(chars) if i not in year_indices)
    identity_positions=[p for i,p in enumerate(positions) if i not in year_indices]
    matches=[(match.start(),alias) for alias in aliases for match in list(re.finditer(re.escape(alias),identity))[:2]
             if identity_positions[match.start()]<4000]
    if not matches:return dict(validation='identity_unconfirmed',reason='Название события не найдено в заголовке или вводной части')
    years=set()
    for offset,alias in matches:
        start=identity_positions[offset];end=identity_positions[offset+len(alias)-1]+1
        years.update(int(y) for y in re.findall(r'(?<!\d)20\d{2}(?!\d)',header[start:end]))
        # Keep the qualifier of a preceding date (e.g. «редакция от»).
        # A 100-character window cut that word off in real GoldenUltra PDFs.
        prefix=header[max(0,start-240):start]
        if not re.search(r'редакц|утвержд|приказ|согласован|стоим|регистр|тариф|взнос|зако|федеральн',prefix,re.I):
            years.update(int(y) for y in re.findall(r'\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+(20\d{2})',prefix,re.I))
        tail=header[end:end+100]
        if match:=re.search(r'(?<!\d)20\d{2}(?!\d)',tail):
            before=tail[:match.start()].casefold()
            if len(before)<=65 and not re.search(r'редакц|утвержд|приказ|стоим|регистр|зако|федеральн|постановлен|провод|основан|истори',before):years.add(int(match[0]))
    for match in re.finditer(r'(?:дат[аы](?:ивремя|время)?(?:иместо|место)?проведения(?:мероприятия|соревнования)?|(?:время|место)(?:иместо|ивремя)?проведения|срокипроведения|(?:полумарафон|марафон|забег|соревнование|мероприятие)проводится)',joined):
        tail=header[positions[match.end()-1]+1:positions[match.end()-1]+241]
        if year:=re.search(r'(?<!\d)20\d{2}(?!\d)',tail):
            before=tail[:year.start()]
            if (re.search(r'\d{1,2}\s*(?:[./]\s*\d{1,2}\s*[./]|января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s*$',before,re.I)
                    and not re.search(r'регистр|стоим|взнос|приказ|редакц|федеральн|зако|постановлен|\bФЗ\b',before,re.I)):
                years.add(int(year[0]))
    if years=={2027}:return dict(validation='valid',season=2027,reason='Название и сезон подтверждены по содержимому')
    if years and 2027 not in years:return dict(validation='wrong_season',seasons=sorted(years),reason='В документе указан другой сезон')
    return dict(validation='season_unconfirmed',seasons=sorted(years),reason='Сезон отсутствует или противоречив; даты тарифов и имя файла не являются подтверждением')


def cityrun_identity(text, url, race):
    """Read district identity and event date from the current CITY RUN document."""
    if urlsplit(url).hostname not in RR_HOSTS:
        return {}
    district = (re.fullmatch(r'125 районов-марафонов\s+[—–-]\s+(.+)', race['name'], re.I)
                or re.fullmatch(r'(.+) марафон', race['name'], re.I))
    filename = unquote(urlsplit(url).path).split('/')[-2]
    numbered = re.fullmatch(r'Положение_[1-9]\d*\s+марафон в районе\s+(.+?)_\d{1,2}\s+[^/]+\.docx?', filename, re.I)
    if not district or not numbered or compact(district[1]) != compact(numbered[1]):
        return {}
    header = ' '.join(text.split())[:4000]
    title = re.match(r'(?:\|\s*)*Положение о проведении легкоатлетического мероприятия\s+'
                     r'[«"]125 районов-марафонов Москвы[»"] в районе ([^,]+),\s*('+DATE_PATTERN+r')', header, re.I)
    if (not title or compact(title[1]) != compact(district[1])
            or not re.search(r'Организатор пробега\s+Беговой проект\s+[«"]CITY RUN[»"]', header, re.I)):
        return {}
    body_dates = re.findall(r'(?:Дата,? время и место проведения\s+)Пробег проводится\s+('
                            +DATE_PATTERN+r')', header, re.I)
    if len(body_dates) != 1:
        return {}
    body, _, _, body_year = body_dates[0]
    try:
        if (extract_date(title[2], expected_year=int(title[5])) != race['dates']
                or extract_date(body, expected_year=int(body_year)) != race['dates']):
            return dict(validation='event_date_conflict',reason='Дата проведения в положении расходится с карточкой')
    except ValueError:
        return {}
    return dict(validation='valid',season=int(body_year),reason='Район и дата подтверждены по содержимому положения CITY RUN')


def inspect_content(data,mime,aliases,*,archive_allowed=True,include_text=False,archive_selection=None):
    if data.startswith(b'PK'):
        with ZipFile(BytesIO(data)) as archive:
            if 'word/document.xml' not in archive.namelist():
                members=[i for i in archive.infolist() if not i.is_dir() and re.search(r'\.(?:pdf|docx?|txt)$',i.filename,re.I)]
                base=dict(format='archive',sha256=sha256(data).hexdigest(),edition=sha256(data).hexdigest())
                if (not archive_allowed or not members or len(members)>8 or sum(i.file_size for i in members)>MAX_BYTES*2
                        or any(i.file_size>MAX_BYTES for i in members)):
                    return dict(base,validation='archive_unconfirmed',reason='Архив требует ручного выбора документа или превышает лимит чтения')
                if archive_selection is not None:
                    selected=[i for i in members if i.filename==archive_selection['member']]
                    # Public cloud ZIPs may be repacked on every download. Bind all
                    # document paths and bytes, excluding ZIP timestamps/compression.
                    manifest=fingerprint(sorted((i.filename,sha256(archive.read(i)).hexdigest()) for i in members))
                    if (manifest!=archive_selection['manifest_sha256'] or len(selected)!=1
                            or sha256(archive.read(selected[0])).hexdigest()!=archive_selection['member_sha256']):
                        return dict(base,validation='archive_unconfirmed',reason='Проверенная редакция архива или выбранного положения изменилась')
                    members=selected
                candidates=[]
                for item in members:
                    try:
                        value=inspect_content(archive.read(item),'text/plain' if item.filename.lower().endswith('.txt') else 'application/octet-stream',aliases,archive_allowed=False,include_text=include_text)
                        if value['validation']=='valid':candidates.append((item.filename,value))
                    except Exception:continue
                if len(candidates)!=1:return dict(base,validation='archive_unconfirmed',reason='В архиве не найден единственный документ с подтверждёнными названием и сезоном')
                name,value=candidates[0]
                return dict(value,format='archive/'+value['format'],member=name,member_sha256=value['sha256'],
                            sha256=base['sha256'],edition=fingerprint([name,value['edition']]))
    text,extra=extract(data,mime,include_pages=include_text)
    if extra['format']=='html' and len(compact(text))<80:
        return dict(sha256=sha256(data).hexdigest(),edition=fingerprint([text,extra['links_sha256']]),
                    **extra,validation='unreadable_html',reason='HTML не содержит читаемого положения; требуется проверка загрузки страницы')
    info=dict(sha256=sha256(data).hexdigest(),text_sha256=sha256(' '.join(text.split()).encode()).hexdigest(),
              title=' '.join(text[:600].split())[:240],**extra,**validate(text,aliases))
    if extra['format']=='html':info['edition']=fingerprint([info['text_sha256'],extra['links_sha256']])
    else:info['edition']=info['sha256']
    if include_text:info['_text']=text
    return info


def inspect(url,hosts,aliases,loader=download,*,include_text=False):
    data,mime=loader(url,hosts)
    rules=[r for r in SOURCE_REGISTRY.get('document_archives',[]) if document_key(r['url'])==document_key(url)]
    if len(rules)>1:raise ValueError('Ambiguous reviewed archive selection')
    info=inspect_content(data,mime,aliases,include_text=True,archive_selection=rules[0] if rules else None)
    # Сломанный шрифт PDF отдаёт одни цифры и знаки: текст есть, букв положения в нём нет (№331).
    # Такой файл, как и скан, читается только по сверке человеком той же редакции.
    unreadable=info.get('validation')=='needs_ocr' or (info.get('validation')=='regulation_unconfirmed'
                                                       and not re.search('[а-яё]',info.get('_text',''),re.I))
    if not include_text:info.pop('_text',None);info.pop('_page_starts',None)
    if unreadable and info.get('format')=='pdf':
        reviewed=[r for r in SOURCE_REGISTRY.get('document_visual_reviews',[])
                  if document_key(r['url'])==document_key(url) and r['sha256']==info['sha256'] and r['pages']==info.get('pages')]
        if len(reviewed)==1:
            rule=reviewed[0];identity=validate('\n'.join(p['text'] for p in rule['excerpts']),aliases)
            if identity.get('validation')=='valid' and identity.get('season')==rule['season']:
                info.update(identity,visual_review={k:rule[k] for k in ('scope','reviewed_on','report','excerpts')})
                info.pop('reason',None)
                # These are scoped, visually checked excerpts, not full OCR.
                # Do not feed them into automatic schedule/course extraction.
                info.pop('_text',None);info.pop('_page_starts',None)
    return dict(info,url=url)


def confirmed_replacements(rid,batch,current,verified):
    """Demote only an exact obsolete 404, with live first-party proof and a pinned edition."""
    for info in current.values():
        for key in ('diagnostic_only','superseded_by','authority_source'):info.pop(key,None)
    ignored=set()
    for rule in SOURCE_REGISTRY.get('document_replacements',{}).get(rid,[]):
        old_key=document_key(rule['obsolete_url']);new_key=document_key(rule['url'])
        old=current.get(old_key,{});new=current.get(new_key,{})
        if (old_key==new_key or old_key not in verified or new_key not in verified
                or old.get('validation')!='error' or old.get('http_status')!=404
                or new.get('validation')!='valid' or new.get('edition')!=rule['edition']
                or new_key not in batch['origins'].get(rule['source'],{})):
            continue
        old.update(diagnostic_only=True,superseded_by=rule['url'],authority_source=rule['source'])
        ignored.add(old_key)
    return ignored


def meaningful_link_change(before,after,ignored,mirrors=None):
    mirrors = mirrors or {}
    def keys(urls):
        return {mirrors.get(key,key) for key in map(document_key,urls) if key not in ignored} - ignored
    return keys(before) != keys(after)


def current_platform_mirrors(rid, batch, current, fetched):
    if int(rid) not in SOURCE_REGISTRY.get('russiarunning_document_mirrors', []):
        return {}
    active = {key for source, links in batch['origins'].items()
              if source in (f'russiarunning-{rid}', f'russiarunning-commerce-{rid}')
              for key in links if key.startswith('rr:')}
    candidates = {key: info for key, info in current.items()
                  if key in fetched and info.get('validation') == 'valid' and info.get('format') == 'pdf'
                  and info.get('sha256')}
    mirrors = {}
    for key, info in candidates.items():
        if urlsplit(info['url']).hostname not in ('disk.yandex.ru', 'disk.360.yandex.ru'):
            continue
        matches = [target for target in active & candidates.keys() if candidates[target]['sha256'] == info['sha256']]
        if len(matches) == 1:
            mirrors[key] = matches[0]
    return mirrors


def confirmed_known_alias(url,current,reference,known):
    key=document_key(url);before=reference.get(key,{});after=current.get(key,{})
    return (urlsplit(url).hostname in RR_HOSTS and key.startswith('rr:') and key in known
            and before.get('validation')==after.get('validation')=='valid'
            and before.get('sha256') is not None and before['sha256']==after.get('sha256')
            and before.get('url')!=url)


def snapshots(report,baselines):
    definitions={s.key:s for s in configured_sources(baselines)};rows={}
    reviewed=reviewed_regulations()
    for name,base in baselines.items():
        race=dict(base,name=name);row=dict(race=race,origins={},urls={},result=None)
        urls=[base.get('regulation_url'),reviewed.get(str(base['id']),{}).get('url')]
        urls.extend(u for u in base.get('links',[]) if u and re.search(r'\.(?:pdf|docx?)(?:[?#]|$)',u,re.I))
        for url in filter(None,urls):
            try:
                wrapper=SOURCE_REGISTRY.get('document_pages',{}).get(str(base['id']),{})
                if wrapper.get('embedded') and document_key(url)==document_key(wrapper['url']):continue
                row['urls'][document_key(url)]=dict(url=clean_url(url),linked=False)
            except ValueError:pass
        rows[str(base['id'])]=row
    for result in report['sources']:
        source=definitions.get(result['source']);name=result.get('race')
        if not source or name not in baselines or source.race!=name or source.url!=result['url']:continue
        row=rows[str(baselines[name]['id'])]
        if row['result'] is None or ('error' not in result and (
                'error' in row['result'] or result['source'].startswith('regulation-'))):row['result']=result
        if 'error' in result:continue
        fields=[f for f in result.get('fields',[]) if f['field']=='regulation_links' and f['decision']=='observed_only']
        if len(fields)!=1:continue
        links={}
        for link in fields[0]['observed']:
            try:key=document_key(link['url']);url=clean_url(link['url'])
            except (ValueError,KeyError):continue
            links[key]=url;row['urls'][key]=dict(url=url,linked=True)
        row['origins'][source.key]=links
    return rows


def update(report,baselines,previous,decisions,*,loader=download):
    if previous and (previous.get('version')!=1 or not isinstance(previous.get('races'),dict)):
        raise ValueError('Unsupported regulation monitor state')
    state=deepcopy(previous) if previous else dict(version=1,races={},history=[])
    if report.get('status')=='skipped':
        report['document_monitor']=dict(state.get('summary',{}),skipped=True)
        return state
    archived=set(report.get('archived_race_ids', ()))
    baselines={name:race for name,race in baselines.items() if race['id'] not in archived}
    definitions=configured_sources(baselines)
    from pilot.document_schedule import profiles,extract_schedule,attach
    schedule_profiles=profiles()
    hosts={urlsplit(u).hostname for race in baselines.values() for u in race['links'] if u}
    hosts.update(urlsplit(s.url).hostname for s in definitions)
    hosts.update(SOURCE_REGISTRY.get('document_hosts',{}))
    hosts.update({'reg.russiarunning.com','myrace.info','toplist.run'})
    batches=snapshots(report,baselines);jobs=[];outputs={};verified=set();worked=set()
    # Справка для сводки: замена положения у ближайшего старта (до того, как старые ссылки перезапишутся).
    from pilot import regulation_notice
    definitions_by_key={s.key:s for s in definitions};notice_reviewed=reviewed_regulations()
    carried=regulation_notice.carriers(batches,state,notice_reviewed)
    saved_latest={rid:row.get('latest',{}) for rid,row in state['races'].items()}
    unread={(str(row['race_id']),row['key']) for row in
            regulation_notice.find(batches,carried,saved_latest,definitions_by_key,notice_reviewed,report.get('day'))
            if not saved_latest.get(str(row['race_id']),{}).get(row['key'],{}).get('sha256')}
    now=report.get('document_checked_at') or max((r['checked_at'] for r in report['sources']),default=datetime.now(timezone.utc).isoformat())
    report['document_checked_at']=now
    run_started=time.monotonic()
    from pilot.executor_review import due,new_cycle,charge,stamp
    from pilot.tier_monitor import tier_ids
    tiers=tier_ids(baselines)
    deferred_races=set()
    for rid,batch in batches.items():
        if not batch['urls'] or batch['result'] is None:continue
        old=state['races'].get(rid,{})
        review=old.get('executor',{})
        if review and not due(review,stamp(now)):
            deferred_races.add(rid)
            for key,saved in old.get('latest',{}).items():
                if key in batch['urls']:outputs[rid,key]=deepcopy(saved)
            continue
        new_cycle(review,stamp(now))
        for key,link in batch['urls'].items():
            saved=old.get('latest',{}).get(key)
            if (report.get('trigger')=='evening' and old.get('day')==report.get('day')
                    and old.get('snapshot')==report.get('snapshot') and saved and not saved.get('retryable')):
                outputs[rid,key]=deepcopy(saved);verified.add((rid,key));continue
            jobs.append((rid,key,link['url'],aliases_for(batch['race'],baselines)))
    def work(job):
        rid,key,url,aliases=job
        started=time.monotonic()
        try:
            profile=schedule_profiles.get(rid)
            schedule_document=profile and document_key(profile['url'])==key
            identity_rules=[r for r in SOURCE_REGISTRY.get('document_identity',{}).get(rid,{}).get('documents',[])
                            if document_key(r['url'])==key]
            info=inspect(url,hosts,aliases,loader,include_text=True)
            text=info.pop('_text',None);pages=info.pop('_page_starts',[])
            if (text and info['validation']=='identity_unconfirmed' and info['format'] in ('doc','docx')
                    and key in batches[rid]['origins'].get('russiarunning-commerce-'+rid,{})):
                info.update(cityrun_identity(text,url,batches[rid]['race']))
            if text and info['validation'] in ('identity_unconfirmed', 'season_unconfirmed'):
                pinned=[r for r in identity_rules if r['sha256']==info.get('sha256')]
                if len(pinned)==1:
                    rule=pinned[0]
                    excerpt=rule.get('excerpt')
                    if excerpt and ' '.join(excerpt.split()) in ' '.join(text.split()):
                        identity=validate(excerpt,[compact(rule['alias'])])
                        if identity['validation']=='valid':
                            info.update(identity,identity_reviewed=True)
                            # The reviewed excerpt confirms identity and season only.
                            text=None
                    elif not excerpt and info['validation']=='identity_unconfirmed':
                        info.update(validate(text,[compact(rule['alias'])]))
                        info['identity_reviewed']=info['validation']=='valid'
                    if info.get('identity_reviewed'):info.pop('reason',None)
            if text and info['validation']=='valid':
                from pilot.document_facts import extract as extract_facts
                info['facts']=extract_facts(text,batches[rid]['race'])
            if schedule_document and text and info['validation']=='valid':
                info['schedule']=extract_schedule(text,batches[rid]['race'],profile,pages)
                info['schedule']['document_edition']=info['edition']
            return rid,key,dict(info,checked_at=now,work_seconds=round(time.monotonic()-started,3))
        except Exception as error:
            if isinstance(error,(KeyboardInterrupt,SystemExit)):raise
            value=dict(url=url,validation='error',error=str(error)[:180],retryable=is_temporary(error) or isinstance(error,TemporaryDocumentError),checked_at=now,work_seconds=round(time.monotonic()-started,3))
            if isinstance(error,HostCooldown):value.update(deferred=True,retry_after_seconds=error.retry_after_seconds)
            if isinstance(error,HTTPError):value['http_status']=error.code
            return rid,key,value
    # Bound work per run; deferred records retain the previous good snapshot.
    # Заменённые положения ближайших стартов читаются первыми, в пределах того же лимита.
    jobs.sort(key=lambda j:((j[0],j[1]) not in unread,int(j[0]) not in tiers,batches[j[0]]['race']['dates'][0],state['races'].get(j[0],{}).get('latest',{}).get(j[1],{}).get('checked_at','')))
    groups={}
    for job in jobs[:MAX_DOCUMENTS]:groups.setdefault(job[0],[]).append(job)
    scheduled=transport_batches(list(groups.values()),url_of=lambda group:group[0][2])
    reviews={}
    def work_batch(batch):
        output=[]
        for group in batch:
            rid=group[0][0];review=deepcopy(state['races'].get(rid,{}).get('executor',dict(spent_seconds=0)))
            for job in group:
                key=job[1];remaining=900-review.get('spent_seconds',0)
                if remaining<=0:
                    saved=state['races'].get(rid,{}).get('latest',{}).get(key)
                    if saved:output.append((rid,key,deepcopy(saved),False))
                    else:output.append((rid,key,dict(url=job[2],validation='deferred',reason='Исчерпан 15-минутный бюджет разбора',checked_at=now),False))
                    continue
                READ_BUDGET.deadline=time.monotonic()+remaining
                try:race_id,key,value=work(job)
                finally:READ_BUDGET.deadline=None
                charge(review,value.get('work_seconds',0),stamp(now)+timedelta(seconds=time.monotonic()-run_started))
                output.append((race_id,key,value,True))
            reviews[rid]=review
        return output
    with ThreadPoolExecutor(max_workers=6) as executor:
        for group in executor.map(work_batch,scheduled):
            for rid,key,value,attempted in group:
                outputs[rid,key]=value
                if attempted:verified.add((rid,key));worked.add((rid,key))
    for rid,key,_,_ in jobs[MAX_DOCUMENTS:]:
        if saved:=state['races'].get(rid,{}).get('latest',{}).get(key):outputs[rid,key]=deepcopy(saved)
    counts={};diagnostic_errors=0
    for rid,batch in batches.items():
        current={key:outputs[rid,key] for key in batch['urls'] if (rid,key) in outputs}
        if not current or batch['result'] is None:continue
        old=state['races'].get(rid,{})
        ignored=confirmed_replacements(rid,batch,current,{key for race_id,key in verified if race_id==rid})
        link_ignored=ignored | {document_key(current[k]['superseded_by']) for k in ignored}
        diagnostic_errors+=len(ignored)
        reference=deepcopy(old.get('reference',{}));good=deepcopy(old.get('last_good',{}));changes={}
        for rule in SOURCE_REGISTRY.get('document_replacements',{}).get(rid,[]):
            info=current.get(document_key(rule['obsolete_url']),{})
            if info.get('validation')=='valid':
                changes.setdefault('needs_review',[]).append(dict(url=info['url'],validation='obsolete_link_recovered',
                    reason='Прежняя устаревшая ссылка снова содержит положение; требуется сверка с выбранной редакцией'))
        known=set()
        for url in [batch['race'].get('regulation_url'),reviewed_regulations().get(rid,{}).get('url'),*batch['race'].get('links',[])]:
            try:
                if url:known.add(document_key(url))
            except ValueError:pass
        for key,info in current.items():
            kind=info['validation'];counts[kind]=counts.get(kind,0)+1
            if kind=='valid':good[key]=deepcopy(info)
            before=reference.get(key)
            if kind not in ('valid','out_of_scope') and key not in ignored:changes.setdefault('needs_review',[]).append({k:info[k] for k in ('url','validation','reason','error') if k in info})
            if before and info.get('edition') and before.get('edition')!=info['edition']:
                changes.setdefault('editions',[]).append(dict(url=info['url'],before=before.get('edition'),after=info['edition'],validation=kind))
            elif not before:
                if key not in known and kind!='out_of_scope' and key not in ignored:changes.setdefault('new_links',[]).append(dict(url=info['url'],validation=kind))
                if kind=='valid':reference[key]=deepcopy(info)
        origins=deepcopy(old.get('origins',{}))
        for key,links in batch['origins'].items():
            before=origins.get(key)
            before_keys={document_key(url) for url in before.values()} if before is not None else None
            if before_keys is not None and before_keys-link_ignored!=set(links)-link_ignored:
                changes.setdefault('links_changed',[]).append(dict(source=key,before=sorted(before.values()),after=sorted(links.values())))
            origins[key]=links
        for origin,before in old.get('origins',{}).items():
            if set(before)-ignored and any(r['source']==origin and 'error' in r for r in report['sources']):
                url=next(r['url'] for r in report['sources'] if r['source']==origin)
                changes.setdefault('needs_review',[]).append(dict(url=url,validation='current_link_unconfirmed',
                    reason='Страница, подтверждавшая текущую ссылку, недоступна'))
        active={key:url for links in batch['origins'].values() for key,url in links.items()}
        expected_urls=[batch['race'].get('regulation_url'),reviewed_regulations().get(rid,{}).get('url')]
        expected_urls.extend(u for u in batch['race'].get('links',[]) if u and re.search(r'\.(?:pdf|docx?)(?:[?#]|$)',u,re.I))
        wrapper=SOURCE_REGISTRY.get('document_pages',{}).get(rid,{})
        expected={document_key(u):u for u in filter(None,expected_urls)
                  if not (wrapper.get('embedded') and document_key(u)==document_key(wrapper['url']))}
        active={k:u for k,u in active.items() if k not in ignored}
        expected={k:u for k,u in expected.items() if k not in ignored}
        mirrors = current_platform_mirrors(rid,batch,current,{key for race_id,key in worked if race_id==rid})
        if active and expected and not {mirrors.get(key,key) for key in expected}.intersection(active):
            changes.setdefault('links_changed',[]).append(dict(source='catalogue',before=sorted(expected.values()),after=sorted(active.values())))
        for result in report['sources']:
            if result.get('race')!=batch['race']['name']:continue
            for value in result.get('fields',[]):
                if value['field']=='regulation_link' and value['decision']=='review':
                    if isinstance(value.get('observed'),str):
                        try:
                            if document_key(value['observed']) in ignored:continue
                        except ValueError:pass
                    changes.setdefault('needs_review',[]).append(dict(url=result['url'],validation='current_link_unconfirmed',reason=value['evidence']))
        # Keep an unanswered finding until an exact editorial decision, rather
        # than forgetting a newly discovered URL on the second identical run.
        for property in ('new_links','links_changed'):
            if property not in changes and old.get('changes',{}).get(property):
                values=deepcopy(old['changes'][property])
                if property=='new_links':
                    values=[dict(v,validation=current.get(document_key(v['url']),{}).get('validation',v['validation'])) for v in values
                            if document_key(v['url']) not in ignored
                            and not confirmed_known_alias(v['url'],current,reference,known)
                            and current.get(document_key(v['url']),{}).get('validation')!='out_of_scope'
                            and (document_key(v['url']) in current or any(
                                document_key(v['url']) in links and origin not in batch['origins']
                                for origin,links in old.get('origins',{}).items()))]
                elif property=='links_changed':
                    values=[v for v in values if meaningful_link_change(
                        v['before'],v['after'],link_ignored,mirrors if v['source']=='catalogue' else None)]
                if values:changes[property]=values
        for values in changes.values():values.sort(key=lambda row:json.dumps(row,sort_keys=True))
        signature_data=[{
            key:{k:info.get(k) for k in ('url','edition','validation','reason','error')} for key,info in current.items()},
            origins,reviewed_regulations().get(rid,{}).get('sha256'),batch['race'].get('regulation_url')]
        if rules:=SOURCE_REGISTRY.get('document_replacements',{}).get(rid):signature_data.append(rules)
        signature=fingerprint(signature_data)
        prior_review=old.get('executor_review') or {}
        executor_review=deepcopy(prior_review) if prior_review.get('signature')==signature else None
        if (changes and set(changes)<={'editions','new_links','links_changed'}
                and all(info['validation'] in ('valid','out_of_scope') and (rid,key) in verified
                        and info.get('checked_at')==now for key,info in current.items())):
            exact=[r for r in SOURCE_REGISTRY.get('executor_document_reviews',{}).get(rid,[]) if r['signature']==signature]
            if len(exact)==1:
                executor_review=deepcopy(exact[0]);reference=deepcopy(current);changes={}
        informational=bool(changes) and set(changes)=={'new_links'} and all(v['validation']=='valid' for v in changes['new_links'])
        queue_changes={} if informational else deepcopy(changes)
        if queue_changes:
            queue_changes['_document_signature']=signature
        field=make_field('regulation_changes',queue_changes,{},'Контроль ссылок, редакций, названия и сезона положения','event')
        decision=decisions.get(classify_field(field,int(rid))[0],{})
        revision=fingerprint([{},[fingerprint(queue_changes)]])
        dismissed=old.get('dismissed')
        if decision.get('outcome')=='dismiss' and decision.get('revision')==revision:
            dismissed=signature
            reference=deepcopy(current);changes={};field=make_field('regulation_changes',{}, {},'Проверенная редактором редакция','event')
        elif dismissed==signature:
            changes={};field=make_field('regulation_changes',{}, {},'Учтённое редактором наблюдение не изменилось','event')
        review=deepcopy(reviews.get(rid,old.get('executor',dict(spent_seconds=0))))
        entry=dict(executor=review,fully_checked=all((rid,key) in worked for key in batch['urls']),race=batch['race']['name'],reference=reference,latest=current,last_good=good,origins=origins,changes=changes,
                   last_seen=max(info.get('checked_at',now) for info in current.values()),
                   day=report.get('day'),snapshot=report.get('snapshot'),dismissed=dismissed,
                   question=bool(field['observed']),informational=informational and bool(changes))
        if executor_review:entry['executor_review']=executor_review
        state['races'][rid]=entry
        before_signature=old.get('observation_signature')
        entry['observation_signature']=signature
        if before_signature!=signature:
            state.setdefault('history',[]).append(dict(race_id=int(rid),at=now,
                before={key:{k:info.get(k) for k in ('url','edition','validation','error')} for key,info in old.get('latest',{}).items()},
                after={key:{k:info.get(k) for k in ('url','edition','validation','error')} for key,info in current.items()}))
        for result in report['sources']:
            if result.get('race')!=batch['race']['name']:continue
            result['document_monitor_grouped']=True
            if any(v.get('retryable') for v in current.values()):result['retryable']=True
            if not result['source'].startswith('regulation-'):continue
            expected=document_key(result['url']);info=current.get(expected)
            active={key for links in batch['origins'].values() for key in links}-ignored
            lost_link=any(expected in before and expected not in batch['origins'].get(origin,before)
                          for origin,before in old.get('origins',{}).items())
            lost_link |= any(set(before)-ignored and origin in batch['origins'] and not (set(batch['origins'][origin])-ignored)
                             for origin,before in old.get('origins',{}).items())
            uncertain_link=any(set(before)-ignored and any(r['source']==origin and 'error' in r for r in report['sources'])
                               for origin,before in old.get('origins',{}).items())
            reviewed = reviewed_regulations().get(rid, {})
            # The exact file has already been checked by an editor. Its fresh
            # digest and current link still prove the reviewed additions, or
            # facts recorded together with the event dates, when the text
            # reader cannot identify the document or its season. A
            # file which names another season is never accepted this way.
            unread = (info or {}).get('validation') in ('identity_unconfirmed', 'season_unconfirmed')
            pinned_file = ((reviewed.get('additions') and (reviewed.get('media_type') == 'application/msword' or unread)
                            or reviewed.get('facts') and reviewed.get('dates') and unread)
                           and expected in active and document_key(reviewed['url']) == expected
                           and result['source'] == f'regulation-{rid}' and 'error' not in result
                           and not result.get('reused') and result.get('sha256') == reviewed['sha256']
                           and (not info or info.get('sha256') in (None, reviewed['sha256'])))
            if (lost_link or uncertain_link or (active and expected not in active)
                    or (info and info['validation'] != 'valid' and not pinned_file)):
                result['regulation_current']=False
                result['fields']=[unavailable_field('regulation_revision','Положение требует сверки названия, сезона или текущей ссылки')]
        if changes or old.get('changes') or executor_review:batch['result'].setdefault('fields',[]).append(field)
    state['notice_carriers']=carried
    state['notices']=regulation_notice.find(batches,carried,{rid:row.get('latest',{}) for rid,row in state['races'].items()},
                                            definitions_by_key,notice_reviewed,report.get('day'))
    cutoff=datetime.fromisoformat(now)-timedelta(days=90)
    state['history']=[r for r in state.get('history',[]) if datetime.fromisoformat(r['at'])>=cutoff][-2000:]
    state['summary']=dict(documents=sum(counts.values()),races=len(state['races']),validation=counts,attempted=min(len(jobs),MAX_DOCUMENTS),
                          diagnostic_errors=diagnostic_errors,
                          questions=sum(row.get('question',bool(row['changes'])) for row in state['races'].values()),
                          informational=sum(row.get('informational',False) for row in state['races'].values()),
                          deferred=max(0,len(jobs)-MAX_DOCUMENTS))
    report['document_monitor']=state['summary']
    attach(report,state,baselines,verified)
    from pilot.document_facts import attach as attach_facts
    attach_facts(report,state,baselines,worked)
    for result in report.get('document_schedules',[]):
        rid=str(baselines[result['race']]['id'])
        result['reused']=(rid,document_key(result['url'])) not in worked
    from pilot.executor_review import tasks
    tasks(report,state,baselines)
    state['summary']['owner_questions']=0
    state['summary']['executor_pending']=state['executor_summary']['pending']
    if counts.get('error',0)>diagnostic_errors and report.get('status')=='complete':report['status']='partial'
    return state


def render(state):
    lines=['# Контроль положений','','Ссылка, прочитанный файл, название и сезон проверяются отдельно. '
           'Этот контроль не публикует даты, дистанции или цены. Ошибка сохраняет последний удачный снимок. '
           'Неоднозначное и нечитаемое идёт в недельный список исполнителя без вопроса владельцу. На старт — 15 минут, затем отсрочка на 7 суток.',
           '',f'Сводка последнего прогона: `{json.dumps(state.get("summary",{}),ensure_ascii=False)}`','',
           '| Забег | Документ | Проверка | Последняя попытка | Последний удачный SHA-256 |', '|---|---|---|---|---|']
    for rid,row in sorted(state['races'].items(),key=lambda item:int(item[0])):
        for key,info in row['latest'].items():
            good=row['last_good'].get(key,{})
            result=table_cell(info.get('reason') or info.get('error') or info['validation'])
            if info.get('diagnostic_only'):
                result+=f' · Устаревшая ссылка; [подтверждённая замена]({safe_link(info["superseded_by"])})'
            lines.append('| '+' | '.join([table_cell(row['race']),f'[Документ]({safe_link(info["url"])})',
                         result,
                         table_cell(info.get('checked_at',row['last_seen'])),table_cell(good.get('sha256'))])+' |')
    lines.extend(['','## Извлечённые данные положений','','Фрагменты ниже — наблюдения, а не опубликованные правки. Доверие и текущая ссылка проверяются отдельно перед очередью.',''])
    for row in state['races'].values():
        for info in row['latest'].values():
            schedule=info.get('schedule',{})
            for field in schedule.get('fields',[]):
                lines.append(f'- {table_cell(row["race"])} · {field["field"]} · {table_cell(field["baseline"])} → {table_cell(field["observed"])} · [Источник]({safe_link(info["url"])}) · {table_cell(field["evidence"])}')
            for issue in schedule.get('issues',[]):
                lines.append(f'- {table_cell(row["race"])} · {issue["field"]} · {table_cell(issue["reason"])}')
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=Path('.pilot/report.json'))
    parser.add_argument('--previous',type=Path,default=Path('.pilot/previous-documents.json'))
    parser.add_argument('--output',type=Path,default=Path('.pilot/documents.json'))
    args=parser.parse_args()
    from pilot.check_sources import load_baselines
    report=json.loads(args.report.read_text(encoding='utf-8'))
    previous=json.loads(args.previous.read_text(encoding='utf-8')) if args.previous.exists() else {}
    decisions=json.loads((ROOT/'pilot/review_decisions.json').read_text(encoding='utf-8'))
    if report.get('input')!='live':raise ValueError('Document network monitor requires a live report')
    report['document_checked_at']=datetime.now(timezone.utc).isoformat()
    state=update(report,load_baselines(),previous,decisions)
    from pilot.check_sources import source_checks
    definitions={s.key:s for s in configured_sources(load_baselines())}
    for row in report['sources']:
        if row.get('regulation_current') is False and row['source'] in definitions:
            row['checks']=source_checks(definitions[row['source']],row)
            if 'error' not in row:row['status']='partial'
    report['decisions']=dict(Counter(f['decision'] for r in report['sources'] for f in r.get('fields',[]) if f['field']!='regulation_links'))
    report['coverage']['source_status']=dict(Counter(r['status'] for r in report['sources']))
    report['coverage']['check_status']=dict(Counter(v for r in report['sources'] for v in r.get('checks',{}).values()))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    args.output.with_suffix('.md').write_text(render(state),encoding='utf-8')
    from pilot.executor_review import render as render_executor
    args.output.with_name('executor-documents.md').write_text(render_executor(report.get('executor_documents',[])),encoding='utf-8')
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(state['summary'],ensure_ascii=False))


if __name__=='__main__':main()
