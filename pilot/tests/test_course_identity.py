import unittest
from unittest.mock import Mock, patch

from pilot.check_sources import (
    HTTPSConnection, ReadTimeoutConnection, SOURCE_REGISTRY, load_baselines,
    parse_html_programme, russiarunning_slots, configured_sources, invalidate_superseded_documents, make_field,
)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные


class CourseIdentityChecks(unittest.TestCase):
    def test_new_document_url_invalidates_facts_from_the_old_available_pdf(self):
        baseline = load_baselines()
        sources = configured_sources(baseline)
        definition = next(source for source in sources if source.key == 'regulation-107')
        fields = [make_field('regulation_link', 'new-url', 'old-url', 'new file')]
        platform = {'source': 'russiarunning-107', 'race': definition.race, 'fields': fields}
        document = {'source': definition.key, 'fields': [make_field('slot_start', '08:00', '08:00', 'old PDF')],
                    'status': 'observed'}
        invalidate_superseded_documents([platform, document], baseline, sources)
        self.assertFalse(document['regulation_current'])
        self.assertEqual([f['field'] for f in document['fields']], ['regulation_revision'])
        self.assertEqual(document['status'], 'partial')
        failed = dict(document, status='error', error='timeout')
        invalidate_superseded_documents([platform, failed], baseline, sources)
        self.assertEqual(failed['status'], 'error')

    def test_connection_and_body_have_independent_timeouts(self):
        connection = ReadTimeoutConnection('example.org', timeout=15, read_timeout=90)
        connection.sock = Mock()
        with patch.object(HTTPSConnection, 'connect'):
            connection.connect()
        self.assertEqual(connection.timeout, 15)
        connection.sock.settimeout.assert_called_once_with(90)

    def test_reviewed_lengths_require_the_same_code_name_and_raw_length(self):
        dates = ['2027-01-08'] * 2
        row = dict(code='1', name='Крест', distance=17, disciplineCode='trail',
                   raceDate='2027-01-08T09:00:00')
        mapping = SOURCE_REGISTRY['platform_events']['4']['course_map']
        self.assertEqual(russiarunning_slots({'races': [row]}, dates, mapping)[0][2], 16.5)
        for changed in ({'name': 'Другой старт'}, {'distance': 18}):
            with self.assertRaises(ValueError):
                russiarunning_slots({'races': [dict(row, **changed)]}, dates, mapping)
        self.assertEqual(russiarunning_slots({'races': [row]}, dates)[0][2], 17)

    def test_primary_programme_keeps_dogtrail_and_two_child_waves_separate(self):
        baseline = load_baselines()['HARD TRAIL SNOW']
        event = SOURCE_REGISTRY['html_programmes']['5']
        html = ('<title>HARD TRAIL SNOW</title><div class="t-rec">Предварительное Расписание '
                'HARD TRAIL SNOW 17 января 2027 '
                '— 11:40 - Детский забег на 500м. '
                '— 12:00 - Старт Догтрейл 7км '
                '— 12:05 - Детский забег на 1км (группы 8 и 11). '
                '— 12:17 - Детский забег на 1км (группа 14). '
                '— 13:30 - Старт Т-7.</div>')
        fields = parse_html_programme(html, baseline, event=event)
        starts = {field['slot_code']: field for field in fields if field['field'] == 'slot_start'}
        self.assertEqual(starts['snow2027dog']['baseline'], '2027-01-17 12:00')
        self.assertEqual(starts['snow2027']['baseline'], '2027-01-17 13:30')
        self.assertIsNone(starts['snow2027_1']['observed'])
        waves = next(field['observed'] for field in fields if field['field'] == 'start_waves')
        self.assertEqual(waves, ['2027-01-17 12:05', '2027-01-17 12:17'])
        with self.assertRaises(ValueError):
            parse_html_programme(html.replace('2027', '2026'), baseline, event=event)
