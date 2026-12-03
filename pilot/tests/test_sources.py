import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from pilot.check_sources import SOURCES, SourceError, extract_date, fetch_remote, load_baselines, parse_grut_page, parse_myrace, run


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
        self.assertEqual(report['failed'], 3)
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
