"""Configure this ephemeral runner to commit and push as the installed GitHub App."""

import json
import os
import re
import subprocess

from pilot.github_read import read


def configure(slug):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug):
        raise ValueError('Некорректное имя приложения GitHub')
    login = slug + '[bot]'
    user = json.loads(read(f'users/{login}'))
    if type(user.get('id')) is not int or user['id'] <= 0 or user.get('login') != login or user.get('type') != 'Bot':
        raise ValueError('GitHub не подтвердил учётную запись приложения')
    subprocess.run(['git', 'config', 'user.name', login], check=True)
    subprocess.run(['git', 'config', 'user.email', f"{user['id']}+{login}@users.noreply.github.com"], check=True)
    # gh reads the masked, short-lived app token from GH_TOKEN, not from a file.
    subprocess.run(['gh', 'auth', 'setup-git'], check=True)


if __name__ == '__main__':
    configure(os.environ['APP_SLUG'])
