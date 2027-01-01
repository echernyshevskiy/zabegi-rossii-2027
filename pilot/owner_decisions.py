"""One owner comment -> one immutable decision+data PR, with live revision checks."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from pilot.auto_apply import digest, moscow_day
from pilot.review_transport import ISSUE, api, command, comments, owner_comment, read_git_json, save_owner_plan, write

FILES = ('pilot/review_decisions.json', 'work/race_details.json', 'work/races.txt', 'work/distance_ids.json')
POLICY = ('pilot/source_registry.json', 'pilot/document_schedules.json', 'pilot/check_sources.py',
          'pilot/catalog_patch.py', 'pilot/review_commands.py', 'pilot/owner_decisions.py', 'pilot/course_additions.py',
          'pilot/autopilot.py','pilot/autopilot_data.py','pilot/rollback.py','pilot/ascent.py','pilot/registration_deadline.py',
          'pilot/commercial.py','pilot/commercial_sources.json','pilot/tier_monitor.py',
          'pilot/document_facts.py','pilot/executor_review.py',
          'pilot/new_races.py','pilot/calendar_duplicates.py','pilot/aggregator_links.py','pilot/candidate_cards.py','pilot/new_race_commands.py','pilot/new_race_rules.json','pilot/new_race_cleanup.py','pilot/place_regions.json','pilot/zabeg_series.py',
          'work/organizer_data.py','work/organizers.json','pilot/organizer_priorities.json')


def git(*args):
    return command('git', *args)


def policy_signature(ref):
    return digest({p: git('show', f'{ref}:{p}') for p in POLICY})


def base_data(ref):
    files = {p: git('show', f'{ref}:{p}')+'\n' for p in FILES}
    details = json.loads(files[FILES[1]].lstrip('\ufeff'))
    baselines = {}
    for row in csv.reader(files[FILES[2]].splitlines(), delimiter='|', quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith('#'):
            continue
        name = row[8]
        baselines[name] = dict(id=int(row[0]), dates=['2027-'+row[1], '2027-'+(row[2] or row[1])],
                               slots=details.get(name, {}).get('slots', []))
    return files, baselines


def select(queue, text, digests, posted, created_at, auto_state=None):
    if re.match(r'^\s*откатить\s+',text,re.I):
        from pilot.rollback import select as rollback_select
        return rollback_select(text,digests,posted,created_at,auto_state or {})
    from pilot.daily_digest import resolve_numbers, timestamp
    from pilot.review_commands import select_entries
    resolved = resolve_numbers(queue, text, digests, posted, created_at)
    if resolved is not None:
        return resolved
    action, rows = select_entries(queue, text)
    if any(r.get('last_seen') and timestamp(r['last_seen']) > timestamp(created_at) for r in rows):
        raise ValueError('Очередь обновилась после этого комментария. Старое решение не применяется к новой ревизии.')
    return action, rows


def collect_fresh(selected, previous_documents, previous_inventory=None):
    from pilot.check_sources import configured_sources, load_baselines, check_group, invalidate_superseded_documents
    from pilot.document_monitor import update
    from pilot.course_inventory import update_inventory
    baselines = load_baselines()
    names = {r['race'] for r in selected}
    keys = {e['source'] for r in selected for e in r['observations']}
    sources = [s for s in configured_sources(baselines) if s.race in names or s.key in keys]
    groups = defaultdict(list)
    for source in sources:
        groups[source.url, source.media_type].append(source)
    # День отчёта — по началу чтения, как в прогоне: после полуночи read_in_run принимает оба дня.
    day = moscow_day(datetime.now(timezone.utc).isoformat()).isoformat()
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = pool.map(lambda group: check_group(group, baselines, None), groups.values())
        results = [r for batch in batches for r in batch]
    invalidate_superseded_documents(results, baselines, sources)
    report = dict(input='live', trigger='manual', status='partial' if any('error' in r for r in results) else 'complete',
                  day=day, sources=results,
                  document_checked_at=datetime.now(timezone.utc).isoformat())
    update(report, baselines, previous_documents, {})
    update_inventory(report, baselines, previous_inventory or {}, {})
    return report, baselines


def confirm_revision(selected, queue, report, baselines):
    from pilot.review_queue import update_queue
    current, fresh = update_queue(report, baselines, queue, {})
    confirmed = []
    for row in selected:
        from pilot.course_identity import canonical_key
        target=canonical_key(row['id'],baselines)
        new = current['entries'].get(target)
        if row['field'] in ('price_rub','price_until','slot_start','time_limit_min','km') and target!=row['id']:
            old_sid=(row.get('proposal_evidence') or {}).get('slot_id')
            if old_sid is None or not new or old_sid!=(new.get('proposal_evidence') or {}).get('slot_id'):raise ValueError('Старая правка не подтверждает постоянный ID дистанции')
        if (target not in fresh or not new or new['status'] != 'pending'
                or new['revision'] != row['revision'] or new['proposed'] != row['proposed']):
            raise ValueError('Вопрос обновился либо источник не удалось перепроверить. '
                             'PR не создан; свежий вопрос появится в следующей сводке.')
        if row['field'] == 'course_addition':
            from pilot.course_additions import confirm
            confirm(report, dict(baselines[row['race']], name=row['race']), row['proposed'])
        confirmed.append(new)
    return confirmed


def build_patch(selected, action, files, baselines, url):
    if action=='добавить':
        from pilot.new_race_commands import build
        return build(selected,files)
    if action == 'откатить':
        from pilot.rollback import build
        return build(selected,files,baselines)
    from pilot.review_commands import apply_comment
    from pilot.catalog_patch import apply_field, PATCHABLE
    decisions = json.loads(files[FILES[0]].lstrip('\ufeff'))
    details = json.loads(files[FILES[1]].lstrip('\ufeff'))
    rows = files[FILES[2]].splitlines()
    registry = json.loads(files[FILES[3]].lstrip('\ufeff'))
    registered = False
    indices = {int(line.split('|', 1)[0]): i for i, line in enumerate(rows) if line and not line.startswith('#')}
    changes = []
    # Measurements may share a stable ID with a duration proposal. Apply the
    # duration against its original length before updating that length.
    for row in sorted(selected,key=lambda r:r['field']=='km'):
        decisions, _ = apply_comment({'entries': {row['id']: row}}, decisions, f"{action} {row['id']}", url)
        if action == 'отклонить' or row['field'] == 'regulation_changes':
            continue
        field, name = row['field'], row['race']
        if row['category'] != 'change' or name not in baselines or not row.get('proposal_evidence'):
            raise ValueError('Это изменение пока требует ручного сопоставления; решение без изменения данных не записано.')
        detail = details.get(name, {})
        proof = row['proposal_evidence']
        if field == 'course_addition':
            from pilot.course_additions import verify_slot, register
            document = verify_slot(row['race_id'], row['proposed'], dict(baselines[name], slots=detail.get('slots', [])))
            if (row['current'] is not None or proof.get('source') != 'regulation-'+str(row['race_id'])
                    or proof.get('rank') != 3 or proof.get('url') != document['url']
                    or proof.get('document_edition') != document['sha256']):
                raise ValueError('Нет точного подтверждения добавления дистанции положением')
            register(registry,row['race_id'],row['proposed']['id'])
            registered = True
            detail.setdefault('slots', []).append(deepcopy(row['proposed']))
        elif field == 'price_rub':
            slots = [s for s in detail.get('slots', []) if s.get('price') == row['current']
                     and type(proof.get('slot_id')) is int and s.get('id') == proof['slot_id']]
            new = row['proposed']
            if len(slots) != 1 or slots[0].get('id') is None or type(new) is not int or new < 0:
                raise ValueError('Не удалось однозначно связать цену с постоянным номером дистанции')
            slot = slots[0]
            slot['price'] = new
            if proof.get('tariff_verified') and proof.get('valid_through'):
                slot.update(priceUntil=proof['valid_through'], priceSource=proof['url'])
            else:
                slot.pop('priceUntil', None)
                slot.pop('priceSource', None)
        elif field in PATCHABLE:
            columns = rows[indices[row['race_id']]].split('|')
            if not apply_field(row, columns, detail, baselines[name]):
                raise ValueError('Данные календаря изменились либо для этой правки нужно ручное сопоставление')
            rows[indices[row['race_id']]] = '|'.join(columns)
        else:
            raise ValueError('Это поле требует ручной правки; решение без изменения данных не записано')
        details[name] = detail
        changes.append(dict(id=row['id'], race=name, field=field, old=row['current'], new=row['proposed'], subject=row['subject']))
    for change in changes:
        if change['field'] != 'course_addition':
            continue
        rid = next(r['race_id'] for r in selected if r['id'] == change['id'])
        columns = rows[indices[rid]].split('|')
        first, last = '2027-'+columns[1], '2027-'+(columns[2] or columns[1])
        if not first <= change['new']['date'] <= last:
            raise ValueError('Добавленная дистанция оказалась вне предложенных дат мероприятия')
    return ({FILES[0]: json.dumps(decisions, ensure_ascii=False, indent=2)+'\n',
             FILES[1]: json.dumps(details, ensure_ascii=False, indent=2)+'\n',
             FILES[2]: '\n'.join(rows)+'\n',
             FILES[3]: json.dumps(registry,ensure_ascii=False,indent=2)+'\n' if registered else files[FILES[3]]}, changes)


def make_plan(selected, action, files, baselines, comment, base_sha, policy):
    output, changes = build_patch(selected, action, files, baselines, comment['html_url'])
    key = digest([comment['id'], comment['body'], [(r['id'], r['revision']) for r in selected]])
    plan = dict(base_sha=base_sha, policy=policy, comment_id=comment['id'], comment_body=comment['body'],
                comment_url=comment['html_url'], selected=selected, action=action, changes=changes,
                files={p: digest(text) for p, text in output.items()}, branch=f"pilot/owner-{comment['id']}-{key}")
    return key, plan, output


def verify_plan(plan, files, baselines, head_files):
    expected, _ = build_patch(plan['selected'], plan['action'], files, baselines, plan['comment_url'])
    if head_files != expected or plan['files'] != {p: digest(t) for p, t in expected.items()}:
        raise ValueError('PR содержит правки вне точного решения владельца')


def verify_consent_shape(key, plan):
    expected = digest([plan['comment_id'], plan['comment_body'],
                       [(r['id'], r['revision']) for r in plan['selected']]])
    action = re.match(r'^\s*(принять|отклонить|откатить|добавить)\s+', plan['comment_body'], re.I)
    if (key != expected or plan['branch'] != f"pilot/owner-{plan['comment_id']}-{expected}"
            or not action or action[1].lower() != plan['action']):
        raise ValueError('Набор или действие не совпадают с точным комментарием владельца')


def bot_pr(pr, slug, branch):
    return (pr['state'] == 'OPEN' and not pr['isDraft'] and not pr['isCrossRepository']
            and pr['baseRefName'] == 'main' and pr['headRefName'] == branch
            and re.fullmatch(r'pilot/owner-[1-9][0-9]*-[0-9a-f]{64}', branch)
            and pr['author'].get('is_bot') is True
            and pr['author']['login'] in {slug+'[bot]', 'app/'+slug})


def publish(repo, slug, folder, plan, key, enabled):
    from pilot.auto_apply_live import PR_FIELDS
    owner_comment(repo, plan['comment_id'], plan['comment_body'])
    verify_consent_shape(key, plan)
    files, baselines = base_data(plan['base_sha'])
    head_files = {p: (folder / Path(p).name).read_text(encoding='utf-8') for p in FILES}
    verify_plan(plan, files, baselines, head_files)
    existing = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--head', plan['branch'],
                                  '--state', 'all', '--json', PR_FIELDS))
    if existing:
        if len(existing) != 1:
            raise ValueError('Найдено несколько PR одного решения')
        if existing[0]['state'] == 'OPEN' and not bot_pr(existing[0], slug, plan['branch']):
            raise ValueError('Существующий PR не принадлежит разрешённому приложению')
        return existing[0]['url']
    # Persist the exact consent before any PR can trigger its checks.
    save_owner_plan(repo, key, plan)
    if git('rev-parse', 'HEAD') != plan['base_sha']:
        raise ValueError('Рабочая копия не совпадает с базой решения')
    remote = git('ls-remote', '--heads', 'origin', 'refs/heads/'+plan['branch'])
    if remote:
        git('fetch', '--no-tags', 'origin', 'refs/heads/'+plan['branch'])
        previous = {p: git('show', f'FETCH_HEAD:{p}')+'\n' for p in FILES}
        verify_plan(plan, files, baselines, previous)
    else:
        for path, text in head_files.items():
            Path(path).write_text(text, encoding='utf-8')
        import subprocess
        subprocess.run(['git', 'diff', '--check', '--', *FILES], check=True)
        subprocess.run(['python', 'work/build_report.py', '--output', '.pilot/owner-validated.html'], check=True)
        subprocess.run(['git', 'add', '--', *FILES], check=True)
        subprocess.run(['git', 'commit', '-m', 'Применить точное решение владельца вместе с данными'], check=True)
        subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/'+plan['branch']], check=True)
    return command('gh', 'pr', 'create', '--repo', repo, '--base', 'main', '--head', plan['branch'],
                   '--title', 'Решение владельца и обновление календаря', '--body-file', str(folder / 'body.md'))


def refresh_base(repo, key, plan, pr, main, current, current_baselines):
    """Update the same bot PR after an unrelated main update; ordinary checks rerun."""
    files, changes = build_patch(plan['selected'], plan['action'], current, current_baselines, plan['comment_url'])
    updated = dict(plan, base_sha=main, changes=changes, files={p: digest(t) for p,t in files.items()})
    save_owner_plan(repo, key, updated)
    tree = api(f'repos/{repo}/git/commits/{main}')['tree']['sha']
    tree = write('POST', f'repos/{repo}/git/trees', dict(base_tree=tree, tree=[
        dict(path=p, mode='100644', type='blob', content=text) for p,text in files.items()]))['sha']
    commit = write('POST', f'repos/{repo}/git/commits', dict(
        message='Обновить базу того же решения владельца перед штатной проверкой', tree=tree,
        parents=[pr['headRefOid'], main]))['sha']
    write('PATCH', f"repos/{repo}/git/refs/heads/{plan['branch']}", dict(sha=commit, force=False))
    print(f"Обновлена база того же PR; ожидаются новые обязательные проверки: {pr['url']}")


def finish(repo, slug, state, enabled):
    from pilot.auto_apply_live import PR_FIELDS, green, view
    if enabled != 'on':
        return
    if state.get('version') != 1:
        raise ValueError('Неизвестный журнал явных решений')
    prs = json.loads(command('gh', 'pr', 'list', '--repo', repo, '--base', 'main', '--state', 'open',
                             '--limit', '100', '--json', PR_FIELDS))
    for key, plan in state.get('proposals', {}).items():
        if plan.get('outcome') in ('closed', 'merged'):
            continue
        verify_consent_shape(key, plan)
        if any(state.get('latest', {}).get(r['id']) != plan['comment_id'] for r in plan['selected']):
            continue
        for initial in prs:
            if not bot_pr(initial, slug, plan['branch']):
                continue
            pr = view(repo, initial['number'])
            if not bot_pr(pr, slug, plan['branch']) or not green(dict(pr, mergeStateStatus='CLEAN')):
                continue
            owner_comment(repo, plan['comment_id'], plan['comment_body'])
            main = git('ls-remote', '--heads', 'origin', 'refs/heads/main').split()[0]
            git('fetch', '--no-tags', 'origin', main, pr['headRefOid'])
            if policy_signature(main) != plan['policy'] or git('merge-base', plan['base_sha'], pr['headRefOid']) != plan['base_sha']:
                continue
            paths = set(git('diff', '--name-only', plan['base_sha'], pr['headRefOid']).splitlines())
            if not paths or not paths <= set(FILES):
                raise ValueError('В PR решения добавлены посторонние файлы')
            base, baselines = base_data(plan['base_sha'])
            head_files = {p: git('show', f"{pr['headRefOid']}:{p}")+'\n' for p in FILES}
            verify_plan(plan, base, baselines, head_files)
            current, current_baselines = base_data(main)
            build_patch(plan['selected'], plan['action'], current, current_baselines, plan['comment_url'])
            latest = view(repo, pr['number'])
            owner_comment(repo, plan['comment_id'], plan['comment_body'])
            checks_ready = green(latest) if main == plan['base_sha'] else green(dict(latest, mergeStateStatus='CLEAN'))
            if (not bot_pr(latest, slug, plan['branch']) or not checks_ready
                    or latest['headRefOid'] != pr['headRefOid'] or latest['baseRefOid'] != main):
                continue
            queue_sha = api(f'repos/{repo}/git/ref/heads/pilot/review-state')['object']['sha']
            git('fetch', '--no-tags', 'origin', queue_sha)
            newest = read_git_json(queue_sha, 'owner-state.json')
            if any(newest.get('latest', {}).get(r['id']) != plan['comment_id'] for r in plan['selected']):
                continue
            if main != plan['base_sha']:
                refresh_base(repo, key, plan, pr, main, current, current_baselines)
                continue
            if not api(f'repos/{repo}').get('allow_auto_merge'):
                continue
            command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--auto', '--squash',
                    '--match-head-commit', pr['headRefOid'])
            try:
                done = view(repo, pr['number'])
            except Exception:
                command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
                raise
            if done['state'] == 'OPEN' and done.get('autoMergeRequest'):
                command('gh', 'pr', 'merge', str(pr['number']), '--repo', repo, '--disable-auto')
            print(f"Результат решения владельца: {done['state']} — {pr['url']}")


def render_body(plan):
    from pilot.review_queue import FIELD_NAMES, table_cell, safe_link
    from pilot.daily_digest import value, subject, change_value
    lines = ['# Решение владельца и данные календаря', '',
             f"[Явное решение владельца]({safe_link(plan['comment_url'])}). Решение и данные находятся в одном PR.", '',
             '| Старт · дистанция | Поле | Было → стало | Источник |', '|---|---|---|---|']
    for row in plan['selected']:
        proof = row.get('proposal_evidence') or row['observations'][0]
        label = table_cell(subject(row)).replace('@', '@\u200b')
        result = change_value(row,True) if plan['action'] in ('принять','откатить','добавить') else 'оставить как есть'
        if plan['action'] == 'принять' and proof.get('move_single_day_courses'):
            result += '; даты дистанций переносятся, часы и постоянные ID сохраняются'
        lines += [f"| {label} | {FIELD_NAMES[row['field']]} | {change_value(row)} → {result} | [Источник]({safe_link(proof['url'])}) |"]
    verification='Проверены исходный автоматический PR, точный номер и текущее значение; источник не объявляется подтверждающим старое значение.' if plan['action']=='откатить' else 'Источники перепроверены после ответа.'
    lines += ['', verification+' При четырёх зелёных проверках и AUTO_APPLY=on '
              'приложение примет этот PR. Постоянная задача решений остаётся открытой.', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'publish', 'finish'])
    args = parser.parse_args()
    repo = os.environ['GITHUB_REPOSITORY']
    folder = Path('.pilot/owner')
    folder.mkdir(parents=True, exist_ok=True)
    def load(path, default):
        path = Path(path)
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    if args.mode == 'finish':
        finish(repo, os.environ['APP_SLUG'], load('.pilot/owner-state.json', {}), os.environ.get('AUTO_APPLY', 'off'))
    elif args.mode == 'prepare':
        event = load(os.environ['GITHUB_EVENT_PATH'], {})
        number = event['comment']['id']
        try:
            comment = owner_comment(repo, number, event['comment']['body'])
            queue = load('.pilot/queue.json', {})
            if re.match(r'^\s*добавить\s+',comment['body'],re.I):
                from pilot.new_race_commands import select as select_new,fresh
                def read_list(sha):
                    git('fetch','--no-tags','origin',sha)
                    return read_git_json(sha,'new-races.json')
                entries=select_new(comment['body'],comments(repo),comment['created_at'],read_list)
                files,baselines=base_data(git('rev-parse','HEAD'))
                selected=fresh(entries,files);action='добавить'
            else:
                action, selected = select(queue, comment['body'], load('.pilot/daily-digests.json', {}), comments(repo), comment['created_at'],load('.pilot/auto-state.json',{}))
            if action == 'откатить':
                base_sha=git('rev-parse','HEAD');files,baselines=base_data(base_sha)
                for row in selected:
                    original_plan=load('.pilot/auto-state.json',{})['proposals'][row['auto_key']]
                    original_files,_=base_data(original_plan['base_sha'])
                    original_details=json.loads(original_files['work/race_details.json'].lstrip('\ufeff')).get(row['race'],{})
                    inverse=row['source_change']
                    if row['field']=='registration':inverse['old_registration_check']=original_details.get('registrationCheck')
                    if row['field'] in ('price_rub','price_until'):
                        old_slot=next(s for s in original_details.get('slots',[]) if s['id']==row['slot_id'])
                        inverse['old_tariff']={k:old_slot[k] for k in ('priceUntil','priceSource') if k in old_slot}
                    prs=api(f"repos/{repo}/pulls?state=closed&head={repo.split('/')[0]}:pilot/auto-{row['auto_key']}&per_page=100")
                    if len(prs)!=1 or not prs[0].get('merged_at'):
                        raise ValueError('Исходный автоматический PR не слит')
            elif action!='добавить':
                report, baselines = collect_fresh(selected, load('.pilot/previous-documents.json', {}),
                                               load('.pilot/previous-inventory.json', {}))
                selected = confirm_revision(selected, queue, report, baselines)
            base_sha = git('rev-parse', 'HEAD')
            files, _ = base_data(base_sha)
            key, plan, output = make_plan(selected, action, files, baselines, comment, base_sha, policy_signature(base_sha))
            if output == files:
                raise ValueError('Это решение уже записано; новых изменений нет.')
            for path, text in output.items():
                (folder / Path(path).name).write_text(text, encoding='utf-8')
            (folder / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
            (folder / 'body.md').write_text(render_body(plan), encoding='utf-8')
            (folder / 'key.txt').write_text(key, encoding='ascii')
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
                stream.write('changed=true\n')
        except ValueError as error:
            from pilot.review_queue import table_cell
            Path('.pilot/owner-feedback.md').write_text(table_cell(str(error))+'\n', encoding='utf-8')
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
                stream.write('changed=false\n')
    else:
        plan = load(folder / 'plan.json', {})
        key = (folder / 'key.txt').read_text(encoding='ascii')
        try:
            url = publish(repo, os.environ['APP_SLUG'], folder, plan, key, os.environ.get('AUTO_APPLY', 'off'))
        except ValueError as error:
            from pilot.review_queue import table_cell
            Path('.pilot/owner-feedback.md').write_text(table_cell(str(error))+'\n', encoding='utf-8')
            return
        (folder / 'pr-url.txt').write_text(url, encoding='utf-8')
        status = api(f"repos/{repo}/pulls/{url.rsplit('/',1)[1]}")
        if status.get('merged_at'):
            feedback = f'Этот [PR]({url}) уже слит; повторный не создавался.'
        elif status['state'] == 'closed':
            feedback = f'Этот [PR]({url}) закрыт без слияния; повторно он не открывается.'
        else:
            feedback = f'Решение и данные предложены одним [PR]({url}). '
            feedback += ('При зелёных обязательных проверках он будет принят автоматически.'
                         if os.environ.get('AUTO_APPLY') == 'on' else 'AUTO_APPLY выключен; PR требует ручного слияния владельцем.')
        Path('.pilot/owner-feedback.md').write_text(feedback+'\n', encoding='utf-8')
        print(url)


if __name__ == '__main__':
    main()
