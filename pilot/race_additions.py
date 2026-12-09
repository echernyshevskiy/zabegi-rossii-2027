"""Exact editorial additions from trusted profiles, never inferred from a participant form."""
from datetime import datetime,timezone
import hashlib,json,re,subprocess
from pathlib import Path
from urllib.request import Request,urlopen
from bs4 import BeautifulSoup

PROFILES=Path(__file__).with_name('race_additions.json')


def profiles():
    data=json.loads(PROFILES.read_text(encoding='utf-8'))
    if data.get('version')!=1:raise ValueError('Unknown editorial additions version')
    return data['races']


def read(ref,path):
    return subprocess.check_output(['git','show',f'{ref}:{path}']).decode('utf-8-sig')


def verify_structure(base,head,before,after):
    if set(before)-set(after):raise ValueError('Удаление старта запрещено обычной проверкой')
    added=sorted(set(after)-set(before));known=profiles();result=[]
    base_details=json.loads(read(base,'work/race_details.json'));details=json.loads(read(head,'work/race_details.json'))
    registry=json.loads(read(head,'work/distance_ids.json'))
    maps=json.loads(read(head,'work/map_locations.json'))
    rows={int(line.split('|')[0]):line for line in read(head,'work/races.txt').splitlines() if line and not line.startswith('#')}
    for offset,rid in enumerate(added,1):
        profile=known.get(str(rid))
        if not profile or rid!=max(before,default=0)+offset:raise ValueError('Нет точного проверенного профиля нового старта в доверенном коде')
        name=after[rid]['name']
        if (rows[rid]!=profile['row'] or name in base_details or details.get(name)!=profile['detail']
                or registry.get('races',{}).get(str(rid))!=[] or str(rid) in maps):
            raise ValueError('Новый старт не совпадает с проверенной карточкой анонса')
        # The first supported format is deliberately narrow: no unverified courses, prices or map point.
        if after[rid]['slots'] or profile['detail'].get('state')!='planned':raise ValueError('Поддерживается только анонс без дистанций и открытой регистрации')
        result.append(dict(race_id=rid,slot_id=None,field='race_addition',old=None,new=after[rid],profile=profile))
    return result


def extract(html,profile):
    post=BeautifulSoup(html,'html.parser').select_one('[data-post="'+profile['post']+'"] .tgme_widget_message_text')
    if post is None:raise ValueError('Официальный пост недоступен')
    text=' '.join(post.get_text(' ',strip=True).split())
    if hashlib.sha256(text.encode()).hexdigest()!=profile['text_sha256']:
        raise ValueError('Официальный анонс изменился; нужна повторная сверка редактором')
    if text.count(profile['event_marker'])!=1:raise ValueError('Неоднозначный блок анонса')
    block=text.split(profile['event_marker'],1)[1]
    if any(fragment not in block for fragment in profile['required_fragments']):
        raise ValueError('Нет подтверждения дат, места или ожидания регистрации')
    return ' … '.join(profile['required_fragments'])


def confirm(addition,fetch=None):
    profile=addition['profile'];url=profile['url']
    if not re.fullmatch(r'https://t\.me/s/ironstar_official/\d+',url):raise ValueError('Неизвестный первичный источник')
    if fetch is None:
        with urlopen(Request(url,headers={'User-Agent':'RunningCalendar/1.0'}),timeout=40) as response:
            html=response.read(2_000_001)
        if len(html)>2_000_000:raise ValueError('Слишком большой ответ источника')
    else:html=fetch(url)
    fragment=extract(html,profile)
    return dict(race_id=addition['race_id'],field='race_addition',url=url,checked_at=datetime.now(timezone.utc).isoformat(),
                text_sha256=profile['text_sha256'],fragment=fragment)


def parse_announcement(data,baseline,*,profile):
    from pilot.check_sources import SourceError,make_field
    try:fragment=extract(data,profile)
    except ValueError as error:raise SourceError(str(error)) from error
    row=profile['row'].split('|')
    # A static announcement confirms its announced dates, not today's registration state.
    return [make_field('date_range',['2027-'+row[1],'2027-'+row[2]],baseline['dates'],fragment)]


def definitions(baselines):
    from functools import partial
    from pilot.check_sources import Source
    names={r['id']:n for n,r in baselines.items()}
    return [Source('announcement-'+rid,names[int(rid)],profile['url'],'text/html',
                   partial(parse_announcement,profile=profile),('date_range',))
            for rid,profile in profiles().items() if int(rid) in names]
