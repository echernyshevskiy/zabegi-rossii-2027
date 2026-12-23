"""Prepare, publish and finish immutable data-only PRs from the approved policy.

Only trusted main code runs here. PR files are read as data, never checked out.
The policy stays pure; GitHub writes happen only in publish/finish.
"""
import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

from pilot.auto_apply import (RUN_LIMIT, classify, digest, identity, moscow_day, moscow_time, read_in_run,
                              reason, rollback_blocks, value_key)

FILES = ('work/race_details.json', 'work/races.txt')
REQUIRED = {'build-and-test', 'Current catalogue prices', 'Current registration status',
            'Current schedule and course facts'}
PR_FIELDS = ('number,url,state,isDraft,author,headRefName,headRefOid,baseRefName,baseRefOid,'
             'isCrossRepository,mergeStateStatus,autoMergeRequest,statusCheckRollup')


def command(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8', timeout=60).strip()


def api(path):
    from pilot.github_read import read
    return json.loads(read(path))


def git(*args):
    return command('git', *args)


def field_value(details, change, races=None):
    if change.get('policy_version') == 2:
        from pilot.autopilot_data import value
        return value(details, change, races)
    race = details.get(change['race'], {})
    if change['field'] == 'registration':
        return race.get('state')
    slots = [s for s in race.get('slots', []) if s.get('id') == change.get('slot_id')]
    if len(slots) != 1:
        return {'missing_or_ambiguous_course': True}
    slot = slots[0]
    if change['field'] == 'slot_start':
        return f"{slot.get('date', change['start'])} {slot['time']}" if slot.get('time') else None
    return slot.get({'price_rub': 'price', 'time_limit_min': 'limit'}[change['field']])


def load_state(value=None):
    state = deepcopy(value) if value is not None else dict(version=1, proposals={}, history=[], tracked={})
    if state.get('version') != 1 or not all(isinstance(state.get(k), t) for k, t in
                                           [('proposals', dict), ('history', list), ('tracked', dict)]):
        raise ValueError('Неизвестный формат журнала автопринятия')
    return state


def bot_pr(pr, slug, branch=None):
    return (bool(re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug))
            and pr['state'] == 'OPEN' and not pr['isDraft'] and not pr['isCrossRepository']
            and pr['baseRefName'] == 'main' and pr['author'].get('is_bot') is True
            and pr['author']['login'] in {slug + '[bot]', 'app/' + slug}
            and re.fullmatch(r'pilot/auto-[0-9a-f]{64}', pr['headRefName']) is not None
            and (branch is None or pr['headRefName'] == branch))


def inspect_history(state, head):
    for target, tracked in list(state['tracked'].items()):
        change, since = tracked['change'], tracked['since']
        subprocess.run(['git', 'merge-base', '--is-ancestor', since, head], check=True,
                       capture_output=True)
        commits = git('rev-list', '--first-parent', '--reverse', f'{since}..{head}', '--', *FILES).splitlines()
        for sha in commits:
            details = json.loads(git('show', f'{sha}:{FILES[0]}'))
            if change.get('field')=='race_addition' and details.get(change['race']) and not details[change['race']].get('retiredRace'):
                continue
            if field_value(details, change, git('show', f'{sha}:work/races.txt') if change.get('policy_version')==2 else None) != change['new']:
                state['history'].append(dict(change, kind='rollback', commit=sha))
                del state['tracked'][target]
                break
        else:
            tracked['since'] = head


def merge_position(merged, merged_at, head):
    """'inside' — слияние в истории head; 'later' — слилось уже после того, как прогон взял head.

    Прогон живёт 10–20 минут и работает на main, снятой в начале. PR сборщика мог слиться
    за это время: GitHub уже называет его коммит, а в локальной копии коммита нет (или он
    не предок head). Это не ошибка данных. Ошибка — когда слияние старше самого head, но
    предком head не является: тогда история или журнал неверны, и прогон должен краснеть.
    """
    try:
        git('merge-base', '--is-ancestor', merged, head)
        return 'inside'
    except subprocess.CalledProcessError as error:
        if error.returncode not in (1, 128):
            raise
    head_time = datetime.fromisoformat(git('show', '-s', '--format=%cI', head))
    if datetime.fromisoformat(merged_at.replace('Z', '+00:00')) >= head_time:
        return 'later'
    raise ValueError(f'Слитый PR ({merged[:12]}) старше {head[:12]}, но не входит в её историю')


def reconcile(state, repo, head):
    """Record merges, then inspect every main commit since each applied value.

    Reading every intermediate value also catches a revert followed by a reapply
    between collector runs. A squash merge is located using GitHub's merge SHA.
    A merge that landed after this run took `head` is left without an outcome and
    settled by the next run, once the merge commit is in its history.
    """
    state = load_state(state)
    inspect_history(state, head)
    owner = repo.split('/')[0]
    for key, plan in state['proposals'].items():
        if plan.get('outcome'):
            continue
        prs = api(f'repos/{repo}/pulls?state=all&head={owner}:pilot/auto-{key}&per_page=100')
        if len(prs) > 1:
            raise ValueError('Несколько PR для одного автоматического предложения')
        if not prs:
            continue
        pr = prs[0]
        if not pr.get('merged_at'):
            if pr['state'] == 'closed':
                plan['outcome'] = 'closed'
            continue
        merged = pr['merge_commit_sha']
        if merge_position(merged, pr['merged_at'], head) == 'later':
            print(f"PR {pr.get('html_url', merged)} слился после начала прогона; итог — в следующем прогоне.")
            continue
        merged_details = json.loads(git('show', f'{merged}:work/race_details.json'))
        if not all(field_value(merged_details, c, git('show', f'{merged}:work/races.txt')) == c['new'] for c in plan['changes']):
            raise ValueError('Слитый PR не совпадает с записанным предложением')
        plan.update(outcome='merged', merge_sha=merged, url=pr['html_url'], merged_at=pr['merged_at'])
        for change in plan['changes']:
            target = json.dumps(identity(change))
            # Chronology is checked below, even when another PR changed it later.
            state['tracked'][target] = dict(change=change, since=merged)
        inspect_history(state, head)
    return state


def source_history(state, observations, day):
    """Release a veto only after a fresh, concrete observation of another value."""
    state = load_state(state)
    blocked = rollback_blocks(state['history'])
    if not blocked:
        return state
    for change in observations:
        if change.get('policy_version') == 2:
            if reason(change,day=day,blocked=set()) is None and value_key(change) not in blocked and any(json.loads(k)[0]==identity(change) for k in blocked):
                state['history'].append(dict(change,kind='source_observed'))
            continue
        evidence = [e for e in change['evidence'] if not e.get('service')]
        if (not evidence or any(e.get('unavailable') or e.get('suspicious')
                                or e.get('decision') == 'review' or e['value'] != change['new']
                                or not read_in_run(e['checked_at'], day) for e in evidence)):
            continue
        if change['field'] in ('slot_start', 'time_limit_min'):
            verified = change.get('binding_verified') and any(e.get('document_verified') for e in evidence)
        else:
            verified = reason(change, day=date.fromisoformat(day), blocked=set()) is None
        if verified and any(json.loads(key)[0] == identity(change) for key in blocked) and value_key(change) not in blocked:
            state['history'].append(dict(change, kind='source_observed'))
    return state


def patch_data(changes, details, races, registry=None):
    if changes and all(c.get('policy_version') == 2 for c in changes):
        from pilot.autopilot_data import patch
        if registry is None and any(c['field'] in ('course_addition','race_addition') for c in changes):
            registry=json.loads(Path('work/distance_ids.json').read_text(encoding='utf-8-sig'))
        return patch(changes, details, races, registry)
    """Apply all or none to detached copies. Never mutate published inputs."""
    details = deepcopy(details)
    for change in changes:
        if field_value(details, change) != change['old']:
            raise ValueError('Календарь изменился после классификации')
        race = details[change['race']]
        evidence = change['evidence']
        if change['field'] == 'registration':
            proof = next(e for e in evidence if e.get('role') == 'registration' and e.get('explicit'))
            race.update(state=change['new'], registrationCheck=dict(
                on=moscow_day(proof['checked_at']).isoformat(), state=change['new'], url=proof['url']))
            continue
        matches = [s for s in race['slots'] if s.get('id') == change['slot_id']]
        if len(matches) != 1:
            raise ValueError('Постоянный номер дистанции неоднозначен')
        slot = matches[0]
        if change['field'] == 'price_rub':
            slot['price'] = change['new']
            if change.get('price_until'):
                proof = next(e for e in evidence if e.get('tariff_verified') and e.get('valid_through') == change['price_until'])
                slot.update(priceUntil=change['price_until'], priceSource=proof['url'])
            else:
                slot.pop('priceUntil', None)
                slot.pop('priceSource', None)
        elif change['field'] == 'slot_start':
            day, time = change['new'].split(' ')
            if slot.get('date', change['start']) != day:
                raise ValueError('Заполнение времени не может менять день дистанции')
            slot['time'] = time
            slot.pop('heldTime', None)
        elif change['field'] == 'time_limit_min':
            slot['limit'] = change['new']
        else:
            raise ValueError('Запрещённое поле в автоматическом наборе')
    return {'work/race_details.json': json.dumps(details, ensure_ascii=False, indent=2) + '\n',
            'work/races.txt': races}


def plan_id(plan):
    return digest(dict(base_sha=plan['base_sha'], files=plan['files'], changes=[
        [identity(c), c['old'], c['new'], c.get('price_until')] for c in plan['changes']]))


# GitHub не принимает описание PR длиннее 65 536 знаков; запас — на хвост и ссылки.
BODY_LIMIT = 60_000


def render_body(plan, run_url):
    from pilot.review_queue import FIELD_NAMES, safe_link, table_cell
    labels = {'open': 'открыта', 'planned': 'ожидается', 'soldout': 'лимит исчерпан',
              'closed': 'закрыта', 'unknown': 'нет подтверждения'}
    def display(v):
        if isinstance(v, dict) and set(v) == {'date', 'time'}:
            from pilot.registration_deadline import label
            return table_cell('до ' + label(v))
        return table_cell(labels.get(v, v) if isinstance(v, str) else v)
    lines = ['# Автообновление календаря', '',
             'Только подтверждённые категории владельца. Слияние выполняет приложение после четырёх зелёных проверок.', '',
             '| Старт · дистанция | Поле | Было → стало | Источник |', '|---|---|---|---|']
    rows = []
    for c in plan['changes']:
        subject = c['race'] + ((' · ' + c['subject']) if c['subject'] != 'event' else '')
        links = ' · '.join(f'[источник {i+1}]({safe_link(url)})' for i, url in
                           enumerate(sorted({e['url'] for e in c['evidence']})))
        value = ('⚠ резкое изменение цены; ' if c.get('sharp_price') else '') + display(c['new']) + (f"; цена действует до {c['price_until']}" if c.get('price_until') else '')
        if c['field']=='race_addition':
            from pilot.new_race_cleanup import addition_summary
            value=c['start']+' · '+table_cell(c['new']['row'].split('|')[9])+' · '+table_cell(addition_summary(c['new']['row']))+' · '+', '.join(str(s['km'])+' км'+(' — '+str(s['price'])+' ₽' if 'price' in s else '') for s in c['new']['detail']['slots'])
        old = display(c['old'])
        if c['field'] == 'source_notes':
            # Служебные пометки — словари на тысячи знаков; в описании хватает их числа.
            old, value = f"пометок: {len(c['old'] or {})}", f"{len(c['new'] or {})}"
        if c['field'] == 'registration_deadline' and c['new'] is None:
            value = 'срок снят: запись открыта, прежний срок прошёл'
        names = dict(FIELD_NAMES, registration_deadline='Срок приёма заявок')
        rows.append(f"| {table_cell(subject)} | {names.get(c['field'],c['field'])} | {old} → {value} | {links} |")
    size = sum(map(len, lines)) + 1000
    for i, row in enumerate(rows):
        if size + len(row) + 1 > BODY_LIMIT:
            lines.append(f'| … | | ещё строк: {len(rows) - i} — полный список в отчёте прогона | |')
            break
        lines.append(row)
        size += len(row) + 1
    lines.extend(['', f'[Доказательства и ручные находки этого прогона]({safe_link(run_url)})', '',
                  'Красная, пропущенная или неизвестная обязательная проверка блокирует слияние. '
                  'Чтобы выключить автопринятие, установите AUTO_APPLY=off.', ''])
    return '\n'.join(lines)


def prepare_current(report, documents, races_context, registry, details, races, state, base_sha, day, enabled, run_url=''):
    from pilot.autopilot import normalize, annotate
    import csv
    priority=json.loads(Path('pilot/organizer_priorities.json').read_text(encoding='utf-8'))
    rows=[dict(id=int(r[0]),name=r[8],organizer=r[10]) for r in csv.reader(races.splitlines(),delimiter='|',quoting=csv.QUOTE_NONE) if r and not r[0].startswith('#')]
    from pilot.owner_automation import priority_rows
    for row in rows:row['organizer']=details.get(row['name'],{}).get('organizer',row['organizer'])
    tiers={r['id'] for group in priority_rows(rows,priority,strict=False) if group['tier'] for r in group['races']}
    changes, _ = normalize(report, races_context, registry, documents, include_confirmed=True)
    changes, conflicts = annotate(changes, report, races_context, state, day, tiers)
    # Include unchanged source facts solely for releasing a previous rollback veto.
    all_observations, _ = normalize(report, races_context, registry, documents, include_confirmed=True)
    state = source_history(state, all_observations, day)
    preview = classify(changes, day=day, auto_apply=enabled, history=state['history'])
    preview['policy_version']=2
    preview['owner']=conflicts
    for c in preview['automatic']:
        if c['field']=='registration':c['old_registration_check']=details.get(c['race'],{}).get('registrationCheck')
        if c['field'] in ('price_rub','price_until'):
            s=next(s for s in details[c['race']]['slots'] if s['id']==c['slot_id'])
            c['old_tariff']={k:s[k] for k in ('priceUntil','priceSource') if k in s}
    if report.get('input') != 'live' or report.get('status') in ('failed', 'skipped'):
        preview['automatic'] = []
    patchable = []
    deferred_notes={}
    for change in preview['automatic']:
        try:
            patch_data([*patchable,change] if change.get('policy_version')==2 else [change], details, races)
        except ValueError as error:
            preview.setdefault('executor',[]).append(dict(change, reason=str(error)))
            deferred_notes.setdefault(change['race'],[]).append(change)
        else:
            patchable.append(change)
    for name,problems in deferred_notes.items():
        existing=next((c for c in patchable if c['race']==name and c['field']=='source_notes'),None)
        notes=dict(existing['new'] if existing else details.get(name,{}).get('autopilotNotes',{}))
        for c in problems:
            proof=c.get('selected') or c['evidence'][0]
            notes[c['field']+':'+str(c.get('slot_id') or 'event')]=dict(kind='review',field=c['field'],slot_id=c.get('slot_id'),url=proof['url'],observed=digest(c['new']))
        if existing:
            existing['new']=notes;existing['evidence'][0]['value']=notes;existing['selected']=existing['evidence'][0]
        else:
            c=problems[0]
            proof=dict(source='derived-notes',rank=1,url='https://github.com/echernyshevskiy/zabegi-rossii-2027',value=notes,checked_at=day+'T12:00:00+03:00',decision='candidate')
            patchable.append(dict(policy_version=2,race=name,race_id=c['race_id'],field='source_notes',old=details.get(name,{}).get('autopilotNotes',{}),new=notes,start=c['start'],end=c['end'],slot_id=None,subject='event',evidence=[proof],tier_a=c.get('tier_a',False)))
    final=classify(patchable,day=day,auto_apply=enabled,history=state['history'])
    from pilot.proposal_validation import partition
    checked,refused=partition(report,final['automatic'],races_context,details,races)
    preview['automatic'] = checked
    preview.setdefault('executor',[]).extend(refused)
    preview.setdefault('executor',[]).extend(final.get('executor',[]))
    plan, files = None, {}
    state['current'] = ''
    if preview['automatic']:
        files = patch_data(preview['automatic'], details, races)
        plan = dict(base_sha=base_sha, changes=preview['automatic'], files={p: digest(t) for p, t in files.items()})
        key = plan_id(plan)
        # A rejected/closed proposal is never silently reopened.
        if state['proposals'].get(key, {}).get('outcome') in ('closed', 'merged'):
            plan, files = None, {}
        else:
            state['proposals'][key] = plan
            state['current'] = key
    return state, preview, plan, files


def publication_day(changes, now=None):
    """День, по правилам которого пакет проверяется перед PR и перед слиянием: сегодня по Москве.
    Сразу после полуночи — вчера, если все чтения пакета моложе предела прогона."""
    now = now or datetime.now(timezone.utc)
    today = moscow_day(now.isoformat())
    yesterday = today - timedelta(days=1)
    try:
        # derived-notes — пометка самого сборщика с условным временем, а не чтение источника.
        read = [moscow_time(e['checked_at']) for c in changes for e in c['evidence']
                if e.get('source') != 'derived-notes']
    except (KeyError, ValueError, TypeError, AttributeError):
        return today.isoformat()
    crossed = any(at.date() == yesterday for at in read) and all(now - at <= RUN_LIMIT for at in read)
    return (yesterday if crossed else today).isoformat()


def verify_patch(plan, base_details, base_races, head_files, day):
    if not re.fullmatch(r'[0-9a-f]{40}', plan['base_sha']):
        raise ValueError('Некорректная база предложения')
    result = classify(plan['changes'], day=day, auto_apply='on')
    if result['owner'] or not result['automatic'] or len(result['automatic']) != len(plan['changes']):
        raise ValueError('Предложение больше не отвечает правилам автопринятия')
    expected = patch_data(result['automatic'], base_details, base_races)
    if expected != head_files or plan['files'] != {p: digest(t) for p, t in expected.items()}:
        raise ValueError('В PR есть правки вне проверенного автоматического набора')


def view(repo, number):
    return json.loads(command('gh', 'pr', 'view', str(number), '--repo', repo, '--json', PR_FIELDS))


def green(pr):
    from pilot.pr_checks import only_superseded_validation_failed, states
    checks=states(pr)
    # UNSTABLE — только когда красная лишь старая попытка проверки данных, перекрытая свежими статусами.
    status_ok = pr['mergeStateStatus']=='CLEAN' or (
        pr['mergeStateStatus']=='UNSTABLE' and only_superseded_validation_failed(pr))
    return status_ok and all(checks.get(name)=={'SUCCESS'} for name in REQUIRED)


def read_plan_patch(plan, head):
    base = plan['base_sha']
    if git('merge-base', base, head) != base:
        raise ValueError('Ветка предложения не основана на записанной main')
    paths = set(git('diff', '--name-only', base, head).splitlines())
    if not paths or not paths <= {*FILES,'work/distance_ids.json'}:
        raise ValueError('Автоматический PR может менять только файлы календаря')
    head_files = {p: git('show', f'{head}:{p}') + '\n' for p in plan['files']}
    # git helper strips trailing newlines; semantic files use one final newline.
    verify_patch(plan, json.loads(git('show', f'{base}:{FILES[0]}')),
                 git('show', f'{base}:{FILES[1]}') + '\n', head_files,
                 publication_day(plan['changes']))


def finish(repo, slug, state, enabled):
    """Called on workflow completion, with a fresh Variables context.

    No pending auto-merge is armed: wait for all four results here first. This
    avoids leaving a queued merge alive after the owner switches AUTO_APPLY off.
    """
    if enabled != 'on':
        print('AUTO_APPLY выключен; автоматических слияний нет.')
        return
    state = load_state(state)
    prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--base', 'main',
                             '--limit', '100', '--json', PR_FIELDS))
    for initial in prs:
        if not bot_pr(initial, slug):
            continue
        key = initial['headRefName'].removeprefix('pilot/auto-')
        plan = state['proposals'].get(key)
        if not plan or state.get('current') != key or plan_id(plan) != key or plan.get('outcome'):
            continue
        pr = view(repo, initial['number'])
        if not bot_pr(pr, slug, initial['headRefName']) or not green(pr):
            print(f"Ждёт внимания или обязательных проверок: {initial['url']}")
            continue
        main = git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]
        if main != plan['base_sha'] or pr['baseRefOid'] != main:
            print(f"База обновилась, нужен следующий прогон: {pr['url']}")
            continue
        git('fetch', '--no-tags', 'origin', main, pr['headRefOid'])
        read_plan_patch(plan, pr['headRefOid'])
        latest = view(repo, pr['number'])
        if (not bot_pr(latest, slug, pr['headRefName']) or not green(latest)
                or latest['headRefOid'] != pr['headRefOid'] or latest['baseRefOid'] != main):
            raise ValueError('PR изменился перед автопринятием')
        if not api(f'repos/{repo}').get('allow_auto_merge'):
            print('Владелец ещё не включил Allow auto-merge. PR остаётся открытым.')
            continue
        command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--auto', '--squash',
                '--match-head-commit', pr['headRefOid'])
        # A concurrent update to main may have made the PR blocked during the
        # request. Do not leave a queued merge waiting for a future/off run.
        try:
            completed = view(repo, pr['number'])
        except Exception:
            command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
            raise
        if completed['state'] == 'OPEN':
            if completed.get('autoMergeRequest'):
                command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
            print(f"Условия изменились; PR остался открытым: {pr['url']}")
        else:
            print(f"Результат автопринятия: {completed['state']} — {pr['url']}")


def already_applied(main, head):
    """True, только если слияние head в main не изменит ни одного файла.

    git merge-tree считает слияние без рабочей копии и без исполнения кода PR.
    Конфликт (код 1) означает, что данные разошлись: такой PR решает человек.
    """
    paths = set(git('diff', '--name-only', git('merge-base', main, head), head).splitlines())
    if not paths or not paths <= {*FILES, 'work/distance_ids.json'}:
        return False
    merged = subprocess.run(['git', 'merge-tree', '--write-tree', main, head],
                            capture_output=True, text=True, encoding='utf-8', timeout=60)
    if merged.returncode == 1:
        return False
    merged.check_returncode()
    return merged.stdout.strip() == git('rev-parse', main + '^{tree}')


def values_in_main(plan, main, head):
    """Все правки предложения уже есть в main, хотя файлы целиком не совпадают.

    Так бывает, когда следующий прогон предложил то же вместе с новыми правками: у новых
    стартов другое время проверки и номер. Ветка должна точно совпадать с записанным планом.
    """
    paths = set(git('diff', '--name-only', git('merge-base', main, head), head).splitlines())
    if (not paths or not paths <= set(plan['files'])
            or any(digest(git('show', f'{head}:{p}') + '\n') != wanted for p, wanted in plan['files'].items())):
        return False
    details = json.loads(git('show', f'{main}:{FILES[0]}'))
    races = git('show', f'{main}:{FILES[1]}')
    changes = [c for c in plan['changes'] if c['field'] != 'source_notes']

    def present(change):
        if change['field'] != 'race_addition':
            return field_value(details, change, races) == change['new']
        current = details.get(change['race'], {})
        url = change['new']['detail'].get('newRaceSource', {}).get('route', {}).get('url')
        return (bool(url) and not current.get('retiredRace')
                and current.get('newRaceSource', {}).get('route', {}).get('url') == url)
    return bool(changes) and all(map(present, changes))


def close_applied(repo, slug, enabled, state=None):
    """Закрыть автоматические PR от старой main, все правки которых в ней уже есть."""
    if enabled != 'on':
        return
    prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--base', 'main',
                             '--limit', '100', '--json', PR_FIELDS))
    for initial in prs:
        if not bot_pr(initial, slug):
            continue
        main = git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]
        head = initial['headRefOid']
        git('fetch', '--no-tags', 'origin', main, head)
        key = initial['headRefName'].removeprefix('pilot/auto-')
        plan = (state or {}).get('proposals', {}).get(key)
        if not already_applied(main, head) and not (
                plan and state.get('current') != key and plan_id(plan) == key and values_in_main(plan, main, head)):
            continue
        latest = view(repo, initial['number'])
        if not bot_pr(latest, slug, initial['headRefName']) or latest['headRefOid'] != head:
            continue
        command('gh', 'pr', 'close', str(initial['number']), '--repo', repo)
        print(f"Закрыт: все правки уже в main — {initial['url']}")


def publish(repo, slug, directory, state, key, enabled):
    if enabled != 'on':
        print('AUTO_APPLY выключен; автоматический PR не создаётся.')
        return
    plan = load_state(state)['proposals'][key]
    if state.get('current') != key or plan_id(plan) != key or plan.get('outcome'):
        raise ValueError('Предложение не совпадает с журналом')
    main = git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]
    if main != plan['base_sha']:
        print('Main обновилась; автоматический PR подготовит следующий прогон.')
        return
    files = {p: (directory / Path(p).name).read_text(encoding='utf-8') for p in plan['files']}
    verify_patch(plan, json.loads(git('show', f'{main}:{FILES[0]}')),
                 git('show', f'{main}:{FILES[1]}') + '\n', files,
                 publication_day(plan['changes']))
    branch = 'pilot/auto-' + key
    prior = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', branch,
                               '--base', 'main', '--state', 'all', '--json', PR_FIELDS))
    if prior:
        if len(prior) != 1 or not bot_pr(prior[0], slug, branch):
            print('Этот набор уже рассмотрен или закрыт; повторный PR не создаётся.')
            return
        git('fetch', '--no-tags', 'origin', prior[0]['headRefOid'])
        read_plan_patch(plan, prior[0]['headRefOid'])
        print(f"Уже есть автоматический PR: {prior[0]['url']}")
        return
    if git('ls-remote', '--heads', 'origin', 'refs/heads/' + branch):
        git('fetch', '--no-tags', 'origin', 'refs/heads/' + branch)
        read_plan_patch(plan, git('rev-parse', 'FETCH_HEAD'))
    else:
        if git('rev-parse', 'HEAD') != main:
            raise ValueError('Рабочая копия не совпадает с проверенной main')
        for path, text in files.items():
            Path(path).write_text(text, encoding='utf-8')
        subprocess.run(['git', 'diff', '--check', '--', *files], check=True)
        subprocess.run(['python', 'work/build_report.py', '--output', '.pilot/auto-validated.html'], check=True)
        subprocess.run(['git', 'add', '--', *files], check=True)
        subprocess.run(['git', 'commit', '-m', 'Автообновление календаря'], check=True)
        subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/' + branch], check=True)
    url = command('gh', 'pr', 'create', '--repo', repo, '--base', 'main', '--head', branch,
                  '--title', 'Автообновление календаря', '--body-file', str(directory / 'body.md'))
    print(f'Создан автоматический PR: {url}. После проверок его обработает отдельное задание.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['publish', 'finish', 'close-applied'])
    parser.add_argument('--state', type=Path, default=Path('.pilot/auto-state.json'))
    parser.add_argument('--key', default='')
    args = parser.parse_args()
    if args.mode == 'close-applied':
        saved = json.loads(args.state.read_text(encoding='utf-8')) if args.state.exists() else None
        close_applied(os.environ['GITHUB_REPOSITORY'], os.environ['APP_SLUG'], os.environ.get('AUTO_APPLY', 'off'), saved)
        return
    state = json.loads(args.state.read_text(encoding='utf-8'))
    params = dict(repo=os.environ['GITHUB_REPOSITORY'], slug=os.environ['APP_SLUG'], state=state,
                  enabled=os.environ.get('AUTO_APPLY', 'off'))
    if args.mode == 'finish':
        finish(**params)
    else:
        publish(**params, directory=Path('.pilot/auto'), key=args.key)




def prepare_legacy(report, documents, races_context, registry, details, races, state, base_sha, day, enabled, run_url=''):
    from pilot.auto_apply_replay import normalize
    changes, _ = normalize(report, races_context, registry, documents)
    # Include unchanged source facts solely for releasing a previous rollback veto.
    all_observations, _ = normalize(report, races_context, registry, documents, include_confirmed=True)
    state = source_history(state, all_observations, day)
    preview = classify(changes, day=day, auto_apply=enabled, history=state['history'])
    if report.get('input') != 'live' or report.get('status') in ('failed', 'skipped'):
        preview['automatic'] = []
    patchable = []
    for change in preview['automatic']:
        try:
            patch_data([change], details, races)
        except ValueError as error:
            preview['owner'].append(dict(change, reason=str(error)))
        else:
            patchable.append(change)
    preview['automatic'] = patchable
    plan, files = None, {}
    state['current'] = ''
    if preview['automatic']:
        files = patch_data(preview['automatic'], details, races)
        plan = dict(base_sha=base_sha, changes=preview['automatic'], files={p: digest(t) for p, t in files.items()})
        key = plan_id(plan)
        # A rejected/closed proposal is never silently reopened.
        if state['proposals'].get(key, {}).get('outcome') in ('closed', 'merged'):
            plan, files = None, {}
        else:
            state['proposals'][key] = plan
            state['current'] = key
    return state, preview, plan, files


def prepare(*args,policy_version=2,**kwargs):
    return (prepare_legacy if policy_version==1 else prepare_current)(*args,**kwargs)

if __name__ == '__main__':
    main()
