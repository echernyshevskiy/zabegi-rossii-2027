"""Время старта 22.12.2026: №66 (положение на сайте организатора) и №98 (карточки дистанций со своей датой)."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from bs4 import BeautifulSoup

from pilot.autopilot import normalize, source_rank
from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import SOURCE_REGISTRY, SourceError, make_field, parse_reviewed_regulation
from pilot.official_pages import parse_page

DAY = '2026-12-22'
CHECKED = DAY + 'T12:00:00+03:00'
ROOT = Path(__file__).parents[2]


class OrganizerSiteRegulation(TestCase):
    """№66 Winter Altai Ultra Trail: положение на сайте организатора, ссылка на TopList ранга не повышает."""

    def setUp(self):
        self.b = load_baselines()
        self.name = 'Winter Altai Ultra Trail'
        self.race = self.b[self.name]
        self.registry = deepcopy(SOURCE_REGISTRY)
        self.document = self.registry['regulations']['66']
        self.sha = self.document['sha256']
        self.data = {}

    def result(self, **extra):
        race, document = self.race, self.document
        dates = make_field('date_range', document['dates'], race['dates'], 'даты')
        facts = [dict(make_field('slot_start', f['value'], None, 'программа'), decision='candidate', slot_id=f['slot_id'],
                      slot_km=f['km']) for f in document['facts']]
        return dict(source='regulation-66', race=self.name, url=document['url'], checked_at=CHECKED,
                    sha256=self.sha, document_edition=self.sha, fields=[dates, *facts], **extra)

    def starts(self, result=None, registry=None, race=None):
        report = dict(day=DAY, input='live', status='complete', sources=[result or self.result()], document_facts=[])
        races = {self.name: race or self.race}
        changes = normalize(report, races, registry or self.registry, include_confirmed=True)[0]
        return {c['slot_id']: c['new'] for c in changes if c['field'] == 'slot_start'}

    def test_reviewed_page_of_the_organizer_gives_both_starts(self):
        self.assertEqual(self.starts(), {3: '2027-02-26 08:00', 4: '2027-02-25 09:00'})

    def test_toplist_stays_second_rank_and_other_races_are_not_affected(self):
        self.assertEqual(source_rank('toplist-66', 'https://toplist.run/race/winter-altai-ultra-trail-2027', self.registry), 2)
        # Сайт организатора разрешён только поимённо: №66 (22.12), №6, №92, №19 и №7 (решения владельца 25.12.2026).
        self.assertEqual(sorted(k for k, v in SOURCE_REGISTRY['regulations'].items() if 'organizer_site' in v), ['19', '6', '66', '7', '92'])
        no_flag = deepcopy(self.registry)
        del no_flag['regulations']['66']['organizer_site']
        self.assertEqual(self.starts(registry=no_flag), {})

    def test_anything_but_the_exact_page_of_the_organizer_gives_nothing(self):
        def other_site():
            self.document['organizer_site'] = 'https://example.org/waut/'
        def other_host_of_document():
            self.document['url'] = 'https://example.org/waut/rules/'
        def http_site():
            self.document['organizer_site'] = 'http://www.altai-trail.ru/waut/'
        def card_without_the_site():
            self.race = dict(self.race, links=[l for l in self.race['links'] if 'altai-trail.ru' not in (l or '')])
        def new_edition():
            self.sha = '0' * 64
        def stale():
            self.race = dict(self.race)
            self.checked = True
        for spoil in (other_site, other_host_of_document, http_site, card_without_the_site, new_edition):
            with self.subTest(spoil.__name__):
                self.setUp()
                spoil()
                self.assertEqual(self.starts(), {})
        # Чтение вчерашнего дня и повторное чтение не подтверждают.
        self.setUp()
        self.assertEqual(self.starts(result=dict(self.result(), checked_at='2026-12-21T12:00:00+03:00')), {})
        self.assertEqual(self.starts(result=self.result(reused=True)), {})
        self.assertEqual(self.starts(result=self.result(error='timeout')), {})

    def test_registry_matches_the_catalogue_and_a_changed_page_gives_no_facts(self):
        slots = {s['id']: s for s in self.race['slots']}
        self.assertEqual({f['slot_id']: f['value'] for f in self.document['facts']},
                         {3: '2027-02-26 08:00', 4: '2027-02-25 09:00'})
        for fact in self.document['facts']:
            slot = slots[fact['slot_id']]
            self.assertEqual((fact['km'], fact['value'][:10]), (slot['km'], slot['date']))
        # MARATHON и HALF-MARATHON (положение 09:00, TopList 10:00) не записаны.
        self.assertEqual({f['slot_id'] for f in self.document['facts']}, {3, 4})
        changed = parse_reviewed_regulation(b'<html>other edition</html>', self.race, document=self.document)
        self.assertEqual([f['field'] for f in changed], ['regulation_revision'])


def card(lid, title, text):
    return (f'<div class="t754__product-full js-product" id="t754__product-{lid}"><div class="t754__title t-name">{title}</div>'
            f'<div class="t754__descr t-descr">{text}</div></div>')


CARDS = {
    1498486363994: ('АЛОЛЬ 5К ДИСТАНЦИЯ 5 КМ (массовый)', 'К участию допускаются все желающие. Старт 22 мая 2027г. в 12:00 Контрольное время 60 минут '
                    'Место старта и финиша совпадают. Фактическая протяженность 5.3км Набор высоты +63м.'),
    1693664877121: ('АЛОЛЬ 10К ДИСТАНЦИЯ 10 КМ', 'Старт 22 мая 2027г. в 12:00 Контрольное время 1ч. 30 минут Фактическая протяженность дистанции 10.9 км'),
    1693665027636: ("НОЧНОЙ АЛОЛЬ 20К (NIGHT ALOL' 20K)", 'Старт 22 мая 2027г. в 21:30 Контрольное время 3 часа'),
    1757865446204: ("ЛЕГКИЙ АЛОЛЬ 30К (30км) (ALOL' light 30К)", 'Старт 22 мая 2027г. в 12:00 Контрольное время 6 часа'),
    1693665219626: ("ЛЕСНОЙ МАРАФОН 50К (57км) (FOREST MARATHON 50К)", 'Старт 22 мая 2027г. в 12:00 Контрольное время 9 часов'),
    1790800544180: ("АЛОЛЬ УЛЬТРА 100К ЭКСТРИМ (107км) (ALOL' ULTRA 100K EXTREME)", 'Старт 22 мая 2027г. в 6:00 Контрольное время 15 часов Фактическая протяженность дистанции 107км'),
    1755109220251: ("АЛОЛЬ УЛЬТРА 180К НЕРЕАЛЬНЫЙ (ALOL' ULTRA 180K UNREAL)", 'Старт 21 мая 2027г. в 16:00 Контрольное время 28 часов Фактическая протяженность дистанции 179.4км'),
}
DAYS = {1: '2027-05-22', 2: '2027-05-22', 4: '2027-05-22', 5: '2027-05-22', 6: '2027-05-22', 7: '2027-05-21'}


class AlolCards(TestCase):
    """№98 Alol Ultra Trail: у каждой карточки дистанции своя дата и час («Старт 22 мая 2027г. в 12:00»)."""

    def setUp(self):
        self.race = deepcopy(load_baselines()['Alol Ultra Trail Unreal'])
        for slot in self.race['slots']:
            if slot['id'] in DAYS:
                slot['date'] = DAYS[slot['id']]
        self.event = SOURCE_REGISTRY['official_events']['98']

    def page(self, cards=None):
        return '<html><body>' + ''.join(card(lid, *text) for lid, text in (cards or CARDS).items()) + '</body></html>'

    def read(self, html=None, race=None):
        fields = parse_page(html or self.page(), race or self.race, event=self.event, today=DAY)
        return {f['slot_id']: f['observed'] for f in fields if f['field'] == 'slot_start' and f['decision'] != 'review'
                and 'unavailable' not in f['evidence'].lower() and f.get('observed')}

    def test_reads_every_bound_card_with_its_own_day(self):
        self.assertEqual(self.read(), {1: '2027-05-22 12:00', 2: '2027-05-22 12:00', 4: '2027-05-22 12:00',
                                       5: '2027-05-22 12:00', 6: '2027-05-22 06:00', 7: '2027-05-21 16:00'})

    def test_real_page_fragment_of_the_organizer(self):
        fragment = (Path(__file__).parent / 'fixtures/official_edge_ultra_alol.html').read_text(encoding='utf-8')
        self.assertEqual(self.read(fragment), self.read())

    def test_night_course_is_not_guessed(self):
        # «20К» на странице и 21 км в каталоге: привязки нет, время ночного старта не берётся.
        self.assertNotIn(3, self.read())
        self.assertEqual({r['id'] for r in self.event['starts']}, {1, 2, 4, 5, 6, 7})

    def test_swapped_card_wrong_length_other_year_or_two_starts_are_skipped(self):
        first = next(iter(CARDS))
        second = 1693664877121
        swapped = {**CARDS, second: ('АЛОЛЬ 12К ДИСТАНЦИЯ 12 КМ', CARDS[second][1])}
        self.assertNotIn(2, self.read(self.page(swapped)))
        # Страница без заголовка события вообще не читается (identity).
        with self.assertRaises(SourceError):
            self.read(self.page({**CARDS, first: ('АЛОЛЬ 7К ДИСТАНЦИЯ 7 КМ', CARDS[first][1])}))
        longer = {**CARDS, first: (CARDS[first][0], CARDS[first][1].replace('5.3км', '5.5км'))}
        self.assertNotIn(1, self.read(self.page(longer)))
        old = {**CARDS, first: (CARDS[first][0], CARDS[first][1].replace('2027г.', '2026г.'))}
        self.assertNotIn(1, self.read(self.page(old)))
        twice = {**CARDS, first: (CARDS[first][0], CARDS[first][1] + ' Старт 22 мая 2027г. в 13:00')}
        self.assertNotIn(1, self.read(self.page(twice)))

    def test_a_moved_day_is_read_with_its_own_day(self):
        # Строка называет 21 мая, а у дистанции записан день 22 мая: значение приходит со своим днём,
        # и заполнение времени (patch_data) день дистанции не меняет — перенос идёт только через проверку.
        first = 1498486363994
        moved = {**CARDS, first: (CARDS[first][0], CARDS[first][1].replace('22 мая', '21 мая'))}
        self.assertEqual(self.read(self.page(moved))[1], '2027-05-21 12:00')
        self.assertEqual(self.race['slots'][0]['date'], '2027-05-22')

    def test_the_old_rules_without_dated_starts_still_wait_for_the_event_date(self):
        from pilot.official_pages import page_starts
        event = SOURCE_REGISTRY['official_events']['13']
        self.assertFalse(all(r.get('dated') for r in event['starts']))

    def test_catalogue_days_are_the_confirmed_ones(self):
        live = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))['Alol Ultra Trail Unreal']
        self.assertEqual({s['id']: s.get('date') for s in live['slots']}, {**{i: None for i in (3,)}, **DAYS})
        # Постоянные номера, длины, названия и старые ключи не менялись.
        base = {s['id']: (s['km'], s.get('name'), s['legacyKeys']) for s in self.race['slots']}
        self.assertEqual({s['id']: (s['km'], s.get('name'), s['legacyKeys']) for s in live['slots']}, base)
