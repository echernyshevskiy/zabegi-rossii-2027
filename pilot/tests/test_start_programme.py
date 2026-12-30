"""Время старта из программы на странице: что читается, что нет, и весь путь до проверки PR."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

from pilot import autopilot as p
from pilot.auto_apply import moscow_day
from pilot.autopilot_data import patch as patch_data
from pilot.check_sources import MOSCOW, check_source, configured_sources
from pilot.proposal_validation import partition
from pilot.start_programme import definitions, parse, read
from pilot.validate_draft_courses import catalogue, changed_fields, validate

RID = 990002
NAME = 'Проверочный забег'
URL = 'https://krasmarafon.ru/proverka'
DAY = datetime.now(MOSCOW).date().isoformat()
RACES = f'{RID}|05-01||MOS|||A|R|{NAME}|Москва|Org||{URL}|{URL}\n'


def page(*rows, header='1 мая 2027'):
    body = ''.join(f'<p>{row}</p>' for row in rows)
    return f'<title>{NAME} | {header}</title><h1>{NAME}</h1>{body}'


def slot(sid, km, **extra):
    return dict(id=sid, km=km, legacyKeys=[[km, '']], **extra)


def race(*slots, dates=('2027-05-01', '2027-05-01'), links=(URL,)):
    return dict(id=RID, dates=list(dates), links=list(links), distances=[s['km'] for s in slots],
                slots=list(slots) or [slot(1, 5), slot(2, 10), slot(3, 21.1), slot(4, 1, audience='kids')],
                prices={}, state=None, cancelled=False, autopilotNotes={}, place='Москва')


def times(*rows, base=None, **options):
    return {sid: value for sid, (value, _) in read(page(*rows, **options), base or race()).items()}


class Recognition(unittest.TestCase):
    def test_each_listed_distance_gets_its_own_time(self):
        self.assertEqual(times('09:00 Старт забега на 5 км', '10.30 – старт участников на 10 км и 21,1 км',
                               '09:10 Старт детского забега на 1 км'),
                         {1: '2027-05-01 09:00', 2: '2027-05-01 10:30', 3: '2027-05-01 10:30'})

    def test_common_start_is_taken_only_when_the_programme_says_so(self):
        self.assertEqual(times('11:00 Старт на 5 км, 10 км, 21 км'),
                         dict.fromkeys([1, 2, 3], '2027-05-01 11:00'))
        self.assertEqual(times('<h2>Старт</h2>', 'Все дистанции — в 23:30, ул. Советская, 1.'),
                         dict.fromkeys([1, 2, 3], '2027-05-01 23:30'))
        self.assertEqual(times('10:00 Старт'), {})
        self.assertEqual(times('10:00 Старт забега'), {})

    def test_distance_sections_and_letters(self):
        self.assertEqual(times('Дистанция «Метеор» 5 км:', '11:30 — 11:45 — предстартовый брифинг;', '12:00 — старт.',
                               'Дистанции «Корона» 10 км и «Сияние» 21 км:', '10:00 — старт.'),
                         {1: '2027-05-01 12:00', 2: '2027-05-01 10:00', 3: '2027-05-01 10:00'})
        self.assertEqual(times('Длина дистанции ~5 км, набор высоты +250 м.', 'Старт в 11:00, контрольное время 2 часа.'),
                         {1: '2027-05-01 11:00'})
        base = race(slot(1, 5, name='XS · 5 км'), slot(2, 43, name='L · около 43 км'))
        self.assertEqual(times('<table><tr><td>09:00</td><td>Старт забега на дистанцию L</td></tr></table>', base=base),
                         {2: '2027-05-01 09:00'})

    def test_clock_and_label_in_neighbouring_tags(self):
        self.assertEqual(times('<div><span>18:00</span><span>Старт на 10 км</span></div>', '<p>18:20</p>',
                               'Старт на 5 км'), {1: '2027-05-01 18:20', 2: '2027-05-01 18:00'})

    def test_other_clock_times_are_not_starts(self):
        for row in ('08:00 Открытие стартового городка 10 км', '08:00 Выдача стартовых номеров на 10 км',
                    '09:40 Брифинг перед стартом 10 км', '12:00 Награждение победителей на старте 10 км',
                    '14:00 Закрытие трассы 10 км', '06:10 Трансфер 10 км к месту старта',
                    '09:00 Старт: кластер A на 10 км', '09:00 Старт детского забега на 10 км',
                    '09:00 Старт северной ходьбы на 10 км', '09:00 Старт эстафеты 10 км',
                    '09:00-10:00 Старт волнами на 10 км', 'Контрольное время 3:30 от старта (12:30) на 10 км',
                    '00:00 Старт забега на 10 км', '09:00 Финиш 10 км'):
            self.assertEqual(times(row), {}, row)

    def test_unsure_times_are_not_written(self):
        for row in ('09:00 Старт забега на 10 км (предварительно)', '09:00 Старт на 10 км — ориентировочно',
                    '09:00 Старт на 10 км, время уточняется', 'около 09:00 Старт на 10 км'):
            self.assertEqual(times(row), {}, row)
        for note in ('Предварительное расписание, время местное', 'Время старта уточняется'):
            self.assertEqual(times(note, '09:00 Старт забега на 10 км'), {}, note)

    def test_only_the_2027_race_day(self):
        row = '09:00 Старт забега на 10 км'
        self.assertEqual(times(row, header='2 мая 2027'), {})
        self.assertEqual(times(row, header='1 мая 2026'), {})
        self.assertEqual(times('1 мая 2026 года', row), {})
        self.assertEqual(times('30 апреля', row), {})
        # Пятница 2026 года: программа осталась от прошлого сезона.
        self.assertEqual(times('30 апреля (четверг)', 'выдача номеров', '1 мая', row), {})
        self.assertEqual(times('30 апреля (пятница)', 'выдача номеров', '1 мая', row), {2: '2027-05-01 09:00'})

    def test_multi_day_race_keeps_the_course_on_its_own_day(self):
        base = race(slot(1, 5), slot(2, 10, date='2027-05-02'), slot(3, 21.1), dates=('2027-05-01', '2027-05-02'))
        self.assertEqual(times('1 мая', '22:00 Старт на 5 км', '2 мая', '09:00 Старт на 10 км и 21 км',
                               base=base, header='1-2 мая 2027'),
                         {1: '2027-05-01 22:00', 2: '2027-05-02 09:00'})
        self.assertEqual(times('09:00 Старт на 5 км', base=base, header='1-2 мая 2027'), {})

    def test_disagreement_inside_the_page_leaves_the_time_empty(self):
        self.assertEqual(times('09:00 Старт на 10 км', '09:30 Старт на 10 км'), {})
        self.assertEqual(times('<h2>Старт</h2>', 'Все дистанции — в 23:30.',
                               'Основной старт на 5 и 10 км — в 21:00 с площади.'), {3: '2027-05-01 23:30'})

    def test_racetime_start_line_under_the_distance_list(self):
        """Racetime (22.12.2026, №172): «Дистанции» → список км → «старт 10:00» — старт перечисленных дистанций."""
        fixture = Path(__file__).parent / 'fixtures/start_programme_racetime_172.html'
        base = dict(race(slot(2, 6.4), slot(3, 9.6), dates=('2027-01-07', '2027-01-07')))
        self.assertEqual({sid: value for sid, (value, _) in read(fixture.read_bytes(), base).items()},
                         {2: '2027-01-07 10:00', 3: '2027-01-07 10:00'})
        one_day = race(slot(1, 5), slot(2, 10))
        listed = ('<h2>Дистанции</h2>', '<p>5 км, 10 км.</p>', '<p>старт 10:00</p>')
        self.assertEqual(times(*listed, base=one_day), {1: '2027-05-01 10:00', 2: '2027-05-01 10:00'})
        # Список без заголовка «Дистанции», другая строка между списком и стартом, лишняя дистанция: ничего не угадываем.
        self.assertEqual(times('<p>5 км, 10 км.</p>', '<p>старт 10:00</p>', base=one_day), {})
        self.assertEqual(times('<h2>Дистанции</h2>', '<p>5 км, 10 км.</p>', '<p>Парк</p>', '<p>старт 10:00</p>',
                               base=one_day), {})
        self.assertEqual(times(*listed, base=race(slot(1, 5))), {1: '2027-05-01 10:00'})
        self.assertEqual(times('<h2>Дистанции</h2>', '<p>5 км, 10 км.</p>', '<p>старт 10:00</p>', '<p>старт 11:00</p>',
                               base=one_day), {1: '2027-05-01 10:00', 2: '2027-05-01 10:00'})
        self.assertEqual(times('<h2>Дистанции</h2>', '<p>5 км, 10 км.</p>', '<p>старт 00:00</p>', base=one_day), {})

    def test_toplist_single_bare_start_line_is_the_common_start(self):
        """TopList (решение владельца 22.12.2026, №114): «10:00 старт» одной строкой — общий старт; на других сайтах — нет."""
        base = race(slot(1, 4.6), slot(2, 9.3), dates=('2027-01-10', '2027-01-10'))
        rows = ('<h2>Программа соревнований</h2>', '<p>10 января 2027</p>', '<p>09:00 регистрация и выдача номеров</p>',
                '<p>10:00 старт</p>', '<p>12:00 окончание контрольного времени</p>')
        html = page(*rows, header='10 января 2027')
        self.assertEqual({s: v for s, (v, _) in read(html, base, True).items()},
                         {1: '2027-01-10 10:00', 2: '2027-01-10 10:00'})
        self.assertEqual(read(html, base), {})
        two = page(*rows, '<p>11:00 старт</p>', header='10 января 2027')
        self.assertEqual(read(two, base, True), {})
        self.assertEqual(definitions({NAME: race(slot(1, 5), links=('https://toplist.run/race/x',))})[0].url,
                         'https://toplist.run/race/x')

    def test_ironstar_programme_table(self):
        """IRONSTAR (22.12.2026, №151–153, 180, 181): «Начало · Конец · Мероприятие», старт — строка «Забег <БРЕНД>»."""
        fixture = Path(__file__).parent / 'fixtures/start_programme_ironstar_voronezh.html'
        html = fixture.read_text(encoding='utf-8')
        day = ('2027-06-05', '2027-06-05')

        def got(title, *slots, source=html, dates=day):
            base = race(*(slots or (slot(1, 5),)), dates=dates)
            return {sid: value for sid, (value, _) in read(source, base, name=title).items()}

        self.assertEqual(got('MANSTAR Воронеж'), {1: '2027-06-05 18:00'})
        self.assertEqual(got('IRONLADY Воронеж'), {1: '2027-06-05 17:00'})
        # Без названия старта, с чужим брендом или с двумя взрослыми дистанциями ничего не угадывается.
        self.assertEqual(got(''), {})
        self.assertEqual(got('STARKIDS Воронеж'), {})
        self.assertEqual(got('MANSTAR Воронеж', slot(1, 5), slot(2, 10)), {})
        # Детская дистанция не мешает: взрослая одна.
        self.assertEqual(got('MANSTAR Воронеж', slot(1, 5), slot(2, 1, audience='kids')), {1: '2027-06-05 18:00'})
        # Старт на другой день, чем у дистанции или карточки, не берётся.
        self.assertEqual(got('MANSTAR Воронеж', dates=('2027-06-06', '2027-06-06')), {})
        self.assertEqual(got('MANSTAR Воронеж', slot(1, 5, date='2027-06-06'), dates=('2027-06-05', '2027-06-06')), {})
        # Прошлый год, день недели не сходится, предварительное расписание, второй старт с другим временем.
        self.assertEqual(got('MANSTAR Воронеж', source=html.replace('2027', '2026')), {})
        self.assertEqual(got('MANSTAR Воронеж', source=html.replace('05.06.2027, суббота', '05.06.2027, пятница')), {})
        self.assertEqual(got('MANSTAR Воронеж', source=html.replace('<h1>', '<p>Предварительное расписание</p><h1>')), {})
        twice = html.replace('<tr><td>18:00</td>', '<tr><td>19:10</td><td></td><td>Забег MANSTAR</td><td>Парк</td></tr><tr><td>18:00</td>')
        self.assertEqual(got('MANSTAR Воронеж', source=twice), {})
        # Служебные строки с тем же брендом — не старты.
        for row in ('<td>16:45</td><td></td><td>Разминка для участников IRONLADY и MANSTAR</td><td>Сцена</td>',
                    '<td>19:00</td><td>19:30</td><td>Церемония награждения забегов IRONLADY, MANSTAR</td><td>Сцена</td>',
                    '<td>15:00</td><td>20:00</td><td>Выдача стартовых пакетов MANSTAR</td><td>ЭКСПО</td>',
                    '<td>00:00</td><td></td><td>Забег MANSTAR</td><td>Парк</td>',
                    '<td>18:40</td><td>18:00</td><td>Забег MANSTAR</td><td>Парк</td>'):
            only = html.split('<h3>05.06.2027')[0] + '<h3>05.06.2027, суббота</h3><table><tr>' + row + '</tr></table>'
            self.assertEqual(got('MANSTAR Воронеж', source=only), {}, row)
        # Другая запись старта: «Старт забега MANSTAR» без часов окончания.
        short = html.replace('<td>18:00</td><td>18:40</td><td>Забег MANSTAR</td>', '<td>18:00</td><td></td><td>Старт забега MANSTAR</td>')
        self.assertEqual(got('MANSTAR Воронеж', source=short), {1: '2027-06-05 18:00'})

    def test_ironstar_reads_the_programme_page_of_the_event(self):
        links = ('https://iron-star.com/event/manstar-voronezh-2027', 'https://iron-star.com/event/manstar-voronezh-2027/',
                 'https://iron-star.com/', 'https://iron-star.com/event/f/sport-is-run', 'http://iron-star.com/event/x-2027')
        source = definitions({NAME: race(slot(1, 5), links=links)})
        self.assertEqual([s.url for s in source], ['https://iron-star.com/event/manstar-voronezh-2027/program'])
        self.assertEqual(source[0].checks, ())

    def test_reviewed_regulation_of_149_matches_the_catalogue(self):
        """№149: положение (PDF MyRace) сверено 22.12.2026; изменённый файл фактов не даёт."""
        from pilot.catalogue_snapshot import load_baselines
        from pilot.check_sources import SOURCE_REGISTRY, parse_reviewed_regulation
        document = SOURCE_REGISTRY['regulations']['149']
        baseline = next(r for r in load_baselines().values() if r['id'] == 149)
        slots = {s['id']: s for s in baseline['slots']}
        self.assertEqual({f['slot_id']: f['value'][11:] for f in document['facts']},
                         {1: '10:20', 2: '10:15', 3: '10:15', 4: '09:30', 5: '09:30'})
        for fact in document['facts']:
            slot = slots[fact['slot_id']]
            self.assertEqual((fact['km'], fact['value'][:10]), (slot['km'], slot.get('date', baseline['dates'][0])))
        changed = parse_reviewed_regulation(b'%PDF-1.4 other edition', baseline, document=document)
        self.assertEqual([f['field'] for f in changed], ['regulation_revision'])
        self.assertNotEqual(changed[0]['decision'], 'unchanged')

    def test_equal_lengths_are_not_guessed(self):
        base = race(slot(1, 10, name='Асфальт'), slot(2, 10, name='Трейл'))
        self.assertEqual(times('09:00 Старт на 10 км', base=base), {})

    def test_recorded_time_is_neither_replaced_nor_disputed(self):
        base = race(slot(1, 5, time='08:00'), slot(2, 10))
        fields = parse(page('09:00 Старт на 5 км и 10 км'), base)
        self.assertEqual([(f['slot_id'], f['observed']) for f in fields], [(2, '2027-05-01 09:00')])
        self.assertEqual(definitions({NAME: race(slot(1, 5, time='08:00'))}), [])
        self.assertEqual(definitions({NAME: race(slot(1, 5), links=('https://example.org/x', 'https://krasmarafon.ru/'))}), [])


class WholeWay(unittest.TestCase):
    def setUp(self):
        self.base = {NAME: race(slot(1, 5, time='08:00'), slot(2, 10))}

    def report(self, html):
        source = next(s for s in configured_sources(self.base) if s.key == f'programme-start-{RID}-1')
        self.assertEqual((source.url, source.checks), (URL, ()))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / (source.key + '.source')).write_text(html, encoding='utf-8')
            result = check_source(source, self.base[NAME], Path(folder))
        self.assertNotIn('error', result)
        self.assertEqual({f['field'] for f in result['fields']} - {'slot_start'}, set())
        # День прогона — по времени самой проверки: DAY берётся при загрузке модуля, и около полуночи
        # по Москве они расходятся (так тест упал на GitHub в 00:00 21.12.2026).
        return dict(sources=[result], day=moscow_day(result['checked_at']).isoformat(), input='live', status='complete')

    def snapshot(self, details):
        return catalogue(RACES, details)

    def test_from_page_to_pull_request_check(self):
        report = self.report(page('09:00 Старт на 5 км', '10:30 Старт на 10 км'))
        changes = p.normalize(report, self.base, {})[0]
        result = p.classify(changes, day=report['day'], auto_apply='on')
        applied = [(c['field'], c['slot_id'], c['old'], c['new']) for c in result['automatic']]
        self.assertEqual(applied, [('slot_start', 2, None, '2027-05-01 10:30')])
        self.assertFalse(result['owner'])
        details = {NAME: dict(slots=deepcopy(self.base[NAME]['slots']))}
        files = patch_data(result['automatic'], details, RACES)
        details_after = files[1] if isinstance(files, tuple) else json.loads(files['work/race_details.json'])
        self.assertEqual([s.get('time') for s in details_after[NAME]['slots']], ['08:00', '10:30'])
        before, after = self.snapshot(details), self.snapshot(details_after)
        course = changed_fields(before, after)
        failures, evidence = validate(report, course, self.base)
        self.assertEqual((failures, len(evidence)), ([], 1))
        kept, _ = partition(report, result['automatic'], self.base, details, RACES)
        self.assertEqual(len(kept), 1)

    def test_wrong_value_and_replacement_are_refused(self):
        report = self.report(page('09:00 Старт на 5 км', '10:30 Старт на 10 км'))
        wrong = [dict(race_id=RID, slot_id=2, field='slot_start', old=None, new='2027-05-01 11:00')]
        self.assertTrue(validate(report, wrong, self.base)[0])
        replaced = [dict(race_id=RID, slot_id=1, field='slot_start', old='2027-05-01 08:00', new='2027-05-01 09:00')]
        self.assertTrue(validate(report, replaced, self.base)[0])
        silent = self.report(page('Программа появится позже'))
        self.assertTrue(validate(silent, [dict(wrong[0], new='2027-05-01 10:30')], self.base)[0])

    def test_disagreeing_sources_leave_the_time_empty_without_questions(self):
        report = self.report(page('10:30 Старт на 10 км'))
        other = deepcopy(report['sources'][0])
        other.update(source=f'programme-start-{RID}-2', url='https://reg.place/events/proverka')
        other['fields'][0]['observed'] = '2027-05-01 11:31'  # больше 30 минут: допуск 22.12.2026 не действует
        report['sources'].append(other)
        result = p.classify(p.normalize(report, self.base, {})[0], day=report['day'], auto_apply='on')
        self.assertEqual((result['automatic'], result['owner']), ([], []))

    def test_sources_within_30_minutes_give_the_earlier_time(self):
        report = self.report(page('10:30 Старт на 10 км'))
        other = deepcopy(report['sources'][0])
        other.update(source=f'programme-start-{RID}-2', url='https://reg.place/events/proverka')
        other['fields'][0]['observed'] = '2027-05-01 11:00'
        report['sources'].append(other)
        result = p.classify(p.normalize(report, self.base, {})[0], day=report['day'], auto_apply='on')
        self.assertEqual([c['new'] for c in result['automatic']], ['2027-05-01 10:30'])
        self.assertEqual(result['owner'], [])


class ControlTenRacetime(unittest.TestCase):
    NAME = 'Контрольная десятка (1 этап)'
    PAGE = 'https://racetime.online/ti/Contr10ka2027-1'
    FIXTURE = Path(__file__).parent / 'fixtures/start_programme_racetime_334.json'

    def setUp(self):
        binding = dict(source='new-race-334', url=self.PAGE, code='distance:10.0')
        course = slot(1, 10.0, name='10 км', date='2027-01-05', sourceBinding=binding)
        self.base = dict(race(course, dates=('2027-01-05', '2027-01-05'), links=(self.PAGE,)), id=334)
        self.source = next(s for s in configured_sources({self.NAME: self.base}) if s.key == 'programme-start-334-racetime')
        self.payload = json.loads(self.FIXTURE.read_bytes())

    def test_exact_course_time_reaches_the_live_validator_and_auto_update(self):
        self.assertEqual(self.source.url, 'https://racetime.online/api/afisha/race/ti/Contr10ka2027-1')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / (self.source.key + '.source')).write_bytes(self.FIXTURE.read_bytes())
            result = check_source(self.source, self.base, path)
        self.assertNotIn('error', result)
        self.assertEqual([(f['field'], f['slot_id'], f['observed']) for f in result['fields']],
                         [('slot_start', 1, '2027-01-05 09:00')])
        bases = {self.NAME: self.base}
        day = moscow_day(result['checked_at']).isoformat()
        report = dict(sources=[result], day=day, input='live', status='complete')
        changes = p.normalize(report, bases, {})[0]
        classified = p.classify(changes, day=day, auto_apply='on')
        self.assertEqual([(c['field'], c['slot_id'], c['old'], c['new']) for c in classified['automatic']],
                         [('slot_start', 1, None, '2027-01-05 09:00')])
        failures, evidence = validate(report, classified['automatic'], bases)
        self.assertEqual((failures, len(evidence)), ([], 1))

    def test_event_time_cannot_stand_in_for_course_time(self):
        group_stage = self.payload['data']['groups'][0]['stages'][0]
        group_stage['startDateTime'] = '2027-01-05T10:15:00'
        fields = self.source.parse(json.dumps(self.payload).encode(), self.base)
        self.assertEqual([f['observed'] for f in fields], ['2027-01-05 10:15'])
        for value in (None, '2027-01-05T00:00:00', '2027-01-06T09:00:00', '2026-01-05T09:00:00'):
            with self.subTest(value=value):
                group_stage['startDateTime'] = value
                self.assertEqual(self.source.parse(json.dumps(self.payload).encode(), self.base), [])
        del group_stage['startDateTime']
        self.assertEqual(self.source.parse(json.dumps(self.payload).encode(), self.base), [])

    def test_api_course_must_be_the_reviewed_group_and_stage(self):
        event = self.payload['data']
        for row, key, value in (
            (event['race'], 'publicUrl', '/ti/Contr10ka2027-2'),
            (event['groups'][0], 'guid', 'another-group'),
            (event['groups'][0], 'displayName', '5 км'),
            (event['groups'][0]['stages'][0], 'raceStageGuid', 'another-stage'),
            (event['stages'][0], 'timeZone', 5),
            (event, 'groups', event['groups'] * 2),
        ):
            with self.subTest(key=key):
                old, row[key] = row[key], value
                self.assertEqual(self.source.parse(json.dumps(self.payload).encode(), self.base), [])
                row[key] = old

    def test_source_is_registered_only_for_the_bound_empty_course(self):
        for metadata in (dict(id=335), dict(km=5), dict(sourceBinding={}), dict(time='08:00')):
            with self.subTest(metadata=metadata):
                base = deepcopy(self.base)
                base['slots'][0].update(metadata)
                self.assertNotIn(self.source.key, {s.key for s in definitions({self.NAME: base})})
        unrelated = dict(self.base, id=335)
        self.assertNotIn(self.source.key, {s.key for s in definitions({self.NAME: unrelated})})


if __name__ == '__main__':
    unittest.main()
