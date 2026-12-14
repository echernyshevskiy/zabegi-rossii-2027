"""Курс ЦБ для справочной цены в рублях: разбор ответа ЦБ, свежесть, округление, публикация."""
from datetime import date
import math
from pathlib import Path
import sys
import unittest

WORK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))
from cbr_rates import check, parse, reference_rub  # noqa: E402


def answer(stamp='12.12.2026', rows=None):
    rows = rows if rows is not None else [('USD', '1', '82,7937'), ('EUR', '1', '89,8726'),
                                          ('JPY', '100', '51,2654'), ('KRW', '1000', '62,7415')]
    items = ''.join(f'<Valute ID="R{i}"><NumCode>{i}</NumCode><CharCode>{code}</CharCode><Nominal>{nominal}</Nominal>'
                    f'<Name>Валюта</Name><Value>{value}</Value></Valute>' for i, (code, nominal, value) in enumerate(rows))
    # ЦБ отвечает в windows-1251 с русскими названиями валют.
    return (f'<?xml version="1.0" encoding="windows-1251"?><ValCurs Date="{stamp}" name="Foreign Currency Market">'
            f'{items}</ValCurs>').encode('cp1251')


class CbrRatesTests(unittest.TestCase):
    def test_answer_gives_rate_per_one_unit_and_iso_date(self):
        table = parse(answer())
        self.assertEqual(table['date'], '2026-12-12')
        self.assertTrue(math.isclose(table['rates']['USD'], 82.7937))
        self.assertTrue(math.isclose(table['rates']['JPY'], 0.512654))  # курс ЦБ — за 100 иен
        self.assertTrue(math.isclose(table['rates']['KRW'], 0.0627415))

    def test_strange_answer_is_rejected(self):
        for broken in (answer(stamp='2026-12-12'), answer(rows=[('USD', '1', '82,79')]),
                       answer(rows=[('USD', '1', '82.79'), ('EUR', '1', '89,87')]),
                       answer(rows=[('USD', '0', '82,79'), ('EUR', '1', '89,87')]),
                       answer(rows=[('USD', '1', '82,79'), ('USD', '1', '83,00'), ('EUR', '1', '89,87')]),
                       answer(rows=[('usd', '1', '82,79'), ('EUR', '1', '89,87')]),
                       b'<html>Service unavailable</html>'):
            with self.assertRaises(Exception):
                parse(broken)

    def test_only_this_week_rate_is_used(self):
        table = parse(answer())
        self.assertEqual(check(table, date(2026, 12, 14)), table)  # понедельник: курс субботы
        self.assertEqual(check(table, date(2026, 12, 10)), table)  # курс на завтра-послезавтра
        for today in (date(2026, 12, 20), date(2026, 12, 8)):
            with self.assertRaises(ValueError):
                check(table, today)
        for broken in ({'date': '2026-12-12', 'rates': {'USD': -1}}, {'date': '2026-12-12', 'rates': {}},
                       {'date': '2026-12-12', 'rates': {'USD': 'много'}}, {'date': '2026-12-12', 'rates': {'USD': 1}, 'x': 1}):
            with self.assertRaises(ValueError):
                check(broken, date(2026, 12, 14))

    def test_reference_sum_is_rounded(self):
        self.assertEqual(reference_rub(215, 89.8726), 19300)   # 19 322 → до сотни
        self.assertEqual(reference_rub(325, 82.7937), 26900)
        self.assertEqual(reference_rub(5, 82.7937), 410)       # меньше тысячи — до десятка
        self.assertEqual(reference_rub(3000, 0.512654), 1500)  # иены

    def test_site_is_published_without_roubles_when_bank_does_not_answer(self):
        workflow = (WORK.parent/'.github/workflows/pages.yml').read_text(encoding='utf-8')
        step = workflow.split('- name: Read the Bank of Russia exchange rates', 1)[1].split('- name:', 1)[0]
        self.assertIn('continue-on-error: true', step)
        self.assertIn('python work/cbr_rates.py --output .pilot/cbr-rates.json', step)
        self.assertIn('rm -f .pilot/cbr-rates.json', step)
        self.assertIn('if [[ -s .pilot/cbr-rates.json ]]; then args+=(--cbr-rates .pilot/cbr-rates.json); fi', workflow)
        self.assertLess(workflow.index('Read the Bank of Russia exchange rates'), workflow.index('python work/build_report.py'))


if __name__ == '__main__':
    unittest.main()
