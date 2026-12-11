"""Переименование старта в PR: сопоставляем подробности по постоянному ID, а не по названию.

`work/race_details.json` хранит подробности под названием старта, поэтому при правке
названия ключ меняется. Проверки PR сравнивают состояние до и после по ключу — без
сопоставления переименованный старт выглядел бы как удалённый и новый.
"""
import csv
import subprocess


def race_names(text):
    rows = csv.reader((text or '').lstrip('\ufeff').splitlines(), delimiter='|', quoting=csv.QUOTE_NONE)
    return {r[0]: r[8] for r in rows if r and not r[0].startswith('#') and len(r) > 8}


def align_renamed(before, base_races, head_races):
    """Вернуть `before`, где ключи переименованных стартов заменены на новые названия."""
    old, new = race_names(base_races), race_names(head_races)
    aligned = dict(before)
    for rid, name in old.items():
        target = new.get(rid)
        if target and target != name and name in aligned and target not in before:
            aligned[target] = aligned.pop(name)
    return aligned


def read_races(ref):
    return subprocess.check_output(['git', 'show', f'{ref}:work/races.txt']).decode('utf-8-sig')
