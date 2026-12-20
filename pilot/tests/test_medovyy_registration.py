from pathlib import Path
import unittest

from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import configured_sources


class MedovyyRegistration(unittest.TestCase):
    def test_open_form_matches_event_and_preliminary_registration_deadline(self):
        baselines = load_baselines()
        baseline = baselines['Медовый забег']
        source = next(s for s in configured_sources(baselines) if s.key == 'official-97')
        page = (Path(__file__).parent / 'fixtures/commercial/medovyy-97.html').read_text(encoding='utf8')

        def registration(html, day):
            fields = source.parse(html, baseline, today=day)
            return next(f for f in fields if f['field'] == 'registration')

        status = registration(page, '2026-12-21')
        self.assertEqual(status['observed'], 'open')
        self.assertTrue(status['explicit'])
        for html, day in (
            (page, '2027-04-26'),
            (page.replace('value="39955"', 'value="11111"'), '2026-12-21'),
            (page.replace('id="submitButton"', 'id="submitButton" disabled'), '2026-12-21'),
            (page.replace(' 25 апреля 2027 года.', '.'), '2026-12-21'),
        ):
            with self.subTest(day=day, html=html):
                self.assertEqual(registration(html, day)['decision'], 'review')
