"""Каждый шаг Actions, который запускает код проекта, ставит его библиотеки заранее.

Так уже падали автоматический PR (10.12.2026) и сводка дня (12.12.2026): задание
запускало модуль, которому через цепочку импортов нужны bs4 и pypdf, а
`pip install -r requirements-pilot.txt` в этом задании не было.

Проверка статическая и с запасом: учитываются и импорты внутри функций. Если код
задания доходит до сторонней библиотеки, задание обязано поставить зависимости до
этого шага. Исключение — только записанное ниже, с причиной.
"""

import ast
import re
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
LOCAL = {'pilot', 'work', 'team', 'security'}
INSTALL = 'pip install -r requirements-pilot.txt'
RUN = re.compile(r'\bpython3?\s+(?:-[A-Za-z]\s+)*(?:-m\s+((?:pilot|work|team|security)(?:\.\w+)+)'
                 r'|((?:pilot|work)/[\w/]+)\.py)')

# Шаги, которые нарочно работают до установки зависимостей.
WITHOUT_INSTALL = {
    ('validate-catalog-pr.yml', 'prices', 'pilot.pr_validation'):
        'Сравнивает base и head системным python3 до setup-python; ветка сравнения '
        'использует только стандартную библиотеку, сторонние нужны лишь функции повтора.',
}


def module_file(name, near=None):
    parts = name.split('.')
    candidates = [ROOT.joinpath(*parts)]
    if near is not None and len(parts) == 1:
        candidates.insert(0, near / parts[0])  # «import course_data» в скрипте work/
    for base in candidates:
        for path in (base.with_suffix('.py'), base / '__init__.py'):
            if path.exists():
                return path
    return None


def third_party(name, *, top_level_only=False, seen=None, near=None):
    """Сторонние библиотеки, до которых доходит модуль: {библиотека: модуль-импортёр}."""
    seen = set() if seen is None else seen
    path = module_file(name, near)
    if path is None or path in seen:
        return {}
    seen.add(path)
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    nodes = tree.body if top_level_only else ast.walk(tree)
    package = name if path.name == '__init__.py' else name.rpartition('.')[0]
    found = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level and not package:
                names = [node.module]  # «from .course_data import …» в модуле, открытом как скрипт
            elif node.level:
                base = package.split('.')[:len(package.split('.')) - node.level + 1]
                names = ['.'.join(base + ([node.module] if node.module else []))]
            else:
                names = [node.module]
                # «from pilot import check_sources» — подмодуль; «from x import name» — нет.
                names += [f'{node.module}.{a.name}' for a in node.names
                          if module_file(f'{node.module}.{a.name}') is not None]
        else:
            continue
        for imported in names:
            top = imported.split('.')[0]
            local = module_file(imported, path.parent)
            if top in LOCAL or (local is not None and local.parent == path.parent):
                if local is not None:
                    for library, via in third_party(imported, top_level_only=top_level_only,
                                                    seen=seen, near=path.parent).items():
                        found.setdefault(library, via)
            elif top not in sys.stdlib_module_names and top != '__future__':
                found.setdefault(top, name)
    return found


def entry_points(text):
    """(задание, модуль, номер строки, поставлены ли зависимости раньше) для одного файла."""
    job, installed, in_jobs = None, False, False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('jobs:'):
            in_jobs = True
            continue
        header = re.match(r'^  ([\w-]+):\s*$', line)
        if in_jobs and header:
            job, installed = header.group(1), False
            continue
        if job is None:
            continue
        if INSTALL in line:
            installed = True
        for match in RUN.finditer(line):
            module = match.group(1) or match.group(2).replace('/', '.')
            if '.tests' not in module:
                yield job, module, number, installed


def problems(name, text):
    found = []
    for job, module, number, installed in entry_points(text):
        if installed:
            continue
        if (name, job, module) in WITHOUT_INSTALL:
            libraries = third_party(module, top_level_only=True)
        else:
            libraries = third_party(module)
        if libraries:
            found.append(f'{name}:{number} задание {job} запускает {module} без {INSTALL}; '
                         f'нужны {", ".join(f"{k} (через {v})" for k, v in sorted(libraries.items()))}')
    return found


class WorkflowDependencies(TestCase):
    def test_every_job_installs_libraries_before_running_code_that_needs_them(self):
        found = []
        for path in sorted((ROOT / '.github/workflows').glob('*.yml')):
            found += problems(path.name, path.read_text(encoding='utf-8'))
        self.assertEqual(found, [], '\n'.join(found))

    def test_exceptions_still_exist_and_import_without_third_party_libraries(self):
        for (name, job, module), reason in WITHOUT_INSTALL.items():
            with self.subTest(module=module):
                text = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
                self.assertIn((job, module), {(j, m) for j, m, _, _ in entry_points(text)}, reason)
                self.assertEqual(third_party(module, top_level_only=True), {})

    def test_the_two_past_failures_would_have_been_caught(self):
        digest = ('jobs:\n  daily_digest:\n    steps:\n      - uses: actions/setup-python@v7\n'
                  '      - run: python -m pilot.daily_digest publish\n')
        self.assertEqual(len(problems('source-pilot.yml', digest)), 1)
        self.assertIn('bs4', problems('source-pilot.yml', digest)[0])
        fixed = digest.replace('      - run: python -m pilot.daily',
                               f'      - run: python -m {INSTALL}\n      - run: python -m pilot.daily')
        self.assertEqual(problems('source-pilot.yml', fixed), [])
        late = digest + f'      - run: python -m {INSTALL}\n'
        self.assertEqual(len(problems('source-pilot.yml', late)), 1, 'установка после запуска не считается')

    def test_project_scripts_with_sibling_imports_are_not_mistaken_for_libraries(self):
        self.assertEqual(third_party('work.build_report'), {})
        self.assertIn('bs4', third_party('pilot.check_sources'))
