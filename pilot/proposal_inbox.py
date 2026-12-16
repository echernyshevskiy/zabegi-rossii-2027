"""Free, deterministic triage of participant proposals. Never changes catalogue data."""
import argparse
import csv
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin

MARKER=re.compile(r'^<!-- race-proposal:v1 ([a-f0-9-]{36}) ([a-f0-9]{64}) -->\n')
RESULT='<!-- race-proposal-check:v1 -->'
FIELDS={'name':150,'place':200,'date':80,'source':1000,'type':30,'details':1200}
TYPES={'Уточняется','Асфальт','Сититрейл','Горный трейл','Трейл'}


def canonical_url(value):
    p=urlsplit(value)
    query=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
           if not k.lower().startswith('utm_') and k.lower() not in {'fqnt','avpt','fbclid','igsh'}]
    return urlunsplit(('',(p.hostname or '').lower().removeprefix('www.'),p.path.rstrip('/'),urlencode(query),''))


def plain(value):
    return ' '.join(re.sub(r'[^\w\s]',' ',value.casefold().replace('ё','е')).split())


def parse_proposal(issue, owner):
    if 'pull_request' in issue or issue.get('user',{}).get('login')!=owner:return None
    body=issue.get('body') or '';marker=MARKER.match(body)
    if not marker:return None
    block=re.search(r'^```json\n([^`]+)\n```$',body,re.M)
    if not block:raise ValueError('Нет структурированных данных заявки')
    data=json.loads(block[1])
    if not isinstance(data,dict) or set(data)!=set(FIELDS):raise ValueError('Неизвестный формат заявки')
    for key,limit in FIELDS.items():
        if not isinstance(data[key],str) or len(data[key])>limit or any(ord(c)<32 for c in data[key] if c not in '\n\r\t'):
            raise ValueError('Некорректное поле заявки')
    if not all(data[k] for k in ('name','place','date','source')) or '2027' not in data['date'] or data['type'] not in TYPES:
        raise ValueError('Неполная заявка или другой сезон')
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    digest=hashlib.sha256(('github-proposal-v1:'+raw).encode()).hexdigest()
    if digest!=marker[2]:raise ValueError('Содержимое заявки изменено после отправки')
    return dict(request_id=marker[1],digest=digest,data=data)


def public_target(url):
    p=urlsplit(url)
    if (p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443)
            or len(url)>2000 or any(c.isspace() or ord(c)<32 for c in url)):
        raise ValueError('Поддерживаются только публичные HTTPS-ссылки без логина и нестандартного порта')
    addresses={row[4][0] for row in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(v).is_global or ipaddress.ip_address(v).is_multicast for v in addresses):
        raise ValueError('Непубличный адрес источника')
    # GitHub-hosted runners may resolve IPv6 without having an IPv6 route.
    # All answers were validated above; prefer an available IPv4 destination.
    return p,sorted(addresses,key=lambda value:(ipaddress.ip_address(value).version!=4,value))[0]


def request_page(url):
    # Connect to the validated IP, preserving TLS hostname verification (no DNS rebinding/proxy).
    p,address=public_target(url)
    connection=http.client.HTTPSConnection(p.hostname,timeout=15)
    try:
        context=ssl.create_default_context()
        minimum_version=context.minimum_version
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        if minimum_version>ssl.TLSVersion.TLSv1_2:
            context.minimum_version=minimum_version
        connection.sock=context.wrap_socket(socket.create_connection((address,443),timeout=15),server_hostname=p.hostname)
        connection.request('GET',urlunsplit(('','',p.path or '/',p.query,'')),headers={'User-Agent':'RunningCalendarProposalCheck/1.0','Accept':'text/html,application/pdf;q=0.8'})
        response=connection.getresponse()
        return response.status,dict(response.getheaders()),response.read(1_000_001)
    finally:connection.close()


def check_source(url,request=None):
    request=request or request_page
    try:
        current=url
        for _ in range(5):
            # request_page validates each redirect and pins the connection's destination IP.
            status,headers,body=request(current);headers={k.lower():v for k,v in headers.items()}
            if status in (301,302,303,307,308):
                current=urljoin(current,headers.get('location',''))
                if not headers.get('location'):raise ValueError('Пустой редирект')
                continue
            if status!=200:return dict(status='unavailable',http_status=status,reason='Источник не отдал страницу; это не опровержение анонса')
            if len(body)>1_000_000:return dict(status='needs_review',reason='Документ больше лимита автоматической проверки')
            if not body.strip():return dict(status='unavailable',reason='Пустой ответ источника')
            if 'text/html' not in headers.get('content-type','').lower():
                return dict(status='needs_review',reason='Документ доступен, требуется чтение содержания',url=current)
            text=body.decode('utf-8',errors='replace')
            login=any(s in text.casefold() for s in ('login • instagram','log in to instagram','войдите в instagram','just a moment...','verify you are human'))
            return dict(status='needs_review' if login else 'reachable',url=current,
                        season_mentioned=bool(re.search(r'\b2027\b',text)),
                        reason='Страница входа или защита от роботов' if login else 'Доступность страницы не подтверждает дату, дистанции или регистрацию')
        return dict(status='unavailable',reason='Слишком много перенаправлений')
    except Exception:
        return dict(status='unavailable',reason='Не удалось безопасно прочитать источник. Заявка сохранена для разбора')


def catalogue():
    details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'))
    result=[]
    for row in csv.reader(Path('work/races.txt').read_text(encoding='utf-8-sig').splitlines(),delimiter='|',quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith('#'):continue
        # Work format is stable: id, dates, region, ... name at 8, source URL at 13.
        urls=[c for c in row if c.startswith(('https://','http://'))]
        detail=details.get(row[8],{})
        urls.extend(v for v in detail.values() if isinstance(v,str) and v.startswith(('https://','http://')))
        result.append(dict(id=int(row[0]),name=row[8],urls=urls))
    return result


def evaluate(proposal,races,source_check=None):
    data=proposal['data'];matches=[]
    for race in races:
        reasons=[]
        if plain(data['name'])==plain(race['name']):reasons.append('Совпадает нормализованное название')
        if any(canonical_url(u)==canonical_url(data['source']) for u in race['urls']):reasons.append('Совпадает ссылка источника')
        if reasons:matches.append(dict(id=race['id'],name=race['name'],reasons=reasons))
    return dict(request_id=proposal['request_id'],digest=proposal['digest'],matches=matches,
                source=(source_check or check_source)(data['source']),
                disposition='possible_duplicate' if matches else 'editor_review',
                checked_at=datetime.now(timezone.utc).isoformat())


def api(path):
    return json.loads(subprocess.check_output(['gh','api','--paginate','--slurp',path],text=True,encoding='utf-8',timeout=60))


def flatten(pages):return [v for page in pages for v in page] if pages and isinstance(pages[0],list) else pages


def catalogue_digest(races):
    return hashlib.sha256(json.dumps(races,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def comment_body(result):
    step=('Следующий шаг: ссылка ведёт на площадку, которую сборщик читает сам. Старт добавится автоматически '
          'при ближайшей проверке источников, если карточка на площадке полная и совпадают название и город; '
          'иначе заявка перейдёт в ручной разбор. Данные сайта пока не изменены.'
          if result.get('automatic') else
          'Следующий шаг: ручной разбор — проверить первоисточник и подготовить редакторский PR. '
          'Заявка видна в ежедневной сводке, пока её не разберут. Данные сайта не изменены.')
    lines=[RESULT,'','**Автоматическая первичная проверка — без ИИ.**',
           f"Проверено: {result['checked_at']}",'',step]
    if result['matches']:
        lines+=['','**Возможный дубль:**']+[f"- Старт №{r['id']}: "+', '.join(r['reasons']) for r in result['matches']]
    else:lines+=['','Точных совпадений названия или ссылки в каталоге не найдено. Это не гарантия отсутствия дубля.']
    source=result['source'];lines+=['',f"Источник: **{source['status']}**. {source['reason']}.",
        '', 'Для добавления нужны подтверждение сезона/даты, организатор, локация и проверка программы. Неопубликованные сведения остаются неизвестными.',
        '', '<!-- proposal-result:'+json.dumps(result,separators=(',',':'),ensure_ascii=False)+' -->']
    return '\n'.join(lines)


def saved_result(comments):
    for row in reversed(comments):
        if row.get('user',{}).get('login')!='github-actions[bot]':continue
        match=re.search(r'<!-- proposal-result:(.+) -->',row.get('body',''))
        if match:
            try:return json.loads(match[1]),row['id']
            except (ValueError,KeyError):continue
    return None,None


def prepare(repo,number=0):
    issues=flatten(api(f'repos/{repo}/issues?state=open&per_page=100')) if not number else [api(f'repos/{repo}/issues/{number}')[0]]
    races=catalogue();snapshot=catalogue_digest(races);plans=[]
    for issue in issues:
        try:proposal=parse_proposal(issue,repo.split('/')[0])
        except (ValueError,TypeError):continue  # No network/automated assertions on a forged or edited payload.
        if not proposal or issue.get('state')!='open':continue
        comments=flatten(api(f'repos/{repo}/issues/{issue["number"]}/comments?per_page=100'))
        old,comment_id=saved_result(comments)
        if old and old.get('digest')==proposal['digest'] and old.get('catalogue_digest')==snapshot:
            try:
                age=datetime.now(timezone.utc)-datetime.fromisoformat(old['checked_at'])
                if age<timedelta(hours=2 if old.get('source',{}).get('status')=='unavailable' else 24):continue
            except (ValueError,KeyError,TypeError):pass
        result=evaluate(proposal,races)
        result['catalogue_digest']=snapshot
        from pilot.proposal_queue import platform
        result['automatic']=bool(platform(proposal['data']['source']))
        plans.append(dict(issue=issue['number'],body=comment_body(result),result=result,comment_id=comment_id))
        if len(plans)>=10:break
    return plans


def publish(repo,plans):
    for plan in plans:
        issue=api(f'repos/{repo}/issues/{plan["issue"]}')[0]
        proposal=parse_proposal(issue,repo.split('/')[0])
        if issue.get('state')!='open' or not proposal or proposal['digest']!=plan['result']['digest']:continue
        comments=flatten(api(f'repos/{repo}/issues/{plan["issue"]}/comments?per_page=100'))
        old,comment_id=saved_result(comments)
        if old==plan['result']:continue
        if old and old.get('checked_at','')>plan['result']['checked_at']:continue
        path=f'repos/{repo}/issues/comments/{comment_id}' if comment_id else f'repos/{repo}/issues/{plan["issue"]}/comments'
        subprocess.run(['gh','api','--method','PATCH' if comment_id else 'POST',path,'--input','-'],
            input=json.dumps(dict(body=plan['body']),ensure_ascii=False),text=True,encoding='utf-8',capture_output=True,check=True,timeout=60)
        # Метка показывает, кто дальше: сборщик или ручной разбор (решение владельца 16.12.2026).
        from pilot.proposal_queue import AUTOMATIC_LABEL,MANUAL_LABEL
        label=AUTOMATIC_LABEL if plan['result'].get('automatic') else MANUAL_LABEL
        subprocess.run(['gh','api','--method','POST',f'repos/{repo}/issues/{plan["issue"]}/labels','--input','-'],
            input=json.dumps(dict(labels=[label]),ensure_ascii=False),text=True,encoding='utf-8',capture_output=True,check=False,timeout=60)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','publish']);parser.add_argument('--issue',type=int,default=0)
    args=parser.parse_args();repo=os.environ['GITHUB_REPOSITORY'];path=Path('.pilot/proposal-inbox.json')
    if args.mode=='prepare':
        plans=prepare(repo,args.issue);path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(plans,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(f'Подготовлено первичных проверок: {len(plans)}. Каталог не изменён.')
    else:publish(repo,json.loads(path.read_text(encoding='utf-8')))


if __name__=='__main__':main()
