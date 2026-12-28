"""Зарубежные старты: страна, оригинальное название, валюта, часовой пояс и лотерея.

Строка зарубежного старта в races.txt устроена как у российского, только в колонке
региона стоит «W-» и код страны из natural-earth-countries.json: W-DEU, W-USA, W-KAZ.
Приставка нужна, потому что голые коды стран совпадают с регионами России
(CHE — Швейцария и Челябинская область, PER — Перу и Пермский край).

Поля в race_details.json (по названию старта):
- utcOffset — обязательно, «+02:00»: от него считаются сроки регистрации;
- originalName — название на языке организатора, показывается под русским и ищется;
- currency — валюта цен по ISO 4217 («EUR»), по умолчанию рубли;
- lottery — лотерея на слот: {"season": 2028, "opens", "closes", "results": даты
  ГГГГ-ММ-ДД, хотя бы одна, "url": https}. Для мейджоров в карточке 2027 года
  показываются и даты лотереи на следующий год.
Российским стартам эти поля, кроме currency="RUB", не нужны.

Флаг страны — картинка из work/flags (эмодзи-флаги Windows не рисует). Мировые
мейджоры перечислены по номерам стартов в work/world_majors.json: на них кнопка
«Мировые мейджоры» в фильтрах.
"""
import base64
import json
import re
from datetime import date
from pathlib import Path

# Страны СНГ и соседние территории — отдельная группа «Соседи» в фильтре.
NEIGHBOURS = {'W-' + code for code in ('ARM', 'AZE', 'BLR', 'KAZ', 'KGZ', 'MDA', 'TJK', 'TKM', 'UZB', 'GEO', 'B35', 'B37')}  # B35 — Абхазия, B37 — Южная Осетия в варианте Natural Earth для России
PREFIX = 'W-'
# В российском варианте контуров Абхазия и Южная Осетия — отдельные территории без кода
# ISO; флаг Грузии им не ставим, своего флага у набора нет — карточка без флага.
NO_FLAG = {PREFIX + 'B35', PREFIX + 'B37'}


def load_flag_codes(path):
    """«W-» + код страны → двухбуквенный код флага (ISO 3166-1 alpha-2, строчными)."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {PREFIX + c['code']: c['iso2'].lower() for c in data['countries']
            if PREFIX + c['code'] not in NO_FLAG and re.fullmatch(r'[A-Z]{2}', c.get('iso2') or '')}


def flag_css(used, flag_codes, flags_dir):
    """CSS с флагами только тех стран, где есть старты; без файла флага сборка падает."""
    rules = []
    for code in sorted(used):
        if code in NO_FLAG:
            continue
        flag = flag_codes.get(code)
        assert flag, f'У страны {code} нет кода флага в natural-earth-countries.json'
        path = Path(flags_dir) / f'{flag}.svg'
        assert path.is_file(), f'Нет флага {path.name} для {code}: положите файл из flag-icons, см. work/flags/README.md'
        data = base64.b64encode(path.read_bytes()).decode('ascii')
        rules.append(f'.flag-{flag}{{background-image:url("data:image/svg+xml;base64,{data}")}}')
    return '\n'.join(rules)


def load_majors(path, abroad_ids):
    """Номера стартов серии мировых мейджоров; каждый должен быть зарубежным стартом каталога."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    majors = data['races']
    assert isinstance(majors, list) and all(type(rid) is int for rid in majors) and len(set(majors)) == len(majors), 'world_majors.json'
    assert set(majors) <= set(abroad_ids), f'Мейджоры не среди зарубежных стартов: {sorted(set(majors) - set(abroad_ids))}'
    return set(majors)


def load_countries(path):
    """«W-» + код страны → русское название из подготовленного файла Natural Earth (без России)."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {PREFIX + c['code']: c['name'] for c in data['countries']
            if c['code'] != 'RUS' and c['name'] and re.fullmatch(r'[A-Z][A-Z0-9]{2}', c['code'])}


def check_codes(countries, region_codes):
    clash = set(countries) & set(region_codes)
    assert not clash, f'Коды стран совпадают с кодами регионов России: {sorted(clash)}'


def abroad_fields(name, code, detail, countries):
    """Поля записи для страницы. Для российского старта — пусто, но лишние поля запрещены."""
    detail = detail or {}
    currency = detail.get('currency', 'RUB')
    assert isinstance(currency, str) and re.fullmatch(r'[A-Z]{3}', currency), (name, 'currency', currency)
    if code not in countries:
        for field in ('utcOffset', 'originalName', 'lottery'):
            assert field not in detail, (name, field, 'только для зарубежных стартов')
        assert currency == 'RUB', (name, 'currency', 'у российского старта цены в рублях')
        return {}
    priced = any('price' in s or s.get('tariffs') for s in [*detail.get('slots', []), *detail.get('retiredSlots', [])])
    assert not priced or 'currency' in detail, (name, 'currency', 'у зарубежного старта с ценами валюта указывается явно')
    offset = detail.get('utcOffset')
    assert isinstance(offset, str) and re.fullmatch(r'[+-](?:0\d|1[0-4]):(?:00|30|45)', offset), (name, 'utcOffset', offset)
    fields = {'abroad': 'near' if code in NEIGHBOURS else 'world'}
    original = detail.get('originalName')
    if original is not None:
        assert isinstance(original, str) and original.strip() == original and original and original != name, (name, 'originalName')
    if 'lottery' in detail:
        lottery = detail['lottery']
        assert isinstance(lottery, dict) and set(lottery) <= {'season', 'opens', 'closes', 'results', 'usual', 'kind', 'url'}, (name, 'lottery')
        assert type(lottery.get('season')) is int and 2027 <= lottery['season'] <= 2029, (name, 'lottery season')
        assert lottery.get('kind', 'qualifying') == 'qualifying', (name, 'lottery kind')
        days = [lottery[key] for key in ('opens', 'closes', 'results') if key in lottery]
        if 'usual' in lottery:
            # Обычный период — ориентир по прошлым сезонам: вместе с объявленными датами не бывает.
            usual = lottery['usual']
            assert not days, (name, 'lottery usual together with dates')
            assert (isinstance(usual, str) and usual == usual.strip() and 0 < len(usual) <= 60
                    and not usual.endswith('.') and not usual.lower().startswith('обычно')), (name, 'lottery usual')
            assert 'url' in lottery, (name, 'lottery usual without url')
        else:
            assert days and all(date.fromisoformat(day).isoformat() == day for day in days), (name, 'lottery dates')
            assert days == sorted(days), (name, 'lottery dates out of order')
        assert lottery.get('url', 'https://').startswith('https://'), (name, 'lottery url')
    return fields
