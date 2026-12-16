"""Publication receipts from the same validated data used to build the calendar."""
import hashlib,json,re,subprocess
from pathlib import Path

FILENAME='proposal-publications.json'


def mapping(root):
    path=Path(root)/'work/proposal_resolutions.json'
    if not path.exists():return []
    data=json.loads(path.read_text(encoding='utf-8'))
    if data.get('version')!=1 or not isinstance(data.get('resolutions'),list):raise ValueError('Unknown proposal resolutions')
    ids=set();requests=set()
    for row in data['resolutions']:
        if (not isinstance(row,dict) or not {'issue','request_id','proposal_digest','race_id','pr'}<=set(row)
                or set(row)-{'issue','request_id','proposal_digest','race_id','pr','commit'}
                or any(type(row[k]) is not int or row[k]<=0 for k in ('issue','race_id','pr'))
                or not re.fullmatch(r'[a-f0-9-]{36}',row['request_id'])
                or not re.fullmatch(r'[a-f0-9]{64}',row['proposal_digest'])
                or ('commit' in row and not re.fullmatch(r'[a-f0-9]{40}',row['commit']))
                or row['issue'] in ids or row['request_id'] in requests):raise ValueError('Invalid/duplicate proposal resolution')
        ids.add(row['issue']);requests.add(row['request_id'])
    return data['resolutions']


def race_row(text,rid):
    found=[line for line in text.splitlines() if line.startswith(str(rid)+'|')]
    if len(found)>1:raise ValueError('Duplicate race ID')
    return found[0] if found else None


def introduced(root,resolution):
    """No network and no trust in issue titles, comments, matching names, or closed state."""
    def git(*args):return subprocess.check_output(['git',*args],cwd=root,stderr=subprocess.DEVNULL).decode('utf-8-sig')
    rid=resolution['race_id'];commit=resolution.get('commit')
    if not commit:
        try:
            candidates=git('log','--first-parent','--diff-merges=first-parent','--reverse','--format=%H','-G',r'^'+str(rid)+r'\|','HEAD','--','work/races.txt').splitlines()
            for candidate in candidates:
                try:
                    if not race_row(git('show',candidate+'^:work/races.txt'),rid) and race_row(git('show',candidate+':work/races.txt'),rid):
                        commit=candidate;break
                except subprocess.CalledProcessError:continue
        except (OSError,subprocess.CalledProcessError):return None
    if not commit:return None
    try:
        if subprocess.run(['git','merge-base','--is-ancestor',commit,'HEAD'],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            return None  # Archives/shallow test checkouts cannot attest history; never fabricate a receipt.
    except OSError:return None
    try:
        if race_row(git('show',commit+'^:work/races.txt'),rid):return None
        row=race_row(git('show',commit+':work/races.txt'),rid)
        if not row:return None
        name=row.split('|')[8]
        details=json.loads(git('show',commit+':work/race_details.json')).get(name,{})
        registry=json.loads(git('show',commit+':work/distance_ids.json'))['races'][str(rid)]
    except (subprocess.CalledProcessError,KeyError,ValueError):return None
    raw=json.dumps(dict(row=row,detail=details,distances=registry),ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return dict(commit=commit,race_name=name,introduced_race_hash=hashlib.sha256(raw.encode()).hexdigest())


def profile_links(root):
    """Заявки, указанные в профилях ручного добавления (pilot/race_additions.json, поле proposal).

    Профиль сливается первым PR, данные — вторым; связь пишут сразу в профиль, а номер PR
    с данными находится сам, как у автодобавления.
    """
    path=Path(root)/'pilot/race_additions.json'
    if not path.exists():return {}
    races=json.loads(path.read_text(encoding='utf-8-sig')).get('races',{})
    return {int(rid):profile['proposal'] for rid,profile in races.items()
            if str(rid).isdigit() and isinstance(profile,dict) and 'proposal' in profile}


def automatic(root,known):
    """Старты, добавленные по заявке участника: сборщиком (newRaceSource.route.proposal)
    или вручную по профилю с полем proposal.

    PR берётся из темы коммита, который ввёл номер старта («… (#310)»). Это только подсказка:
    pilot/proposal_completion.py до закрытия заявки сверяет, что этот PR слит именно этим коммитом.
    """
    path=Path(root)/'work/race_details.json'
    if not path.exists():return []
    details=json.loads(path.read_text(encoding='utf-8-sig'));profiles=profile_links(root)
    text=(Path(root)/'work/races.txt').read_text(encoding='utf-8-sig');result=[]
    for line in text.splitlines():
        parts=line.split('|')
        if len(parts)<9 or not parts[0].isdigit():continue
        link=details.get(parts[8],{}).get('newRaceSource',{}).get('route',{}).get('proposal') or profiles.get(int(parts[0]))
        if not isinstance(link,dict) or link.get('issue') in known:continue
        proof=introduced(root,dict(race_id=int(parts[0])))
        if not proof:continue
        try:subject=subprocess.check_output(['git','log','-1','--format=%s',proof['commit']],cwd=root,stderr=subprocess.DEVNULL).decode('utf-8').strip()
        except (OSError,subprocess.CalledProcessError):continue
        pr=re.search(r'\(#([1-9][0-9]*)\)$',subject)
        if not pr:continue
        row=dict(issue=link['issue'],request_id=link['request_id'],proposal_digest=link['proposal_digest'],race_id=int(parts[0]),pr=int(pr[1]))
        if (type(row['issue']) is not int or row['issue']<=0 or not re.fullmatch(r'[a-f0-9-]{36}',str(row['request_id']))
                or not re.fullmatch(r'[a-f0-9]{64}',str(row['proposal_digest']))):continue
        result.append(row)
    return result


def build_feed(root,visible_ids=None):
    root=Path(root);text=(root/'work/races.txt').read_text(encoding='utf-8-sig');publications=[]
    explicit=mapping(root)
    for resolution in [*explicit,*automatic(root,{r['issue'] for r in explicit})]:
        rid=resolution['race_id']
        if not race_row(text,rid) or (visible_ids is not None and rid not in visible_ids):continue
        proof=introduced(root,resolution)
        if proof:publications.append(dict(resolution,**proof))
    return dict(version=1,publications=publications)
