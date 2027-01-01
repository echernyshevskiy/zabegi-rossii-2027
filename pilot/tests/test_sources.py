import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError

from pilot.check_sources import (
    SOURCES, SourceError, check_source, configured_sources, extract_date, fetch, fetch_remote, load_baselines, make_field, parse_grut_page,
    parse_grut_rules, parse_heroleague, parse_kazan, parse_marathonec, parse_myrace, parse_myrace_index, parse_russiarunning,
    parse_russiarunning_api, parse_runningcommunity, parse_wildtrail, run, source_checks,
)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные


GRUT_PAGE = '<div id="about"><div class="story-text"><div class="story-left"><h2>{date}</h2></div>' \
            '<p>Golden Ring Ultra-Trail 100</p></div></div><article id="reg">' \
            '<div class="reg">Информация о трансфере</div><div class="reg">{registration}</div></article>'
BEFORE_SEASON = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


class SourceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()

    def parse_api(self, *args, **kwargs):
        from datetime import datetime, timezone
        return parse_russiarunning_api(*args, now=datetime(2026,12,7,tzinfo=timezone.utc), **kwargs)

    def grut(self, date, registration):
        sample = GRUT_PAGE.format(date=date, registration=registration)
        return parse_grut_page(sample, self.baselines['Golden Ring Ultra Trail 100'])

    def test_registration_coverage_distinguishes_status_from_signal(self):
        source = SOURCES[0]
        status = make_field('registration', 'open', None, 'Регистрация открыта')
        signal = make_field('registration_signal', 'checkout_link', None, 'Ссылка на оформление')
        unclear = make_field('registration_signal', 'no_verified_availability', None, 'Места скрыты', review=True)
        for fields, expected in (([], 'missing'), ([signal], 'signal'), ([unclear], 'review'),
                                 ([status], 'observed'), ([status, unclear], 'observed')):
            with self.subTest(expected=expected):
                self.assertEqual(source_checks(source, {'fields': fields})['registration'], expected)
        self.assertEqual(source_checks(source, {'fields': [status], 'error': 'timeout'})['registration'], 'error')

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
        self.assertEqual(extract_date('01 - 03 мая 2027', expected_year=2027), ['2027-05-01', '2027-05-03'])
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

    def test_grut_mirror_only_recovers_the_date_and_checks_the_season(self):
        source = next(source for source in SOURCES if source.key == 'grut')
        baseline = self.baselines[source.race]
        page = GRUT_PAGE.format(date='23–25 июля 2027 года', registration='Регистрация открыта').encode()
        with patch('pilot.check_sources.fetch', side_effect=[TimeoutError('slow'), page]):
            result = check_source(source, baseline, None)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['evidence_url'], source.fallback.url)
        self.assertEqual(result['checks'], {'date_range': 'observed', 'registration': 'missing'})
        with patch('pilot.check_sources.fetch', side_effect=[TimeoutError('slow'), page.replace(b'2027', b'2026')]):
            stale = check_source(source, baseline, None)
        self.assertEqual(stale['status'], 'error')
        self.assertIn('different season', stale['fallback_error'])

    def test_grut_program_crosses_page_break_and_keeps_other_routes_if_one_is_missing(self):
        headline = 'Положение Golden Ring Ultra Trail 100. Дата мероприятия: 23–25 июля 2027 года. '
        first = (headline + '3.1. Дата проведения: 23–25 июля 2027 года '
                 '24 июля 2027 года 14:45 - Фан Ран (FUN RUN) 15:10 - Фан Ран (FUN RUN) '
                 '25 июля 2026 года 06:00 - Т80 '
                 '25 июля 2027 года 05:00 - T100 08:00 - Т30 и Летняя трейл-эстафета')
        second = ('09:40 - Т10 3.2. Место проведения. 3.3. Дистанции: T100 - 109,5 км, набор 660 м; '
                  'Т30 и Летняя трейл-эстафета - 34,3 км, набор 153 м; Т10 - 11.8 км, набор 74 м; '
                  'Фан Ран (FUN RUN) - 1 км. 4. Руководство')
        source = next(source for source in SOURCES if source.key == 'rules')
        baseline = deepcopy(self.baselines[source.race])
        next(slot for slot in baseline['slots'] if slot.get('name', '').startswith('Летняя эстафета'))['km'] = 34.2
        pages = [Mock(extract_text=Mock(return_value=text)) for text in (first, second)]
        with patch('pilot.check_sources.PdfReader', return_value=Mock(pages=pages)):
            fields = parse_grut_rules(b'%PDF-example', baseline)
        for page in pages:  # Font-based widths glue the words of the December 2026 edition together.
            page.extract_text.assert_called_once_with(space_width=200.0)
        facts = {(f['field'], f['subject']): (f['observed'], f['decision']) for f in fields}
        self.assertEqual(facts['date_range', 'event'], (baseline['dates'], 'unchanged'))
        self.assertEqual(facts['slot_start', 'T10'], ('2027-07-25 09:40', 'unchanged'))
        self.assertEqual(facts['slot_start', 'T100'], ('2027-07-25 05:00', 'unchanged'))
        self.assertEqual(facts['km', 'Летняя эстафета'], (34.3, 'candidate'))
        self.assertEqual(facts['km', 'T80'][1], 'review')
        self.assertEqual(facts['slot_start', 'T80'][1], 'review')
        self.assertNotIn(('slot_start', 'FUN RUN'), facts)

    def test_login_is_rejected_and_partial_prices_preserve_the_date(self):
        baseline = self.baselines['City Trail 1 Izmailovo']
        with self.assertRaisesRegex(SourceError, 'event header is missing'):
            parse_myrace(b'<h1>Login</h1>', baseline)
        sample = ('<div class="event-header"><a class="text-large">25 апреля 2027</a>'
                  '<div class="heading-huge">City Trail 1 Izmailovo</div></div><div class="event-details">'
                  '<div class="event-details__title">Активности</div><div class="block-text">'
                  '<div class="event-details-amount"><div>Basic</div><div>4000 руб</div></div>'
                  '</div></div>')
        fields = parse_myrace(sample, baseline)
        self.assertEqual(fields[0]['decision'], 'unchanged')
        self.assertEqual((fields[1]['field'], fields[1]['decision']), ('price_rub', 'review'))
        self.assertIn('incomplete', fields[1]['evidence'])

    def test_myrace_medium_title_requires_exact_identity_and_single_heading(self):
        event = {'id': 2106, 'title': 'Метеоритный GRUT'}
        sample = ('<div class="event-header"><a class="text-large">31 июля - 1 августа 2027</a>'
                  '<div class="heading-medium">Метеоритный GRUT</div></div>')
        baseline = {'dates': ['2027-07-31','2027-08-01']}
        self.assertEqual(parse_myrace(sample, baseline, event=event)[0]['decision'], 'unchanged')
        with self.assertRaises(SourceError):
            parse_myrace(sample.replace('Метеоритный GRUT', 'Другой старт'), baseline, event=event)
        with self.assertRaises(SourceError):
            parse_myrace(sample.replace('</div></div>', '</div><div class="heading-huge">Метеоритный GRUT</div></div>'), baseline, event=event)

    def test_myrace_prices_use_reviewed_slot_mapping_instead_of_bib_distance(self):
        baseline = {'dates': ['2027-08-06', '2027-08-08'], 'slots': [{'id':1,'km': 10.9,'price':8500}], 'prices': {10.9: 8500}}
        event = {'id': 2088, 'title': 'Elbrus Wild Trail 2027', 'price_slots': {'BAKSAN 11': 10.9},'activity_ids':{'BAKSAN 11':{'id':1,'name':'','lengths':[10.9]}}}
        sample = ('<div class="event-header"><a class="text-large">6 - 8 August 2027</a>'
                  '<div class="heading-huge">Elbrus Wild Trail 2027</div>'
                  '<a href="/checkout/start/2088">Регистрация</a></div>'
                  '<div class="event-details"><div class="event-details__title">Активности</div>'
                  '<div class="block-text"><div class="event-details-amount"><div>BAKSAN 11</div>'
                  '<div>8 500 руб</div></div></div></div>')
        fields = parse_myrace(sample, baseline, event=event)
        self.assertEqual(fields[0]['observed'], baseline['dates'])
        self.assertEqual(fields[1]['slot_km'], 10.9)
        self.assertEqual(fields[1]['decision'], 'unchanged')
        self.assertEqual(fields[2]['field'], 'registration_signal')
        self.assertEqual(parse_myrace(sample, baseline, event=dict(event, date_scope='programme'))[0]['field'], 'price_rub')
        with self.assertRaisesRegex(SourceError, 'identity'):
            parse_myrace(sample.replace('Elbrus', 'Dagestan'), baseline, event=event)
        with self.assertRaisesRegex(SourceError, 'season'):
            parse_myrace(sample.replace('August 2027', 'August 2026'), baseline, event=event)
        different_course = dict(baseline, slots=[{'km': 11}])
        self.assertEqual(parse_myrace(sample, different_course, event=event)[1]['decision'], 'review')

    def test_myrace_index_only_suggests_new_dated_running_events(self):
        def card(code, when, name, category='Трейл'):
            return (f'<a class="events-list__item" href="/events/{code}"><div class="date">{when}</div>'
                    f'<div class="flag">Миасс</div><h2>{name}<div>Регистрация</div></h2><div class="type">{category}</div></a>')
        available = card(901, '31 июля - 1 августа 2027', 'Летний трейл')
        page = '<div id="items">' + available + available + card(902, '3 августа 2026', 'Старый трейл')
        page += card(2030, '9 мая 2027', 'Онлайн трейл') + card(1698, '23 - 24 января 2027', 'Lake Ice Race')
        page += card(903, '7 мая 2027', 'Заезд велосипедистов', category='Велоспорт') + '</div>'
        fields = parse_myrace_index(page, self.baselines)
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]['observed']['date'], '2027-07-31')
        self.assertEqual(fields[0]['observed']['name'], 'Летний трейл')
        self.assertEqual(fields[0]['observed']['link'], 'https://myrace.info/events/901')

    def test_shared_live_page_is_downloaded_once_for_multiple_races(self):
        sources = tuple(source for source in configured_sources(self.baselines)
                        if source.key in ('heroleague-cities', 'heroleague-28'))
        rows = [
            {'city': {'name_ru': city}, 'event_public_id': 'zabeg2027',
             'public_id': code, 'public': True, 'start_time': '2027-05-22T08:00:00',
             'registration_open': '2026-11-16T14:04:58', 'registration_close': '2027-05-21T05:00:00'}
            for city, code in (('Ижевск', 'zabeg2027_554840_2205'), ('Зеленоградск', 'zabeg2027_463828_2205'))
        ]
        with (patch('pilot.check_sources.configured_sources', return_value=sources),
              patch('pilot.check_sources.fetch', return_value=json.dumps({'values': rows}).encode()) as network):
            report = run(now=BEFORE_SEASON)
        network.assert_called_once()
        self.assertEqual(report['coverage']['monitored_races'], 2)
        self.assertEqual({source['status'] for source in report['sources']}, {'observed'})

    def test_arctic_does_not_round_unrelated_lengths_into_existing_slots(self):
        baseline = {'dates': ['2027-07-03'] * 2,
                    'prices': {0.6: 700, 3: 1200, 10: 1500, 21.1: 1700, 42.2: 2100}}
        rows = ''.join(f'<tr class="info"><td><b class="event-name">{name}</b></td>'
                       f'<td class="text-center"><span class="main-color">{price} ₽</span></td></tr>'
                       for name, price in [('600 м', 700), ('3000 м', 1200), ('10 км', 1500), ('21,0975 км', 1700),
                                           ('42,195 км', 2100)])
        template = ('<div id="sub-header"><h1>Арктический марафон 2027</h1></div>'
                    '<p class="event-date">3 июля 2027</p><div class="distance-registration">'
                    '<table class="registration">{}</table></div>')
        fields = parse_russiarunning(template.format(rows), baseline)
        self.assertEqual([field['slot_km'] for field in fields if field['field'] == 'price_rub'], [0.6, 3, 10, 21.1, 42.2])
        for corrupted in (rows.replace('10 км', '9,98 км'), rows.replace('1500 ₽', ''), rows.split('</tr>', 1)[1]):
            fields = parse_russiarunning(template.format(corrupted), baseline)
            self.assertEqual(fields[0]['decision'], 'unchanged')
            self.assertEqual(fields[1]['decision'], 'review')
            self.assertNotIn('slot_km', fields[1])
        fields = parse_russiarunning(template.format(rows.replace('1500 ₽', '15000 ₽')), baseline)
        self.assertEqual(next(field['decision'] for field in fields if field.get('slot_km') == 10), 'review')

    def test_source_failures_do_not_stop_independent_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            fixtures = Path(folder)
            (fixtures / 'myrace.source').touch()
            (fixtures / 'grut.source').write_text(
                GRUT_PAGE.format(date='23–25 июля 2027', registration='Регистрация открыта'), encoding='utf-8')
            report = run(fixtures)
        from pilot.check_sources import load_baselines as live_baselines  # run() читает живой каталог
        source_count = len(configured_sources(live_baselines()))
        self.assertEqual(report['failed'], source_count - 1)
        self.assertEqual(report['decisions'], {'unchanged': 1, 'candidate': 1})
        self.assertIn('empty response', report['sources'][0]['error'])
        self.assertEqual(report['coverage']['source_status'], {'error': source_count - 1, 'observed': 1})
        self.assertEqual(report['coverage']['check_status']['observed'], 2)

    def test_truncated_http_cannot_abort_later_sources(self):
        import pilot.check_sources as pilot
        original = pilot.fetch
        with tempfile.TemporaryDirectory() as folder:
            fixtures = Path(folder)
            (fixtures / 'grut.source').write_text(
                GRUT_PAGE.format(date='23–25 июля 2027', registration='Регистрация открыта'), encoding='utf-8')

            def response(source, opener, fixture_dir):
                if source.key == 'myrace':
                    raise IncompleteRead(b'partial', 150)
                return original(source, opener, fixture_dir)

            with patch('pilot.check_sources.fetch', side_effect=response):
                report = run(fixtures)
        self.assertIn('IncompleteRead', report['sources'][0]['error'])
        self.assertEqual(report['sources'][2]['status'], 'observed')

    def test_every_scheduled_run_checks_all_sources_again(self):
        sources = SOURCES[:3]
        statuses = {'myrace': 'error', 'russiarunning': 'observed', 'grut': 'observed'}

        def checked(group, *_):
            return [dict(source=source.key, race=source.race, url=source.url,
                         fields=[], checks={}, status=statuses[source.key],
                         **({'error': 'timeout'} if statuses[source.key] == 'error' else {}))
                    for source in group]

        with (patch('pilot.check_sources.configured_sources', return_value=sources),
              patch('pilot.check_sources.check_group', side_effect=checked) as network):
            first = run(trigger='scheduled', now=BEFORE_SEASON)
            self.assertEqual(first['status'], 'partial')
            self.assertEqual(first['attempted_sources'], [source.key for source in sources])
            self.assertEqual(first['reused_sources'], [])
            self.assertIsNone(first['recovery'])
            statuses['myrace'] = 'observed'
            second = run(previous=first, trigger='scheduled', now=BEFORE_SEASON)
        self.assertEqual(second['status'], 'complete')
        self.assertEqual(second['attempted_sources'], first['attempted_sources'])
        self.assertEqual(second['reused_sources'], [])
        self.assertEqual(network.call_count, 6)

    def test_fallback_is_rechecked_in_every_full_run(self):
        source = next(source for source in configured_sources(self.baselines) if source.key == 'russiarunning-109')
        html = ('<div id="sub-header"><h1>Ультратрейл Тридцатка 2027</h1></div>'
                '<div class="event-date">11 сентября 2027</div>').encode()
        with patch('pilot.check_sources.configured_sources', return_value=(source,)):
            with patch('pilot.check_sources.fetch', side_effect=[TimeoutError('slow'), html,
                                                                 TimeoutError('slow again'), html]) as network:
                first = run(trigger='scheduled', now=BEFORE_SEASON)
                second = run(previous=first, trigger='scheduled', now=BEFORE_SEASON)
        self.assertEqual(network.call_count, 4)
        self.assertEqual(first['sources'][0]['evidence_url'], source.fallback.url)
        self.assertEqual(second['sources'][0]['evidence_url'], source.fallback.url)
        self.assertFalse(second['sources'][0].get('reused'))

    def test_http_429_is_deferred_and_grut_allows_30_seconds(self):
        source = next(source for source in SOURCES if source.key == 'grut')
        opener = Mock()
        opener.open.side_effect = HTTPError(source.url, 429, 'Busy', None, None)
        with patch('pilot.check_sources.time.sleep') as delay:
            with self.assertRaises(HTTPError):
                fetch_remote(source, opener)
        self.assertEqual(opener.open.call_count, 1)
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 15)
        delay.assert_not_called()
        self.assertEqual(next(item for item in SOURCES if item.key == 'rules').timeout, 30)
        self.assertEqual(source.fallback.timeout, 30)

    def test_retry_when_content_length_exposes_truncated_response(self):
        source = SOURCES[0]
        opener = MagicMock()
        reader = opener.open.return_value.__enter__.return_value
        reader.status = 200
        reader.headers.get_content_type.return_value = 'text/html'
        reader.headers.get.return_value = '8'
        reader.read.side_effect = [b'short', b'restored']
        with patch('pilot.check_sources.time.sleep') as delay:
            self.assertEqual(fetch_remote(source, opener), b'restored')
        self.assertEqual(opener.open.call_count, 2)
        delay.assert_called_once_with(3)

    def test_download_content_type_still_requires_a_pdf_signature(self):
        source = next(source for source in SOURCES if source.key == 'rules')
        opener = MagicMock()
        reader = opener.open.return_value.__enter__.return_value
        reader.status = 200
        reader.headers.get_content_type.return_value = 'application/octet-stream'
        reader.headers.get.return_value = None
        reader.read.return_value = b'%PDF-1.7 example'
        self.assertEqual(fetch(source, opener, None), b'%PDF-1.7 example')
        reader.read.return_value = b'<html>error</html>'
        with self.assertRaisesRegex(SourceError, 'not a PDF'):
            fetch(source, opener, None)

    def test_registration_api_requires_complete_slots_before_saying_soldout(self):
        race = {'name': 'Дневной старт', 'code': 'trail-15', 'distance': 15, 'disciplineCode': 'trail',
                'raceDate': '2027-02-14T10:30:00', 'isParticipantLimitReached': True,
                'availableRegistrationsCount': 0, 'disableRegistration': False,
                'registrationOpenDate': '2026-11-30T09:00:00', 'registrationCloseDate': '2027-02-08T20:59:00'}
        night = dict(race, name='Ночной старт', code='night-15', raceDate='2027-02-13T22:30:00')
        baseline = {'dates': ['2027-02-13', '2027-02-14'], 'state': 'open',
                    'slots': [{'km': 15, 'time': '11:00', 'date': '2027-02-14'},
                              {'km': 15, 'time': '22:30', 'date': '2027-02-13'}]}
        event = {'code': 'NOVGORODICE2027', 'beginDate': '2027-02-13T22:30:00', 'endDate': '2027-02-14T14:00:00'}

        def observations(rows, **changes):
            sample = dict(event, races=rows, **changes)
            return self.parse_api(json.dumps(sample), baseline, code='NOVGORODICE2027')

        fields = observations([race, night])
        self.assertFalse(any(field['field'] == 'slot_start' for field in fields))
        self.assertEqual(sum(field['field'] == 'course_binding' for field in fields), 2)
        self.assertEqual((fields[-1]['observed'], fields[-1]['decision']), ('soldout', 'candidate'))
        for rows in ([race], [race, dict(night, code=race['code'])]):
            fields = observations(rows)
            self.assertEqual(fields[0]['decision'], 'unchanged')
            self.assertEqual(fields[-1]['decision'], 'review')
        incomplete = next(field for field in observations([race]) if field['field'] == 'registration_window')
        self.assertEqual((incomplete['observed'], incomplete['decision']),
                         (['2026-11-30', '2027-02-08'], 'review'))
        self.assertIn('только по опубликованным', incomplete['evidence'])
        invalid = next(field for field in observations([dict(race, registrationCloseDate='2027-03-01T00:00:00')])
                       if field['field'] == 'registration_window')
        self.assertEqual(invalid['observed'], 'Данные не подтверждены')
        self.assertTrue(any(field.get('subject') == 'Дневной старт' for field in observations([race])))
        conflict = observations([race, dict(night, availableRegistrationsCount=5)])[-1]
        self.assertEqual((conflict['field'], conflict['decision']), ('registration_signal', 'review'))
        with self.assertRaisesRegex(SourceError, 'event code'):
            self.parse_api(json.dumps(dict(event, code='NOVGORODICE2026')), baseline, code='NOVGORODICE2027')

    def test_kazan_legacy_registration_page_checks_dates_and_running_distances(self):
        page = ('<div id="sub-header"><h1>СберПрайм Казанский марафон 2027</h1></div>'
                '<p class="event-date">01 - 03 мая 2027</p><div class="distance-registration">'
                '<table class="registration">'
                + ''.join(f'<tr class="info"><td><b class="event-name">{label}</b></td></tr>'
                          for label in ['3.2 км первая волна', '3.2 км вторая волна', '10 км', '21.1 км', '42.2 км'])
                + '</table></div>')
        fields = parse_kazan(page, self.baselines['СберПрайм Казанский марафон'])
        self.assertEqual([(field['field'], field['decision']) for field in fields],
                         [('date_range', 'unchanged'), ('distances_km', 'unchanged')])

    def test_slot_variants_and_online_entries_cannot_misstate_availability(self):
        baseline = {'dates': ['2027-04-03'] * 2, 'state': 'open', 'distances': [10, 21.1],
                    'slots': [{'id':1,'km': 10, 'time': '09:00', 'date': '2027-04-03'}]}
        race = {'name': '10 км', 'code': '10k', 'distance': 10, 'disciplineCode': 'run',
                'raceDate': '2027-04-03T09:00:00', 'isParticipantLimitReached': True, 'availableRegistrationsCount': 0,
                'disableRegistration': False, 'registrationOpenDate': '2026-12-01T09:00:00',
                'registrationCloseDate': '2027-04-02T20:00:00'}
        cases = [race, dict(race, name='10 км с футболкой', code='10k-shirt'),
                 dict(race, name='21,1 км', code='half', distance=21.0975),
                 dict(race, name='Онлайн', code='online', distance=0, isParticipantLimitReached=False,
                      availableRegistrationsCount=200)]
        data = {'code': 'Sample2027', 'beginDate': '2027-04-03T07:00:00', 'endDate': '2027-04-03T12:00:00'}
        fields = self.parse_api(json.dumps(dict(data, races=cases)), baseline, code='Sample2027',course_map={'10k':dict(id=1,name='10 км',reported_km=10),'10k-shirt':dict(id=1,name='10 км с футболкой',reported_km=10)})
        self.assertEqual([field['decision'] for field in fields if field['field'] == 'slot_start'],
                         ['unchanged', 'observed_only'])
        self.assertEqual(fields[-1]['observed'], 'soldout')
        differing_kits = [cases[0], dict(cases[1], raceDate='2027-04-03T10:00:00'), *cases[2:]]
        differing = self.parse_api(json.dumps(dict(data, races=differing_kits)), baseline, code='Sample2027',course_map={'10k':dict(id=1,name='10 км',reported_km=10),'10k-shirt':dict(id=1,name='10 км с футболкой',reported_km=10)})
        self.assertEqual([field['decision'] for field in differing if field['field'] == 'slot_start'],
                         ['review', 'review', 'observed_only'])
        with_available_kit = [cases[0], dict(cases[1], isParticipantLimitReached=False,
                                           availableRegistrationsCount=1), *cases[2:]]
        available = self.parse_api(json.dumps(dict(data, races=with_available_kit)), baseline, code='Sample2027',course_map={'10k':dict(id=1,name='10 км',reported_km=10),'10k-shirt':dict(id=1,name='10 км с футболкой',reported_km=10)})
        self.assertEqual(available[-1]['observed'], 'open')
        with_missing = self.parse_api(json.dumps(dict(data, races=cases[:2])), baseline, code='Sample2027',course_map={'10k':dict(id=1,name='10 км',reported_km=10),'10k-shirt':dict(id=1,name='10 км с футболкой',reported_km=10)})
        self.assertEqual(with_missing[-1]['decision'], 'review')

    def test_road_half_marathon_label_normalizes_known_precision_without_matching_a_trail(self):
        baseline = {'dates': ['2027-04-03'] * 2, 'state': 'open', 'distances': [21.1],
                    'slots': [{'id':1,'km': 21.1, 'time': '09:00', 'date': '2027-04-03'}]}
        row = {'name': 'Бег по шоссе 21,0975 км', 'code': 'half', 'distance': 21.097, 'disciplineCode': 'run',
               'raceDate': '2027-04-03T09:00:00', 'isParticipantLimitReached': False,
               'availableRegistrationsCount': None, 'hideAvailabilityParticipantsCount': True,
               'registrationOpenDate': '2026-12-01T09:00:00', 'registrationCloseDate': '2027-04-02T20:00:00'}
        event = {'code': 'Sample2027', 'beginDate': '2027-04-03T07:00:00', 'endDate': '2027-04-03T12:00:00'}
        fields = self.parse_api(json.dumps(dict(event, races=[row])), baseline, code='Sample2027',course_map={'half':dict(id=1,name=row['name'],reported_km=row['distance'])})
        self.assertEqual([f['decision'] for f in fields if f['field'] == 'slot_start'], ['unchanged'])
        self.assertEqual(fields[-1]['observed'], 'no_verified_availability')
        self.assertIn('Остаток мест скрыт', fields[-1]['evidence'])
        trail = dict(row, name='Лесной трейл 21,097 км', disciplineCode='trail')
        fields = self.parse_api(json.dumps(dict(event, races=[trail])), baseline, code='Sample2027',course_map={'half':dict(id=1,name=row['name'],reported_km=row['distance'])})
        self.assertTrue(all(f['decision']=='review' for f in fields if f['field']=='slot_start'))
        self.assertTrue(any(r.get('km')==21.097 for f in fields if f['field']=='course_inventory' for r in f['observed']))
        self.assertEqual(fields[-1]['decision'], 'review')

    def test_relay_and_individual_start_use_separate_times_at_the_same_distance(self):
        from pilot.tests.course_baseline import before_measurement_proposals
        baseline = before_measurement_proposals(self.baselines)['Зимний забег DAGRUN']
        individual = {'name': '12km', 'code': 'solo', 'distance': 12, 'disciplineCode': 'run',
                      'raceDate': '2027-01-07T09:00:00', 'isParticipantLimitReached': True,
                      'disableRegistration': False, 'availableRegistrationsCount': 0,
                      'registrationOpenDate': '2026-12-01T09:00:00',
                      'registrationCloseDate': '2027-01-06T20:00:00'}
        relay = dict(individual, name='ЭСТАФЕТА', code='relay', disciplineCode='run-relay',
                     raceDate='2027-01-07T09:20:00', isParticipantLimitReached=False, availableRegistrationsCount=3)
        child = dict(individual, name='Детский забег', code='kids', distance=1, raceDate='2027-01-07T10:30:00')
        event = {'code': 'TestDAGRUN', 'beginDate': '2027-01-07T09:00:00', 'endDate': '2027-01-07T17:00:00'}

        def observations(team):
            mapping = {'solo': {'id': 1, 'name': individual['name'], 'reported_km': 12}}
            if team['distance'] == 12:
                mapping['relay'] = {'id': 2, 'name': team['name'], 'reported_km': 12}
            return self.parse_api(json.dumps(dict(event, races=[individual, team, child])),
                                          baseline, code=event['code'], course_map=mapping)

        fields = observations(relay)
        times = {field.get('slot_code'): field for field in fields if field['field'] == 'slot_start'}
        self.assertEqual((times['solo']['decision'], times['solo']['slot_relay']), ('unchanged', False))
        self.assertEqual((times['relay']['decision'], times['relay']['slot_relay']), ('candidate', True))
        self.assertEqual(times['relay']['baseline'], '2027-01-07 09:00')
        self.assertEqual(fields[-1]['observed'], 'open')
        self.assertTrue(any(field['field'] == 'lineup' for field in fields))

        unknown = observations(dict(relay, distance=0))
        self.assertFalse(any(field.get('slot_code') == 'relay' for field in unknown))
        # С 15.12 эстафета, которую не удалось сопоставить, не делает состав неполным (scope_policy).
        self.assertEqual(unknown[-1]['field'], 'registration')
        self.assertNotEqual(unknown[-1]['decision'], 'review')
        self.assertTrue(any(field.get('slot_code') == 'solo' for field in unknown))
        from pilot.scope_policy import legacy_scope
        with legacy_scope():
            unknown = observations(dict(relay, distance=0))
        self.assertEqual(unknown[-1]['decision'], 'review')
        self.assertIn('12 (эстафета)', unknown[-1]['evidence'])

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
        date_field, distances, badge, documents = parse_runningcommunity(sample, baseline)
        self.assertEqual(documents['field'],'regulation_links')
        self.assertEqual(date_field['decision'], 'unchanged')
        self.assertEqual(distances['observed'], [10, 42.2])
        self.assertEqual((badge['field'], badge['decision']), ('registration_signal', 'observed_only'))
        partial = parse_runningcommunity(sample.replace('id="marathonItem2"', 'id="marathonItem3"'), baseline)
        self.assertEqual(partial[0]['decision'], 'unchanged')
        self.assertIn('panel identity', partial[1]['evidence'])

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
        with self.assertRaisesRegex(SourceError, 'exactly one public'):
            parse_heroleague(json.dumps({'values': [dict(entry, event_public_id='zabeg2026')]}).encode(), baseline)
