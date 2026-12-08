"""Close bot catalog PRs whose complete patch is included in a newer bot PR."""

import argparse
import json
import re
import subprocess


PR_FIELDS = 'number,url,state,isDraft,author,headRefName,headRefOid,baseRefName,isCrossRepository'
CATALOG_FILES = {'work/race_details.json', 'work/races.txt'}


def command(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8', timeout=60)


def bot_draft(pr, bot_login=None):
    authors = {'app/github-actions', 'github-actions[bot]'}
    if bot_login:
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*\[bot\]', bot_login):
            raise ValueError('Invalid catalog app identity')
        authors.update({bot_login, 'app/' + bot_login.removesuffix('[bot]')})
    return (pr['state'] == 'OPEN' and not pr['isCrossRepository']
            and pr['baseRefName'] == 'main' and pr['author']['is_bot']
            and pr['author']['login'] in authors
            and re.fullmatch(r'pilot/(?:catalog|prices)-[0-9a-f]{64}', pr['headRefName']) is not None)


def json_changes(before, after, path=()):
    changes = {}
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        for key in before:
            changes.update(json_changes(before[key], after[key], path + (key,)))
    elif (isinstance(before, list) and isinstance(after, list) and len(before) == len(after)
          and [row.get('id') if isinstance(row, dict) else None for row in before]
          == [row.get('id') if isinstance(row, dict) else None for row in after]):
        for index, (old, new) in enumerate(zip(before, after)):
            changes.update(json_changes(old, new, path + (index,)))
    elif before != after:
        changes[path] = (json.dumps(before, sort_keys=True, ensure_ascii=False),
                         json.dumps(after, sort_keys=True, ensure_ascii=False))
    return changes


def included_patch(older, newer):
    return bool(older) and all(newer.get(key) == value for key, value in older.items())


def patch(pr):
    command('git', 'fetch', '--no-tags', 'origin', f"refs/pull/{pr['number']}/head")
    head = command('git', 'rev-parse', 'FETCH_HEAD').strip()
    if head != pr['headRefOid']:
        raise ValueError('Pull request changed while reading its patch')
    base = command('git', 'merge-base', 'origin/main', head).strip()
    files = command('git', 'diff', '--name-only', base, head).splitlines()
    if not files or not set(files) <= CATALOG_FILES:
        return {}
    result = {}
    for filename in files:
        old, new = (command('git', 'show', f'{ref}:{filename}') for ref in (base, head))
        if filename.endswith('.json'):
            result.update({(filename, *key): value for key, value in
                           json_changes(json.loads(old), json.loads(new)).items()})
        else:
            rows = []
            for text in (old, new):
                rows.append({line.split('|', 1)[0]: line for line in text.splitlines() if line})
            result.update({(filename, key): (rows[0].get(key), rows[1].get(key))
                           for key in rows[0].keys() | rows[1].keys()
                           if rows[0].get(key) != rows[1].get(key)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--new-pr', required=True, type=int)
    parser.add_argument('--bot-login', help='The configured catalog app login, ending in [bot]')
    parser.add_argument('--apply', action='store_true', help='Close fully superseded bot PRs')
    args = parser.parse_args()
    view = lambda number: json.loads(command('gh', 'pr', 'view', str(number), '--repo', args.repo,
                                             '--json', PR_FIELDS))
    newer = view(args.new_pr)
    if not bot_draft(newer, args.bot_login):
        raise ValueError('The replacement must be an open catalog bot PR in this repository')
    command('git', 'fetch', '--no-tags', 'origin', 'main')
    replacement = patch(newer)
    candidates = json.loads(command('gh', 'pr', 'list', '--repo', args.repo, '--base', 'main',
                                    '--state', 'open', '--limit', '100', '--json', PR_FIELDS))
    for older in candidates:
        if older['number'] >= newer['number'] or not bot_draft(older, args.bot_login):
            continue
        if not included_patch(patch(older), replacement):
            continue
        current, latest = view(older['number']), view(newer['number'])
        if (not bot_draft(current, args.bot_login) or not bot_draft(latest, args.bot_login)
                or current['headRefOid'] != older['headRefOid'] or latest['headRefOid'] != newer['headRefOid']):
            raise ValueError('A pull request changed before supersession')
        if args.apply:
            command('gh', 'pr', 'close', str(older['number']), '--repo', args.repo)
        print(f"{'Closed' if args.apply else 'Would close'} {older['url']}; replaced by {newer['url']}")


if __name__ == '__main__':
    main()
