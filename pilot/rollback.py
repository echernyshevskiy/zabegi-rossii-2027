"""Exact owner-authorized inverses of numbered, actually merged automatic changes."""
from copy import deepcopy
import json
import re

from pilot.auto_apply import digest


def select(text,digests,posted,created_at,auto_state):
    from pilot.daily_digest import timestamp
    from pilot.review_transport import trusted_comment
    match=re.fullmatch(r'откатить\s+(\d+(?:\s*,\s*\d+)*)',text.strip(),re.I)
    if not match:raise ValueError('Команда отката: откатить 3, 5')
    selected=[]
    for number in dict.fromkeys(re.findall(r'\d+',match[1])):
        candidates=[]
        for snapshot in digests.get('days',{}).values():
            item=snapshot.get('automatic_items',{}).get(number)
            if item and any(trusted_comment(p) and p['body'].replace('\r\n','\n').strip()==snapshot['body'].replace('\r\n','\n').strip() and timestamp(p['created_at'])<=timestamp(created_at) for p in posted):candidates.append(item)
        if len(candidates)!=1:raise ValueError('Номер отката отсутствует в опубликованной сводке или неоднозначен')
        c=deepcopy(candidates[0]);key=c.get('auto_key');plan=auto_state.get('proposals',{}).get(key)
        if not plan or not any(digest(original)==c.get('change_digest') for original in plan['changes']):raise ValueError('Правка не подтверждена журналом автоприменения')
        if c.get('policy_version') is None:
            if c['field'] not in {'price_rub','registration','slot_start','time_limit_min'}:raise ValueError('Старая правка не поддерживает точный откат')
            c['policy_version']=2
        c.update(id='rollback:'+number,revision=digest(c),category='rollback',current=c['new'],proposed=c['old'],source_change=deepcopy(c),subject=c.get('subject','event'))
        proof=deepcopy(c.get('selected') or c['evidence'][0])
        c.update(observations=[proof],proposal_evidence=proof)
        selected.append(c)
    return 'откатить',selected


def build(selected,files,baselines):
    from pilot.autopilot_data import patch
    details=json.loads(files['work/race_details.json'].lstrip('\ufeff'))
    registry=json.loads(files['work/distance_ids.json'].lstrip('\ufeff'))
    inverses=[]
    for row in selected:
        source=row['source_change'];c=deepcopy(source)
        if c.get('policy_version')!=2:raise ValueError('Номер относится к старой политике без точного отката')
        c.update(old=source['new'],new=source['old'],restore_tariff=source.get('old_tariff',{}),restore_registration_check=source.get('old_registration_check'))
        c.pop('price_until',None)
        inverses.append(c)
    output=patch(list(reversed(inverses)),details,files['work/races.txt'],registry,rollback=True)
    return dict(files,**output),[dict(c,id=row['id']) for c,row in zip(inverses,selected)]


def verify_head(head):
    """A rollback has no new-source proof: verify exact persisted consent instead.

    Called by the trusted-main validators, never executes proposed code.
    """
    from pilot.review_transport import api,command,read_git_json,owner_comment
    from pilot.owner_decisions import base_data,verify_plan,verify_consent_shape
    import os
    repo=os.environ.get('GITHUB_REPOSITORY')
    if not repo:return False
    event_path=os.environ.get('GITHUB_EVENT_PATH')
    if event_path:
        from pathlib import Path
        event=json.loads(Path(event_path).read_text(encoding='utf-8'))
        branch=event.get('pull_request',{}).get('head',{}).get('ref')
        if branch is not None and not branch.startswith('pilot/owner-'):return False
    ref=api(f'repos/{repo}/git/ref/heads/pilot/review-state')['object']['sha']
    command('git','fetch','--no-tags','origin',ref)
    state=read_git_json(ref,'owner-state.json',{'proposals':{}})
    for key,plan in state.get('proposals',{}).items():
        if plan.get('action') not in ('откатить','добавить') or plan.get('outcome') in ('closed','merged'):continue
        remote=api(f"repos/{repo}/git/ref/heads/{plan['branch']}")['object']['sha']
        if remote!=head:continue
        verify_consent_shape(key,plan);owner_comment(repo,plan['comment_id'],plan['comment_body'])
        files,baselines=base_data(plan['base_sha'])
        paths=command('git','diff','--name-only',plan['base_sha'],head).splitlines()
        if not set(paths)<=set(files):raise ValueError('В откате есть посторонние файлы')
        proposed={p:command('git','show',f'{head}:{p}')+'\n' for p in files}
        verify_plan(plan,files,baselines,proposed)
        if plan['action']=='добавить':
            from pilot.new_races import verify
            for row in plan['selected']:verify(row['proposed'],row['race_id'],owner=True)
        return True
    return False
