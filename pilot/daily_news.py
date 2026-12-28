"""News layout over immutable, actually merged changes and permanent numbers."""
from collections import Counter
from datetime import date
import re

from pilot.review_queue import FIELD_NAMES,safe_link,table_cell


def text(value,limit=240):
    return table_cell(value).replace('@','@\u200b')[:limit]


def sharp(row):
    if row['field']!='price_rub':return False
    a,b=row['old'],row['new']
    return bool(row.get('sharp_price') or type(b) is int and b>=0 and (
        b==0 or type(a) is int and (a==0 and b>0 or a>0 and (b>2*a or b*2<a))))


def label(row):
    result=text(row['race'])
    if row.get('subject') and row['subject']!='event':result+=' · '+text(row['subject'])
    elif row.get('slot_id') is not None:result+=f" · дистанция №{row['slot_id']}"
    return result


def change_line(row):
    from pilot.daily_digest import value
    before,after=value(row['old']),value(row['new'])
    if row['field']=='price_rub':
        sign=row.get('currency','₽')  # у зарубежных стартов — код валюты карточки
        def rub(v):return 'не указано' if v is None else 'бесплатно' if v==0 else value(v)+' '+sign
        before,after=rub(row['old']),rub(row['new'])
    elif row['field']=='race_addition':
        before='нет в календаре' if row['old'] is None else 'есть в календаре'
        after='снят после отката' if row['new'] is None else text(row['new']['row'].split('|')[9])+' · '+', '.join(text(s['km'])+' км' for s in row['new']['detail']['slots'])
    elif row['field']=='tariff_schedule':before,after=f"{len(row['old'])} периодов",f"{len(row['new'])} периодов"
    elif row['field']=='source_notes':before,after=f"{len(row['old'])} пометок",f"{len(row['new'])} пометок"
    number=f"**№{row['number']}** · " if row.get('number') else ''
    return f"- {number}{label(row)} · {text(FIELD_NAMES.get(row['field'],row['field']))}: {before} → {after}. [PR]({safe_link(row['url'])})"


def last_by_race(rows,field):
    """A registration opened then closed during the day is not an opening now."""
    from pilot.daily_digest import timestamp
    groups={}
    for row in rows:
        if row['field']==field:groups.setdefault(row.get('race_id') or row['race'],[]).append(row)
    result=[]
    for group in groups.values():
        if all(r.get('merged_at') for r in group):group=sorted(group,key=lambda r:timestamp(r['merged_at']))
        result.append(group[-1])
    return result


def news_lines(rows):
    output=[]
    for row in last_by_race(rows,'race_addition'):
        if row['new'] is None or row.get('currently_unavailable'):continue
        new=row['new'];columns=new['row'].split('|')
        distances=', '.join(text(s['km'])+' км' for s in new['detail']['slots']) or 'Дистанции уточняются'
        from pilot.new_race_cleanup import addition_summary
        output.append(f"- **Новый старт:** {text(row['race'])} · {text(row.get('start') or columns[1])} · {text(columns[9])} · {text(addition_summary(new['row']))}. "+
            distances+f". [Регистрация и подробности]({safe_link(row.get('public_url') or row['url'])}).")
    for row in last_by_race(rows,'registration'):
        if row['new']=='open' and row['old']!='open' and not row.get('currently_unavailable'):output.append(f"- **Открылась регистрация:** {text(row['race'])}. [Регистрация]({safe_link(row.get('public_url') or row['url'])}).")
    return output


def editorial_key(row):
    from pilot.auto_apply import digest
    return digest([row['url'],row.get('race_id') or row['race'],row['field'],row['old'],row['new']])


def editorial_changes(repo,now,covered_urls=()):
    """Read new cards and registration transitions from actual main history.

    Ordinary editorial PRs do not appear in the bot journals. Never turn their
    prepared branches into news, or guess automatic provenance without a journal.
    """
    import json,subprocess
    from datetime import timedelta
    from pilot.review_transport import command
    from pilot.weekly_digest import catalogue,DATA
    from pilot.daily_digest import timestamp
    def git(*args):return command('git',*args)
    start=now-timedelta(days=1)
    lines=git('log','--first-parent','--format=%H%x09%cI','--since='+start.isoformat(),'--until='+now.isoformat(),'HEAD','--',*DATA).splitlines()
    if not lines:return []
    prs=json.loads(command('gh','pr','list','--repo',repo,'--base','main','--state','merged','--search',f'merged:{start.date()}..{now.date()}','--limit','1000','--json','url,mergeCommit,mergedAt,mergedBy'))
    if len(prs)>=1000:raise ValueError('Неполная история новых стартов; сводка не публикуется')
    by_sha={p['mergeCommit']['oid']:p for p in prs if p.get('mergeCommit')}
    legacy=json.loads(git('show','HEAD:work/legacy_race_ids.json'));cache={}
    def load(ref):
        if ref not in cache:cache[ref]=catalogue(git('show',ref+':'+DATA[0]),json.loads(git('show',ref+':'+DATA[1])),legacy)
        return cache[ref]
    current=load('HEAD');rows=[]
    for line in reversed(lines):
        sha,stamp=line.split('\t');pr=by_sha.get(sha,{})
        stamp=pr.get('mergedAt') or stamp
        if not start<=timestamp(stamp)<=now:continue
        url=pr.get('url') or f'https://github.com/{repo}/commit/{sha}'
        if url in covered_urls:continue
        parents=git('rev-list','--parents','-n','1',sha).split()
        if len(parents)<2 or any(subprocess.run(['git','cat-file','-e',parents[1]+':'+p],capture_output=True).returncode for p in DATA):continue
        before,after=load(parents[1]),load(sha)
        for rid,item in after.items():
            if rid not in current or current[rid]['detail'].get('retiredRace') or item['detail'].get('retiredRace'):continue
            c=item['columns'];detail=item['detail']
            shared=dict(race=c[8],race_id=rid,slot_id=None,subject='event',url=url,merged_at=stamp,
                        origin='unconfirmed' if not pr or (pr.get('mergedBy') or {}).get('is_bot') or (pr.get('mergedBy') or {}).get('login','').endswith('[bot]') else 'manual',start='2027-'+c[1])
            if rid not in before:
                display=dict(detail)
                if not display.get('slots'):display['slots']=[dict(km=float(km)) for km in c[11].split(',') if km]
                display.setdefault('regUrl',c[13] or c[14])
                rows.append(dict(shared,field='race_addition',old=None,new=dict(row='|'.join(c),detail=display)))
            else:
                old=before[rid]['detail'].get('state');new=detail.get('state')
                if old!=new:rows.append(dict(shared,field='registration',old=old,new=new))
    return rows


def full_document(snapshot):
    # Persisted text survives future renderer changes, just like the daily body.
    if isinstance(snapshot.get('full_changes_text'),str):return snapshot['full_changes_text']
    rows=snapshot.get('applied',[])
    lines=[f"# Все внесённые в main изменения за {snapshot['day']}",'',
        'Номера автоматических правок совпадают с ежедневной сводкой; команда в #41 — `откатить 3, 5`. '
        'Это фактически слитые правки. Подготовленные планы сюда не входят.','']
    for origin,title in [('automatic','Автоматически'),('owner','По решению владельца'),('manual','Вручную'),('unconfirmed','Происхождение не подтверждено журналом')]:
        selected=[r for r in rows if r['origin']==origin]
        if not selected:continue
        lines += ['## '+title,'']+[change_line(r) for r in selected]+['']
    return '\n'.join(lines)+'\n'


def verify_full_changes(snapshot,reader):
    from pilot.auto_apply import digest
    if snapshot.get('format_version')!=3 or not snapshot.get('applied'):return
    expected_path='daily-changes/'+date.fromisoformat(snapshot['day']).isoformat()+'.md'
    if snapshot.get('full_changes_path')!=expected_path:raise ValueError('Неверный путь полного списка')
    expected=full_document(snapshot)
    if digest(expected)!=snapshot.get('full_changes_digest'):raise ValueError('Журнал полного списка изменён')
    if reader(expected_path).replace('\r\n','\n').strip()!=expected.strip():raise ValueError('Полный список ещё не сохранён вместе со сводкой')


def render(snapshot,question_rows,repo,detail_limit=15):
    date.fromisoformat(snapshot['day'])
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):raise ValueError('Invalid digest repository')
    rows=snapshot['applied'];automatic=[r for r in rows if r['origin']=='automatic']
    full=f"https://github.com/{repo}/blob/pilot/review-state/daily-changes/{snapshot['day']}.md"
    news=news_lines(rows);alerts=snapshot.get('source_alerts',[]);prices=[r for r in rows if sharp(r)]
    conflicts=snapshot.get('conflict_questions',[])
    lines=[f"Календарь: новости за {snapshot['day']}",'']
    if news:
        lines += ['**Новое**','']+news[:detail_limit]+['']
        if len(news)>detail_limit:lines += [f'Ещё новостей: {len(news)-detail_limit}. [Полный список изменений]({full}).','']
    if automatic:
        counts=Counter(r['field'] for r in automatic)
        lines += [f"**Обновлено автоматически: {len(automatic)}**",'',
            '; '.join(f'{text(FIELD_NAMES.get(k,k))}: {n}' for k,n in sorted(counts.items()))+'.','']
        detail=[change_line(r) for r in automatic[:detail_limit]]
        if len(automatic)>detail_limit:
            lines += [f'<details><summary>Показать первые {detail_limit} из {len(automatic)} правок</summary>','',*detail,'','</details>','',f'[Полный список всех {len(automatic)} автоматических правок с номерами]({full}).','']
        else:lines += detail+['']
        if snapshot['automatic_items']:lines += ['Откат: `откатить 3, 5` — укажите номера правок. Бот подготовит PR отката.','']
    others=[r for r in rows if r['origin']!='automatic']
    if others:
        counts=Counter(r['origin'] for r in others)
        lines += [f"Другие опубликованные правки: по вашему решению — {counts['owner']}, вручную — {counts['manual']}, без подтверждённого происхождения — {counts['unconfirmed']}. [Полный список]({full}).",'']
    failed_prs=snapshot.get('failed_auto_prs',[])
    if alerts or prices or failed_prs:
        lines += ['**Требует внимания**','']
        for pr in failed_prs[:detail_limit]:
            checks=', '.join(pr.get('failed_checks',[])) or 'проверки не прошли'
            label='автоматический PR' if pr.get('automatic_pr',True) else 'PR решения владельца'
            lines += [f"- Не прошёл {label}: [открыть PR]({safe_link(pr['url'])}) · {text(checks)}. Исполнителю — проверить причину; слияние заблокировано."]
        for a in alerts[:detail_limit]:lines += [f"- Сбой источника уровня А: {text(a['race'])}, не читается {a['hours']} ч. [Источник]({safe_link(a['url'])})."]
        if len(alerts)>detail_limit:lines += [f'- Остальные сбои: {len(alerts)-detail_limit}. [Список исполнителя](https://github.com/{repo}/blob/pilot/review-state/tier-health.md).']
        lines += [change_line(r).replace('- ','- ⚠ Резкое изменение цены: ',1) for r in prices[:detail_limit]]
        if len(prices)>detail_limit:lines += [f'- Остальные резкие изменения: {len(prices)-detail_limit}. [Полный список]({full}).']
        lines += ['']
    from pilot.regulation_notice import render as render_regulation_notices
    lines.extend(render_regulation_notices(snapshot.get('regulation_notices', [])))
    from pilot.abroad_date_alerts import render as render_abroad_date_alerts
    lines.extend(render_abroad_date_alerts(snapshot.get('abroad_date_alerts', {})))
    from pilot.abroad_card import render as render_abroad_card
    lines.extend(render_abroad_card(snapshot.get('abroad_card_alerts', {}), detail_limit))
    from pilot.proposal_queue import render as render_proposals
    lines.extend(render_proposals(snapshot.get('pending_proposals', []), repo))
    if question_rows or conflicts:
        lines += ['**Вопросы**','']
        for c in conflicts:
            lines += [f"- {text(c['race'])}: первоисточники расходятся с {text(c['conflict_since'])}. Текущее значение в каталоге сохраняется. Какому источнику доверять в дальнейшем?"]
        if question_rows:
            lines += ['**Принять** — разрешить конкретную правку после повторной проверки. **Отклонить** — оставить данные и сохранить отказ. Рекомендация — подсказка, а не предмет принятия.','',*question_rows,'',
                'Ответьте `принять НОМЕРА` или `отклонить НОМЕРА`. Номера закреплены за вопросом и его редакцией.']
        if snapshot.get('deferred_items'):lines += ['',f"Остальные {len(snapshot['deferred_items'])} готовых вопросов отложены; перед показом они будут проверены заново."]
    return '\n'.join(lines).rstrip()+'\n'
