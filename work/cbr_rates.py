"""Курс ЦБ РФ для справочной цены зарубежных стартов в рублях.

При публикации сайта (pages.yml) скрипт читает официальные курсы ЦБ на сегодня и пишет
небольшой JSON; сборщик с флагом --cbr-rates добавляет к иностранной цене сумму в рублях
и дату курса. Страница сама ничего не запрашивает: всё уже внутри сборки.

Если ЦБ не ответил или ответ странный, файл не пишется, и сайт собирается без рублей —
цена в валюте старта остаётся главной, рубли только подсказка.

    python work/cbr_rates.py --output .pilot/cbr-rates.json
"""
import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

URL = 'https://www.cbr.ru/scripts/XML_daily.asp'
LIMIT = 200_000
# ЦБ публикует курс на следующий рабочий день, а в выходные действует пятничный.
MAX_AGE_DAYS = 7
MAX_AHEAD_DAYS = 3


def parse(xml):
    """Курсы за одну единицу валюты: {'date': 'ГГГГ-ММ-ДД', 'rates': {'USD': 82.79, …}}."""
    root = ElementTree.fromstring(xml)
    stamp = root.get('Date', '')
    if root.tag != 'ValCurs' or not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', stamp):
        raise ValueError('Ответ ЦБ не похож на таблицу курсов')
    rates = {}
    for item in root.findall('Valute'):
        code = item.findtext('CharCode', '')
        nominal = item.findtext('Nominal', '')
        value = item.findtext('Value', '')
        if not re.fullmatch(r'[A-Z]{3}', code) or not re.fullmatch(r'[1-9]\d{0,6}', nominal):
            raise ValueError(f'Непонятная строка курса: {code!r}')
        if not re.fullmatch(r'\d{1,7},\d{1,8}', value):
            raise ValueError(f'Непонятный курс {code}: {value!r}')
        rate = float(value.replace(',', '.')) / int(nominal)
        if code in rates or not (math.isfinite(rate) and rate > 0):
            raise ValueError(f'Повтор или неверный курс {code}')
        rates[code] = rate
    if not {'USD', 'EUR'} <= rates.keys():
        raise ValueError('В ответе ЦБ нет доллара или евро')
    return dict(date=datetime.strptime(stamp, '%d.%m.%Y').date().isoformat(), rates=rates)


def check(table, today):
    """Курс не старше недели и не из далёкого будущего; коды и значения — как после parse."""
    if set(table) != {'date', 'rates'} or not isinstance(table['rates'], dict) or not table['rates']:
        raise ValueError('Файл курсов ЦБ: нужны date и rates')
    on = date.fromisoformat(table['date'])
    if not today - timedelta(days=MAX_AGE_DAYS) <= on <= today + timedelta(days=MAX_AHEAD_DAYS):
        raise ValueError(f'Курс ЦБ на {on} — не на текущую неделю (сегодня {today})')
    for code, rate in table['rates'].items():
        if not re.fullmatch(r'[A-Z]{3}', code) or type(rate) not in (int, float) or not (math.isfinite(rate) and rate > 0):
            raise ValueError(f'Файл курсов ЦБ: неверный курс {code}')
    return table


def reference_rub(price, rate):
    """Справочная сумма: до сотни рублей (до десятка — для сумм меньше тысячи)."""
    value = price * rate
    step = 100 if value >= 1000 else 10
    return int(round(value / step) * step)


def moscow_today():
    return (datetime.now(timezone.utc) + timedelta(hours=3)).date()


def fetch():
    with urlopen(Request(URL, headers={'User-Agent': 'RunningCalendar/1.0'}), timeout=30) as response:
        xml = response.read(LIMIT + 1)
    if len(xml) > LIMIT:
        raise ValueError('Слишком большой ответ ЦБ')
    return xml


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    table = check(parse(fetch()), moscow_today())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(table, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f"Курс ЦБ на {table['date']}: USD {table['rates']['USD']:.4f}, EUR {table['rates']['EUR']:.4f}")


if __name__ == '__main__':
    sys.exit(main())
