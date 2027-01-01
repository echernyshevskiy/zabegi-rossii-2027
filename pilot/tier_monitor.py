"""Every-run tier-A reads and durable 48-hour failures, separate from owner questions."""
from collections import defaultdict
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


def disabled_ticket_ids(fields):
    by_slot = defaultdict(list)
    for f in fields:
        if (f['field'] != 'course_inventory' or f.get('decision') == 'review'
                or f.get('suspicious') or not isinstance(f.get('observed'), list)):
            continue
        for row in f['observed']:
            sid = row.get('catalog_id')
            if type(sid) is not int or row.get('mapping_changed') or row.get('exclude_from_catalogue'):
                continue
            codes = {variant['code'] for variant in row.get('variants', [])} or {row['code']}
            flags = row.get('registration_disabled', {})
            by_slot[sid].extend(flags.get(code) is True for code in codes)
    return {sid for sid, disabled in by_slot.items() if all(disabled)}


def update(report,baselines,previous=None,*,now=None,commerce=None):
    from pilot.field_freshness import timestamp
    from pilot.check_sources import configured_sources
    from pilot.autopilot import source_rank
    from pilot.check_sources import SOURCE_REGISTRY
    from pilot.race_additions import profiles
    now=now or datetime.now(timezone.utc);state=deepcopy(previous or dict(version=1,sources={},races={}))
    if state.get('version')!=1 or not isinstance(state.get('sources'),dict) or not isinstance(state.get('races'),dict):raise ValueError('Invalid tier source journal')
    from pilot.check_sources import MOSCOW
    today=now.astimezone(MOSCOW).date().isoformat()
    tiers=tier_ids(baselines)-set(report.get('archived_race_ids', ()))
    definitions={s.key:s for s in configured_sources(baselines)};alerts=[]
    valid_prices={};valid_status={};unpublished_prices=set()
    disabled_prices=defaultdict(set);disappeared_prices=defaultdict(set);source_failures=defaultdict(set)
    for result in report.get('sources',[]) if report.get('input')=='live' else []:
        name=result.get('race');source=definitions.get(result.get('source'))
        if name not in baselines or baselines[name]['id'] not in tiers or not source or source.race!=name:continue
        checks={'price_rub','registration'}&set(source.checks)
        if not checks:continue
        if source_rank(source.key,source.url,SOURCE_REGISTRY) not in (1,2):continue
        identity=source.key+'|'+source.url;entry=state['sources'].setdefault(identity,dict(race=name,race_id=baselines[name]['id'],url=source.url))
        checked=timestamp(result['checked_at'])
        if not timedelta()<=now-checked<=timedelta(hours=24):continue
        source_error = result.get('error') or result.get('primary_error') or result.get('evening_error')
        if result.get('url')!=source.url:
            source_error = 'Адрес ответа не совпадает с настроенным источником'
        if result.get('reused'):
            source_error = source_error or 'Использован ответ предыдущего прогона'
        if result.get('status')=='error':
            source_error = source_error or 'Не удалось прочитать источник'
        if source_error:
            source_failures[name].update(checks)
            fields=[]
        else:
            from pilot.course_identity import bind_result
            fields=bind_result(result,baselines[name]).get('fields',[])
        supported=[f for f in fields if f['field'] in ('price_rub','registration')]
        usable=[f for f in supported if f.get('decision')!='review' and not any(
            f.get(key) for key in ('suspicious','identity_error','not_published'))]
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
        if not source_error and active_prices:
            entry['price_history'] = {**price_history, **{str(sid): until for sid, until in active_prices.items()}}
            prices=valid_prices.setdefault(name,{})
            for sid in active_prices:
                prices[sid]=max(prices.get(sid,checked),checked)
        statuses={f['observed'] for f in usable if f['field']=='registration'
                  and f.get('observed') in ('open','closed','soldout','planned')}
        if len(statuses)==1:
            valid_status[name]=max(valid_status.get(name,checked),checked)
        if 'price_rub' in checks and not source_error:
            disabled=disabled_ticket_ids(fields)-active_prices.keys()
            disabled_prices[name].update(disabled)
            disappeared_prices[name].update(missing_prices)
            price_fields=[f for f in supported if f['field']=='price_rub']
            if not (disabled or missing_prices) and price_fields and all(f.get('not_published') for f in price_fields):
                unpublished_prices.add(name)
        # Diagnostics and observations have separate lifetimes: a missing price keeps
        # its alert running even if the same response confirmed registration.
        unread_fields=not usable and any(not f.get('not_published') for f in supported)
        entry['url']=result.get('companion_url',source.url) if result.get('error_phase')=='companion' else source.url
        entry['last_attempt']=now.isoformat()
        if source_error or missing_prices or unread_fields:
            entry.setdefault('failure_since',checked.isoformat())
            missing_note = 'Пропали ранее прочитанные цены дистанций ' + ', '.join(map(str, sorted(missing_prices))) if missing_prices else None
            entry['error']=str(source_error or missing_note or 'Не прочитаны поддерживаемые поля')[:240]
        else:
            entry['last_success']=checked.isoformat();entry.pop('failure_since',None);entry.pop('error',None)
    from pilot import foreign_commerce
    page_profiles = profiles()
    if commerce is None:
        commerce = foreign_commerce.observations(report, baselines, page_profiles, now)
    for name, race in baselines.items():
        if race['id'] in tiers:
            state['races'].setdefault(str(race['id']), dict(name=name))
    commerce_sources = foreign_commerce.apply_tier(
        commerce, state, tiers, now, valid_prices, valid_status, source_failures)
    for name,race in baselines.items():
        if race['id'] not in tiers:continue
        entry=state['races'][str(race['id'])]
        adult={s['id'] for s in race['slots'] if s.get('audience')!='kids'}
        if adult and adult<=valid_prices.get(name,{}).keys():entry['prices_checked_at']=min(valid_prices[name][sid] for sid in adult).isoformat()
        if name in valid_status:entry['registration_checked_at']=valid_status[name].isoformat()
    active={s.key+'|'+s.url for s in definitions.values() if s.race in baselines and baselines[s.race]['id'] in tiers}
    active.update(commerce_sources)
    for identity,entry in state['sources'].items():
        if identity in active and entry.get('failure_since') and now-timestamp(entry['failure_since'])>timedelta(hours=48):alerts.append(dict(entry,hours=int((now-timestamp(entry['failure_since'])).total_seconds()/3600)))
    alerts=list({(a['race_id'],a['url']):a for a in sorted(alerts,key=lambda a:a['hours'])}.values())
    fresh=sum(all(e.get(k) and timedelta()<=now-timestamp(e[k])<=timedelta(days=3) for k in ('prices_checked_at','registration_checked_at')) for rid,e in state['races'].items() if int(rid) in tiers)
    gaps=[]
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
        missing_price_ids=set(adult)-valid_prices.get(name,{}).keys()
        profile = page_profiles.get(profile_key, {})
        gap=dict(race_id=race['id'],race=name,missing=missing,adult_ids=adult,
                 page_profile=page_profile,
                 prices_unpublished=name in unpublished_prices and name not in valid_prices,
                 price_reader=any('price_rub' in s.checks for s in readers) or bool(foreign_commerce.configured(profile, 'prices')),
                 registration_reader=any('registration' in s.checks for s in readers) or bool(foreign_commerce.configured(profile, 'registration')),
                 missing_price_ids=sorted(missing_price_ids))
        if 'prices_checked_at' in missing:
            for key, ids in [('disabled_ticket_ids',disabled_prices[name]),
                             ('disappeared_price_ids',disappeared_prices[name])]:
                if uncovered := ids & missing_price_ids:
                    gap[key]=sorted(uncovered)
        errors=[field for field, stamp in [('price_rub','prices_checked_at'),('registration','registration_checked_at')]
                if field in source_failures[name] and stamp in missing]
        if errors:gap['source_error_fields']=errors
        gaps.append(gap)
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
                for key, prefix in [('disabled_ticket_ids','Отключены привязанные билеты для ID '),
                                    ('disappeared_price_ids','Пропали ранее прочитанные цены ID ')]:
                    if gap.get(key):reasons.append(prefix+', '.join(map(str,gap[key])))
                other_ids=set(gap['missing_price_ids'])-set(gap.get('disabled_ticket_ids',[]))-set(gap.get('disappeared_price_ids',[]))
                if not (gap.get('prices_unpublished') or gap.get('page_profile')) and gap['price_reader'] and other_ids:
                    reasons.append('Не подтверждены цены ID '+', '.join(map(str,sorted(other_ids))))
            if gap.get('source_error_fields'):
                error_fields=', '.join('цен' if k=='price_rub' else 'регистрации' for k in gap['source_error_fields'])
                reasons.append('Ошибка при чтении источника '+error_fields)
            if not reasons:reasons.append('Нет свежего однозначного подтверждения источника')
            lines.append('| '+table_cell(gap['race'])+' | '+fields+' | '+table_cell('; '.join(reasons))+' |')
    return '\n'.join(lines)+'\n'
