import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from pilot.check_sources import (
    SOURCES, SourceError, extract_date, fetch_remote, load_baselines, parse_grut_page, parse_marathonec,
    parse_heroleague, parse_myrace, parse_runningcommunity, parse_wildtrail, run,
)


GRUT_PAGE = '<div id="about"><div class="story-text"><div class="story-left"><h2>{date}</h2></div>' \
            '<p>Golden Ring Ultra-Trail 100</p></div></div><article id="reg">' \
            '<div class="reg">Информация о трансфере</div><div class="reg">{registration}</div></article>'


class SourceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()

    def grut(self, date, registration):
        sample = GRUT_PAGE.format(date=date, registration=registration)
        return parse_grut_page(sample, self.baselines['Golden Ring Ultra Trail 100'])

    def test_discovery_deduplicates_and_preserves_possible_date_changes(self):
        header = '<tr><th>Дата</th><th>Название забега</th><th>Дистанции</th><th>Город</th></tr>'

        def row(day, title, city, category='shosse'):
            return (f'<tr><td>{day}</td><td>{title}</td><td>5 км</td><td>{city}</td>'
                    f'<td></td><td></td><td></td><td></td><td>{category}</td></tr>')

        arctic = '<a href="https://reg.russiarunning.com/event/arcticmarathon_2027">Марафон</a>'
        new = row('01/02/2027', '<a href="../start/">Забег</a>', 'Тула', 'trejl shosse')
        same_name_other_city = row('06/06/2027', 'Красочный забег', 'Тула')
        old_season = row('01/02/2026', 'Старый забег', 'Тула')
        skiing = row('01/02/2027', 'Лыжный забег', 'Тула', '')
        ladoga = '<a href="/ladoga-winter-trail-2/">Другой заголовок</a>'
        table = (f'<table>{header}{row("03/07/2027", arctic, "Воркута")}'
                 f'{row("04/07/2027", arctic, "Воркута")}{same_name_other_city}{new}{new}{old_season}{skiing}'
                 f'{row("14/02/2027", ladoga, "Берёзово")}{row("21/02/2027", ladoga, "Берёзово")}</table>')
        leads = [item['observed'] for item in parse_marathonec(table, self.baselines)]
        self.assertEqual([item['date'] for item in leads], ['2027-07-04', '2027-06-06', '2027-02-01', '2027-02-21'])
        self.assertEqual(leads[0]['possible_matches'], ['Арктический марафон'])
        self.assertEqual(leads[1]['possible_matches'], [])
        self.assertEqual(leads[2]['link'], 'https://marathonec.ru/start/')
        self.assertEqual(leads[2]['categories'], ['shosse', 'trejl'])
        self.assertEqual(leads[3]['possible_matches'], ['Ladoga Winter Trail'])

    def test_discovery_flags_a_missing_or_empty_calendar(self):
        with self.assertRaisesRegex(SourceError, 'table is missing'):
            parse_marathonec('<h1>Access denied</h1>', self.baselines)
        with self.assertRaisesRegex(SourceError, 'no running rows'):
            parse_marathonec('<table><tr><td>Дата</td><td>Название забега</td>'
                            '<td>Дистанции</td><td>Город</td></tr></table>', self.baselines)

    def test_date_range_and_season(self):
        self.assertEqual(extract_date('23-24-25 июля 2027 года', expected_year=2027),
                         ['2027-07-23', '2027-07-25'])
        with self.assertRaisesRegex(SourceError, 'different season'):
            self.grut('23–25 июля 2026 года', 'Регистрация открыта')

    def test_hidden_comment_does_not_override_visible_status(self):
        active = 'Регистрация на Golden Ring Ultra-Trail 100 закрыта по достижению лимитов участников!'
        fields = self.grut('23–25 июля 2027 года', active + '<!--Регистрация открыта-->')
        self.assertEqual((fields[1]['observed'], fields[1]['decision']), ('soldout', 'unchanged'))

    def test_conflicting_status_is_reviewed_without_replacement(self):
        fields = self.grut('23–25 июля 2027 года',
                           'Регистрация открыта. Регистрация закрыта по достижению лимитов.')
        self.assertEqual((fields[1]['field'], fields[1]['decision']), ('registration_signal', 'review'))

    def test_missing_status_does_not_create_closed_update(self):
        fields = self.grut('23–25 июля 2027 года', '')
        self.assertEqual((fields[1]['observed'], fields[1]['decision']), ('missing', 'review'))

    def test_login_and_partial_data_are_rejected(self):
        baseline = self.baselines['City Trail 1 Izmailovo']
        with self.assertRaisesRegex(SourceError, 'event header is missing'):
            parse_myrace(b'<h1>Login</h1>', baseline)
        sample = ('<div class="event-header"><a class="text-large">25 апреля 2027</a>'
                  '<div class="heading-huge">City Trail 1 Izmailovo</div></div><div class="event-details">'
                  '<div class="event-details__title">Активности</div><div class="block-text">'
                  '<div class="event-details-amount"><div>Basic</div><div>4000 руб</div></div>'
                  '</div></div>')
        with self.assertRaisesRegex(SourceError, 'incomplete'):
            parse_myrace(sample, baseline)

    def test_source_failures_do_not_stop_independent_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            fixtures = Path(folder)
            (fixtures / 'myrace.source').touch()
            (fixtures / 'grut.source').write_text(
                GRUT_PAGE.format(date='23–25 июля 2027', registration='Регистрация открыта'), encoding='utf-8')
            report = run(fixtures)
        self.assertEqual(report['failed'], len(SOURCES) - 1)
        self.assertEqual(report['decisions'], {'unchanged': 1, 'candidate': 1})
        self.assertIn('empty response', report['sources'][0]['error'])

    def test_retry_is_limited_to_transient_errors(self):
        source = SOURCES[0]
        opener = Mock()
        timeout = URLError(TimeoutError())
        forbidden = HTTPError(source.url, 403, 'Forbidden', {}, None)
        with patch('pilot.check_sources.time.sleep') as delay:
            opener.open.side_effect = [timeout, forbidden]
            with self.assertRaises(HTTPError):
                fetch_remote(source, opener)
            self.assertEqual(opener.open.call_count, 2)
            delay.assert_called_once_with(3)
            opener.reset_mock()
            opener.open.side_effect = forbidden
            with self.assertRaises(HTTPError):
                fetch_remote(source, opener)
            opener.open.assert_called_once()

    def test_wild_trail_uses_published_route_lengths(self):
        sample = '''<title>Dagestan Wild Trail '27</title>
        <div class="t-rec"><h1 class="tn-atom">9–11 апреля 2027, Гуниб</h1>Регистрация открыта</div>
        <div class="t-rec">
          <div class="tn-atom">24 часа<br>99 км<br>6300+ м</div>
          <a href="/dwt/unikda100">Unkida 100</a>
          <div class="tn-atom">3.5 часа<br>8.3 км<br>550+ м</div>
          <a href="/dwt/extreme">Детали</a>
        </div>'''
        date_field, distances, registration = parse_wildtrail(sample, self.baselines['Dagestan Wild Trail'])
        self.assertEqual(date_field['observed'], ['2027-04-09', '2027-04-11'])
        self.assertEqual(distances['observed'], [8.3, 99])
        self.assertEqual(registration['observed'], 'open')

    def test_runningcommunity_selects_current_card_and_matching_panel(self):
        card = '''<div class="marathon-tiles-item" href="#marathonItem{index}">
          <div class="marathon-tiles-item__name">The Moscow Marathon</div>
          <div class="marathon-tiles-item__day">25-26</div>
          <div class="marathon-tiles-item__month">September</div>
          <div class="marathon-tiles-item__year">{year}</div>
          <div class="marathon-tiles-item__badge">Coming Soon</div>
        </div>'''
        panel = '''<div id="marathonItem2">
          <h2 class="big-slider-item__info-name">The Moscow Marathon</h2>
          <ul><li class="distances__item">42.2 km</li><li class="distances__item">10 km</li>
          <li class="distances__item">Corporate and student relays</li></ul>
        </div>'''
        baseline = self.baselines['СберПрайм Московский марафон']
        sample = card.format(index=1, year=2026) + card.format(index=2, year=2027) + panel
        date_field, distances, badge = parse_runningcommunity(sample, baseline)
        self.assertEqual(date_field['decision'], 'unchanged')
        self.assertEqual(distances['observed'], [10, 42.2])
        self.assertEqual((badge['field'], badge['decision']), ('registration_signal', 'observed_only'))
        with self.assertRaisesRegex(SourceError, 'panel identity'):
            parse_runningcommunity(sample.replace('id="marathonItem2"', 'id="marathonItem3"'), baseline)

    def test_heroleague_checks_city_season_and_public_flag(self):
        entry = {'city': {'name_ru': 'Ижевск'}, 'event_public_id': 'zabeg2027',
                 'public_id': 'zabeg2027_554840_2205', 'public': True, 'start_time': '2027-05-22T05:00:00',
                 'registration_open': '2026-11-16T14:04:58', 'registration_close': '2027-05-21T05:00:00'}
        baseline = self.baselines['ЗаБег.РФ · Ижевск']
        sample = json.dumps({'values': [dict(entry, public=False), entry]}).encode()
        date_field, window = parse_heroleague(sample, baseline)
        self.assertEqual(date_field['decision'], 'unchanged')
        self.assertEqual(window['observed'], ['2026-11-16', '2027-05-21'])
        self.assertEqual(window['decision'], 'observed_only')
        with self.assertRaisesRegex(SourceError, 'city list'):
            parse_heroleague(b'[]', baseline)
        with self.assertRaisesRegex(SourceError, 'public Izhevsk'):
            parse_heroleague(json.dumps({'values': [dict(entry, event_public_id='zabeg2026')]}).encode(), baseline)
