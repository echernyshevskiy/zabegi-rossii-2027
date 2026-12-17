"""Generate an owner report from trusted configuration and saved collector data.

This module never changes catalogue data, policy, variables or repository settings.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from pilot.auto_apply import MOSCOW, ALLOWED
from pilot.auto_apply_replay import role
from pilot.check_sources import ROOT, SOURCE_REGISTRY, configured_sources, load_baselines, reviewed_regulations
from pilot.document_schedule import definitions
from pilot.field_coverage import capabilities
from pilot.review_queue import table_cell

FIELDS = {'dates':'Даты', 'registration':'Регистрация', 'prices':'Цены',
          'distances':'Дистанции', 'times':'Время старта', 'limits':'Лимиты времени'}
KINDS = {'dates':'date_range','distances':'course_inventory','registration':'registration', 'prices':'price_rub', 'times':'slot_start', 'limits':'time_limit_min'}
PLATFORMS = {'events.run-rus.com':'RussiaRunning', 'reg.russiarunning.com':'RussiaRunning',
             'reg.topliga.ru':'RussiaRunning', 'myrace.info':'MyRace', 'toplist.run':'TopList',
             'racetime.online':'Limetime', 'reg.o-time.ru':'O-time', 'reg.place':'REGPLACE'}


def platform(url):
    host=(urlsplit(url or '').hostname or '').lower().removeprefix('www.')
    return PLATFORMS.get(host,host)


def priority_rows(rows, config, *, strict=True):
    from work.organizer_data import OrganizerRegistry
    registry=OrganizerRegistry.load()
    groups=defaultdict(dict)
    for row in rows:
        entries=registry.resolve(row['organizer']) or [dict(name='Не указан')]
        for entry in entries:
            name=config.get('aliases',{}).get(entry['name'],entry['name'])
            groups[name][row['id']]=row
    groups={name:list(races.values()) for name,races in groups.items()}
    unknown=(set(config['include']) | set(config['exclude']))-groups.keys()
    if strict and unknown:
        raise ValueError('Приоритет ссылается на отсутствующего организатора: '+', '.join(sorted(unknown)))
    result=[]
    for name, races in groups.items():
        tier=(len(races)>=config['minimum_races'] or name in config['include']) and name not in config['exclude'] and name!='Не указан'
        result.append(dict(name=name,races=races,tier=tier))
    return sorted(result,key=lambda r:(-len(r['races']),r['name']))


def auto_capable(field, sources, race, registry, schedules=None):
    """Configured policy route, not a promise that every future value is eligible."""
    from pilot.autopilot import source_rank
    if field not in FIELDS:return False
    if field=='distances':return any(source_rank(source.key,source.url,registry)==1 and 'course_inventory' in source.checks for source in sources)
    return any(source_rank(source.key,source.url,registry) in (1,2) for source in sources)


def build(rows, baselines, sources, documents, config, *, day, enabled='unknown', queue=None, queue_sha='', coverage=None, auto_state=None,new_races=None,tier_health=None):
    active=defaultdict(list)
    for source in sources:
        if source.race in baselines:
            active[source.race].append(source)
    counts={}
    for field in FIELDS:
        buckets=Counter(auto=0,proposal=0,untracked=0)
        for name,race in baselines.items():
            checks=[s for s in active[name] if field in capabilities(s,documents)]
            bucket=('auto' if enabled=='on' and auto_capable(field,checks,race,SOURCE_REGISTRY)
                    else 'proposal' if checks else 'untracked')
            buckets[bucket]+=1
        counts[field]=dict(buckets)
    organizers=priority_rows(rows,config)
    platforms=defaultdict(list)
    for row in rows:
        platforms[platform(row['reg_url']) or 'Ссылка регистрации не указана'].append(row)
    platform_rows=[]
    tier_ids={r['id'] for g in organizers if g['tier'] for r in g['races']}
    for name,races in platforms.items():
        matched={r['id']:[s for s in active[r['name']] if name==platform(s.url)] for r in races if r['reg_url']}
        checked=lambda field:sum(any(field in s.checks for s in matched.get(r['id'],[])) for r in races)
        platform_rows.append(dict(name=name,count=len(races),tier=sum(r['id'] in tier_ids for r in races),
                                  read=sum(bool(matched.get(r['id'])) for r in races),
                                  prices=checked('price_rub'),registration=checked('registration')))
    return dict(day=day,total=len(rows),enabled=enabled,counts=counts,organizers=organizers,
                platforms=sorted(platform_rows,key=lambda r:(-r['count'],r['name'])),config=config,
                active=active,queue=queue,queue_sha=queue_sha,coverage=coverage,auto_state=auto_state,new_races=new_races,tier_health=tier_health)


def render(data):
    c=data['counts'];total=data['total'];config=data['config']
    pending=[r for r in (data.get('queue') or {}).get('entries',{}).values() if r['status']=='pending']
    categories=Counter(r.get('category') for r in pending)
    lines=['# Что в календаре обновляется само','',
        f"Срез на **{data['day']} МСК**. В календаре **{total} стартов**. `AUTO_APPLY`: **{data['enabled']}**.",
        'Страница создаётся сборщиком; еженедельный итог готовит её новую версию в отдельном PR. '
        'Версия в main меняется после слияния владельцем. Политика и данные календаря этим отчётом не меняются.','',
        '## Обновление по полям','',
        'Числа — старты, каждый учитывается в одном столбце. «Обновляется само» означает, что настроен путь '
        'автоматического применения при соблюдении текущих правил; это не число уже внесённых правок '
        'и не гарантия для любой дистанции. «Только предлагается» — чтение настроено, автоматический путь '
        'для поля не подключён либо выключен. «Не отслеживается» — чтение этого поля не настроено.','',
        '| Поле | Обновляется само, условно | Только предлагается | Не отслеживается |',
        '|---|---:|---:|---:|']
    for key,title in FIELDS.items():
        n=c[key];lines.append(f"| {title} | {n['auto']} | {n['proposal']} | {n['untracked']} |")
    from pilot.new_races import rules as new_rules
    addition_cap=new_rules()['max_additions_per_run']
    leads=str(categories['new'])+' находок' if data.get('queue') is not None else 'Число находок неизвестно'
    lines += [f'| Новые старты | Полные карточки площадок и организаторов уровня А, до {addition_cap} за прогон | {leads} | За пределами подключённых источников: число неизвестно |','',
        'Для новых стартов нет конечного числа всех возможных событий, поэтому доля от каталога не вычисляется. '
        'Точные числа находок приведены ниже по сохранённой очереди.','',
        'Первоисточник — площадка регистрации или официальный сайт — применяется автоматически при точной привязке. '
        'Более свежий первоисточник побеждает при конфликте, на сайте остаётся пометка. '
        'Агрегатор не блокирует первоисточник; сведения только агрегатора показываются с подписью. '
        'В строке дистанций автоматический путь означает добавление точно связанной новой дистанции по полному составу площадки. '
        'Положения вспомогательные и не блокируют обновление. Однозначные часы и лимиты из свежего положения допускаются при точной дистанции, текущей ссылке первоисточника и совпадающей дате; площадка имеет приоритет. Нечитаемое и спорное — в недельный список исполнителя, без вопроса владельцу; на старт 15 минут, затем пометка и отсрочка на неделю. Время и лимиты могут заменяться; '
        'цена может снижаться или становиться бесплатной. Новая дистанция добавляется, если до старта больше 14 дней. '
        'Исчезновение из источника даёт пометку, без удаления. Отмена требует прямого первичного указания. '
        'Лимиты: 60 полей за прогон, 15 фактов на старт (цена, срок и расписание одной дистанции — один тариф); выключатель AUTO_APPLY и четыре обязательные проверки сохраняются. '
        'Для фактически слитых правок в сводке есть номера и команда «откатить».','',
        f"**Чтение цен: {c['prices']['auto']+c['prices']['proposal']}/{total} "
        f"({100*(c['prices']['auto']+c['prices']['proposal'])/total:.1f}%).** Это настройка чтения, а не свежесть цен.",'']
    target=(7*total+9)//10
    missing=max(0,target-c['prices']['auto']-c['prices']['proposal'])
    lines += [f'Цель чтения цен — 70%: {target} стартов из {total}. До неё не хватает {missing}.','']
    if data.get('queue') is not None and 'executor_documents' in data['queue']:
        tasks=data['queue']['executor_documents']
        lines += [f'Документы в недельном списке исполнителя: {len(tasks)}. Они не требуют решения владельца. [Список](https://github.com/echernyshevskiy/zabegi-rossii-2027/blob/pilot/review-state/executor-documents.md).','']
    coverage=data.get('coverage')
    if coverage:
        lines += [f"Последняя сохранённая проверка: **{coverage['day']}**; в её каталоге {coverage['races_count']} стартов. "
                  'Она может отставать от текущей main. Настройка источника не доказывает успешное чтение.', '']
    queue=data.get('queue')
    if queue is not None:
        pending=[r for r in queue['entries'].values() if r['status']=='pending']
        categories=Counter(r.get('category') for r in pending)
        date_conflicts=sum(r['field']=='date_range' and r.get('category')!='new' for r in pending)
        lines += [f"Открытая очередь: **{len(pending)}**; находки новых стартов: **{categories['new']}**; "
                  f"расхождения дат: **{date_conflicts}**.", '']
    if data.get('tier_health'):
        h=data['tier_health']
        lines += [f"Уровень А: оба поля проверены не старше 3 суток у {h['fresh_prices_and_registration']}/{h['total_tier_a']} ({h['fresh_share']}%). Цель — 95%. Проверка части дистанций не считается полной.",f"Сбоев источников дольше 48 часов: {len(h.get('alerts',[]))}; это работа исполнителя, не вопрос владельцу.",'']
    if data.get('new_races'):
        counts=data['new_races'].get('counts',{})
        lines += [f"Новые находки: автоплан — {counts.get('automatic',0)}, недельный список — {counts.get('weekly',0)}, закрыто по правилам — {counts.get('closed',0)}. Автоплан ещё не означает слияние.",'[Найдено, не добавлено](https://github.com/echernyshevskiy/zabegi-rossii-2027/blob/pilot/review-state/new-races.md). Критерии: `pilot/new_race_rules.json`.','']
    auto=data.get('auto_state')
    if auto is not None:
        merged=[p for p in auto['proposals'].values() if p.get('outcome')=='merged']
        lines += [f"В журнале подтверждено автоматически слитых правок: **{sum(len(p['changes']) for p in merged)}** "
                  f"в {len(merged)} PR за всю сохранённую историю. Подготовленные предложения сюда не входят.", '']
    if data['queue_sha']:
        base='https://github.com/echernyshevskiy/zabegi-rossii-2027'
        lines += [f"[Снимок очереди и проверки]({base}/tree/{data['queue_sha']}) · "
                  f"[Подробное покрытие]({base}/blob/{data['queue_sha']}/coverage.md)", '']
    lines += ['## Организаторы и предлагаемый уровень А','',config['rule'],
        'Статус списка: **предложение**. Настройки и пояснения: [organizer_priorities.json](pilot/organizer_priorities.json). '
        'Порог, варианты названий, включения и исключения редактируются без изменения кода. '
        'Названия берутся из единого реестра work/organizers.json, как на сайте. Настоящие соорганизаторы учитываются отдельно; один старт может входить в несколько строк. '
        'В таблице показано настроенное чтение хотя бы одного поля; это не охват всех полей.', '',
        '| Организатор | Стартов | Читается автоматически | Уровень А | Пояснение |', '|---|---:|---:|---|---|']
    for group in data['organizers']:
        name=group['name'];races=group['races'];read=sum(bool(data['active'][r['name']]) for r in races)
        lines.append(f"| {table_cell(name)} | {len(races)} | {read}/{len(races)} | "
                     f"{'предложен' if group['tier'] else '—'} | {table_cell(config['notes'].get(name,''))} |")
    lines += ['', '## Площадки регистрации','',
        'Группировка по явной ссылке регистрации в карточке, один старт — одна площадка. '
        'RussiaRunning объединяет events.run-rus.com, reg.russiarunning.com и reg.topliga.ru. '
        'Домен иной страницы не считается площадкой регистрации без ссылки в карточке. '
        'Чтение календаря площадки для поиска новых стартов не засчитывается как чтение карточки.', '',
        '| Площадка | Стартов | Из них уровень А | Читается автоматически | Цены | Статус регистрации |',
        '|---|---:|---:|---:|---:|---:|']
    for r in data['platforms']:
        lines.append(f"| {table_cell(r['name'])} | {r['count']} | {r['tier']} | {r['read']}/{r['count']} | {r['prices']} | {r['registration']} |")
    lines += ['', 'Источник подсчёта: work/races.txt, work/race_details.json, pilot/source_registry.json, '
        'профили положений и текущая политика pilot/auto_apply.py. Новые адаптеры и новая политика в этапе 0 не включаются.', '']
    if 'card_completeness' in data:
        from pilot.card_completeness import render as render_completeness
        lines.append(render_completeness(data['card_completeness']))
    return '\n'.join(lines)


def generate(output, *, enabled='unknown', state_ref=None, day=None, saved=None):
    from pilot.review_transport import read_git_json, command
    details=json.loads((ROOT/'work/race_details.json').read_text(encoding='utf-8-sig'))
    rows=[]
    for row in csv.reader((ROOT/'work/races.txt').read_text(encoding='utf-8-sig').splitlines(),delimiter='|',quoting=csv.QUOTE_NONE):
        if row and not row[0].startswith('#') and not details.get(row[8],{}).get('retiredRace'):
            rows.append(dict(id=int(row[0]),name=row[8],organizer=details.get(row[8],{}).get('organizer',row[10]),reg_url=details.get(row[8],{}).get('regUrl')))
    baselines=load_baselines()
    config=json.loads((ROOT/'pilot/organizer_priorities.json').read_text(encoding='utf-8'))
    enabled=enabled if enabled in ('on','off') else 'unknown'
    saved=dict(saved or {});sha=''
    if state_ref:
        sha=command('git','rev-parse',state_ref)
        saved={key:read_git_json(sha,path,{} if key in ('new_races','tier_health') else None) for key,path in [('queue','queue.json'),('coverage','coverage.json'),('auto_state','auto-state.json'),('new_races','new-races.json'),('tier_health','tier-health.json')]}
    if saved.get('tier_health'):
        from pilot.tier_monitor import update as assess_tier
        saved['tier_health']=assess_tier({},baselines,saved['tier_health'])
    data=build(rows,baselines,(*configured_sources(baselines),*definitions(baselines)),reviewed_regulations(),config,
               day=day or datetime.now(MOSCOW).date().isoformat(),enabled=enabled,queue_sha=sha,**saved)
    from pilot.card_completeness import build as completeness, load_reviewed
    from pilot.weekly_digest import catalogue
    races = catalogue((ROOT/'work/races.txt').read_text(encoding='utf-8-sig'), details)
    inventory = read_git_json(sha, 'course-inventory.json', {}) if sha else {}
    data['card_completeness'] = completeness(races, configured_sources(baselines), reviewed_regulations(),
                                             day=data['day'], queue=data['queue'], inventory=inventory,
                                             reviewed=load_reviewed(ROOT))
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(render(data),encoding='utf-8')
    return data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('.pilot/OWNER-AUTOMATION.md'))
    parser.add_argument('--auto-apply',default=os.environ.get('AUTO_APPLY','unknown'))
    parser.add_argument('--state-ref')
    args=parser.parse_args()
    generate(args.output,enabled=args.auto_apply,state_ref=args.state_ref)


if __name__=='__main__':
    main()
