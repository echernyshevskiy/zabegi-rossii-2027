"""Turn an owner's single issue comment into review decisions for a PR."""

import argparse
import json
import re
from pathlib import Path


COMMAND = re.compile(r'^(принять|отклонить)\s+([^\s]+)$', re.IGNORECASE)


def select_entries(queue, comment):
    match = COMMAND.fullmatch(comment.strip())
    if not match:
        raise ValueError('Команда: «принять ID», «отклонить ID» или «принять НОМЕР:ИСТОЧНИК».')
    action, target = match.group(1).lower(), match.group(2)
    entries = queue['entries']
    if target in entries:
        row = entries[target]
        if row['status'] != 'pending':
            raise ValueError('Вопрос уже закрыт или его нужно обновить перед решением.')
        selected = [row]
    else:
        from pilot.review_queue import review_bucket
        race, separator, source = target.partition(':')
        if not separator or not race.isdecimal() or not source.startswith('regulation-schedule-'):
            raise ValueError('Группу можно выбрать только по номеру старта и источнику положения.')
        selected = [row for row in entries.values()
                    if row['status'] == 'pending' and row['race_id'] == int(race)
                    and review_bucket(row) == 'ready'
                    and any(item['source'] == source for item in row['observations'])]
        if not selected:
            raise ValueError('Для этой группы нет готовых к принятию вопросов.')
        identities = {(item['url'], item.get('document_edition'))
                      for row in selected for item in row['observations'] if item['source'] == source}
        if len(identities) != 1:
            raise ValueError('В группе больше одной редакции или ссылки документа.')
    if action == 'принять' and any(row['proposed'] is None for row in selected):
        raise ValueError('Неоднозначное значение нельзя принять без выбора источника.')
    return action, selected


def apply_comment(queue, decisions, comment, issue_url):
    action, selected = select_entries(queue, comment)
    outcome = 'approve' if action == 'принять' else 'dismiss'
    updated = dict(decisions)
    changed = []
    for row in selected:
        existing = decisions.get(row['id'], {})
        if (existing.get('revision') == row['revision']
                and existing.get('outcome') == outcome
                and (outcome != 'approve'
                     or existing.get('value', row['proposed']) == row['proposed'])):
            continue
        evidence = row.get('proposal_evidence') or row['observations'][0]
        decision = {
            'revision': row['revision'], 'outcome': outcome,
            'note': f'Решение владельца в {issue_url}',
            'url': evidence['url'],
        }
        if outcome == 'approve':
            decision['value'] = row['proposed']
        updated[row['id']] = decision
        changed.append(row['id'])
    return updated, changed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--decisions', type=Path, required=True)
    parser.add_argument('--comment', required=True)
    parser.add_argument('--issue-url', required=True)
    parser.add_argument('--selected', type=Path, required=True)
    args = parser.parse_args()
    queue = json.loads(args.queue.read_text(encoding='utf-8'))
    decisions = json.loads(args.decisions.read_text(encoding='utf-8'))
    updated, selected = apply_comment(queue, decisions, args.comment, args.issue_url)
    args.decisions.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    args.selected.write_text('\n'.join(selected) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
