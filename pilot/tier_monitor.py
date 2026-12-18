"""Every-run tier-A reads and durable 48-hour failures, separate from owner questions."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import csv,json
from pathlib import Path

TEAM_PRIORITY=Path('.pilot/team-priority.json')


def team_marked_ids(data):
    """Старты с отметками команды по публичным счётчикам: хотят, купили слот, точка поддержки."""
    if not isinstance(data,dict) or data.get('ok') is not True or not isinstance(data.get('races'),dict):
        raise ValueError('Team marks schema changed')
    ids=set()
    for rid,marks in data['races'].items():
        if not str(rid).isdigit() or not isinstance(marks,dict):continue
        counts=[(marks.get(k) or {}).get('count',0) for k in ('want','run')]
        if any(type(c) is int and c>0 for c in counts):ids.add(int(rid))
    for point in data.get('supportPoints') or []:
        if isinstance(point,dict) and str(point.get('raceId','')).isdigit():ids.add(int(point['raceId']))
    return ids


def fetch_team_priority(fetch=None,path=TEAM_PRIORITY):
    """Один анонимный запрос к публичному чтению отметок; ники и ключи не запрашиваются.
    Сбой не останавливает сверку: приоритет команды на этот прогон просто не добавляется."""
    try:
        endpoint=json.loads(Path('work/team_config.json').read_text(encoding='utf-8'))['endpoint']
        if fetch is None:
            from urllib.request import Request,urlopen
            request=Request(endpoint+'?read=pilot',headers={'User-Agent':'zabegi-source-pilot'})
            for attempt in (1,2):  # Google иногда обрывает первое TLS-соединение
                try:
                    with urlopen(request,timeout=40) as response:data=json.loads(response.read(2_000_000))
                    break
                except OSError:
                    if attempt==2:raise
        else:data=fetch(endpoint)
        ids=sorted(team_marked_ids(data))
    except Exception as error:
        path.unlink(missing_ok=True)
        return dict(ok=False,error=str(error)[:200])
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(race_ids=ids),ensure_ascii=False)+'\n',encoding='utf-8')
    return dict(ok=True,count=len(ids))


def team_ids(baselines,path=TEAM_PRIORITY):
    """Отмеченные командой старты из файла текущего прогона и точки поддержки из карточек."""
    known={r['id'] for r in baselines.values()}
    try:ids={int(x) for x in json.loads(path.read_text(encoding='utf-8')).get('race_ids',[]) if type(x) is int}
    except (OSError,ValueError,AttributeError):ids=set()
    ids|={r['id'] for r in baselines.values() if any(s.get('supportPoint') is True for s in r.get('slots',[]))}
    return ids&known


def tier_ids(baselines):
    from pilot.owner_automation import priority_rows
    details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'))
    rows=[dict(id=r['id'],name=name,organizer=details.get(name,{}).get('organizer','')) for name,r in baselines.items()]
    organizers={int(r[0]):r[10] for r in csv.reader(Path('work/races.txt').read_text(encoding='utf-8-sig').splitlines(),delimiter='|') if r and not r[0].startswith('#')}
    for row in rows:row['organizer']=details.get(row['name'],{}).get('organizer',organizers.get(row['id'],''))
    priorities=json.loads(Path('pilot/organizer_priorities.json').read_text(encoding='utf-8'))
    organizers={r['id'] for group in priority_rows(rows,priorities,strict=False) if group['tier'] for r in group['races']}
    # Старты, которые команда отметила (хочу, купил слот, точка поддержки), входят в уровень А:
    # их проверяют первыми, следят за свежестью цены и регистрации и за сбоями дольше 48 часов.
    return organizers|team_ids(baselines)

def prioritize(sources,baselines):
    tiers=tier_ids(baselines)
    return sorted(sources,key=lambda s:(not (s.race in baselines and baselines[s.race]['id'] in tiers),not bool({'price_rub','registration'}&set(s.checks))))

def update(report,baselines,previous=None,*,now=None):
    from pilot.field_freshness import timestamp
    from pilot.check_sources import configured_sources
    from pilot.autopilot import source_rank
    from pilot.check_sources import SOURCE_REGISTRY
    from pilot.race_additions import profiles
    now=now or datetime.now(timezone.utc);state=deepcopy(previous or dict(version=1,sources={},races={}))
    if state.get('version')!=1 or not isinstance(state.get('sources'),dict) or not isinstance(state.get('races'),dict):raise ValueError('Invalid tier source journal')
    from pilot.check_sources import MOSCOW
    today=now.astimezone(MOSCOW).date().isoformat()
    tiers=tier_ids(baselines);definitions={s.key:s for s in configured_sources(baselines)};alerts=[]
    valid_prices={};valid_status={};pending_runc_prices=set();attempted=set(report.get('attempted_sources',[]))
    for result in report.get('sources',[]) if report.get('input')=='live' else []:
        name=result.get('race');source=definitions.get(result.get('source'))
        if name in baselines:
            from pilot.course_identity import bind_result
            result=bind_result(result,baselines[name])
        if name not in baselines or baselines[name]['id'] not in tiers or not source or not {'price_rub','registration'}&set(source.checks):continue
        if source_rank(source.key,source.url,SOURCE_REGISTRY) not in (1,2):continue
        identity=source.key+'|'+source.url;entry=state['sources'].setdefault(identity,dict(race=name,race_id=baselines[name]['id'],url=source.url))
        fresh=not result.get('reused') and not result.get('evening_error')
        checked=timestamp(result['checked_at'])
        if checked>now or now-checked>timedelta(hours=24):continue
        failed=bool(result.get('error') or result.get('primary_error') or result.get('evening_error'))
        supported=[f for f in result.get('fields',[]) if f['field'] in ('price_rub','registration')]
        usable=[f for f in supported if f.get('decision')!='review' and not f.get('suspicious')]
        # An explicit 'not published' outcome is not a network/parser outage.
        failed=failed or bool(supported and not usable and not all(f.get('not_published') for f in supported))
        active_prices = {
            f['slot_id']: f.get('valid_through') for f in usable
            if f['field']=='price_rub' and type(f.get('slot_id')) is int
            and type(f.get('observed')) is int and f['observed'] >= 0
            and (not f.get('valid_from') or f['valid_from'] <= today)
            and (not f.get('valid_through') or f['valid_through'] >= today)
        }
        price_history = entry.get('price_history', {})
        missing_prices = {
            s['id'] for s in baselines[name]['slots']
            if 'price_rub' in source.checks and (
                str(s['id']) in price_history
                and (not price_history[str(s['id'])] or price_history[str(s['id'])] >= today)
                or s.get('priceSource') == source.url and type(s.get('price')) is int
                and (not s.get('priceUntil') or s['priceUntil'] >= today)
            )
        } - active_prices.keys()
        if not fresh or missing_prices:failed=True
        if fresh and active_prices:
            entry['price_history'] = {**price_history, **{str(sid): until for sid, until in active_prices.items()}}
        entry['url']=result.get('companion_url',source.url) if result.get('error_phase')=='companion' else source.url
        entry['last_attempt']=now.isoformat()
        if failed:
            entry.setdefault('failure_since',checked.isoformat())
            missing_note = 'Пропали ранее прочитанные цены дистанций ' + ', '.join(map(str, sorted(missing_prices))) if missing_prices else None
            entry['error']=str(result.get('error') or result.get('primary_error') or missing_note or 'Не прочитаны поддерживаемые поля')[:240]
        else:
            entry['last_success']=checked.isoformat();entry.pop('failure_since',None);entry.pop('error',None)
            price_fields = [f for f in supported if f['field'] == 'price_rub']
            if source.key.startswith('runningcommunity-page-') and price_fields and all(
                f.get('not_published') for f in price_fields
            ):
                pending_runc_prices.add(name)
            for f in usable:
                if f['field']=='registration' and f['observed'] in ('open','closed','soldout','planned'):
                    valid_status[name]=max(valid_status.get(name,checked),checked)
                if f['field']=='price_rub' and type(f.get('observed')) is int and f['observed']>=0:
                    if f.get('valid_from') and f['valid_from']>today or f.get('valid_through') and f['valid_through']<today:continue
                    slots=[s for s in baselines[name]['slots'] if type(f.get('slot_id')) is int and s['id']==f['slot_id']]
                    if len(slots)==1:
                        prices=valid_prices.setdefault(name,{})
                        prices[slots[0]['id']]=max(prices.get(slots[0]['id'],checked),checked)
    for name,race in baselines.items():
        if race['id'] not in tiers:continue
        entry=state['races'].setdefault(str(race['id']),dict(name=name))
        adult={s['id'] for s in race['slots'] if s.get('audience')!='kids'}
        if adult and adult<=valid_prices.get(name,{}).keys():entry['prices_checked_at']=min(valid_prices[name][sid] for sid in adult).isoformat()
        if name in valid_status:entry['registration_checked_at']=valid_status[name].isoformat()
    active={s.key+'|'+s.url for s in definitions.values() if s.race in baselines and baselines[s.race]['id'] in tiers}
    for identity,entry in state['sources'].items():
        if identity in active and entry.get('failure_since') and now-timestamp(entry['failure_since'])>timedelta(hours=48):alerts.append(dict(entry,hours=int((now-timestamp(entry['failure_since'])).total_seconds()/3600)))
    alerts=list({(a['race_id'],a['url']):a for a in sorted(alerts,key=lambda a:a['hours'])}.values())
    fresh=sum(all(e.get(k) and timedelta()<=now-timestamp(e[k])<=timedelta(days=3) for k in ('prices_checked_at','registration_checked_at')) for rid,e in state['races'].items() if int(rid) in tiers)
    gaps=[]
    page_profiles = profiles()
    for name,race in baselines.items():
        if race['id'] not in tiers:continue
        entry=state['races'][str(race['id'])]
        missing=[k for k in ('prices_checked_at','registration_checked_at') if not entry.get(k) or not timedelta()<=now-timestamp(entry[k])<=timedelta(days=3)]
        if not missing:continue
        readers=[s for s in definitions.values() if s.race==name]
        profile_key = str(race['id'])
        page_profile = (page_profiles.get(profile_key, {}).get('provider') == 'reviewed_pages'
                        and any(s.key == 'announcement-' + profile_key for s in readers))
        adult=sorted(s['id'] for s in race['slots'] if s.get('audience')!='kids')
        gaps.append(dict(race_id=race['id'],race=name,missing=missing,adult_ids=adult,
                         page_profile=page_profile,
                         prices_unpublished=name in pending_runc_prices and name not in valid_prices,
                         price_reader=any('price_rub' in s.checks for s in readers),
                         registration_reader=any('registration' in s.checks for s in readers),
                         missing_price_ids=sorted(set(adult)-set(valid_prices.get(name,{})))))
    state.update(checked_at=now.isoformat(),alerts=alerts,total_tier_a=len(tiers),fresh_prices_and_registration=fresh,
                 fresh_share=round(100*fresh/len(tiers),1) if tiers else None,gaps=sorted(gaps,key=lambda g:g['race_id']))
    report['tier_a']=dict(total=len(tiers),fresh=fresh,percent=state['fresh_share'],alerts=alerts)
    return state

def render(state):
    from pilot.review_queue import table_cell
    lines=['# Цены и регистрация крупных организаторов','',f"Оба поля проверены не старше 3 суток: {state['fresh_prices_and_registration']}/{state['total_tier_a']} ({state['fresh_share']}%). Цель — 95%. Частичная проверка дистанций не считается полной.",'','Сбои больше 48 часов — исполнителю, без вопроса владельцу.','']
    for a in state['alerts']:lines.append(f"- {table_cell(a['race'])}: {a['hours']} ч · [источник]({a['url']}) · {table_cell(a['error'])}")
    if state.get('gaps'):
        lines += ['', '## Что мешает цели 95%', '', '| Старт | Неподтверждённые поля | Причина / непокрытые ID дистанций |', '|---|---|---|']
        for gap in state['gaps']:
            fields=', '.join('цены' if k=='prices_checked_at' else 'регистрация' for k in gap['missing'])
            reasons=[]
            if not gap['adult_ids']:reasons.append('Нет точного состава взрослых дистанций')
            if gap.get('page_profile'):
                reasons.append('Сверяется по профилю')
            else:
                if not gap['price_reader']:reasons.append('Нет читателя цен')
                if not gap['registration_reader']:reasons.append('Нет читателя регистрации')
                if 'prices_checked_at' in gap['missing']:
                    if gap.get('prices_unpublished'):
                        reasons.append('Цены ещё не опубликованы')
                    elif gap['price_reader'] and gap['missing_price_ids']:
                        reasons.append('Не подтверждены цены ID '+', '.join(map(str,gap['missing_price_ids'])))
            if not reasons:reasons.append('Нет свежего однозначного подтверждения источника')
            lines.append('| '+table_cell(gap['race'])+' | '+fields+' | '+table_cell('; '.join(reasons))+' |')
    return '\n'.join(lines)+'\n'
