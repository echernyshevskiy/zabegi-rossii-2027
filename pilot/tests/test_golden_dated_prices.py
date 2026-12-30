"""Взносы goldenultra.ru «с такого-то числа»: действует цена последней наступившей даты."""
from copy import deepcopy
from datetime import date, datetime, timezone
from unittest.mock import patch
import unittest

from pilot.autopilot import annotate, classify, normalize
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.check_sources import SOURCE_REGISTRY, check_source, configured_sources
from pilot.commercial import config, parse_golden

B = load_baselines()
NAME = next(name for name, race in B.items() if race['id'] == 67)
BASE = 'Размер регистрационного взноса составляет: 30 km - 5000 руб. 20 km - 4000 руб. 10 km - 3000 руб.'
STEP = ('Размер регистрационного взноса с 28 декабря 2026 года составляет: '
        '30 km - 5500 руб. 20 km - 4500 руб. 10 km - 3500 руб.')
LATER = ('Размер регистрационного взноса с 15 января 2027 года составляет: '
         '30 km - 6100 руб. 20 km - 5100 руб. 10 km - 4100 руб.')
EXPO = ('При регистрации на Экспо Мероприятия (27 февраля 2027 года) стоимость составит*: '
        '30 km - 6500 руб. 20 km - 5500 руб. 10 km - 4400 руб.')
COMPANY = ('Размер регистрационного взноса для юридических лиц и Индивидуальных Предпринимателей составляет: '
           '30 km - 6000 руб. 20 km - 4800 руб. 10 km - 3600 руб.')
COMPANY_STEP = ('Размер регистрационного взноса с 28 декабря 2026 года для юридических лиц и '
                'Индивидуальных Предпринимателей составляет: 30 km - 6600 руб. 20 km - 5400 руб. 10 km - 4200 руб.')
OLD = {10: 3000, 20: 4000, 30: 5000}
NEW = {10: 3500, 20: 4500, 30: 5500}


class Noon29(datetime):
    # Часы подменяются во всех модулях сверки: иначе тест зависит от реальной даты запуска.
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 29, 12, tzinfo=timezone.utc).astimezone(tz)


def page(*blocks):
    return ('<title>Зимний вальс</title><h1>Зимний вальс</h1>'
            '<div id="rules-01">Дата проведения: 27 февраля 2027</div>'
            '<div id="registration">Регистрация участников производится с 12:00 10 ноября 2026 года '
            f'до 12:00 31 января 2027 года. {" ".join(blocks)}</div>').encode()


def read(raw, day):
    return parse_golden(raw, B[NAME], event=config()['events']['67'], today=date.fromisoformat(day))


def prices(fields):
    return {f['slot_km']: f['observed'] for f in fields if f['field'] == 'price_rub' and f['decision'] != 'review'}


def periods(fields):
    return {(f['valid_from'], f['valid_through']) for f in fields
            if f['field'] == 'price_rub' and f['decision'] != 'review'}


class DatedFees(unittest.TestCase):
    PAGE = page(BASE, STEP, EXPO, COMPANY, COMPANY_STEP)

    def test_day_before_keeps_the_old_price_until_the_eve(self):
        fields = read(self.PAGE, '2026-12-27')
        self.assertEqual(prices(fields), OLD)
        self.assertEqual(periods(fields), {('2026-11-11', '2026-12-27')})

    def test_new_price_applies_from_the_named_day(self):
        for day in ('2026-12-28', '2026-12-29'):
            fields = read(self.PAGE, day)
            self.assertEqual(prices(fields), NEW, day)
            self.assertEqual(periods(fields), {('2026-12-28', '2027-01-30')}, day)

    def test_several_steps_in_a_row(self):
        raw = page(BASE, STEP, LATER, EXPO)
        self.assertEqual(prices(read(raw, '2026-12-27')), OLD)
        self.assertEqual(periods(read(raw, '2027-01-14')), {('2026-12-28', '2027-01-14')})
        self.assertEqual(prices(read(raw, '2027-01-14')), NEW)
        self.assertEqual(prices(read(raw, '2027-01-15')), {10: 4100, 20: 5100, 30: 6100})

    def test_step_after_the_company_block_is_not_lost(self):
        self.assertEqual(prices(read(page(BASE, EXPO, COMPANY, STEP), '2026-12-28')), NEW)

    def test_step_printed_before_the_base_block(self):
        self.assertEqual(prices(read(page(STEP, BASE, EXPO), '2026-12-29')), NEW)

    def test_remark_without_prices_does_not_raise_a_question(self):
        note = 'Размер регистрационного взноса не возвращается. Перерегистрация 1000 руб.'
        self.assertEqual(prices(read(page(BASE, STEP, EXPO, note), '2026-12-29')), NEW)

    def test_company_and_expo_fees_are_never_taken(self):
        for raw in (page(BASE, EXPO, COMPANY, COMPANY_STEP), page(BASE, COMPANY_STEP, COMPANY, EXPO)):
            self.assertEqual(prices(read(raw, '2027-01-10')), OLD)

    def test_unclear_blocks_give_a_question_instead_of_a_price(self):
        def heading(value):
            return STEP.replace('с 28 декабря 2026 года', value)
        cases = {
            'без года': (BASE, heading('с 28 декабря')),
            'несуществующий день': (BASE, heading('с 32 декабря 2026 года')),
            'незнакомый месяц': (BASE, heading('с 28 декабрь 2026 года')),
            'число вместо месяца': (BASE, heading('с 28.12.2026')),
            'другое условие': (BASE, heading('с 28 декабря 2026 года для участников клуба')),
            'дата вне регистрации': (BASE, heading('с 1 февраля 2027 года')),
            'две даты одинаковы': (BASE, STEP, LATER.replace('15 января 2027', '28 декабря 2026')),
            'два взноса без даты': (BASE, BASE.replace('5000', '5200')),
            'дата перед заголовком': (BASE, 'С 28 декабря 2026 года ' + BASE),
            'дата внутри списка': (BASE, 'С 28 декабря 2026 года стоимость: 30 km - 5500 руб.'),
            'неполный список': (BASE, STEP.replace(' 10 km - 3500 руб.', '')),
            'две суммы дистанции': (BASE, STEP + ' 10 km - 3900 руб.'),
            'со вместо с, суммы в р.': (BASE, heading('со 2 декабря 2026 года').replace('руб.', 'р.')),
            'после даты': (BASE, heading('после 27 декабря 2026 года').replace('руб.', '₽')),
            'оговорка про юрлиц': (BASE, heading('с 28 декабря 2026 года (кроме взноса для юридических лиц)')),
            'другие слова после Экспо': (BASE, EXPO, 'С 28 декабря 2026 года стоимость участия: 30 km - 5500 руб.'),
            'другой заголовок после юрлиц': (BASE, EXPO, COMPANY,
                'Регистрационный взнос с 28 декабря 2026 года составляет: 30 km - 5500 руб.'),
        }
        for label, blocks in cases.items():
            with self.subTest(label):
                fields = read(page(*blocks, EXPO), '2026-12-29')
                self.assertEqual(prices(fields), {})
                question = [f for f in fields if f['field'] == 'price_rub']
                self.assertEqual([f['decision'] for f in question], ['review'])
                self.assertNotIn('not_published', question[0])

    def test_single_reading_closes_the_conflict_marks_and_updates_all_three(self):
        old = deepcopy(B)
        old[NAME]['autopilotNotes'] = {f'price_rub:{sid}': dict(kind='conflict', field='price_rub', slot_id=sid,
            url='https://goldenultra.ru/waltz/', observed='x') for sid in (1, 2)}
        for slot in old[NAME]['slots']:
            slot['price'] = OLD[slot['km']]
        source = next(s for s in configured_sources(old) if s.key == 'official-commerce-67')
        with patch('pilot.check_sources.fetch', return_value=self.PAGE), \
                patch('pilot.commercial.datetime', Noon29), patch('pilot.check_sources.datetime', Noon29):
            result = check_source(source, old[NAME], None)
        report = dict(day='2026-12-29', input='live', status='ok', sources=[result])
        changes, _ = normalize(report, old, SOURCE_REGISTRY, include_confirmed=True)
        changes, _ = annotate(changes, report, old, {}, '2026-12-29')
        automatic = classify(changes, day='2026-12-29', auto_apply='on')['automatic']
        self.assertEqual({c['slot_id']: c['new'] for c in automatic if c['field'] == 'price_rub'},
                         {1: 3500, 2: 4500, 3: 5500})
        self.assertEqual([c['new'] for c in automatic if c['field'] == 'source_notes'], [{}])


if __name__ == '__main__':
    unittest.main()
