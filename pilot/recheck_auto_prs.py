"""Select recorded open automatic PRs for trusted-main validation after code changes."""
import json,os,re
from pathlib import Path
from pilot.auto_apply_live import command,load_state,plan_id


def unfinished(pr,main):
    """Плановый повтор: PR на текущей main, обязательные статусы ещё не все зелёные."""
    from pilot.auto_apply_live import REQUIRED
    from pilot.pr_checks import states
    if pr.get('baseRefOid')!=main:return False  # на старой main его всё равно заменит следующий прогон
    current=states(pr)
    return not all(current.get(name)=={'SUCCESS'} for name in REQUIRED)


def select(prs,state,*,main=None):
    """После правки main — все записанные открытые PR; по расписанию (main задана) — только незавершённые."""
    result=[]
    for pr in prs:
        if main is not None and not unfinished(pr,main):continue
        branch=pr.get('headRefName','')
        if (pr.get('state')!='OPEN' or pr.get('isDraft') or pr.get('isCrossRepository')
            or pr.get('baseRefName')!='main' or not (pr.get('author') or {}).get('is_bot')
            or not re.fullmatch(r'pilot/auto-[0-9a-f]{64}',branch)):continue
        key=branch.removeprefix('pilot/auto-');plan=state.get('proposals',{}).get(key)
        if not plan or plan.get('outcome') in ('closed','merged') or plan_id(plan)!=key:continue
        if type(pr.get('number')) is not int or pr['number']<=0:raise ValueError('Invalid PR number')
        result.append(str(pr['number']))
    return sorted(set(result),key=int)


def main():
    state=load_state(json.loads(Path('.pilot/auto-state.json').read_text(encoding='utf-8')))
    prs=json.loads(command('gh','pr','list','--repo',os.environ['GITHUB_REPOSITORY'],'--base','main','--state','open','--limit','1000','--json','number,state,isDraft,isCrossRepository,author,headRefName,baseRefName,baseRefOid,statusCheckRollup'))
    scheduled=os.environ.get('GITHUB_EVENT_NAME')=='schedule'
    numbers=select(prs,state,main=os.environ['GITHUB_SHA'] if scheduled else None)
    if len(numbers)>100:raise ValueError('Too many automatic PRs for one recheck')
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:out.write('prs='+json.dumps(numbers)+'\n')
    print('Открытых записанных автоматических PR для перепроверки: '+str(len(numbers)))

if __name__=='__main__':main()
