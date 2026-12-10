"""Measured progress and seven-day comparisons, with explicit missing history."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path

from pilot.auto_apply import moscow_day


def at(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None:raise ValueError('Metrics need an explicit timezone')
    return result


def executor_count(queue):
    """Deferred work still counts; a document is one task per race."""
    cases={('document',r['race_id']) for r in queue.get('executor_documents',[])}
    owner_cases={tuple(pair) for pair in queue.get('autopilot',{}).get('owner_conflicts',[])}
    for row in queue.get('entries',{}).values():
        if row.get('status')!='pending' or (row.get('race_id'),row.get('field')) in owner_cases:continue
        evidence=row.get('observations',[])
        document=row.get('field') in ('regulation_changes','regulation_link','regulation_revision','schedule_review')
        document |= bool(evidence) and all(o.get('source','').startswith('regulation-') or o.get('source')=='rules' for o in evidence)
        cases.add(('document',row['race_id']) if document else ('queue',row['id']))
    return len(cases)


def sample(queue,baselines,tier,documents,now):
    from pilot.check_sources import configured_sources
    readers=len({s.race for s in configured_sources(baselines) if 'price_rub' in s.checks})
    reviews=[]
    for entry in documents.get('races',{}).values():
        review=entry.get('executor',{}).get('last_manual_review')
        if review and now-timedelta(days=7)<=at(review['ended_at'])<=now:reviews.append(review['seconds'])
    return dict(checked_at=now.isoformat(),day=moscow_day(now.isoformat()).isoformat(),
        price_coverage=round(100*readers/len(baselines),1) if baselines else None,
        price_readers=readers,total_races=len(baselines),
        tier_fresh=tier.get('fresh_share'),tier_checked=tier.get('fresh_prices_and_registration'),tier_total=tier.get('total_tier_a'),
        executor_pending=executor_count(queue),review_minutes=round(max(reviews)/60,1) if reviews else None,recorded_reviews=len(reviews))


def update(previous,current):
    state=deepcopy(previous) if previous else dict(version=1,days={})
    if state.get('version')!=1 or not isinstance(state.get('days'),dict):raise ValueError('Invalid autopilot metrics history')
    if moscow_day(current['checked_at']).isoformat()!=current['day']:raise ValueError('Metrics day does not match its timestamp')
    old=state['days'].get(current['day'])
    if not old or at(current['checked_at'])>=at(old['checked_at']):state['days'][current['day']]=deepcopy(current)
    for day in sorted(state['days'])[:-120]:del state['days'][day]
    return state


def record(folder,queue):
    from pilot.check_sources import load_baselines
    from pilot.tier_monitor import update as assess
    folder=Path(folder)
    def read(name,default):
        path=folder/name
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    report=read('report.json',{});now=datetime.now(timezone.utc)
    # Only the final new-race routing step records a sample, never an intermediate
    # pending queue or a missing/failed collection disguised as zero work.
    if report.get('input')!='live' or report.get('status') in ('failed','skipped') or report.get('day')!=moscow_day(now.isoformat()).isoformat():return
    b=load_baselines();tier=read('tier-health.json',{})
    if tier:tier=assess({},b,tier,now=now)
    current=sample(queue,b,tier,read('documents.json',{}),now)
    current['collection_complete']=report.get('status')=='complete'
    state=update(read('previous-autopilot-metrics.json',{}),current)
    (folder/'autopilot-metrics.json').write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def before_week(history,now):
    cutoff=now-timedelta(days=7)
    eligible=[s for s in history.get('days',{}).values() if cutoff-timedelta(hours=24)<=at(s['checked_at'])<=cutoff]
    return max(eligible,key=lambda s:at(s['checked_at']),default={})


def share(commits):
    if any(c['kind']=='unknown' for c in commits):return None
    total=sum(len(c['changes']) for c in commits)
    return round(100*sum(len(c['changes']) for c in commits if c['hands_off'])/total,1) if total else None


def questions(digests,posted,start,end):
    from pilot.review_transport import trusted_comment
    from pilot.daily_digest import MARKER
    by_body={s['body'].replace('\r\n','\n').strip():s for s in digests.get('days',{}).values() if s.get('body')}
    counts={};unknown=False;seen=set()
    for post in posted:
        body=post.get('body','').replace('\r\n','\n').strip()
        if not trusted_comment(post) or not MARKER.search(body) or not start<=at(post['created_at'])<end:continue
        identity=post.get('id') or post.get('html_url') or body
        if identity in seen:continue
        seen.add(identity)
        day=moscow_day(post['created_at']).isoformat();snapshot=by_body.get(body)
        if snapshot is None:unknown=True;continue
        if 'question_count' in snapshot:n=snapshot['question_count']
        elif '**Вопросы по длительным конфликтам первоисточников**' in body:unknown=True;continue
        else:n=len(snapshot.get('items',{}))
        counts[day]=counts.get(day,0)+n
    return None if unknown else max(counts.values(),default=0)


def comparison(current,history,commits,previous_commits,digests,posted,start,end,now):
    previous=before_week(history,now)
    now_values=dict(current,questions=questions(digests,posted,start,end),auto_share=share(commits))
    old_values=dict(previous,questions=questions(digests,posted,start-timedelta(days=7),start),auto_share=share(previous_commits))
    rows=[]
    for key,title,target,unit in [
        ('questions','Опубликованных вопросов в день, максимум','≤3, обычно 0',''),
        ('auto_share','Изменений без ручной работы за полную неделю','≥80%','%'),
        ('tier_fresh','Уровень А: все взрослые цены и регистрация не старше 3 суток','≥95%','%'),
        ('price_coverage','Настроенное автоматическое чтение цен','≥70%','%'),
        ('executor_pending','Очередь исполнителя, включая отложенное','≤30',''),
        ('review_minutes','Максимум учтённого ручного разбора на старт','≤15 мин',' мин'),
    ]:
        value=now_values.get(key);old=old_values.get(key)
        rows.append(dict(key=key,title=title,target=target,unit=unit,value=value,previous=old,delta=round(value-old,1) if value is not None and old is not None else None))
    return dict(as_of=now.isoformat(),previous_as_of=previous.get('checked_at'),rows=rows,recorded_reviews=current.get('recorded_reviews',0),
        missing_history=not bool(previous),historical_period=[start.isoformat(),end.isoformat()])


def render(metrics):
    from pilot.review_queue import table_cell
    def value(n,unit):return 'нет данных' if n is None else str(n)+unit
    lines=['**Цели автопилота и изменение за неделю**','',
        '| Показатель | Сейчас / последняя полная неделя | 7 суток назад / предыдущая неделя | Изменение | Цель |',
        '|---|---:|---:|---:|---|']
    for r in metrics['rows']:
        delta='нет данных' if r['delta'] is None else f"{r['delta']:+g}"+(' п.п.' if r['unit']=='%' else r['unit'])
        lines.append(f"| {table_cell(r['title'])} | {value(r['value'],r['unit'])} | {value(r['previous'],r['unit'])} | {delta} | {r['target']} |")
    lines += ['',
        'Вопросы считаются по фактически опубликованным сводкам; отсутствие комментариев не доказывает исправность сборщика. '
        'Доля автоматических правок относится к завершённым неделям и не рассчитывается при неизвестном происхождении или отсутствии изменений. '
        'Остальные показатели — на дату подготовки и по сохранённому измерению не позже 7 суток назад (допуск 24 часа).',
        'Чтение цен означает наличие читателя, а не свежие суммы. В очереди документы считаются по одному на старт, остальные записи отдельно; отложенные задачи включены. '
        f"Учёт ручного времени охватывает {metrics['recorded_reviews']} записанных сессий; незаписанная работа не считается проверенной.",'']
    if metrics['missing_history']:lines += ['Сопоставимого измерения за прошлую неделю ещё нет; изменение не подменено нулём.','']
    return lines
