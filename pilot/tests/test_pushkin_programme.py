"""Расписание «Пушкин — Петербург» со страницы организатора вместо общего часа площадки."""
from unittest import TestCase

from pilot.autopilot import normalize
from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines, make_field, parse_html_programme
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные

CHECKED = '2026-12-12T12:00:00+03:00'
SERVICE = '2027-09-05 08:00'
STARTS = {1: '2027-09-05 13:00', 2: '2027-09-05 08:40', 3: '2027-09-05 09:00',
          4: '2027-09-05 09:00', 5: '2027-09-05 08:40'}
HTML = """<title>100-й ПЕТЕРБУРГСКИЙ МАРАФОН Пушкин - Петербург – Беговое сообщество PushkinRun</title>
<div class="t-rec">Старты состоятся в первой половине дня воскресенья 5 сентября 2027 года в Санкт-Петербурге.
<strong>Проект расписания (возможны изменения):</strong><br>08:30 - завершение работы камер хранения<br>
08:40 – старт дистанции 10 км (Парк Победы, все кластеры) и 42,2 км (только элитный кластер)<br>
09:00 – старт дистанции 30 и 42,2 км г. Пушкин (масс-старт)<br>09:08 - встреча лидеров 10 км (муж)<br>
12:45 - приветствие участников 5 км<br>13:00 - старт 5 км (Дворцовая площадь)<br>13:14 - встреча лидера 5 км</div>"""


class PushkinProgramme(TestCase):
    def setUp(self):
        self.b = load_baselines()
        self.name = next(n for n, r in self.b.items() if r['id'] == 56)
        self.race = self.b[self.name]
        for slot in self.race['slots']:
            slot['time'] = '08:00'
        self.sources = {s.key: s for s in configured_sources(self.b)}

    def parse(self, html=HTML):
        return parse_html_programme(html, self.race, event=SOURCE_REGISTRY['html_programmes']['56'])

    def starts(self, programme):
        platform = [dict(make_field('slot_start', SERVICE, None, 'площадка', code), slot_id=sid, slot_code=code,
                         slot_km=next(s['km'] for s in self.race['slots'] if s['id'] == sid))
                    for sid, code in enumerate(('5km', '10km', '30km', '42km', '42_elite'), 1)]
        # The platform answered later than the organizer's page and still must not win.
        rows = [dict(source=key, race=self.name, url=self.sources[key].url, checked_at=at, fields=fields)
                for key, at, fields in (('programme-56', CHECKED, programme),
                                        ('russiarunning-56', CHECKED.replace('12:00', '12:30'), platform)) if fields]
        changes = normalize(dict(day='2026-12-12', input='live', status='complete', sources=rows, document_facts=[]),
                            self.b, SOURCE_REGISTRY, include_confirmed=True)[0]
        return {c['slot_id']: c['new'] for c in changes if c['field'] == 'slot_start'}

    def test_each_permanent_distance_gets_its_own_published_start(self):
        self.assertEqual(self.starts(self.parse()), STARTS)

    def test_common_platform_hour_alone_changes_nothing(self):
        self.assertEqual(self.starts([]), {})

    def test_other_year_or_missing_schedule_is_rejected(self):
        for html in (HTML.replace('2027', '2026'), HTML.replace('Старты состоятся', 'Старты пройдут'), HTML + HTML):
            with self.subTest(html[:40]), self.assertRaises(ValueError):
                self.parse(html)

    def test_missing_line_leaves_only_that_distance_unconfirmed(self):
        starts = self.starts(self.parse(HTML.replace('старт 5 км', 'начало 5 км')))
        self.assertEqual(starts, {sid: value for sid, value in STARTS.items() if sid != 1})
