import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pilot.inspect_regulations import inspect


class InspectionChecks(unittest.TestCase):
    def page(self, title='Вядь трейл. Горячее сердце зимы', link='https://myrace.info/static/example.pdf'):
        return (f'<div class="event-header"><div class="heading-medium">{title}</div></div>'
                f'<a href="{link}">Регламент участия</a>').encode()

    def test_myrace_document_is_read_only_after_identity_check(self):
        with tempfile.TemporaryDirectory() as temp, patch('pilot.inspect_regulations.download',
                side_effect=[self.page(), b'%PDF-example']) as download, patch(
                'pilot.inspect_regulations.PdfReader', return_value=Mock(pages=[Mock(extract_text=lambda: 'Программа')])):
            result = inspect(142, Path(temp))
            self.assertEqual(result['status'], 'read')
            self.assertEqual(download.call_count, 2)
            self.assertEqual((Path(temp)/'142.txt').read_text(encoding='utf-8'), 'Программа')

    def test_wrong_event_or_untrusted_document_host_is_rejected_before_download(self):
        for page in [self.page(title='Другой старт'), self.page(link='https://example.org/document.pdf'),
                     self.page(link='https://user:password@myrace.info/static/example.pdf')]:
            with tempfile.TemporaryDirectory() as temp, patch('pilot.inspect_regulations.download', return_value=page) as download:
                self.assertEqual(inspect(142, Path(temp))['status'], 'error')
                self.assertEqual(download.call_count, 1)
