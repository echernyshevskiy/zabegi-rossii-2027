"""Recheck proposed registration states using trusted main-branch adapters."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess

from pilot.check_sources import configured_sources,load_baselines,check_source
from pilot.review_queue import role_rank
from pilot.pr_validation import collect_with_retry, RECHECK


def changed_states(before,after):
    changes=[]
    for name,old in before.items():
        state=after.get(name,{}).get('state')
        if old.get('state')!=state:
            if state not in ('open','closed','soldout','planned'):
                raise ValueError(f'{name}: unsupported registration change')
            changes.append((name,state))
    return changes


def changed_deadlines(before,after):
    """Сроки приёма заявок, которые автоматика записала или изменила: (старт, срок или None, площадка).

    Срок с `deadlineSource` прочитан с площадки и подтверждается свежим чтением. Срок без пометки
    внесён человеком, его проверяет обычный разбор PR; снять пометку вместе со сроком может только человек."""
    from pilot.registration_deadline import current
    changes=[]
    for name,old in before.items():
        was,now=current(old),current(after.get(name,{}))
        if was==now:continue
        if now[1] is not None or (was[1] is not None and now[0] is None):
            changes.append((name,now[0],now[1]))
    return changes


def validate_deadlines(report,changes,baselines):
    """Срок принимается, только если свежее чтение площадки даёт ровно его и тот же адрес источника."""
    from pilot.autopilot_validation import conflict_reason, explained
    failures=[]
    for name,expected,source in changes:
        choice,why=explained(report,baselines,name,'registration_deadline')
        if choice is None:
            failures.append(f'{name}: срок приёма заявок не подтверждён свежим чтением площадки'
                            +(f' ({why})' if why else ''))
        elif conflict_reason(choice):
            failures.append(f'{name}: '+conflict_reason(choice))
        elif choice['new']!=expected:
            failures.append(f'{name}: срок расходится с площадкой')
        elif expected is not None and choice['selected']['url']!=source:
            failures.append(f'{name}: адрес источника срока не совпадает с прочитанным')
    return failures


def validate(report,changes,baselines):
    definitions={s.key:s for s in configured_sources(baselines) if 'registration' in s.checks}
    failures=[]
    for name,expected in changes:
        from pilot.autopilot_validation import conflict_reason, selected
        choice=selected(report,baselines,name,'registration')
        if choice is not None:
            conflict = conflict_reason(choice)
            if conflict or choice['new']!=expected:
                failures.append(f'{name}: ' + (conflict or 'статус расходится с выбранным первоисточником'))
            continue
        eligible=[s for s in definitions.values() if s.race==name]
        rank=max((role_rank('registration',s.key) for s in eligible),default=-1)
        states=[]
        for result in report['sources']:
            source=definitions.get(result['source'])
            if (not source or source.race!=name or result.get('race')!=name or result.get('url')!=source.url
                    or 'error' in result or role_rank('registration',source.key)!=rank):
                continue
            fields=result.get('fields',[])
            if 'date_range' in source.checks and not any(f['field']=='date_range' and f['decision']=='unchanged' for f in fields):
                continue
            states.extend(f['observed'] for f in fields if f['field']=='registration'
                          and f['decision'] in ('unchanged','candidate','observed_only'))
        if not states or any(state!=expected for state in states):
            failures.append(f'{name}: {expected}')
    return failures


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--head',default='FETCH_HEAD');args=parser.parse_args()
    head=subprocess.check_output(['git','rev-parse','--verify',f'{args.head}^{{commit}}'],text=True).strip()
    from pilot.rollback import verify_head
    if verify_head(head):
        print('Подтверждён точный откат владельца');return
    base=subprocess.check_output(['git','merge-base','origin/main',head],text=True).strip()
    def read(ref):return json.loads(subprocess.check_output(['git','show',f'{ref}:work/race_details.json']))
    from pilot.catalog_names import align_renamed,read_races
    # Переименованный старт сравниваем с его прежней записью по постоянному ID.
    from pilot.race_additions import reviewed_update_names
    abroad=reviewed_update_names(base,head)  # статус зарубежных подтверждает проверка дат по страницам профиля
    aligned=align_renamed(read(base),read_races(base),read_races(head))
    changes=[c for c in changed_states(aligned,read(head)) if c[0] not in abroad]
    deadlines=[c for c in changed_deadlines(aligned,read(head)) if c[0] not in abroad]
    if not changes and not deadlines:
        print('No registration states changed.');return
    baselines=load_baselines();names={name for name,*_ in [*changes,*deadlines]}
    selected=[s for s in configured_sources(baselines) if s.race in names and 'registration' in s.checks]
    def collect():
        with ThreadPoolExecutor(max_workers=4) as executor:
            return {'sources':list(executor.map(lambda s:check_source(s,baselines[s.race],None),selected))}
    report=collect_with_retry(collect)
    from pilot.autopilot_validation import shared_choices
    with shared_choices(report, baselines):
        failures=validate(report,changes,baselines)+validate_deadlines(report,deadlines,baselines)
    if failures:raise ValueError('Регистрация не подтверждена свежими данными: '+'; '.join(failures)+'. '+RECHECK)
    print(f'Confirmed current registration states for {len(changes)} events and deadlines for {len(deadlines)}.')


if __name__=='__main__':main()
