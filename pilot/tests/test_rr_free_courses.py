"""Подтверждение уже известных нулевых цен при отключённой регистрации."""
import hashlib
import json
import unittest
from unittest.mock import patch

from pilot.check_sources import COURSE_REVIEWS, configured_sources, load_baselines
from pilot.commercial import config, parse_rr_fresh

BASELINES = load_baselines()
DESCRIPTION = '<b>Стоимость участия:</b><br>2 км – бесплатно<br>5 км – бесплатно<br>10 км – 2450 рублей'


def digest(html):
    return hashlib.sha256(html.encode()).hexdigest()


def baseline(rid):
    return next(r for r in BASELINES.values() if r['id'] == rid)


def read(event, rid, description, rows, prices):
    race = baseline(rid)
    data = dict(code=event['code'], id='event', descriptionHtml=description, races=rows,
                beginDate=race['dates'][0] + 'T09:30:00', endDate=race['dates'][1] + 'T11:30:00')
    receipt = json.dumps([dict(EventId='event', RacePrices=prices)])
    return parse_rr_fresh(json.dumps(data), race, event=event, companion=receipt)


def amounts(fields):
    return {f['slot_id']: f['observed'] for f in fields
            if f['field'] == 'price_rub' and f.get('explicit')}


class FreeCourses(unittest.TestCase):
    def setUp(self):
        self.event = config()['events']['291']
        self.profile = self.event['free_courses']
        # Компактный аналог проверенной редакции без контактов организатора.
        self.profile['programme_sha256'] = digest(DESCRIPTION)
        self.rows, self.prices = [], []
        for rule in self.profile['courses']:
            for code in rule['codes']:
                ticket = COURSE_REVIEWS['291'][code]['expected']['variants'][0]
                uid = 'ticket-' + code
                self.rows.append(dict(ticket, id=uid, distance=rule['km'], disciplineCode='run',
                                      raceDate='2027-01-17T09:30:00', disableRegistration=True))
                self.prices.append(dict(RaceId=uid, Price=0, BasePrice=0, PriceRuleType=0, HasCommission=False))

    def fields(self, description=DESCRIPTION):
        return read(self.event, 291, description, self.rows, self.prices)

    def test_description_confirms_existing_prices_without_opening_registration(self):
        fields = self.fields()
        self.assertEqual(amounts(fields), {2: 0, 3: 0})
        for field in fields:
            if field['field'] == 'price_rub':
                self.assertEqual(field['decision'], 'unchanged')
                self.assertIn('Описание организатора', field['evidence'])
        ordinary = read(dict(code=self.event['code']), 291, DESCRIPTION, self.rows, self.prices)
        self.assertEqual([f for f in fields if f['field'] != 'price_rub'],
                         [f for f in ordinary if f['field'] != 'price_rub'])
        self.assertEqual(amounts(ordinary), {})

    def test_concessions_and_changed_context(self):
        concession = DESCRIPTION.replace('5 км – бесплатно', '5 км – бесплатно по промокоду')
        for html in (DESCRIPTION + '<p>Только для ветеранов</p>',
                     DESCRIPTION.replace('Стоимость участия:', 'Бесплатно для детей:'),
                     concession):
            with self.subTest(html=html):
                self.assertEqual(amounts(self.fields(html)), {})
        # Даже с совпавшим хешем строка об отдельной льготе не подходит.
        self.profile['programme_sha256'] = digest(concession)
        self.assertEqual(amounts(self.fields(concession)), {3: 0})

    def test_missing_or_renamed_age_group(self):
        self.rows[0]['name'] += ' (льготный)'
        self.assertEqual(amounts(self.fields()), {3: 0})
        self.rows.pop(0)
        self.assertEqual(amounts(self.fields()), {3: 0})

    def test_never_replaces_paid_or_missing_catalogue_price(self):
        slot = next(s for s in baseline(291)['slots'] if s['id'] == 2)
        for price in (150, None):
            with self.subTest(price=price), patch.dict(slot, price=price):
                self.assertEqual(amounts(self.fields()), {3: 0})

    def test_missing_price_is_not_zero(self):
        self.prices.pop(0)
        self.assertEqual(amounts(self.fields()), {3: 0})

    def test_conflicting_age_group_is_for_review(self):
        for change in (dict(Price=150), dict(BasePrice=150), dict(PriceRuleType=2),
                       dict(HasCommission=True), dict(Price=False)):
            with self.subTest(change=change):
                original = self.prices[0]
                self.prices[0] = dict(original, **change)
                fields = self.fields()
                self.assertEqual(amounts(fields), {3: 0})
                self.assertTrue(any(f['field'] == 'price_rub' and f.get('slot_id') == 2
                                    and f['decision'] == 'review' for f in fields))
                self.prices[0] = original

    def test_enabled_ticket_uses_regular_price(self):
        self.rows[0]['disableRegistration'] = False
        self.prices[0].update(Price=150, BasePrice=150)
        self.assertEqual(amounts(self.fields()), {2: 150, 3: 0})

    def test_tyumen_economy_price_stays_with_economy(self):
        source = next(s for s in configured_sources(BASELINES) if s.key == 'russiarunning-commerce-306')
        event = source.parse.keywords['event']
        rows, prices = [], []
        for code, name, price in (
            ('41b18e76-4e66-4522-ae15-c283f97633a8', '5 км забег ЭКОНОМ', 2290),
            ('fe8769c2-fe02-4361-bfb7-8a94f1573ec4', '5 км забег ОПТИМУМ', 0),
        ):
            rows.append(dict(code=code, id=code, name=name, distance=5, disciplineCode='run',
                             raceDate='2027-05-22T09:00:00', disableRegistration=not price))
            prices.append(dict(RaceId=code, Price=price, BasePrice=price, PriceRuleType=0, HasCommission=False))
        self.assertEqual(amounts(read(event, 306, DESCRIPTION, rows, prices)), {2: 2290})
