"""№66 Winter Altai: время 42 и 21 км со страницы «Расписание» организатора (решение владельца 24.12.2026)."""
from pathlib import Path
from unittest import TestCase

from pilot.autopilot import normalize
from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import SOURCE_REGISTRY, SourceError, configured_sources, parse_html_programme

DAY = '2026-12-24'
NAME = 'Winter Altai Ultra Trail'
PAGE = (Path(__file__).parent / 'fixtures/waut_times_2027.html').read_text(encoding='utf-8')
START = '10.00: Старт WAUT MARATHON, HALF-MARATHON'


class WautProgramme(TestCase):
    def setUp(self):
        self.race = load_baselines()[NAME]
        self.event = SOURCE_REGISTRY['html_programmes']['66']

    def read(self, page=PAGE):
        return parse_html_programme(page.encode(), self.race, event=self.event)

    def starts(self, page=PAGE):
        return {f['slot_id']: f['observed'] for f in self.read(page) if f['field'] == 'slot_start' and str(f.get('observed')).startswith('20')}

    def test_reads_only_marathon_and_half_and_keeps_the_event_dates(self):
        self.assertEqual(self.starts(), {1: '2027-02-27 10:00', 2: '2027-02-27 10:00'})
        dates = [f for f in self.read() if f['field'] == 'date_range']
        self.assertEqual([(f['observed'], f['decision']) for f in dates], [(self.race['dates'], 'unchanged')])

    def test_the_collector_accepts_the_values_from_the_organizer_page(self):
        source = configured_sources({NAME: self.race})
        source = next(s for s in source if s.key == 'programme-66')
        row = dict(source=source.key, race=NAME, url=source.url, checked_at=DAY + 'T12:00:00+03:00', fields=self.read())
        report = dict(day=DAY, input='live', status='complete', sources=[row], document_facts=[])
        changes = normalize(report, {NAME: self.race}, SOURCE_REGISTRY, include_confirmed=True)[0]
        self.assertEqual({c['slot_id']: c['new'] for c in changes if c['field'] == 'slot_start'},
                         {1: '2027-02-27 10:00', 2: '2027-02-27 10:00'})

    def test_other_day_other_year_or_missing_line_gives_no_time(self):
        for page in (PAGE.replace(START, '10.00: Старт WAUT MARATHON'),
                     PAGE.replace(START, START + '<br/>11.00: Старт WAUT MARATHON, HALF-MARATHON'),
                     PAGE.replace('27 февраля 2027', '28 февраля 2027'),
                     PAGE.replace('2027', '2026')):
            self.assertEqual(self.starts(page), {})
        with self.assertRaises(SourceError):
            self.read(PAGE.replace('Программа мероприятия', 'Другая страница'))
