"""One news digest per day, with permanent revision-bound question and rollback numbers."""
import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

from pilot.pr_checks import failed as failed_checks
from pilot.auto_apply import digest, moscow_day, read_in_run
from pilot.review_transport import ISSUE, api, command, comments, post_once, trusted_comment, write

MARKER = re.compile(r'<!-- catalog-digest:([0-9a-f]{64}) -->')


def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Не подтверждено время сводки')
    return dt


def fresh_state(before=None):
    state = deepcopy(before) if before is not None else dict(version=1, next_number=1, numbers={}, days={})
    if state.get('version') != 1 or type(state.get('next_number')) is not int or state['next_number'] < 1:
        raise ValueError('Неизвестный журнал номеров сводки')
    if not isinstance(state.get('numbers'), dict) or not isinstance(state.get('days'), dict):
        raise ValueError('Повреждён журнал номеров сводки')
    numbers = list(state['numbers'].values())
    if (any(type(n) is not int or n <= 0 for n in numbers) or len(numbers) != len(set(numbers))
            or state['next_number'] <= max(numbers, default=0)):
        raise ValueError('Номера сводки должны быть уникальными и никогда не повторяться')
    return state


def value(value):
    from pilot.review_queue import table_cell
    labels = {'open': 'открыта', 'closed': 'закрыта', 'planned': 'ожидается',
              'soldout': 'лимит исчерпан', 'unknown': 'не подтверждено'}
    if (isinstance(value,list) and len(value) == 2 and value[0] == value[1]
            and isinstance(value[0],str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',value[0])):
        value = value[0]
    if isinstance(value, dict) and 'name' in value and 'date' in value:
        if 'id' in value and 'time' in value and 'km' in value:
            price = f" · {value['price']} ₽ до {value['priceUntil']}" if 'price' in value and 'priceUntil' in value else ''
            value = f"{value['name']} · {value['km']:g} км · {value['date']} {value['time']}" + price
        else:
            value = f"{value['name']} · {value['date']}"
    text = table_cell(labels.get(value, value) if isinstance(value, str) else value).replace('@', '@\u200b')
    return text if len(text) <= 600 else text[:600] + '…'


def change_value(row,after=False):
    if row['field']=='race_addition':
        item=row['proposed'] if after else row['current']
        return 'нет в календаре' if item is None else table_cell(item['row'].split('|')[8]+' · '+item['row'].split('|')[9])
    result=value(row['proposed'] if after else row['current'])
    rename=(row.get('proposal_evidence') or {}).get('name_change')
    if row['field']=='km' and rename:
        result+=' км; '+value(rename['new'] if after else rename['old'])
    return result


def recommendation(row, *, day=None, failures=()):
    if row['field'] not in {'price_rub', 'price_until', 'registration', 'date_range', 'slot_start',
                            'time_limit_min', 'km', 'distances_km', 'course_addition'} or row.get('category') != 'change':
        return 'оставить как есть — требуется ручное сопоставление сведений'
    obs = [e for e in row['observations'] if e.get('decision') != 'ignored']
    if day:
        try:
            stale = any(not read_in_run(e['checked_at'], day) or e['url'] in failures for e in obs)
        except (KeyError, ValueError, TypeError):
            stale = True
        if stale:
            return 'оставить как есть — источник не удалось подтвердить свежими данными'
    if row['field'] in {'slot_start', 'time_limit_min', 'km', 'course_addition'} and max((e['rank'] for e in obs), default=0) < 3:
        return 'оставить как есть — нужно подтверждение положения'
    if row['field'] == 'date_range' and max((e['rank'] for e in obs), default=0) < 2:
        return 'оставить как есть — нужно подтверждение организатора или положения'
    if (row.get('proposed') is not None and obs
            and all(e['value'] == row['proposed'] and e.get('decision') != 'review' for e in obs)):
        return 'принять — источники однозначно подтверждают предложенное значение'
    return 'оставить как есть — сведения расходятся или требуют дополнительной проверки'


def subject(row):
    label = row.get('subject') or 'event'
    if row['field'] in {'course_changes', 'regulation_changes', 'schedule_review', 'registration',
                         'lineup', 'distances_km'} or label.startswith(('inventory:', 'regulation:', 'course-')):
        label = 'event'
    return row['race'] + ((' · '+label) if label != 'event' else '')


def matches_change(row, change):
    proof = row.get('proposal_evidence') or {}
    return (row['race_id'] == change.get('race_id') and row['field'] == change.get('field')
            and row['proposed'] == change.get('new') and proof.get('slot_id') == change.get('slot_id'))


def question_blocker(row, day, failures, files, baselines, selected):
    """Only ask the owner about a verified, concrete and executable data patch."""
    from pilot.owner_decisions import build_patch
    if row.get('category') != 'change' or row.get('proposed') is None or row['current'] == row['proposed']:
        return 'Исполнителю нужно сформулировать конкретную правку'
    if not recommendation(row, day=day, failures=failures).startswith('принять —'):
        return 'Исполнителю нужно подтвердить источники и сопоставить сведения'
    if row.get('suspicious') or any(e.get('suspicious') or e.get('unavailable') for e in row['observations']):
        return 'Исполнителю нужно проверить подозрительный или недоступный источник'
    from pilot.review_queue import safe_link
    proof = row.get('proposal_evidence') or {}
    if not safe_link(proof.get('url', '')):
        return 'Исполнителю нужно приложить проверяемый источник правки'
    if files is None or baselines is None:
        return 'Не проверена применимость к текущему календарю'
    try:
        _, changes = build_patch(selected + [row], 'принять', files, baselines, '')
    except (ValueError, KeyError, TypeError, IndexError):
        return 'Исполнителю нужно подготовить применимую правку календаря'
    if not any(c['id'] == row['id'] and c['old'] != c['new'] for c in changes):
        return 'Нет конкретного изменения данных календаря'
    return ''


def render_executor_queue(queue, reasons):
    from pilot.review_queue import FIELD_NAMES, safe_link
    lines = ['# Рабочая очередь исполнителя', '',
             'Здесь ещё нет готовых запросов владельцу. Исполнитель проверяет источники, '
             'сопоставляет дистанции и готовит конкретные правки. '
             'Этот список не запускает фоновую работу агентом.', '',
             '| Забег / дистанция | Поле | Что разобрать | Сейчас | Наблюдения | ID |',
             '| --- | --- | --- | --- | --- | --- |']
    for key, reason in reasons.items():
        row = queue['entries'].get(key)
        if not row:
            continue
        proof = '; '.join(f"{value(e['value'])} ([источник]({safe_link(e.get('url', ''))}))"
                          for e in row['observations'])
        lines.append(f"| {value(subject(row))} | {value(FIELD_NAMES.get(row['field'], row['field']))} | "
                     f"{value(reason)} | {value(row['current'])} | {proof} | {value(key)} |")
    return '\n'.join(lines) + '\n'


def write_executor_queue(folder, queue, reasons):
    text = render_executor_queue(queue, reasons)
    from pilot.abroad_date_alerts import render as render_abroad_date_alerts
    if abroad := render_abroad_date_alerts(queue.get('abroad_date_alerts', {})):
        text += '\n' + '\n'.join(abroad)
    from pilot import abroad_card
    if changed := abroad_card.render(abroad_card.findings(queue.get('abroad_card_alerts', {}))):
        text += '\n' + '\n'.join(changed)
    preflight = folder / 'preflight-rejections.md'
    if preflight.exists():
        text += '\n\n' + preflight.read_text(encoding='utf-8')
    (folder / 'executor-review.md').write_text(text, encoding='utf-8')


def decision_inbox(queue, day, *, failures=(), files=None, baselines=None, automatic=(), in_progress=()):
    """All currently executable owner questions, before the daily portion limit."""
    from pilot.review_queue import review_bucket
    pending = sorted((r for r in queue['entries'].values() if r['status'] == 'pending'),
                     key=lambda r: (r.get('start') or '9999', r['race'], r['id']))
    documents = [r for r in pending if review_bucket(r) == 'document'
                 or r['field'] in {'regulation_link', 'regulation_revision', 'schedule_review'}]
    questions, executor_items = [], {}
    for row in pending:
        if row in documents:
            executor_items[row['id']] = 'Проверка документа исполнителем'
        elif any(matches_change(row, change) for change in automatic):
            # The automatic data pipeline owns these; no duplicate owner request.
            continue
        elif any(row['id'] == r['id'] and row['revision'] == r['revision'] for r in in_progress):
            # The owner already answered this exact revision; its PR is pending.
            continue
        elif queue.get('autopilot',{}).get('policy_version') == 2 and [row['race_id'],row['field']] not in queue['autopilot']['owner_conflicts']:
            executor_items[row['id']] = 'Разбирается автоматикой; вопрос владельцу не требуется'
        else:
            why = question_blocker(row, day, failures, files, baselines, questions)
            if why:
                executor_items[row['id']] = why
            else:
                questions.append(row)
    return questions, executor_items, documents


def unique_applied(changes):
    """Deduplicate one actual PR patch, retaining distinct distances and owner consent."""
    result={};priority={'automatic':0,'manual':1,'owner':2}
    for row in changes:
        row=dict(row);row.setdefault('origin','automatic')
        rid=row.get('race_id')
        if rid is None and re.match(r'^\d+:',str(row.get('id',''))):rid=int(row['id'].split(':')[0])
        target=('slot',row['slot_id']) if row.get('slot_id') is not None else ('subject',row.get('subject') or row.get('id') or 'event')
        key=digest([row.get('url','').rstrip('/'),rid or row['race'].casefold(),row['field'],target,row['old'],row['new']])
        if key not in result or priority.get(row['origin'],1)>priority.get(result[key]['origin'],1):result[key]=row
    return list(result.values())


def applied_lines(changes):
    from pilot.review_queue import FIELD_NAMES,safe_link,table_cell
    lines=[]
    groups=[('automatic','Применено автоматически без решения владельца за сутки'),
            ('owner','Применено по вашему решению за сутки'),('manual','Применено вручную за сутки')]
    for origin,title in groups:
        rows=[r for r in unique_applied(changes) if r['origin']==origin]
        if not rows and origin!='automatic':continue
        lines += ['**'+title+'**','']
        if not rows:lines += ['Подтверждённых применённых изменений нет.','']
        for row in rows:
            label=row['race'];subject=row.get('subject')
            if subject and subject!='event':label+=' · '+subject
            elif row.get('slot_id') is not None:label+=f" · дистанция №{row['slot_id']}"
            elif row.get('km') is not None:label+=f" · {row['km']:g} км"
            label=table_cell(label).replace('@','@\u200b')
            before_value=value(row['old']);after_value=value(row['new'])
            if row['field']=='race_addition':
                before_value='нет в календаре' if row['old'] is None else 'есть в календаре'
                after_value='снят после отката' if row['new'] is None else table_cell(row['new']['row'].split('|')[9])+' · '+', '.join(str(s['km'])+' км' for s in row['new']['detail']['slots'])
            if row['field']=='tariff_schedule':
                before_value=str(len(row['old']))+' периодов';after_value=str(len(row['new']))+' периодов'
            if row['field']=='source_notes':
                before_value=str(len(row['old']))+' пометок';after_value=str(len(row['new']))+' пометок'
            prefix=f"**№{row['number']}** · " if row.get('number') else ''
            if row.get('sharp_price'):prefix+='⚠ резкое изменение цены · '
            lines += [f"- {prefix}{label} · {table_cell(FIELD_NAMES.get(row['field'],row['field']))}: "
                      f"{before_value} → {after_value}. [PR]({safe_link(row['url'])})"]
        lines += ['']
    return lines


def last_scheduled_run(repo):
    """Read current schedule results; a later successful manual run cannot hide a failure."""
    try:
        response=api(f'repos/{repo}/actions/workflows/source-pilot.yml/runs?event=schedule&branch=main&per_page=30')
        runs=[r for r in response['workflow_runs'] if r.get('event')=='schedule' and r.get('head_branch')=='main']
        # Creation identifies the scheduled event; manually rerunning an older event
        # must not hide a newer failed scheduled event.
        return max(runs,key=lambda r:timestamp(r.get('created_at') or r['run_started_at']),default=None)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):return None


def scheduled_line(run):
    if not run:return 'нет подтверждённых сведений'
    if isinstance(run,str):return timestamp(run).astimezone(timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК')+'; статус не подтверждён'
    from pilot.review_queue import safe_link
    started=run.get('run_started_at') or run.get('created_at')
    when=timestamp(started).astimezone(timezone(timedelta(hours=3))).strftime('%d.%m.%Y %H:%M МСК') if started else 'время не подтверждено'
    result=run.get('conclusion');status=run.get('status')
    states={'failure':'завершился с ошибкой','cancelled':'отменён','timed_out':'превышено время выполнения',
            'success':'успешно завершён','action_required':'требует действия','startup_failure':'ошибка запуска',
            'stale':'остановлен как устаревший','skipped':'пропущен','neutral':'завершён без подтверждённого успеха'}
    if status in ('queued','requested','waiting','pending'):label='ожидает выполнения'
    elif status=='in_progress':label='выполняется; итог ещё неизвестен'
    else:label=states.get(result,'итог не подтверждён')
    url=safe_link(run.get('html_url',''))
    return f"{when} — **{label}**"+(f' ([запуск]({url}))' if url else '')


def _prepare_numbered(queue, before, day, *, applied=(), attention=(), failures=(), last_scheduled=None,
            files=None, baselines=None, automatic=(), owner_changes=(), in_progress=()):
    from pilot.review_queue import FIELD_NAMES, safe_link, table_cell as raw_cell
    def table_cell(text):
        return raw_cell(text).replace('@', '@\u200b')
    state = fresh_state(before)
    if day in state['days'] and state['days'][day].get('body'):
        return state, state['days'][day]
    applied=unique_applied(applied)
    automatic_items={}
    for change in applied:
        if change.get('origin')=='automatic' and change.get('auto_key') and change.get('change_digest'):
            token='rollback:'+digest([change.get('auto_key'),change.get('change_digest')])
            if token not in state['numbers']:
                state['numbers'][token]=state['next_number'];state['next_number']+=1
            change['number']=state['numbers'][token]
            automatic_items[str(change['number'])]=deepcopy(change)
    all_questions, executor_items, documents = decision_inbox(queue,day,failures=failures,
        files=files,baselines=baselines,automatic=automatic,in_progress=in_progress)
    limit=max(0,3-len(queue.get('autopilot',{}).get('conflict_questions',[])[:3]))
    questions = all_questions[:limit]
    deferred = {r['id']:dict(revision=r['revision']) for r in all_questions[limit:]}
    # Source failures and unfinished bot checks belong to the executor, not the
    # owner's decision inbox. No message if there is no decision or applied news.
    conflict_questions=queue.get('autopilot',{}).get('conflict_questions',[])[:3]
    if queue.get('autopilot',{}).get('policy_version')==2:questions=[]
    source_alerts=[a for a in attention if isinstance(a,dict) and a.get('source_outage')]
    attention=[a for a in attention if a not in source_alerts]
    news = bool(questions or applied or conflict_questions or source_alerts or attention)
    snapshot = dict(day=day, items={}, automatic_items=automatic_items, applied=list(applied), failures=sorted(failures),last_scheduled=deepcopy(last_scheduled),
                    executor_items=executor_items, ready_count=len(all_questions), deferred_items=deferred, body='')
    if news:
        lines = [f'Календарь: сводка за {day}', '']+applied_lines(applied)
        if source_alerts:
            lines += ['**Сбои источников уровня А — исполнителю**','']
            for a in source_alerts:lines += [f"- {table_cell(a['race'])}: источник не читается {a['hours']} ч. [Источник]({safe_link(a['url'])})."]
            lines += ['']
        if automatic_items:lines += ['Откат: `откатить 3, 5` — укажите номера автоматических правок. Бот создаст PR обратных изменений; повторное применение того же значения источника блокируется.','']
        if questions:lines += ['', '**Ждёт вашего решения**', '']
        if conflict_questions:
            lines += ['**Вопросы по длительным конфликтам первоисточников**','']
            for c in conflict_questions:
                lines += [f"- {table_cell(c['race'])}: источники расходятся с {c['conflict_since']}. Текущее значение в каталоге сохраняется. Какому источнику доверять в дальнейшем?",'']
        if questions:
            lines += ['Каждая строка — готовая правка календаря. **Принять** — разрешить именно эту правку: '
                      'бот ещё раз проверит источник и создаст PR; при зелёных проверках и включённом '
                      'автопринятии он сольёт PR. **Отклонить** — оставить данные календаря прежними '
                      'и записать отклонение этой версии предложения через PR. '
                      'Рекомендация — подсказка, а не предмет принятия. '
                      'Без ответа предложение остаётся открытым.', '',
                      '| № | Забег / дистанция | Предлагаемое действие | Было | Стало после принятия | Источники | Почему спрашиваем / рекомендация |',
                      '| --- | --- | --- | --- | --- | --- | --- |']
        for index,row in enumerate(questions):
            identity = digest([row['id'], row['revision']])
            number = state['numbers'].get(identity,state['next_number'])
            proof = []
            for evidence in row['observations']:
                url = safe_link(evidence.get('url', ''))
                if url and evidence['value'] == row.get('proposed'):
                    text = f'[источник]({url})'
                else:
                    text = f"{value(evidence['value'])} ([источник]({url}))" if url else value(evidence['value'])
                if text not in proof:
                    proof.append(text)
            label = subject(row)
            action_names = {'price_rub': 'Изменить взнос, ₽', 'price_until': 'Изменить срок действия цены',
                            'registration': 'Изменить статус регистрации', 'date_range': 'Изменить даты забега',
                            'slot_start': 'Изменить время старта', 'time_limit_min': 'Изменить лимит времени, мин',
                            'km': 'Изменить длину дистанции, км', 'distances_km': 'Изменить список дистанций, км',
                            'course_addition': 'Добавить подтверждённую дистанцию'}
            if row['field'] == 'date_range' and (row.get('proposal_evidence') or {}).get('move_single_day_courses'):
                action_names['date_range'] = 'Перенести день забега и его дистанций; часы и ID сохранить'
            if row['field']=='km' and (row.get('proposal_evidence') or {}).get('name_change'):
                action_names['km']='Изменить длину и соответствующее название; ID сохранить'
            why_owner = next((c['reason'] for c in owner_changes if matches_change(row, c) and c.get('reason')),
                             'Требуется ваше согласие на эту правку календаря')
            if why_owner == 'Нет цены площадки регистрации':
                why_owner = ('Цена подтверждена положением, но не площадкой регистрации; '
                             'поэтому автоматическое принятие без вашего согласия не разрешено')
            if row['field'] == 'course_addition':
                why_owner = 'Добавление дистанции требует вашего явного согласия'
            # Table cells keep literal permanent numbers, including gaps.
            proposed = change_value(row,True) if row.get('proposed') is not None else 'Нет однозначного значения'
            previous = 'Дистанции нет в календаре' if row['field'] == 'course_addition' else change_value(row)
            block = [f"| **{number}** | {value(label)} | "
                     f"{table_cell(action_names[row['field']])} | "
                     f"{previous} | {proposed} | {'; '.join(proof) or '—'} | "
                     f"{table_cell(why_owner)}. Рекомендуется {recommendation(row, day=day, failures=failures)} |"]
            if sum(map(len, lines + block)) > 48000:
                deferred.update({r['id']:dict(revision=r['revision']) for r in questions[index:]})
                lines += ['', 'Остальные вопросы остаются в полной очереди; они не получили номеров этой сводки.', '']
                break
            if identity not in state['numbers']:
                state['numbers'][identity] = number
                state['next_number'] += 1
            lines += block
            snapshot['items'][str(number)] = dict(id=row['id'], revision=row['revision'])
        lines += ['']
        if deferred:
            lines += [f'Ещё готовых правок в очереди — {len(deferred)}. В одной сводке не больше 3 вопросов; '
                      'остальные появятся в следующих сводках после свежей проверки.','']
        if not questions:
            lines += ['Новых вопросов к вам нет.', '']
        last = scheduled_line(last_scheduled)
        lines += ['**Не требует решения:** '
                  f'на разборе исполнителя — {len(executor_items)} (в том числе документов — {len(documents)}); '
                  f'сбоев источников — {len(failures)}; последний плановый запуск на момент подготовки — {last}.', '']
        if questions:
            lines += ['Ответьте отдельным комментарием: `принять НОМЕРА` или `отклонить НОМЕРА`, '
                      'перечислив номера из таблицы через запятую. Номера закреплены за вопросом '
                      'и его редакцией и не выдаются другим вопросам.', '']
        snapshot['snapshot_id'] = digest({k: snapshot[k] for k in ('day', 'items', 'applied', 'failures','last_scheduled')})
        snapshot['body'] = f"<!-- catalog-digest:{snapshot['snapshot_id']} -->\n\n" + '\n'.join(lines)
    state['days'][day] = snapshot
    for old in sorted(state['days'])[:-90]:
        del state['days'][old]
    return state, snapshot


def prepare(queue,before,day,*,repo=None,proposals=(),notices=(),**options):
    """Keep exact question/rollback allocation; render only new snapshots as news."""
    from pilot.daily_news import render,full_document
    from datetime import date
    date.fromisoformat(day)
    if before and before.get('days',{}).get(day,{}).get('body'):
        state=fresh_state(before)
        return state,state['days'][day]
    state,snapshot=_prepare_numbered(queue,before,day,**options)
    snapshot['format_version']=3
    snapshot['conflict_questions']=deepcopy(queue.get('autopilot',{}).get('conflict_questions',[])[:3])
    snapshot['question_count']=len(snapshot['items'])+len(snapshot['conflict_questions'])
    snapshot['failed_auto_prs']=[deepcopy(a) for a in options.get('attention',[]) if isinstance(a,dict) and not a.get('source_outage') and a.get('url') and (a.get('failed_checks') or failed_checks(a))]
    snapshot['source_alerts']=[deepcopy(a) for a in options.get('attention',[]) if isinstance(a,dict) and a.get('source_outage') and a.get('hours',0)>48]
    if abroad := queue.get('abroad_date_alerts'):
        snapshot['abroad_date_alerts'] = deepcopy(abroad)
    # Находка по всей карточке попадает в сводку один раз: снова — только если пропавшее изменилось.
    from pilot import abroad_card
    found = abroad_card.findings(queue.get('abroad_card_alerts', {}))
    seen = next((state['days'][d]['abroad_card_seen'] for d in sorted(state['days'], reverse=True)
                 if d < day and 'abroad_card_seen' in state['days'][d]), {})
    snapshot['abroad_card_seen'] = {rid: abroad_card.signature(item) for rid, item in found.items()}
    changed = {rid: item for rid, item in found.items() if seen.get(rid) != snapshot['abroad_card_seen'][rid]}
    if changed:
        snapshot['abroad_card_alerts'] = changed
    if proposals:snapshot['pending_proposals']=deepcopy(list(proposals))  # открытые заявки участников
    # Preserve the already preflighted canonical question rows and permanent IDs.
    question_rows=[line for line in snapshot['body'].splitlines() if line.startswith(('| № |','| --- |','| **'))]
    # Справка, а не вопрос: не входит в items и question_count.
    if notices:snapshot['regulation_notices']=deepcopy(list(notices))
    meaningful=bool(snapshot['items'] or snapshot['conflict_questions'] or snapshot['applied'] or snapshot['source_alerts'] or snapshot['failed_auto_prs'] or abroad or changed or proposals or notices)
    if not meaningful:
        snapshot['body']=''
        return state,snapshot
    details={}
    if options.get('files'):
        details=json.loads(options['files']['work/race_details.json'].lstrip('\ufeff'))
    for row in snapshot['applied']:
        detail=details.get(row['race'],{})
        row['currently_unavailable']=bool(detail.get('cancelled') or detail.get('retiredRace'))
        if detail.get('currency','RUB')!='RUB':row['currency']=detail['currency']
        public=detail.get('regUrl')
        if row['field']=='race_addition' and row['new']:public=row['new']['detail'].get('regUrl') or public
        if public:row['public_url']=public
    repo=repo or os.environ.get('GITHUB_REPOSITORY') or 'echernyshevskiy/zabegi-rossii-2027'
    if snapshot['applied']:
        snapshot['full_changes_path']='daily-changes/'+day+'.md'
        snapshot['full_changes_text']=full_document(snapshot)
        snapshot['full_changes_digest']=digest(snapshot['full_changes_text'])
    body=render(snapshot,question_rows,repo)
    if len(body)>47000:body=render(snapshot,question_rows,repo,detail_limit=5)
    if len(body)>48000:body=render(snapshot,question_rows,repo,detail_limit=0)
    if len(body)>48000:raise ValueError('Сводка не помещается в комментарий; публикация остановлена')
    snapshot['snapshot_id']=digest({k:v for k,v in snapshot.items() if k not in ('body','snapshot_id')})
    snapshot['body']=f"<!-- catalog-digest:{snapshot['snapshot_id']} -->\n\n"+body
    return state,snapshot


def resolve_numbers(queue, comment, state, posted, created_at):
    match = re.fullmatch(r'(принять|отклонить)\s+(\d+(?:\s*,\s*\d+)*)', comment.strip(), re.I)
    if not match:
        return None
    day = moscow_day(created_at).isoformat()
    snapshot = state.get('days', {}).get(day)
    if not snapshot or not snapshot.get('body'):
        raise ValueError('Для этого дня нет опубликованной сводки. Используйте полный ID из очереди.')
    published = [p for p in posted if trusted_comment(p)
                 and p['body'].replace('\r\n', '\n').strip() == snapshot['body'].replace('\r\n', '\n').strip()
                 and timestamp(p['created_at']) <= timestamp(created_at)]
    if not published:
        raise ValueError('Сводка ещё не опубликована или была изменена; короткие номера не применены.')
    numbers = list(dict.fromkeys(re.findall(r'\d+', match.group(2))))
    rows = []
    for number in numbers:
        selected = snapshot['items'].get(number)
        if not selected:
            raise ValueError('Такого номера нет в сводке этого дня; вчерашний номер не применяется к другому вопросу.')
        row = queue['entries'].get(selected['id'])
        if not row or row['revision'] != selected['revision'] or row['status'] != 'pending':
            raise ValueError('Вопрос обновился или уже решён. Старое решение не применено; он появится в следующей сводке.')
        rows.append(row)
    return match.group(1).lower(), rows


def recent_changes(repo, auto_state, owner_state, now, reported=None,*,include_editorial=False,reported_editorial=()):
    """Read actual merges, not just prepared plans; include red pending auto PRs."""
    applied, attention = [], []
    since = now - timedelta(days=1)
    def append_changes(kind,plan,url,automatic):
        origin='owner' if kind=='owner' else 'automatic' if automatic else 'manual'
        if origin!='automatic' and plan.get('merged_at') and not since<=timestamp(plan['merged_at'])<=now:return
        selected={r.get('id'):r for r in plan.get('selected',[])}
        for change in plan.get('changes',[]):
            row=dict(change,url=url,origin=origin,merged_at=plan.get('merged_at'))
            if kind=='auto':
                row.update(auto_key=key,change_digest=digest(change))
                if automatic and reported is not None and digest([key,row['change_digest']]) in reported:continue
            source=selected.get(row.get('id'),{})
            if not row.get('subject') and source.get('subject'):row['subject']=source['subject']
            slot=(source.get('proposal_evidence') or {}).get('slot_id')
            if row.get('slot_id') is None and slot is not None:row['slot_id']=slot
            applied.append(row)
    for kind, state in [('auto', auto_state), ('owner', owner_state)]:
        for key, plan in state.get('proposals', {}).items():
            if plan.get('outcome') == 'closed':
                continue
            if plan.get('outcome') == 'merged':
                if not (kind=='auto' and reported is not None) and not since <= timestamp(plan['merged_at']) <= now:
                    continue
                if type(plan.get('merged_automatically')) is bool:
                    append_changes(kind,plan,plan['url'],plan['merged_automatically'])
                    continue
            branch = ('pilot/auto-' + key) if kind == 'auto' else plan['branch']
            prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', branch,
                                     '--state', 'all', '--json', 'url,state,mergedAt,mergedBy,author,statusCheckRollup'))
            for pr in prs:
                author, merger = pr.get('author') or {}, pr.get('mergedBy') or {}
                def login(actor):
                    return actor.get('login', '').removeprefix('app/').removesuffix('[bot]')
                automatic = bool(author.get('is_bot') and merger.get('is_bot') and login(author) == login(merger))
                if pr.get('mergedAt'):
                    plan.update(outcome='merged', merged_at=pr['mergedAt'], url=pr['url'], merged_automatically=automatic)
                elif pr['state'] == 'CLOSED':
                    plan['outcome'] = 'closed'
                elif pr['state'] == 'OPEN':
                    plan.update(outcome='open', url=pr['url'])
                if pr.get('mergedAt') and ((kind=='auto' and reported is not None) or since <= timestamp(pr['mergedAt']) <= now):
                    append_changes(kind,plan,pr['url'],automatic)
                elif pr['state'] == 'OPEN':
                    from pilot.pr_checks import failed
                    checks=failed(pr)
                    if checks:attention.append(dict(pr,failed_checks=checks,automatic_pr=kind=='auto'))

    if include_editorial:
        from pilot.daily_news import editorial_changes,editorial_key
        covered={p['url'] for journal in (auto_state,owner_state) for p in journal.get('proposals',{}).values() if p.get('outcome')=='merged' and p.get('url')}
        covered.update(r['url'] for r in applied)
        applied.extend(r for r in editorial_changes(repo,now,covered) if editorial_key(r) not in reported_editorial)
    return unique_applied(applied),list({r['url']:r for r in attention}.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'publish', 'reply'])
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY'))
    parser.add_argument('--comment-id', type=int)
    parser.add_argument('--out-dir', type=Path, default=Path('.pilot'))
    args = parser.parse_args()
    folder = args.out_dir
    def read(name, default):
        path = folder / name
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    if args.mode == 'prepare':
        report = read('report.json', {})
        now = datetime.now(timezone.utc)
        owner_state = read('previous-owner-state.json', dict(version=1, proposals={}, latest={}))
        previous_digests=read('previous-digests.json',None)
        if previous_digests is not None:
            posted_bodies={p['body'].replace('\r\n','\n').strip() for p in comments(args.repo) if trusted_comment(p)}
            reported=set(previous_digests.get('reported_automatic',[]))
            editorial_reported=set(previous_digests.get('reported_editorial',[]))
            for snap in previous_digests.get('days',{}).values():
                if snap.get('body','').replace('\r\n','\n').strip() in posted_bodies:
                    reported.update(digest([c['auto_key'],c['change_digest']]) for c in snap.get('automatic_items',{}).values())
                    from pilot.daily_news import editorial_key
                    editorial_reported.update(editorial_key(c) for c in snap.get('applied',[]) if c.get('origin') in ('manual','unconfirmed'))
            previous_digests['reported_automatic']=sorted(reported)
            previous_digests['reported_editorial']=sorted(editorial_reported)
        else:reported=set();editorial_reported=set()
        from pilot import regulation_notice
        shown=[snap for snap in (previous_digests or {}).get('days',{}).values()
               if snap.get('body') and snap['body'].replace('\r\n','\n').strip() in posted_bodies] if previous_digests is not None else []
        notices=regulation_notice.due(read('documents.json',{}).get('notices',[]),shown,report['day'])
        applied, attention = recent_changes(args.repo, read('auto-state.json', {}), owner_state, now,reported=reported,include_editorial=True,reported_editorial=editorial_reported)
        (folder / 'owner-state.json').write_text(json.dumps(owner_state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        attention += [dict(a,source_outage=True) for a in read('tier-health.json',{}).get('alerts',[])]
        last_run=last_scheduled_run(args.repo)
        from pilot.owner_decisions import base_data
        files, baselines = base_data('HEAD')
        preview = read('auto-preview.json', {})
        from pilot.proposal_queue import load as load_proposals, pending
        state, snapshot = prepare(read('review-state.json', {}), previous_digests,
            report['day'],repo=args.repo, applied=applied, attention=attention,
            proposals=pending(load_proposals(folder / 'proposals.json'), now, read('new-races.json', {})),
            notices=notices,
            failures=sorted(r['url'] for r in report['sources'] if 'error' in r),
            last_scheduled=last_run,
            files=files, baselines=baselines, automatic=preview.get('automatic', []),
            owner_changes=preview.get('owner', []),
            in_progress=[row for plan in owner_state.get('proposals', {}).values()
                         if plan.get('outcome') == 'open' for row in plan['selected']])
        queue = read('review-state.json', {})
        write_executor_queue(folder, queue, snapshot.get('executor_items', {}))
        (folder / 'daily-digests.json').write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        (folder / 'daily-digest.md').write_text(snapshot['body'], encoding='utf-8')
        if snapshot.get('format_version')==3 and snapshot.get('full_changes_path'):
            from pilot.daily_news import full_document
            full=full_document(snapshot)
            if digest(full)!=snapshot['full_changes_digest']:raise ValueError('Полный список правок изменился')
            from datetime import date
            day_name=date.fromisoformat(report['day']).isoformat()
            if snapshot['day']!=day_name or snapshot['full_changes_path']!='daily-changes/'+day_name+'.md':raise ValueError('Неверный путь полного списка')
            path=folder/'daily-changes'/(day_name+'.md');path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(full,encoding='utf-8')
    elif args.mode == 'publish':
        state = read('daily-digests.json', {})
        snapshot = state.get('days', {}).get(moscow_day(datetime.now(timezone.utc).isoformat()).isoformat(), {})
        if not snapshot.get('body'):
            print('Нет новостей; комментарий не публикуется.')
            return
        # A repeated morning/manual run cannot send a second daily comment.
        day = snapshot['day']
        for row in comments(args.repo):
            if trusted_comment(row) and MARKER.search(row['body']) and moscow_day(row['created_at']).isoformat() == day:
                print('Сводка за сегодня уже опубликована.')
                return
        from pilot.daily_news import verify_full_changes
        verify_full_changes(snapshot,lambda path:command('git','show','FETCH_HEAD:'+path))
        issue = api(f'repos/{args.repo}/issues/{ISSUE}')
        if issue['state'] != 'open' or '<!-- catalog-review -->' not in (issue.get('body') or ''):
            raise ValueError('Не подтверждена постоянная задача сводки')
        text = ('<!-- catalog-review -->\n\nНовости календаря: новые старты, открытия регистрации и автоматические изменения. Номера автоматических правок поддерживают `откатить 3, 5`. '
                'После сводки отвечайте `принять 1, 3` или `отклонить 2` с её номерами. '
                'Бот перепроверит источники и предложит решение вместе с изменениями одним PR. '
                'Полные ID из очереди также работают.\n\n'
                f'[Полная очередь](https://github.com/{args.repo}/blob/pilot/review-state/README.md). '
                'Свои PR исполнитель не сливает; задача остаётся открытой.')
        write('PATCH', f'repos/{args.repo}/issues/{ISSUE}', dict(title='Календарь: сводка и решения', body=text))
        print(post_once(args.repo, f"<!-- catalog-digest:{snapshot['snapshot_id']} -->", snapshot['body']))
    else:
        if not args.comment_id:
            raise ValueError('Нужен номер комментария')
        path = folder / 'owner-feedback.md'
        if path.exists() and path.read_text(encoding='utf-8').strip():
            print(post_once(args.repo, f'<!-- catalog-owner-reply:{args.comment_id} -->', path.read_text(encoding='utf-8')))


if __name__ == '__main__':
    main()
