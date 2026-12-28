"""Exact editorial additions from trusted profiles, never inferred from a participant form."""
from datetime import datetime,timezone
import hashlib,json,re,subprocess
from pathlib import Path
from urllib.request import Request,urlopen
from bs4 import BeautifulSoup

PROFILES=Path(__file__).with_name('race_additions.json')
# Профили со сверкой по фрагментам официальных страниц: зарубежные и российские без разборщика.
PAGE_PROVIDERS=('reviewed_abroad','reviewed_pages')


def profiles():
    data=json.loads(PROFILES.read_text(encoding='utf-8'))
    if data.get('version')!=1:raise ValueError('Unknown editorial additions version')
    return data['races']


def reserved_race_ids(catalogue_ids, *, known=None):
    """Numbers held by trusted page-checked profiles until the start enters the catalogue."""
    if known is None:
        known = profiles()
    reserved = {int(profile['row'].split('|', 1)[0])
                for profile in known.values() if profile.get('provider') in PAGE_PROVIDERS}
    return reserved.difference(catalogue_ids)


def next_race_id(catalogue_ids, *, known=None):
    ids = set(catalogue_ids)
    return max(ids | reserved_race_ids(ids, known=known), default=0) + 1


def read(ref,path):
    return subprocess.check_output(['git','show',f'{ref}:{path}']).decode('utf-8-sig')


def verify_structure(base,head,before,after):
    if set(before)-set(after):raise ValueError('Удаление старта запрещено обычной проверкой')
    added=sorted(set(after)-set(before));known=profiles();result=[]
    reserved = reserved_race_ids(before, known=known)
    expected = max(set(before) | reserved, default=0) + 1
    base_details=json.loads(read(base,'work/race_details.json'));details=json.loads(read(head,'work/race_details.json'))
    registry=json.loads(read(head,'work/distance_ids.json'))
    maps=json.loads(read(head,'work/map_locations.json'))
    rows={int(line.split('|')[0]):line for line in read(head,'work/races.txt').splitlines() if line and not line.startswith('#')}
    for rid in added:
        profile=known.get(str(rid))
        if details.get(after[rid]['name'],{}).get('newRaceSource'):
            new=dict(row=rows[rid],detail=details[after[rid]['name']],distance_ids=registry.get('races',{}).get(str(rid)))
            if rid!=expected or after[rid]['name'] in base_details or str(rid) in maps:raise ValueError('Неверный ID или привязка нового старта')
            from pilot.new_races import ensure_new
            earlier='\n'.join(a['profile']['card']['row'] for a in result if a['profile'].get('provider')=='autopilot')
            ensure_new(new,read(base,'work/races.txt')+'\n'+earlier,{**details,**base_details})
            result.append(dict(race_id=rid,slot_id=None,field='race_addition',old=None,new=after[rid],profile=dict(provider='autopilot',url=new['detail']['newRaceSource']['route']['url'],card=new)))
            expected += 1
            continue
        fills_reservation = profile and profile.get('provider') in PAGE_PROVIDERS and rid in reserved
        if not profile or (not fills_reservation and rid != expected):
            raise ValueError('Нет точного проверенного профиля нового старта в доверенном коде')
        name=after[rid]['name']
        if (rows[rid]!=profile['row'] or name in base_details or details.get(name)!=profile['detail']
                or registry.get('races',{}).get(str(rid))!=profile.get('distance_ids',[]) or str(rid) in maps):
            raise ValueError('Новый старт не совпадает с проверенной карточкой анонса')
        # The first supported format is deliberately narrow: no unverified courses, prices or map point.
        if profile.get('provider')=='ironstar_primary':
            if (profile['detail'].get('state')!='unknown' or profile.get('distance_ids')!=[1]
                    or profile['detail'].get('slots')!=[dict(id=1,km=5,name='5 км',legacyKeys=[[5,'5 км']])]):
                raise ValueError('Профиль первоисточника допускает только подтверждённые 5 км без цены, часов и регистрации')
        elif profile.get('provider')=='reviewed_platform':
            if not profile.get('review_sha256') or not profile.get('reviewed_courses'):
                raise ValueError('Нет проверенного состава первоисточника')
        elif profile.get('provider')=='reviewed_html':
            if not profile.get('review_sha256') or profile.get('html_kind') not in ('volgograd_calendar','otime'):
                raise ValueError('Нет проверенной схемы HTML-первоисточника')
        elif profile.get('provider') in PAGE_PROVIDERS:
            from pilot.abroad_additions import check_profile
            check_profile(profile)
        elif after[rid]['slots'] or profile['detail'].get('state')!='planned':
            raise ValueError('Поддерживается только анонс без дистанций и открытой регистрации')
        result.append(dict(race_id=rid,slot_id=None,field='race_addition',old=None,new=after[rid],profile=profile))
        if not fills_reservation:
            expected += 1
    previous_max = max(before, default=0)
    if added and any(rid not in after and rid not in reserved for rid in range(previous_max + 1, added[-1])):
        raise ValueError('Пропуск номера без зарубежного профиля')
    return result


def reviewed_updates(base,head,before,after,*,now=None):
    """Изменения уже добавленных зарубежных стартов: только точь-в-точь по профилю из main.

    Российский старт с профилем reviewed_pages редактор правит так же (два PR, данные точь-в-точь
    по профилю); другие правки такого старта идут обычными российскими проверками (18.12.2026).

    Робот не читает иностранные страницы, поэтому зарубежную карточку (дистанции, цены,
    время, регистрацию) меняют в два PR: сначала профиль reviewed_abroad с новой карточкой
    и фрагментами страниц, потом данные. Данные должны совпасть с профилем полностью; тогда
    проверки PR не ищут российских источников, а заново читают страницы профиля (confirm).
    Одно исключение с одним PR — цена по опубликованному расписанию (price_steps профиля в main):
    в карточке меняются только цена и её срок у дистанций, чья ступень уже действует.
    Постоянные номера дистанций, их name и legacyKeys не меняются и не удаляются.
    """
    from pilot.abroad_additions import check_profile
    known=profiles()
    def state(ref):
        rows={int(line.split('|')[0]):line for line in read(ref,'work/races.txt').splitlines() if line and not line.startswith('#')}
        return rows,json.loads(read(ref,'work/race_details.json')),json.loads(read(ref,'work/distance_ids.json')).get('races',{})
    (old_rows,old_details,old_ids),(rows,details,ids)=state(base),state(head)
    result=[]
    for rid in sorted(set(before)&set(after)):
        name=after[rid]['name'];old_name=before[rid]['name']
        old=(old_rows[rid],old_details.get(old_name),old_ids.get(str(rid)))
        new=(rows[rid],details.get(name),ids.get(str(rid)))
        if old==new:
            continue
        profile=known.get(str(rid))
        domestic=not (old_rows[rid].split('|')[3].startswith('W-') or rows[rid].split('|')[3].startswith('W-'))
        if domestic:
            # Российский старт с профилем reviewed_pages: правка редактора точь-в-точь по обновлённому
            # профилю (название — тоже по профилю) сверяется его страницами. Иначе — обычные проверки.
            if (not profile or profile.get('provider')!='reviewed_pages'
                    or new!=(profile['row'],profile['detail'],profile.get('distance_ids'))):
                continue
        elif not profile or profile.get('provider')!='reviewed_abroad':
            raise ValueError(f'{rid}: зарубежная карточка меняется только по сверенному профилю в main')
        check_profile(profile)
        if not domestic and new!=(profile['row'],profile['detail'],profile.get('distance_ids')):
            from pilot import price_steps
            steps=(price_steps.stepped_slots(old[1],new[1],profile,now)
                   if (name,old[0],old[2])==(old_name,new[0],new[2]) else None)
            if steps:
                result.append(dict(race_id=rid,slot_id=None,field='price_step',old=before[rid],new=after[rid],profile=profile,steps=steps))
                continue
        if (name!=old_name and not domestic or rows[rid]!=profile['row'] or details.get(name)!=profile['detail']
                or ids.get(str(rid))!=profile.get('distance_ids')):
            raise ValueError(f'{rid}: изменение зарубежной карточки не совпадает со сверенным профилем')
        kept={s['id']:s for s in [*profile['detail'].get('slots',[]),*profile['detail'].get('retiredSlots',[])]}
        for slot in [*(old[1] or {}).get('slots',[]),*(old[1] or {}).get('retiredSlots',[])]:
            same=kept.get(slot['id'])
            if not same or same.get('name')!=slot.get('name') or same.get('legacyKeys')!=slot.get('legacyKeys'):
                raise ValueError(f"{rid}/{slot['id']}: постоянный номер дистанции, её name и legacyKeys не меняются")
        if not set(old[2] or [])<=set(new[2] or []):
            raise ValueError(f'{rid}: номера дистанций из реестра не удаляются')
        result.append(dict(race_id=rid,slot_id=None,field='race_update',old=before[rid],new=after[rid],profile=profile))
    return result


def reviewed_update_names(base,head):
    """Названия зарубежных стартов, чьи изменения подтверждает профиль (для проверок цен и регистрации)."""
    from pilot.validate_draft_courses import catalogue
    def cat(ref):return catalogue(read(ref,'work/races.txt'),json.loads(read(ref,'work/race_details.json')))
    before,after=cat(base),cat(head)
    return {u['new']['name'] for u in reviewed_updates(base,head,before,{rid:r for rid,r in after.items() if rid in before})}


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
    if profile.get('provider')=='autopilot':
        from pilot.new_races import verify
        card=profile['card']
        if card['detail']['newRaceSource']['owner']:raise ValueError('Owner addition needs exact consent validation')
        return verify(card,addition['race_id'],**({'fetch':fetch} if fetch else {}))
    if addition.get('field')=='price_step':
        from pilot.abroad_additions import confirm_steps
        return dict(race_id=addition['race_id'],field='price_step',url=url,
                    checked_at=datetime.now(timezone.utc).isoformat(),pages=confirm_steps(profile,addition['steps'],fetch=fetch))
    if profile.get('provider') in PAGE_PROVIDERS:
        from pilot.abroad_additions import confirm as confirm_abroad
        return dict(race_id=addition['race_id'],field=addition.get('field','race_addition'),url=url,
                    checked_at=datetime.now(timezone.utc).isoformat(),pages=confirm_abroad(profile,fetch=fetch))
    if profile.get('provider')=='reviewed_html':
        from pilot.late_season_sources import confirm as confirm_html
        return dict(race_id=addition['race_id'],field='race_addition',url=url,
                    checked_at=datetime.now(timezone.utc).isoformat(),**confirm_html(profile,fetch=fetch))
    if profile.get('provider')=='reviewed_platform':
        from pilot.reviewed_additions import confirm as confirm_reviewed
        return dict(race_id=addition['race_id'],field='race_addition',url=url,
                    checked_at=datetime.now(timezone.utc).isoformat(),**confirm_reviewed(profile,fetch=fetch))
    if profile.get('provider')=='ironstar_primary':
        from pilot.discovery_primary import request,ironstar,fingerprint
        facts=ironstar((fetch or request)(url),profile['primary'])
        if fingerprint(facts)!=profile['facts_sha256']:
            raise ValueError('Основные факты первоисточника изменились; нужна повторная сверка')
        return dict(race_id=addition['race_id'],field='race_addition',url=url,
                    checked_at=datetime.now(timezone.utc).isoformat(),facts_sha256=profile['facts_sha256'],facts=facts)
    if not re.fullmatch(r'https://t\.me/s/ironstar_official/\d+',url):raise ValueError('Неизвестный первичный источник')
    if fetch is None:
        with urlopen(Request(url,headers={'User-Agent':'RunningCalendar/1.0'}),timeout=40) as response:
            html=response.read(2_000_001)
        if len(html)>2_000_000:raise ValueError('Слишком большой ответ источника')
    else:html=fetch(url)
    fragment=extract(html,profile)
    return dict(race_id=addition['race_id'],field='race_addition',url=url,checked_at=datetime.now(timezone.utc).isoformat(),
                text_sha256=profile['text_sha256'],fragment=fragment)


def parse_announcement(data,baseline,*,profile,now=None):
    from pilot.check_sources import SourceError,make_field
    if profile.get('provider')=='reviewed_html':
        from pilot.late_season_sources import observed,price_is_current
        from pilot.check_sources import unavailable_field
        facts,proof,registration=observed(data,profile)
        fields=[make_field('date_range',facts['dates'],baseline['dates'],'Явный анонс организатора / карточка сезона 2027')]
        if profile['html_kind']=='otime':
            fields.extend([make_field('distances_km',facts['distances_km'],baseline['distances'],'Проверенный состав беговых билетов'),
                           make_field('registration',registration['state'],baseline.get('state'),'Явные срок и кнопка регистрации O-time')])
            fields.append(make_field('price_rub',proof['prices'],baseline.get('prices'),'Выделенные действующие цены; зачёркнутые исключены') if price_is_current(proof)
                          else unavailable_field('price_rub','Истёк срок показанного тарифа; нужна проверка новой цены'))
        return fields
    if profile.get('provider')=='reviewed_platform':
        from pilot.reviewed_additions import observed
        facts,state=observed(data,profile)
        fields=[make_field('date_range',facts['dates'],baseline['dates'],'Проверенная карточка события'),
                make_field('distances_km',sorted({s['km'] for s in profile['detail']['slots']}),baseline['distances'],'Редакторская сверка состава и положения')]
        if profile['primary']['provider']=='russiarunning':
            fields.append(make_field('registration',state,baseline.get('state'),'Проверены сроки и доступность очных беговых билетов'))
        return fields
    if profile.get('provider')=='ironstar_primary':
        from pilot.discovery_primary import ironstar
        facts=ironstar(data,profile['primary'])
        return [make_field('date_range',facts['dates'],baseline['dates'],'Дата в карточке и разметке события'),
                make_field('distances_km',facts['distances_km'],baseline['distances'],'Явное поле дистанции на странице организатора')]
    try:
        if profile.get('provider') in PAGE_PROVIDERS:
            from pilot.abroad_additions import daily_proof,page_text
            fragment=daily_proof(page_text(data),profile)
        else:fragment=extract(data,profile)
    except ValueError as error:raise SourceError(str(error)) from error
    row=profile['row'].split('|')
    # A static announcement confirms its announced dates, not today's registration state.
    # У однодневного старта дата окончания пустая — как в каталоге, это та же дата.
    return [make_field('date_range',['2027-'+row[1],'2027-'+(row[2] or row[1])],baseline['dates'],fragment),
            *price_step_fields(data,baseline,profile=profile,url=profile['url'],now=now)]


def price_step_fields(data,baseline,*,profile,url,now=None):
    """Цены действующих ступеней расписания, фрагмент которых сейчас есть на странице url."""
    from pilot import price_steps
    from pilot.abroad_additions import page_text
    from pilot.check_sources import make_field
    current=[s for s in price_steps.active(profile,now).values() if s['url']==url]
    if not current:return []
    text=page_text(data)
    slots={s.get('id'):s for s in baseline.get('slots',[])}
    result=[]
    for step in current:
        slot=slots.get(step['slot_id'])
        fragment=price_steps.found(step,text)
        if slot is None or fragment is None:continue  # цена не меняется; находку даёт abroad_card
        field=make_field('price_rub',step['price'],slot.get('price'),fragment,f"{slot['km']:g} км")
        field.update(slot_id=slot['id'],slot_km=slot['km'],slot_code=f"course-{slot['id']}",tariff_verified=True,explicit=True)
        if 'until' in step:field['price_until']=step['until'][:10]
        result.append(field)
    return result


def definitions(baselines,*,now=None):
    from functools import partial
    from pilot import abroad_card, price_steps
    from pilot.check_sources import Source
    names={r['id']:n for n,r in baselines.items()}
    def checks(profile):
        provider=profile.get('provider')
        if provider=='reviewed_html':
            return ('date_range','distances_km','registration','price_rub') if profile['html_kind']=='otime' else ('date_range',)
        if provider=='reviewed_platform':return ('date_range','distances_km','registration')
        return ('date_range','distances_km') if provider=='ironstar_primary' else ('date_range',)
    def media_type(profile):
        # Карточка RussiaRunning по адресу /api/ приходит данными, а не страницей (22.12.2026, №300).
        if profile.get('provider')=='reviewed_platform' and profile['primary']['provider']=='russiarunning':return 'application/json'
        if profile.get('provider') in PAGE_PROVIDERS and profile['url'].startswith('https://reg.russiarunning.com/api/'):return 'application/json'
        return 'text/html'
    from pilot.abroad_additions import parse_lottery_watch
    known=[(rid,profile) for rid,profile in profiles().items() if applies(profile,rid,names)]
    def card(profile,url):
        return abroad_card.checker(profile,url,now) if profile.get('provider') in PAGE_PROVIDERS else None
    def other_pages(rid,profile):
        """Остальные страницы профиля (кроме первой): фрагменты карточки и ступени цен."""
        if profile.get('provider') not in PAGE_PROVIDERS:return
        urls=dict.fromkeys([*(p['url'] for p in profile['pages']),*price_steps.urls(profile)])
        urls.pop(profile['url'],None)
        for index,url in enumerate(urls,2):
            if check:=card(profile,url):
                yield Source(f'card-{rid}-{index}',names[int(rid)],url,media_type(dict(profile,url=url)),
                             partial(price_step_fields,profile=profile,url=url,now=now),(),card=check)
    return [*(Source('announcement-'+rid,names[int(rid)],profile['url'],
                     media_type(profile),
                     partial(parse_announcement,profile=profile,now=now),
                     checks(profile),card=card(profile,profile['url']))
              for rid,profile in known),
            *(source for rid,profile in known for source in other_pages(rid,profile)),
            # Лотерея следующего сезона: находка в «Анонсах организаторов», карточка не меняется.
            *(Source('lottery-'+rid,None,profile['lottery_watch']['url'],'text/html',
                     partial(parse_lottery_watch,race=names[int(rid)],watch=profile['lottery_watch']),('season_announcement',))
              for rid,profile in known if profile.get('provider') in PAGE_PROVIDERS and 'lottery_watch' in profile)]


def applies(profile,rid,names):
    """Профиль относится к старту каталога, только если совпадают и номер, и название.

    Если номер уже занят другим стартом, чужой профиль не должен его сверять.
    """
    return names.get(int(rid))==profile['row'].split('|')[8]


def prepare(state,rows,details,registry,*,now=None):
    """Prepare exact reviewed additions as artifacts; never write the catalogue."""
    from copy import deepcopy
    from datetime import timedelta
    from pilot.discovery_primary import fingerprint
    now=now or datetime.now(timezone.utc)
    names_by_id={int(line.split('|')[0]):line.split('|')[8] for line in rows.splitlines() if line and not line.startswith('#')}
    known = profiles()
    expected = next_race_id(names_by_id, known=known)
    output_details,output_registry=deepcopy(details),deepcopy(registry)
    additions=[];blocked=[]
    for rid,profile in sorted(known.items(),key=lambda pair:int(pair[0])):
        if int(rid) in names_by_id:
            if profile.get('provider')=='ironstar_primary' and names_by_id[int(rid)]!=profile['row'].split('|')[8]:
                blocked.append(dict(race_id=int(rid),reason='Постоянный номер уже занят другим стартом'));break
            continue
        if profile.get('provider') in PAGE_PROVIDERS:continue  # добавляют вручную отдельным PR данных
        if profile.get('provider') in ('reviewed_platform','reviewed_html') and not any(
                state.get('entries',{}).get(key,{}).get('latest',{}).get('url')==profile['url'] for key in state.get('active',[])):
            continue
        if int(rid)!=expected or profile.get('provider') not in ('ironstar_primary','reviewed_platform','reviewed_html'):
            blocked.append(dict(race_id=int(rid),reason='Номер или формат профиля требует редакторской сверки'));break
        candidates=[entry.get('last_success',{}) for key,entry in state.get('entries',{}).items()
                    if key in state.get('active',[]) and entry.get('latest',{}).get('status') in ('confirmed_core','cached')]
        matches=[proof for proof in candidates if proof.get('url')==profile['url']
                 and proof.get('facts_sha256')==profile['facts_sha256']
                 and fingerprint(proof.get('facts'))==profile['facts_sha256']
                 and now-timedelta(hours=6)<=datetime.fromisoformat(proof['checked_at'])<=now
                 and proof.get('candidate_signature')]
        if len(matches)!=1:
            blocked.append(dict(race_id=int(rid),reason='Нет единственного свежего подтверждения точного проверенного профиля'));break
        row=profile['row'].split('|');name=row[8]
        if name in output_details:raise ValueError('Имя нового старта уже используется')
        rows=rows.rstrip()+'\n'+profile['row']+'\n'
        output_details[name]=deepcopy(profile['detail'])
        output_registry['races'][rid]=deepcopy(profile['distance_ids'])
        additions.append(dict(race_id=int(rid),name=name,url=profile['url'],facts_sha256=profile['facts_sha256']))
        expected+=1
    return dict(additions=additions,blocked=blocked,rows=rows,details=output_details,registry=output_registry)


def main():
    import argparse
    parser=argparse.ArgumentParser(description='Prepare reviewed new-race files without publishing them')
    parser.add_argument('--primary',type=Path,default=Path('.pilot/discovery-primary.json'))
    parser.add_argument('--output',type=Path,default=Path('.pilot/new-races'))
    args=parser.parse_args();root=Path(__file__).resolve().parent.parent
    state=json.loads(args.primary.read_text(encoding='utf-8'))
    result=prepare(state,(root/'work/races.txt').read_text(encoding='utf-8-sig'),
                   json.loads((root/'work/race_details.json').read_text(encoding='utf-8-sig')),
                   json.loads((root/'work/distance_ids.json').read_text(encoding='utf-8-sig')))
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'plan.json').write_text(json.dumps({k:result[k] for k in ('additions','blocked')},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if result['additions']:
        (args.output/'races.txt').write_text(result['rows'],encoding='utf-8')
        for name,value in [('race_details.json',result['details']),('distance_ids.json',result['registry'])]:
            (args.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    else:
        for name in ('races.txt','race_details.json','distance_ids.json'):
            (args.output/name).unlink(missing_ok=True)
    print(f"Prepared new races: {len(result['additions'])}; catalogue unchanged")


if __name__=='__main__':main()
