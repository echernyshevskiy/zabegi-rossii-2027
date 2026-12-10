"""Reject mutable external Action references in every workflow."""
from pathlib import Path
import re
import yaml


def check(root=Path('.github/workflows')):
    failures = []
    for path in sorted(root.glob('*.y*ml')):
        document = yaml.safe_load(path.read_text(encoding='utf-8'))
        for name, job in document['jobs'].items():
            for entry in [job, *job.get('steps', [])]:
                reference = entry.get('uses')
                if reference and not reference.startswith('./'):
                    if not re.fullmatch(r'[^@]+@[a-f0-9]{40}', reference):
                        failures.append(f'{path}:{name}: external action must use a full commit SHA')
    if failures:
        raise SystemExit('\n'.join(failures))


if __name__ == '__main__':
    check()
