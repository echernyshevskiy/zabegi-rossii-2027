"""Close an explicitly resolved proposal only after its receipt is on the public site."""
import argparse,json,os,re,subprocess
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import URLError
from pilot.proposal_inbox import api,flatten,parse_proposal
from work.proposal_publications import build_feed,FILENAME

MARKER='<!-- race-proposal-published:v1 -->'


def site(repo):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):raise ValueError('Invalid repository')
    owner,name=repo.split('/')
    return f'https://{owner}.github.io/{name}/'


def public_feed(repo):
    with urlopen(Request(site(repo)+FILENAME,headers={'User-Agent':'RunningCalendarPublicationCheck/1.0','Cache-Control':'no-cache'}),timeout=25) as response:
        raw=response.read(500001)
    if len(raw)>500000:raise ValueError('Too large publication receipt')
    feed=json.loads(raw)
    if feed.get('version')!=1 or not isinstance(feed.get('publications'),list):raise ValueError('Unknown publication receipt')
    return feed['publications']


def write(repo,method,path,data):
    result=subprocess.run(['gh','api','--method',method,f'repos/{repo}/'+path,'--input','-'],input=json.dumps(data,ensure_ascii=False),
                          text=True,encoding='utf-8',capture_output=True,check=True,timeout=60)
    return json.loads(result.stdout)


def issue_matches(issue,receipt,owner):
    try:proposal=parse_proposal(issue,owner)
    except (ValueError,TypeError):return False
    return bool(proposal and issue['number']==receipt['issue'] and proposal['request_id']==receipt['request_id'] and proposal['digest']==receipt['proposal_digest'])


def merged_pr(repo,receipt):
    pr=api(f'repos/{repo}/pulls/{receipt["pr"]}')[0]
    return bool(pr.get('merged_at') and pr.get('merge_commit_sha')==receipt['commit']
                and pr.get('base',{}).get('ref')=='main' and pr.get('base',{}).get('repo',{}).get('full_name')==repo)


def completion_comment(receipt,repo):
    return MARKER+'\n\n**Забег опубликован на сайте.**\n\n'+site(repo)+'\n\n'+f'Карточка №{receipt["race_id"]}, PR #{receipt["pr"]}. Проверены слияние, неизменённая заявка и подтверждение из опубликованной сборки.\n\n'+\
        '<!-- proposal-publication:'+json.dumps(receipt,ensure_ascii=False,separators=(',',':'))+' -->'


def completed_comment(comments,receipt):
    for row in comments:
        if row.get('user',{}).get('login')!='github-actions[bot]':continue
        m=re.search(r'<!-- proposal-publication:(.+) -->',row.get('body',''))
        try:
            if m and json.loads(m[1])==receipt:return True
        except ValueError:pass
    return False


def prepare(repo):
    expected=build_feed(Path('.'))['publications']
    if not expected:return []
    try:published=public_feed(repo)
    except (URLError,OSError,ValueError):
        print('Подтверждение на публичном сайте недоступно. Заявки сохранены для следующего запуска.')
        return []
    plans=[]
    for receipt in expected:
        if receipt not in published:continue
        issue=api(f'repos/{repo}/issues/{receipt["issue"]}')[0]
        if not issue_matches(issue,receipt,repo.split('/')[0]) or not merged_pr(repo,receipt):continue
        comments=flatten(api(f'repos/{repo}/issues/{receipt["issue"]}/comments?per_page=100'))
        if issue.get('state')=='closed' and completed_comment(comments,receipt):continue
        plans.append(receipt)
    return plans


def publish(repo,plans):
    # Revalidate the public receipt, main's mapping, original proposal, and merged PR after preparation.
    expected=build_feed(Path('.'))['publications'];published=public_feed(repo) if plans else []
    for receipt in plans:
        if receipt not in expected or receipt not in published:continue
        issue=api(f'repos/{repo}/issues/{receipt["issue"]}')[0]
        if not issue_matches(issue,receipt,repo.split('/')[0]) or not merged_pr(repo,receipt):continue
        comments=flatten(api(f'repos/{repo}/issues/{receipt["issue"]}/comments?per_page=100'))
        if not completed_comment(comments,receipt):
            write(repo,'POST',f'issues/{receipt["issue"]}/comments',dict(body=completion_comment(receipt,repo)))
        if issue.get('state')!='closed':write(repo,'PATCH',f'issues/{receipt["issue"]}',dict(state='closed',state_reason='completed'))


def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','publish']);args=p.parse_args()
    path=Path('.pilot/proposal-completion.json');repo=os.environ['GITHUB_REPOSITORY']
    if args.mode=='prepare':
        plans=prepare(repo);path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(plans,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(f'Подтверждено опубликованных заявок для завершения: {len(plans)}.')
    else:publish(repo,json.loads(path.read_text(encoding='utf-8')))


if __name__=='__main__':main()
