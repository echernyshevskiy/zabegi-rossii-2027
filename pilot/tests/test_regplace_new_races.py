"""Новые старты с reg.place: карточка события как полная карточка первоисточника (18.12.2026).

Страница синтетическая: настоящие карточки reg.place содержат ФИО, почту и телефон организатора.
"""
from datetime import datetime, timezone
from unittest import TestCase

from pilot.candidate_cards import extract
from pilot.discovery_primary import target
from pilot.new_races import card_problems, rules
from pilot.platform_routes import route
from pilot.primary_platforms import regplace_place, reviewed_url

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
URL = 'https://reg.place/events/test-trail27'


def card(code, title, km, limits='', available=True):
    meta = f'<div class="race-card__meta-item"><span class="race-card__meta-label">Дистанция</span><span>{km}</span></div>' if km else ''
    limit = f'<div class="race-card__meta-item race-card__limits"><span class="race-card__meta-label">Ограничения</span><span>{limits}</span></div>' if limits else ''
    state = 'race-card--available' if available else 'race-card--closed'
    return (f'<article class="race-card {state}"><h3 class="race-card__title">{title}</h3><div class="race-card__meta">{meta}{limit}</div>'
            f'<a class="race-card__button race-card__button--primary" href="/events/test-trail27/registration/heat?entry=race_card&amp;race_id={code}">От 2 000 ₽</a></article>')


def page(*, title='Лесной трейл 2027', day='16.01.2027', place='Руза, Московская обл, г Руза, поселок Брикет, д 1',
         og=URL, cards=None, note='Регистрация до 2027-01-14 23:59 (UTC+3)'):
    cards = cards if cards is not None else [
        card(101, '7 км', '7,0 км', 'Возраст: по 2013 г. р.'), card(102, 'LONG', '21,0 км', 'Возраст: от 18 лет'),
        card(103, 'TEEN', '2,8 км', 'Возраст: от 11 до 14 лет'), card(104, 'Fun 500 м', '500,0 м', 'Возраст: c 2017 по 2025 г. р.'),
        card(105, '5 км', None)]
    return (f'<html><head><meta property="og:url" content="{og}"></head><body><div class="event-page__intro">'
            f'<div class="event-page__date">{day}</div><h1 class="event-page__title">{title}</h1>'
            f'<div class="event-page__location"><span>{place}</span></div><p class="event-page__lead">Трейл по лесу</p>'
            f'<div class="event-page__actions"><a class="btn btn-cta" href="/events/test-trail27/registration">Зарегистрироваться · От 1 000 ₽</a></div>'
            f'<div class="event-page__registration-note">{note}</div></div><div id="races">{"".join(cards)}</div></body></html>').encode()


def expected(**extra):
    return dict(provider='regplace', url=URL, name='Трейл «Лесной»', place='Руза · Московская', **extra)


class RegplaceNewRaceTests(TestCase):
    def test_route_and_reviewed_url(self):
        self.assertEqual(route(URL + '/registration'), dict(provider='regplace', url=URL))
        self.assertEqual(route(URL + '?utm_source=probeg')['url'], URL)
        for bad in ('http://reg.place/events/a', 'https://reg.place/events/a?city=x', 'https://reg.place/organizers/a',
                    'https://reg.place.example/events/a'):
            with self.subTest(bad=bad):
                self.assertIsNone(route(bad))
        self.assertTrue(reviewed_url(URL))
        self.assertFalse(reviewed_url(URL + '/registration'))

    def test_aggregator_link_targets_regplace(self):
        row = dict(status='pending', category='new', start='2027-01-16', discovery_members=[dict(
            id='a', source='probeg-index', name='Трейл «Лесной»', place='Руза · Московская', date='2027-01-16',
            url='https://probeg.org/event/1/', primary_urls=[URL])])
        found = target(row)
        self.assertEqual((found['provider'], found['url'], found['direct']), ('regplace', URL, True))

    def test_complete_card_courses_ages_and_open_registration(self):
        c = extract(page(), expected(direct=True, date='2027-01-16'), rules(), NOW)
        self.assertEqual((c['name'], c['place'], c['dates'], c['state'], c['organizer']),
                         ('Лесной трейл 2027', 'Руза, Московская область', ['2027-01-16'] * 2, 'open', ''))
        self.assertEqual([(s['code'], s['km'], s['audience']) for s in c['slots']],
                         [('race:101', 7.0, 'adult'), ('race:102', 21.0, 'adult'), ('race:103', 2.8, 'kids'),
                          ('race:104', 0.5, 'kids'), ('race:105', 5.0, 'adult')])
        self.assertEqual(card_problems(c), [])
        self.assertEqual(c['kind'], 'T')

    def test_registration_state_needs_a_future_deadline(self):
        late = datetime(2027, 1, 15, tzinfo=timezone.utc)
        self.assertEqual(extract(page(), expected(direct=True), rules(), late)['state'], 'unknown')
        self.assertEqual(extract(page(note=''), expected(direct=True), rules(), NOW)['state'], 'unknown')

    def test_identity_season_city_and_adult_course(self):
        for broken in (dict(og='https://reg.place/events/other'), dict(day='16.01.2026'), dict(day='16.01.2027 17.01.2027'),
                       dict(place='Тверь, Тверская обл'), dict(title='Лесной трейл 2026'),
                       dict(cards=[card(1, 'Детский 1 км', '1,0 км')])):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                extract(page(**broken), expected(direct=True), rules(), NOW)
        with self.assertRaises(ValueError):  # не прямая ссылка: название сверяется
            extract(page(title='Совсем другое событие'), expected(), rules(), NOW)

    def test_place_keeps_city_and_region_only(self):
        self.assertEqual(regplace_place('Звягинки, Орловская обл, Орловский р-н, село Звягинки, ул Луговая, д 1'),
                         'Звягинки, Орловская область')
        self.assertEqual(regplace_place('Москва, Дмитровское шоссе, 163'), 'Москва')
        self.assertEqual(regplace_place('Майкоп, Респ Адыгея, ул Ленина'), 'Майкоп, Республика Адыгея')
