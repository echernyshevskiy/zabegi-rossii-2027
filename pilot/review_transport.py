"""GitHub transport for the permanent review issue and data-only queue state."""
import json
import subprocess

ISSUE = 41
BOT = 'github-actions[bot]'


def command(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8', timeout=60).strip()


def api(path):
    return json.loads(command('gh', 'api', '--method', 'GET', path))


def write(method, path, value):
    result = subprocess.run(['gh', 'api', '--method', method, path, '--input', '-'],
                            input=json.dumps(value, ensure_ascii=False), text=True,
                            encoding='utf-8', capture_output=True, check=True, timeout=60)
    return json.loads(result.stdout) if result.stdout.strip() else None


def comments(repo):
    pages = json.loads(command('gh', 'api', '--paginate', '--slurp',
                               f'repos/{repo}/issues/{ISSUE}/comments?per_page=100'))
    return [row for page in pages for row in page]


def trusted_comment(row):
    return row.get('user', {}).get('login') == BOT and row['user'].get('type') == 'Bot'


def post_once(repo, marker, body):
    if marker not in body:
        body = marker + '\n\n' + body
    for row in comments(repo):
        if trusted_comment(row) and marker in row['body']:
            return row['html_url']
    return write('POST', f'repos/{repo}/issues/{ISSUE}/comments', {'body': body})['html_url']


def owner_comment(repo, number, expected_body=None):
    if type(number) is not int or number <= 0:
        raise ValueError('Некорректный комментарий владельца')
    row = api(f'repos/{repo}/issues/comments/{number}')
    if (row['user']['login'] != repo.split('/')[0] or row.get('author_association') != 'OWNER'
            or row['issue_url'] != f'https://api.github.com/repos/{repo}/issues/{ISSUE}'
            or (expected_body is not None and row['body'] != expected_body)):
        raise ValueError('Решение владельца удалено, изменено или относится к другой задаче')
    issue = api(f'repos/{repo}/issues/{ISSUE}')
    if issue['state'] != 'open' or '<!-- catalog-review -->' not in (issue.get('body') or '') or issue.get('pull_request'):
        raise ValueError('Постоянная задача решений не подтверждена')
    return row


def read_git_json(ref, path, default=None):
    value = subprocess.run(['git', 'show', f'{ref}:{path}'], capture_output=True, check=False)
    if value.returncode:
        if default is not None:
            return default
        raise ValueError('Не найден сохранённый журнал решений')
    return json.loads(value.stdout)


def save_owner_plan(repo, key, plan):
    """Fast-forward-only queue update, preserving unrelated concurrent state."""
    ref = f'repos/{repo}/git/refs/heads/pilot/review-state'
    base = api(f'repos/{repo}/git/ref/heads/pilot/review-state')['object']['sha']
    command('git', 'fetch', '--no-tags', 'origin', base)
    state = read_git_json(base, 'owner-state.json', {'version': 1, 'proposals': {}})
    if state.get('version') != 1:
        raise ValueError('Неизвестный журнал решений')
    for row in plan['selected']:
        if state.get('latest', {}).get(row['id'], 0) > plan['comment_id']:
            raise ValueError('Уже есть более новое решение владельца')
    for row in plan['selected']:
        state.setdefault('latest', {})[row['id']] = plan['comment_id']
    state['proposals'][key] = plan
    tree = api(f'repos/{repo}/git/commits/{base}')['tree']['sha']
    tree = write('POST', f'repos/{repo}/git/trees', {'base_tree': tree, 'tree': [dict(
        path='owner-state.json', mode='100644', type='blob',
        content=json.dumps(state, ensure_ascii=False, indent=2)+'\n')]})['sha']
    commit = write('POST', f'repos/{repo}/git/commits', dict(
        message='Записать точное решение владельца для одного PR', tree=tree, parents=[base]))['sha']
    # Another queue update is not our ancestor and GitHub rejects the fast-forward.
    write('PATCH', ref, {'sha': commit, 'force': False})
    return commit
