"""Лимит из программы площадки: однозначный разбор, только пустое значение и весь путь до проверки PR."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pilot import autopilot as p
from pilot.autopilot_data import patch as patch_data
from pilot.check_sources import MOSCOW, SOURCE_REGISTRY, check_source, configured_sources
from pilot.programme_limit import read
from pilot.review_queue import update_queue
from pilot.validate_draft_courses import catalogue, changed_fields, validate

RID = 990002
NAME = 'Проверочный забег'
CODE = 'PROVERKA2027'
URL = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=' + CODE
DAY = datetime.now(MOSCOW).date().isoformat()
EVENT = '00000000-0000-0000-0000-000000000001'
RACES = f'{RID}|05-01||MOS|||R||{NAME}|Москва|Org||{URL}|{URL}\n'


DOCUMENT = dict(url='https://example.org/polozhenie.pdf', sha256='0' * 64, facts=[])


def row(text):
    return f'<p>✅</p><p>{text.split(" ", 1)[0]}</p><p>{text.split(" ", 1)[1]}</p>'


COMMON = ['9:15 - получение стартовых номеров;', '9:55 - предстартовый инструктаж;',
          '10:00 - общий старт участников на все дистанции;', '12:15 - закрытие всех дистанций.',
          '🥇 Награждение сразу после завершения вашей дистанции.']


def programme(*rows):
    return ''.join(f'<p>{text}</p>' for text in rows)


def race(**extra):
    slots = [dict(id=1, km=5, name='5 км', date='2027-05-01', time='10:00', **extra),
             dict(id=2, km=10, name='10 км', date='2027-05-01')]
    for slot in slots:  # та же привязка дистанции к коду площадки, что у карточек из RussiaRunning
        slot['sourceBinding'] = dict(source=f'russiarunning-commerce-{RID}', url=URL, code=str(slot['km']))
    return dict(id=RID, dates=['2027-05-01', '2027-05-01'], slots=slots, distances=[5, 10], prices={}, links=['https://reg.russiarunning.com/event/' + CODE],
                state='unknown', cancelled=False, region='MOS', deadline=None, regulation_url=None)


def payload(html):
    slots = [dict(id=str(km), code=str(km), name=f'{km} км', distance=km, disciplineCode='run', raceDate='2027-05-01T10:00:00')
             for km in (5, 10)]
    return dict(id=EVENT, code=CODE, title=NAME, beginDate='2027-05-01T10:00:00', endDate='2027-05-01T12:15:00',
                races=slots, programHtml=html)


def minutes(html, **extra):
    return {sid: value[0] for sid, value in read(html.encode(), race(**extra)).items()}


class Reading(unittest.TestCase):
    def test_common_start_and_common_closing_split_over_paragraphs(self):
        html = ''.join(row(text) if text[0].isdigit() else f'<p>{text}</p>' for text in COMMON)
        self.assertEqual({1: 135, 2: 135}, minutes(html))

    def test_each_distance_has_its_own_start_and_closing(self):
        html = programme('10:00 — старт 10 км', '10:30 — старт 5 км',
                         '11:30 — закрытие дистанции 5 км', '12:00 — закрытие финиша на 10 км')
        self.assertEqual({1: 60, 2: 120}, minutes(html))

    def test_distance_without_its_own_start_stays_empty(self):
        self.assertEqual({2: 135}, minutes(programme('10:00 — старт 10 км', '12:15 — финиш закрывается')))

    def test_checkpoint_slot_limit_and_pace_are_not_a_time_limit(self):
        for extra in ('11:00 — закрытие трассы на отметке 5 км', '11:00 — закрытие дистанции на 5-м км',
                      'Лимит участников 300 человек.', 'Темп не медленнее 8:00 мин/км.',
                      '12:30 — закрытие регистрации', '13:00 — закрытие мероприятия'):
            self.assertEqual({1: 135, 2: 135}, minutes(programme(*COMMON, extra)), extra)
        self.assertEqual({}, minutes(programme('10:00 — общий старт', '11:00 — закрытие трассы на отметке 5 км')))

    def test_anything_ambiguous_gives_nothing(self):
        start, finish = '10:00 — общий старт', '12:15 — закрытие финиша'
        cases = {
            'нет закрытия': [start, '12:15 — награждение'],
            'два закрытия': [start, finish, '13:00 — закрытие трассы'],
            'закрытие без длины': [start, '12:15 — закрытие дистанции'],
            'диапазон': [start, '12:00 - 12:15 — закрытие финиша'],
            'примерно': [start, 'примерно 12:15 — закрытие финиша'],
            'предварительно': ['Предварительная программа', start, finish],
            'старт неизвестной дистанции': [start, '10:30 — старт полумарафона', finish],
            'старт без дистанции': ['10:00 — старт', finish],
            'чужая длина': [start, '12:15 — закрытие дистанции 21 км'],
            'волны': [start, 'Старт волнами.', finish],
            'свой лимит': [start, finish, 'Лимит времени — 2 часа.'],
            'проект программы': ['ПРОЕКТ ПРОГРАММЫ', start, finish],
            'второй старт с возрастом': [start, '10:30 — старт 5 км (с 12 лет)', '10:30 — старт 10 км (с 16 лет)', finish],
            'прошлый сезон': ['1 мая 2026 года', start, finish],
            'другой день': [start, '2 мая 2027', finish],
            'закрытие раньше старта': ['10:00 — общий старт', '9:00 — закрытие финиша'],
        }
        for name, rows in cases.items():
            self.assertEqual({}, minutes(programme(*rows)), name)

    def test_age_note_of_an_unlisted_length_changes_nothing(self):
        rows = ['10:00 — общий старт', '10:05 — старт забега на 3 км (с 12 лет)', '12:15 — закрытие финиша']
        self.assertEqual({1: 135, 2: 135}, minutes(programme(*rows)))

    def test_two_day_programme_needs_day_headers(self):
        event = dict(race(), dates=['2027-05-01', '2027-05-02'])
        rows = ['10:00 — общий старт', '12:00 — закрытие финиша']
        self.assertEqual({}, read(programme(*rows).encode(), event))
        headed = programme('1 мая 2027', *rows, '2 мая 2027', 'награждение')
        self.assertEqual({1: 120, 2: 120}, {s: v[0] for s, v in read(headed.encode(), event).items()})


class WholeRoad(unittest.TestCase):
    def setUp(self):
        self.base = race()
        self.base.pop('regulation_url')
        self.baselines = {NAME: self.base}
        self.registry = dict(source_roles={}, service_times={}, regulations={})

    def observe(self, html=None, baseline=None):
        source = next(s for s in configured_sources(self.baselines) if s.key == f'russiarunning-commerce-{RID}')
        body = json.dumps(payload(html or programme(*COMMON))).encode()
        prices = json.dumps([dict(EventId=EVENT, RacePrices=[])]).encode()

        def answer(request, *args):
            return prices if 'getPersonalPrices' in request.url else body

        with tempfile.TemporaryDirectory() as folder, patch('pilot.check_sources.fetch', side_effect=answer):
            result = check_source(source, baseline or self.base, Path(folder))
        result['checked_at'] = f'{DAY}T12:00:00+03:00'
        return result

    def report(self, *results):
        return dict(sources=list(results), input='live', day=DAY, status='complete')

    def limits(self, result):
        return {f['slot_id']: f['observed'] for f in result['fields'] if f['field'] == 'time_limit_min'}

    def document(self, value):
        url = DOCUMENT['url']
        return dict(source=f'regulation-{RID}', race=NAME, url=url, checked_at=f'{DAY}T12:00:00+03:00',
                    fields=[dict(field='time_limit_min', observed=value, baseline=None, decision='candidate',
                                 subject='5 км', evidence='положение', slot_id=1, slot_km=5)])

    def test_applied_without_questions_and_confirmed_before_merge(self):
        result = self.observe()
        self.assertEqual({1: 135, 2: 135}, self.limits(result))
        changes, _ = p.normalize(self.report(result), self.baselines, self.registry)
        limits = [c for c in p.classify(changes, day=DAY, auto_apply='on')['automatic'] if c['field'] == 'time_limit_min']
        self.assertEqual([(1, 135), (2, 135)], sorted((c['slot_id'], c['new']) for c in limits))

        state, _ = update_queue(self.report(result), self.baselines, {}, {})
        self.assertFalse([k for k in state['entries'] if 'time_limit_min' in k])

        details = {NAME: dict(slots=self.base['slots'])}
        patched = json.loads(patch_data(limits, details, RACES, dict(races={}))['work/race_details.json'])
        before = catalogue(RACES, details)
        changed = changed_fields(before, catalogue(RACES, patched))
        self.assertEqual({'time_limit_min'}, {c['field'] for c in changed})
        failures, evidence = validate(self.report(result), changed, self.baselines)
        self.assertEqual([], failures)
        self.assertEqual(2, len(evidence))

    def test_regulation_disagreement_blocks_and_asks(self):
        report = self.report(self.observe(), self.document(180))
        changes, _ = p.normalize(report, self.baselines, self.registry)
        result = p.classify(changes, day=DAY, auto_apply='on')
        self.assertNotIn((1, 'time_limit_min'), [(c['slot_id'], c['field']) for c in result['automatic']])
        asked = next(c for c in result['executor'] if c['field'] == 'time_limit_min' and c['slot_id'] == 1)
        self.assertIn('расходится с положением', asked['reason'])
        with patch.dict(SOURCE_REGISTRY['regulations'], {str(RID): DOCUMENT}):
            state, _ = update_queue(report, self.baselines, {}, {})
        entry = state['entries'][f'{RID}:time_limit_min:course-1']
        self.assertEqual('pending', entry['status'])
        self.assertEqual({135, 180}, {o['value'] for o in entry['observations']})

    def test_regulation_agreement_is_not_a_disagreement(self):
        changes, _ = p.normalize(self.report(self.observe(), self.document(135)), self.baselines, self.registry)
        result = p.classify(changes, day=DAY, auto_apply='on')
        self.assertIn((1, 135), [(c['slot_id'], c['new']) for c in result['automatic'] if c['field'] == 'time_limit_min'])

    def test_recorded_limit_that_matches_does_not_stop_the_others(self):
        filled = race(limit=135)
        filled.pop('regulation_url')
        self.assertEqual({2: 135}, self.limits(self.observe(baseline=filled)))

    def test_recorded_limit_that_disagrees_silences_the_whole_programme(self):
        filled = race(limit=180)
        filled.pop('regulation_url')
        result = self.observe(baseline=filled)
        self.assertEqual({}, self.limits(result))
        state, _ = update_queue(self.report(result), {NAME: filled}, {}, {})
        self.assertFalse([k for k in state['entries'] if 'time_limit_min' in k])

    def test_reviewed_regulation_that_disagrees_keeps_only_the_disputed_distance(self):
        fact = dict(field='time_limit_min', value=180, slot_id=1)
        with patch.dict(SOURCE_REGISTRY['regulations'], {str(RID): dict(DOCUMENT, facts=[fact])}):
            self.assertEqual({1: 135}, self.limits(self.observe()))
        with patch.dict(SOURCE_REGISTRY['regulations'], {str(RID): dict(DOCUMENT, facts=[dict(fact, value=135)])}):
            self.assertEqual({1: 135, 2: 135}, self.limits(self.observe()))

    def test_disagreeing_start_is_left_alone(self):
        later = race()
        later.pop('regulation_url')
        later['slots'][0]['time'] = '10:30'
        self.assertEqual({2: 135}, self.limits(self.observe(baseline=later)))


if __name__ == '__main__':
    unittest.main()
