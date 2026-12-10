import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from security.scan_apps_script import findings


class SarifGate(TestCase):
    def test_error_notification_cannot_pass_as_zero_findings(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'result.sarif'
            path.write_text(json.dumps({'runs': [{'results': [], 'invocations': [
                {'toolExecutionNotifications': [{'level': 'error'}]}]}]}))
            with self.assertRaises(RuntimeError):
                findings(path)

    def test_note_level_alert_is_still_a_finding(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'result.sarif'
            alert = {'ruleId': 'test/rule', 'level': 'note'}
            path.write_text(json.dumps({'runs': [{'results': [alert, {'kind': 'pass'}]}]}))
            self.assertEqual(findings(path), [alert])
