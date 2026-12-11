"""Read actual main history; publish one immutable weekly accounting comment."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import csv
import json
import os
from pathlib import Path
import re
import subprocess

from pilot.auto_apply import MOSCOW, digest
from pilot.daily_digest import timestamp
from pilot.review_transport import ISSUE, api, command, comments, trusted_comment, write, read_git_json
from pilot.review_queue import table_cell, safe_link

DATA = ('work/races.txt', 'work/race_details.json')
DOCUMENTS = {'regulation_link', 'regulation_revision', 'regulation_changes', 'schedule_review'}


def period(now):
    """The last completed Moscow Monday-to-Monday week, even on a late retry."""
    local = now.astimezone(MOSCOW)
    end = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=local.weekday())
    return end - timedelta(days=7), end


def cell(value):
    return table_cell(value).replace('@', '@\u200b')


def catalogue(text, details, legacy=None):
    result = {}
    for columns in csv.reader(text.lstrip('\ufeff').splitlines(), delimiter='|', quoting=csv.QUOTE_NONE):
        if not columns or columns[0].startswith('#'):
            continue
        if re.fullmatch(r'\d{2}-\d{2}', columns[0]):
            if len(columns)<13: raise ValueError('Повреждена старая таблица стартов')
            key='2027-'+columns[0]+'|'+columns[2]+'|'+columns[7]
            columns=[str((legacy or {}).get(key,'legacy:'+key))]+columns
        if len(columns) < 14:
            raise ValueError('Повреждена историческая таблица стартов')
        rid=int(columns[0]) if columns[0].isdigit() else columns[0]
        if rid in result: raise ValueError('Повтор исторического ID')
        columns += [''] * (15-len(columns))
        result[rid] = dict(columns=columns, detail=details.get(columns[8], {}))
    return result


def course_map(slots):
    result={}
    for slot in slots:
        sid=slot.get('id')
        if type(sid) is not int or sid<=0 or sid in result:
            raise ValueError('Нет однозначного постоянного ID дистанции')
        result[sid]=slot
    return result


def historical_snapshot(slots,day):
    # An unnumbered archive can be compared only as a whole document. It cannot
    # identify a target course or fabricate a per-course price/time statistic.
    result=[]
    for slot in slots:
        row={k:v for k,v in slot.items() if k not in {'id','legacyKeys'}}
        row['date']=row.get('date',day)
        result.append(row)
    return result


def differences(before, after):
    """Count public field updates, not bookkeeping IDs or verification stamps."""
    changes = []
    def add(rid, field, old, new, sid=None):
        if old != new:
            changes.append(dict(race_id=rid, slot_id=sid, field=field, old=old, new=new))
    for rid in sorted(before.keys() | after.keys(),key=str):
        if rid not in before or rid not in after:
            add(rid, 'race', before.get(rid), after.get(rid))
            continue
        a, b = before[rid], after[rid]
        ac, bc = a['columns'], b['columns']
        add(rid, 'date_range', ac[1:3], bc[1:3])
        for index in (3,4,5,6,7,8,9,10,12,13,14):
            add(rid, 'race_column_'+str(index), ac[index], bc[index])
        ad, bd = a['detail'], b['detail']
        for key in sorted(ad.keys() | bd.keys()):
            if key not in {'slots', 'registrationCheck', 'retiredSlots','useSlotDistances'}:
                add(rid, 'detail_'+key, ad.get(key), bd.get(key))
        def slots(columns,detail):
            detailed=list(detail.get('slots',[]))
            if not detail.get('useSlotDistances'):
                known={s['km'] for s in detailed}
                detailed += [dict(km=float(km)) for km in columns[11].split(',') if km and float(km) not in known]
            return detailed
        old_slots,new_slots=slots(ac,ad),slots(bc,bd)
        use_ids = all(type(s.get('id')) is int for s in old_slots+new_slots)
        if not use_ids:
            add(rid,'historical_course_snapshot',historical_snapshot(old_slots,'2027-'+ac[1]),historical_snapshot(new_slots,'2027-'+bc[1]))
            continue
        am, bm = course_map(old_slots), course_map(new_slots)
        for sid in sorted(am.keys() | bm.keys(),key=str):
            if sid not in am or sid not in bm:
                add(rid, 'course', am.get(sid), bm.get(sid),sid)
                continue
            x,y = am[sid],bm[sid]
            # Price and its validity period are one tariff; source-only updates
            # remain a separate visible-reference correction.
            add(rid, 'tariff', [x.get('price'),x.get('priceUntil')], [y.get('price'),y.get('priceUntil')],sid)
            add(rid, 'slot_start', [x.get('date','2027-'+ac[1]),x.get('time')], [y.get('date','2027-'+bc[1]),y.get('time')],sid)
            for key in sorted(x.keys() | y.keys()):
                if key not in {'id','legacyKeys','price','priceUntil','date','time'}:
                    add(rid, 'course_'+key, x.get(key),y.get(key),sid)
    return changes


def actor_bot(actor):
    return actor.get('is_bot') is True or actor.get('type') == 'Bot'


def document_task(row):
    proposal=row.get('proposed')
    reasons,urls=[],set()
    labels={'season_unconfirmed':'Подтвердить сезон 2027','wrong_season':'Найти положение сезона 2027',
            'identity_unconfirmed':'Подтвердить название и принадлежность документа'}
    if isinstance(proposal,dict):
        for finding in proposal.get('needs_review',[]):
            reasons.append(labels.get(finding.get('validation')) or finding.get('reason') or 'Проверить документ')
            if finding.get('url'):urls.add(finding['url'])
        if proposal.get('new_links'):
            reasons.append('Проверить новые ссылки на положения')
            for link in proposal['new_links']:
                url=link.get('url') if isinstance(link,dict) else link
                if isinstance(url,str):urls.add(url)
    if not urls:
        urls={o['url'] for o in row.get('observations',[]) if o.get('url')}
    if not reasons:
        reasons.append({'regulation_link':'Проверить ссылку на положение',
                        'regulation_revision':'Проверить новую редакцию положения',
                        'schedule_review':'Сопоставить расписание с дистанциями'}.get(
                            row['field'],'Проверить редакцию и сведения положения'))
    return dict(race=row['race'],subject='; '.join(dict.fromkeys(reasons)),urls=sorted(urls))


def count_owner_decisions(state,posted,repo,start,end):
    """Count handled choices, including rejections, not changed catalogue fields."""
    actual={r['id']:r for r in posted if r.get('user',{}).get('login')==repo.split('/')[0]
            and r.get('author_association')=='OWNER'}
    choices=set();replies=set()
    for plan in state.get('proposals',{}).values():
        comment=actual.get(plan.get('comment_id'))
        if (not comment or comment['body']!=plan.get('comment_body')
                or not re.match(r'^(принять|отклонить|добавить|откатить)\s+',comment['body'].strip(),re.I)
                or not start<=timestamp(comment['created_at'])<end):
            continue
        for row in plan.get('selected',[]):
            choices.add((comment['id'],row['id'],row['revision']))
            replies.add(comment['id'])
    return dict(choices=len(choices),replies=len(replies))


def provenance(pr, auto, owner, read_file):
    """A bot label alone never proves a policy-approved or owner-approved update."""
    if not pr:
        return 'manual', False
    branch = pr['headRefName']
    author, merger = pr.get('author') or {}, pr.get('mergedBy') or {}
    def login(actor):
        return actor.get('login','').removeprefix('app/').removesuffix('[bot]')
    hands_off = actor_bot(author) and actor_bot(merger) and login(author) == login(merger)
    for kind,state,pattern in [('auto',auto,r'pilot/auto-([0-9a-f]{64})'),
                               ('owner',owner,r'pilot/owner-[1-9][0-9]*-([0-9a-f]{64})')]:
        match = re.fullmatch(pattern,branch)
        if not match or not actor_bot(author):
            continue
        plan = state.get('proposals',{}).get(match[1])
        expected = plan.get('files',{}) if plan else {}
        if not plan or not expected or not all(path in expected for path in DATA):
            return 'unknown',False
        allowed = {*DATA, 'pilot/review_decisions.json','work/distance_ids.json'}
        if not set(expected) <= allowed:
            return 'unknown',False
        if kind == 'owner' and (plan.get('branch') != branch or not plan.get('comment_id')
                                or not plan.get('comment_url') or not plan.get('selected')):
            return 'unknown',False
        if all(digest(read_file(path).strip()+'\n') == signature for path,signature in expected.items()):
            return (kind if kind == 'owner' or hands_off else 'manual'),hands_off
        return 'unknown',False
    return ('unknown',False) if actor_bot(merger) else ('manual',False)


def render(snapshot):
    start,end = timestamp(snapshot['start']), timestamp(snapshot['end'])
    counts = Counter()
    untouched = 0
    for entry in snapshot['commits']:
        counts[entry['kind']] += len(entry['changes'])
        if entry['hands_off']:
            untouched += len(entry['changes'])
    total = sum(counts.values())
    share = (f'{untouched}/{total} ({100*untouched/total:.1f}%)' if total and not counts['unknown']
             else 'не рассчитывается: есть изменения с неподтверждённым происхождением' if counts['unknown']
             else 'не рассчитывается: изменений не было')
    lines = [snapshot['marker'],'',
        f"**Календарь: еженедельный итог за {start:%d.%m.%Y}–{end-timedelta(days=1):%d.%m.%Y}**",'',
        '| Способ внесения | Изменений |','| --- | ---: |',
        f"| Автоматически по безопасным правилам | {counts['auto']} |",
        f"| По явному решению владельца | {counts['owner']} |",
        f"| Вручную, включая ручное слияние данных | {counts['manual']} |",
        f"| Происхождение не подтверждено | {counts['unknown']} |",'',
        f'**Доля без ручной работы исполнителя: {share}.**',
        'В числителе только правки, созданные и слитые приложением по проверенному журналу; '
        'ответ владельца считается согласованием, ручное слияние — ручной работой.','',
        f"Подтверждённых обработчиком решений владельца за неделю: {snapshot.get('owner_decisions',{}).get('choices',0)} "
        f"по {snapshot.get('owner_decisions',{}).get('replies',0)} ответам. Принятия и отклонения учитываются; "
        'один ответ по нескольким вопросам содержит несколько решений. Это отдельный счётчик от применённых правок.','',
        'Считаются фактические изменения полей в main, а не PR или рекомендации. '
        'Цена и срок тарифа считаются вместе; добавление старта или дистанции — одной правкой. '
        'Служебные ID, старые ключи отметок и даты проверки в подсчёт не входят. '
        'Повторная правка и откат учитываются отдельно.','',
        f"Начальных загрузок календаря без предыдущих данных: {len(snapshot.get('initial_imports',[]))}; "
        'они исключены из доли изменений. Исторические дистанции до появления ID '
        'сравниваются по точным параметрам; изменение идентичности считается удалением и добавлением.','',
        f"Очередь на {timestamp(snapshot['queue_as_of']).astimezone(MOSCOW):%d.%m.%Y %H:%M} МСК: "
        f"открыто {snapshot['pending']}, ждут дольше 7 дней — **{snapshot['older_than_7']}**. "
        f"Без подтверждённой даты появления — {snapshot['unknown_age']}.",'',
        *(snapshot.get('queue_health_lines',['Наблюдения за устойчивостью очереди ещё не записаны.']) if not snapshot.get('autopilot_metrics') else []), '',
        '**Документы — для исполнителя, ответа владельца не требуют**','',
        'Это список на следующий разбор исполнителем, а не обещание автоматического разбора агентом. '
        'Владельцу выносятся только конкретные подтверждённые правки календаря.','']
    if snapshot.get('autopilot_metrics'):
        from pilot.autopilot_metrics import render as render_metrics
        lines[4:4]=render_metrics(snapshot['autopilot_metrics'])
    if 'executor_documents' in snapshot:
        work=snapshot['executor_documents']
        lines += [f"Документы исполнителю: {len(work)}; отложено: {sum(bool(r.get('review_after')) and not r.get('due',True) for r in work)}. На старт — 15 минут, затем отсрочка на неделю. Это не вопросы владельцу.",'']
    if snapshot.get('price_readers'):
        p=snapshot['price_readers']
        lines += [f"Настроенное чтение цен: **{p['covered']}/{p['total']} ({p['percent']}%)**; цель — 70%. Это наличие читателя, не число свежих подтверждённых цен.",'']
    if snapshot.get('tier_health'):
        h=snapshot['tier_health']
        lines += [f"Крупные организаторы: цены всех взрослых дистанций и регистрация проверены не старше 3 суток у **{h['fresh_prices_and_registration']}/{h['total_tier_a']} ({h['fresh_share']}%)**. Цель — 95%. Сбоев источников дольше 48 часов: {len(h.get('alerts',[]))}.",'']
    if 'new_races_count' in snapshot:
        lines += [f"<!-- new-races-list:{snapshot['queue_sha']} -->",f"**Найдено, не добавлено: {snapshot['new_races_count']}** · [Таблица с номерами](https://github.com/{snapshot['repo']}/blob/{snapshot['queue_sha']}/new-races.md).",'Можно ответить `добавить 4, 7`; карточки проверяются заново.','']
    if snapshot['documents']:
        lines += ['| Старт | Что проверить | Источник |','| --- | --- | --- |']
        for row in snapshot['documents']:
            links = '; '.join(f'[источник]({safe_link(url)})' for url in row['urls']) or '—'
            line = f"| {cell(row['race'])} | {cell(row['subject'])} | {links} |"
            if len('\n'.join(lines))+len(line)>42000:
                lines += ['', 'Остальные документы доступны в полной очереди по ссылке ниже.']
                break
            lines.append(line)
    else:
        lines.append('Открытых вопросов о документах нет.')
    lines += ['', f"[Что обновляется само](https://github.com/{snapshot['repo']}/blob/main/OWNER-AUTOMATION.md).",
              'Обновлённая страница сохраняется в артефакте этого итога; отдельный отчётный PR обновляет main после слияния владельцем.',
              '', f"[Полная очередь на момент итога](https://github.com/{snapshot['repo']}/blob/{snapshot['queue_sha']}/README.md).",
              f"[История календаря](https://github.com/{snapshot['repo']}/commits/{snapshot['main_sha']}/work).",
              'Подробные изменения и исходные SHA сохранены в артефакте запуска еженедельного итога.','']
    return '\n'.join(lines)


def prepare(repo, now, main_sha, queue_sha, queue, commits, initial_imports=(),queue_health=None,owner_decisions=None):
    start,end = period(now)
    pending = [r for r in queue['entries'].values() if r['status']=='pending']
    old,unknown = 0,0
    for row in pending:
        try:
            first = timestamp(row['first_seen'])
            if first > now: raise ValueError('Дата из будущего')
            old += now-first > timedelta(days=7)
        except (KeyError,ValueError,TypeError):
            unknown += 1
    docs = [document_task(r) for r in pending if r['field'] in DOCUMENTS]
    snapshot = dict(version=1,repo=repo,start=start.isoformat(),end=end.isoformat(),
        marker=f'<!-- catalog-weekly:{end.date().isoformat()} -->',queue_as_of=now.isoformat(),
        main_sha=main_sha,queue_sha=queue_sha,pending=len(pending),older_than_7=old,
        unknown_age=unknown,documents=sorted(docs,key=lambda r:(r['race'],r['subject'])),
        commits=commits,initial_imports=list(initial_imports))
    snapshot['owner_decisions']=owner_decisions or dict(choices=0,replies=0)
    if queue_health and queue_health.get('days'):
        from pilot.queue_health import describe
        latest=queue_health['days'][max(queue_health['days'])]
        lines=describe(latest,queue_health)
        lines.insert(0,f"Последнее наблюдение размера очереди: {latest['day']}.")
        if (now-timestamp(latest['checked_at'])).total_seconds()>86400:
            lines.append('Наблюдение старше суток: текущий размер и соблюдение порогов не подтверждены.')
        snapshot['queue_health_lines']=lines
    snapshot['body'] = render(snapshot)
    snapshot['signature'] = digest(snapshot)
    return snapshot


def git(*args):
    return command('git',*args)


def collect(repo, now):
    main = git('rev-parse','HEAD')
    queue_sha = git('rev-parse','refs/remotes/origin/pilot/review-state')
    queue = read_git_json(queue_sha,'queue.json')
    auto = read_git_json(queue_sha,'auto-state.json',{'proposals':{}})
    owner = read_git_json(queue_sha,'owner-state.json',{'proposals':{}})
    start,end = period(now)
    search = f'merged:{(start-timedelta(days=8)).date()}..{end.date()}'
    prs = json.loads(command('gh','pr','list','--repo',repo,'--state','merged','--base','main',
        '--search',search,'--limit','1000','--json',
        'number,url,mergeCommit,mergedAt,headRefName,author,mergedBy'))
    if len(prs)>=1000:
        raise ValueError('Слишком большая история PR; неполный итог не публикуется')
    by_commit = {p['mergeCommit']['oid']:p for p in prs if p.get('mergeCommit')}
    commits,previous_commits,initial_imports = [],[],[]
    legacy=read_git_json(main,'work/legacy_race_ids.json',{})
    def read(ref,path):
        return git('show',f'{ref}:{path}')
    def load(ref):
        return catalogue(read(ref,DATA[0]),json.loads(read(ref,DATA[1])),legacy)
    history = git('log','--first-parent','--format=%H%x09%cI%x09%ae',main,'--',*DATA).splitlines()
    for line in history:
        sha,stamp,email = line.split('\t')
        pr = by_commit.get(sha)
        merged_at = pr['mergedAt'] if pr else stamp
        if not start-timedelta(days=7) <= timestamp(merged_at) < end:
            continue
        parents = git('rev-list','--parents','-n','1',sha).split()
        if len(parents)<2 or any(subprocess.run(['git','cat-file','-e',f'{parents[1]}:{path}'],
                capture_output=True).returncode for path in DATA):
            if timestamp(merged_at)>=start:initial_imports.append(sha)
            continue
        changes = differences(load(parents[1]),load(sha))
        if not changes:
            continue
        kind,hands_off = provenance(pr,auto,owner,lambda path:read(sha,path))
        if not pr and '[bot]' in email:
            kind='unknown'
        target=commits if timestamp(merged_at)>=start else previous_commits
        target.append(dict(sha=sha,merged_at=merged_at,pr=pr['url'] if pr else None,
                            kind=kind,hands_off=hands_off,changes=changes))
    health=read_git_json(queue_sha,'queue-health.json',{})
    posted=comments(repo)
    decisions=count_owner_decisions(owner,posted,repo,start,end)
    snapshot=prepare(repo,now,main,queue_sha,queue,commits,initial_imports,health,decisions)
    new=read_git_json(queue_sha,'new-races.json',{})
    snapshot.pop('signature',None)
    tier=read_git_json(queue_sha,'tier-health.json',{})
    if tier:
        from pilot.tier_monitor import update as assess_tier
        from pilot.check_sources import load_baselines
        tier=assess_tier({},load_baselines(),tier,now=now)
    from pilot.check_sources import load_baselines,configured_sources
    baselines=load_baselines();covered=len({s.race for s in configured_sources(baselines) if 'price_rub' in s.checks})
    snapshot['price_readers']=dict(covered=covered,total=len(baselines),percent=round(100*covered/len(baselines),1))
    snapshot['tier_health']=tier
    work=queue.get('executor_documents',[])
    if 'executor_documents' in queue:snapshot['executor_documents']=work
    existing={d['race'] for d in snapshot['documents']}
    snapshot['documents'].extend(dict(race=r['race'],subject=r['subject']+((' · отложено до '+r['review_after']) if r.get('review_after') else ''),urls=r['urls']) for r in work if r['race'] not in existing)
    snapshot['new_races_count']=sum(e.get('disposition')=='weekly' for e in new.get('entries',{}).values())
    from pilot.autopilot_metrics import sample,comparison
    measured=sample(queue,baselines,tier,read_git_json(queue_sha,'documents.json',{}),now)
    history_metrics=read_git_json(queue_sha,'autopilot-metrics.json',{})
    digests=read_git_json(queue_sha,'daily-digests.json',{})
    snapshot['autopilot_metrics']=comparison(measured,history_metrics,commits,previous_commits,digests,posted,start,end,now)
    snapshot['body']=render(snapshot);snapshot['signature']=digest(snapshot)
    return snapshot


def publish(repo,snapshot,now):
    # The write job reads only JSON, checks its exact renderer and period, and
    # executes exclusively main code with the built-in token.
    value = dict(snapshot)
    signature = value.pop('signature')
    start,end = period(now)
    if (digest(value)!=signature or snapshot['body']!=render(snapshot)
            or snapshot['repo']!=repo or snapshot['start']!=start.isoformat()
            or snapshot['end']!=end.isoformat()
            or snapshot['marker']!=f'<!-- catalog-weekly:{end.date().isoformat()} -->'
            or not all(re.fullmatch('[0-9a-f]{40}',snapshot[k]) for k in ('main_sha','queue_sha'))
            or timestamp(snapshot['queue_as_of'])>now or len(snapshot['body'])>48000):
        raise ValueError('Недельный снимок изменён, устарел или относится к другому периоду')
    issue = api(f'repos/{repo}/issues/{ISSUE}')
    if issue['state']!='open' or '<!-- catalog-review -->' not in (issue.get('body') or '') or issue.get('pull_request'):
        raise ValueError('Постоянная задача не подтверждена')
    for row in comments(repo):
        if trusted_comment(row) and snapshot['marker'] in row['body']:
            return row['html_url']
    return write('POST',f'repos/{repo}/issues/{ISSUE}/comments',{'body':snapshot['body']})['html_url']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['prepare','publish'])
    parser.add_argument('--repo',default=os.environ.get('GITHUB_REPOSITORY'))
    parser.add_argument('--out-dir',type=Path,default=Path('.pilot/weekly'))
    args=parser.parse_args();now=datetime.now(timezone.utc)
    args.out_dir.mkdir(parents=True,exist_ok=True)
    path=args.out_dir/'snapshot.json'
    if args.mode=='prepare':
        snapshot=collect(args.repo,now)
        from pilot.owner_automation import generate
        generate(args.out_dir/'OWNER-AUTOMATION.md', enabled=os.environ.get('AUTO_APPLY','unknown'),
                 state_ref='refs/remotes/origin/pilot/review-state')
        path.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (args.out_dir/'weekly-digest.md').write_text(snapshot['body'],encoding='utf-8')
        print(snapshot['body'])
    else:
        print(publish(args.repo,json.loads(path.read_text(encoding='utf-8')),now))


if __name__=='__main__':
    main()
