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
"""
import json
import re
from datetime import date
from pathlib import Path

# Страны СНГ и соседние территории — отдельная группа «Соседи» в фильтре.
NEIGHBOURS = {'W-' + code for code in ('ARM', 'AZE', 'BLR', 'KAZ', 'KGZ', 'MDA', 'TJK', 'TKM', 'UZB', 'GEO', 'B35', 'B37')}  # B35 — Абхазия, B37 — Южная Осетия в варианте Natural Earth для России
PREFIX = 'W-'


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
    offset = detail.get('utcOffset')
    assert isinstance(offset, str) and re.fullmatch(r'[+-](?:0\d|1[0-4]):(?:00|30|45)', offset), (name, 'utcOffset', offset)
    fields = {'abroad': 'near' if code in NEIGHBOURS else 'world'}
    original = detail.get('originalName')
    if original is not None:
        assert isinstance(original, str) and original.strip() == original and original and original != name, (name, 'originalName')
    if 'lottery' in detail:
        lottery = detail['lottery']
        assert isinstance(lottery, dict) and set(lottery) <= {'season', 'opens', 'closes', 'results', 'url'}, (name, 'lottery')
        assert type(lottery.get('season')) is int and 2027 <= lottery['season'] <= 2029, (name, 'lottery season')
        days = [lottery[key] for key in ('opens', 'closes', 'results') if key in lottery]
        assert days and all(date.fromisoformat(day).isoformat() == day for day in days), (name, 'lottery dates')
        assert days == sorted(days), (name, 'lottery dates out of order')
        assert lottery.get('url', 'https://').startswith('https://'), (name, 'lottery url')
    return fields
