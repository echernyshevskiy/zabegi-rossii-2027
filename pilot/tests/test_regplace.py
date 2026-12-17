"""reg.place: разбор сохранённой карточки «Спутника» и отказ при неоднозначных данных (17.12.2026)."""
from datetime import datetime, timezone
from pathlib import Path
import unittest

from pilot.auto_apply_replay import explicit_status, role
from pilot.check_sources import SourceError
from pilot.regplace import definitions, event_url, parse, rubles
from pilot.review_queue import role_rank

URL = 'https://reg.place/events/sputnik-2027'
PAGE = (Path(__file__).parent / 'fixtures/regplace-sputnik-2027.html').read_text(encoding='utf-8')
NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def baseline(**changes):
    return dict(dict(id=262, dates=['2027-04-25', '2027-04-25'], state='open', links=[URL, None],
                     slots=[dict(id=1, km=15, name='15 км', price=2105), dict(id=2, km=5, name='5 км')]), **changes)


def fields(page=PAGE, base=None, now=NOW):
    return parse(page, base or baseline(), url=URL, now=now)


def only(rows, name):
    return [row for row in rows if row['field'] == name]


class RegplaceTests(unittest.TestCase):
    def test_saved_card_gives_date_registration_and_current_prices(self):
        rows = fields()
        self.assertEqual(only(rows, 'date_range')[0]['decision'], 'unchanged')
        status = only(rows, 'registration')[0]
        self.assertEqual((status['observed'], status['decision']), ('open', 'unchanged'))
        self.assertTrue(explicit_status(dict(source='regplace-262'), status))
        self.assertEqual({(p['slot_id'], p['observed'], p['decision']) for p in only(rows, 'price_rub')},
                         {(1, 2105, 'unchanged'), (2, 2105, 'observed_only')})
        self.assertEqual(only(rows, 'slot_start'), [])

    def test_next_price_tier_becomes_a_change(self):
        page = PAGE.replace('От 2 105,26', 'От 3 157,89').replace('2 105,26 ₽', '3 157,89 ₽')
        rows = only(fields(page), 'price_rub')
        self.assertEqual([(p['slot_id'], p['observed'], p['decision']) for p in rows if p['slot_id'] == 1],
                         [(1, 3158, 'candidate')])

    def test_price_outside_the_published_list_needs_review(self):
        page = PAGE.replace('От 2 105,26', 'От 2 500')
        rows = only(fields(page), 'price_rub')
        self.assertTrue(rows and all(p['decision'] == 'review' for p in rows))

    def test_relay_of_the_same_length_is_not_confused_with_a_personal_course(self):
        base = baseline(slots=[dict(id=3, km=5, name='Эстафета · 5 км', disciplineCode='run-relay'),
                               dict(id=2, km=5, name='5 км')])
        self.assertEqual([p['slot_id'] for p in only(fields(base=base), 'price_rub')], [2])
        twins = baseline(slots=[dict(id=1, km=5, name='5 км А'), dict(id=2, km=5, name='5 км Б')])
        self.assertEqual(only(fields(base=twins), 'price_rub'), [])

    def test_registration_is_never_guessed(self):
        late = only(fields(now=datetime(2027, 4, 23, tzinfo=timezone.utc)), 'registration')[0]
        self.assertEqual(late['decision'], 'review')
        no_button = PAGE.replace('btn-cta', 'other')
        self.assertEqual(only(fields(no_button), 'registration')[0]['decision'], 'review')
        self.assertEqual(only(fields(no_button), 'price_rub'), [])
        closed = no_button.replace('Регистрация до', 'Регистрация закрыта')
        row = only(fields(closed), 'registration')[0]
        self.assertEqual((row['observed'], row['decision']), ('closed', 'candidate'))
        both = PAGE.replace('Регистрация до', 'Регистрация закрыта')
        self.assertEqual(only(fields(both), 'registration')[0]['decision'], 'review')

    def test_other_event_or_season_is_rejected(self):
        for page in (PAGE.replace('events/sputnik-2027"', 'events/sputnik-2028"'),
                     PAGE.replace('25.04.2027', '25.04.2026'),
                     '<html><body>upstream connect error</body></html>'):
            with self.assertRaises(SourceError):
                fields(page)
        moved = only(fields(PAGE.replace('25.04.2027', '26.04.2027')), 'date_range')[0]
        self.assertEqual(moved['decision'], 'candidate')

    def test_source_is_connected_only_by_one_exact_event_link(self):
        self.assertEqual(event_url([URL, URL + '/', None, 'https://zelrun.com/']), URL)
        for links in ([URL, 'https://reg.place/events/other'], ['https://reg.place/events'],
                      ['http://reg.place/events/a'], ['https://reg.place.example.org/events/a'],
                      [URL + '/registration']):
            self.assertIsNone(event_url(links), links)
        sources = list(definitions({'Спутник': baseline(),
                                    'Другой': baseline(id=1, links=['https://zelrun.com/'])}))
        self.assertEqual([(source.key, source.url) for source in sources], [('regplace-262', URL)])
        self.assertEqual((role('regplace-262', {}), role_rank('price_rub', 'regplace-262')),
                         ('registration', 3))

    def test_kopecks_are_rounded_to_a_rouble(self):
        self.assertEqual([rubles(value) for value in ('От 2 105,26 ₽', '– 3 157,89 ₽', '1 500 ₽', 'Бесплатно')],
                         [2105, 3158, 1500, None])


if __name__ == '__main__':
    unittest.main()
