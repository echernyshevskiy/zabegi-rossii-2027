import json
import tempfile
import unittest
from pathlib import Path

from work.team_config import load_team_config


class TeamConfigChecks(unittest.TestCase):
    def test_absent_and_empty_endpoint_disable_feature(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.json'
            self.assertIsNone(load_team_config(path))
            for value in [{}, {'endpoint': ''}, {'endpoint': None}]:
                path.write_text(json.dumps(value),encoding='utf-8')
                self.assertIsNone(load_team_config(path))

    def test_only_public_script_endpoint_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.json'
            for value in [{'endpoint':'https://example.com/'},{'endpoint':'https://script.google.com/macros/s/id/dev'},
                          {'endpoint':'https://script.google.com/macros/s/id/exec?key=secret'},
                          {'endpoint':'','key':'secret'},{'endpoint':False},[]]:
                path.write_text(json.dumps(value),encoding='utf-8')
                with self.assertRaises(ValueError):load_team_config(path)
            value={'endpoint':'https://script.google.com/macros/s/public-id/exec'}
            path.write_text(json.dumps(value),encoding='utf-8')
            self.assertEqual(load_team_config(path),value)

    def test_public_feedback_url_is_optional_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'config.json'
            endpoint='https://script.google.com/macros/s/public-id/exec'
            for feedback in ['javascript:alert(1)', 'http://example.com', 'https://user:pass@example.com',
                             'https://example.com/?key=secret', 'https://example.com/\npath', [], 42]:
                path.write_text(json.dumps({'endpoint':endpoint,'feedbackUrl':feedback}),encoding='utf-8')
                with self.assertRaises(ValueError):load_team_config(path)
            value={'endpoint':endpoint,'feedbackUrl':'https://example.com/form?type=feedback&lang=ru'}
            path.write_text(json.dumps(value),encoding='utf-8')
            self.assertEqual(load_team_config(path),value)


if __name__=='__main__':unittest.main()
