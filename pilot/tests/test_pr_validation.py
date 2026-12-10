import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

from pilot.pr_validation import DATA_PATHS, collect_with_retry, revision


class SourceRetryTests(TestCase):
    def test_mismatch_does_not_retry_or_relax_validation(self):
        report = {'sources': [{'fields': [{'observed': 999, 'decision': 'candidate'}]}]}
        collect, sleep = Mock(return_value=report), Mock()
        self.assertIs(collect_with_retry(collect, sleep=sleep), report)
        self.assertEqual(collect.call_count, 1)
        sleep.assert_not_called()

    def test_download_failure_recovers_once_after_three_minutes(self):
        error = {'sources': [{'url': 'https://organizer.example', 'error': 'timeout', 'error_phase': 'download'}]}
        good = {'sources': [{'fields': []}]}
        collect, sleep = Mock(side_effect=[error, good]), Mock()
        self.assertIs(collect_with_retry(collect, sleep=sleep), good)
        sleep.assert_called_once_with(180)
        self.assertEqual(collect.call_count, 2)

    def test_permanent_failure_names_source_and_rerun_button(self):
        error = {'sources': [{'race': 'Забег', 'url': 'https://organizer.example', 'error': 'timeout', 'error_phase': 'download'}]}
        collect, sleep = Mock(return_value=error), Mock()
        with self.assertRaisesRegex(ValueError, 'Забег — https://organizer.example.*Re-run failed jobs'):
            collect_with_retry(collect, sleep=sleep)
        self.assertEqual(collect.call_count, 2)

    def test_parse_error_is_not_a_download_retry(self):
        report = {'sources': [{'error': 'wrong season', 'error_phase': 'parse'}]}
        sleep = Mock()
        self.assertIs(collect_with_retry(lambda: report, sleep=sleep), report)
        sleep.assert_not_called()

    def test_auxiliary_document_download_does_not_block_primary_validation(self):
        report = {'pr_documents': [{'latest': {'pdf': {'url': 'https://organizer.example/a.pdf', 'validation': 'error', 'error': 'timeout'}}}]}
        collect, sleep = Mock(side_effect=[report, {}]), Mock()
        self.assertEqual(collect_with_retry(collect, sleep=sleep), report)
        sleep.assert_not_called()


class RevisionTests(TestCase):
    def compare(self, paths, *, event='pull_request_target'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = {'base': {'sha': 'a' * 40, 'ref': 'main', 'repo': {'full_name': 'owner/repo'}}, 'head': {'sha': 'b' * 40}}
            (root / 'event.json').write_text(json.dumps({'pull_request': payload}))
            env = dict(PR_NUMBER='123', GITHUB_EVENT_NAME=event, GITHUB_EVENT_PATH=str(root / 'event.json'),
                       GITHUB_REPOSITORY='owner/repo', GITHUB_OUTPUT=str(root / 'output'))
            def command(args):
                if args[0] == 'gh':
                    return json.dumps(payload).encode()
                if args[1] == 'merge-base':
                    return b'c' * 40
                self.assertEqual(args[:5], ['git', 'diff', '--name-only', '--no-renames', '-z'])
                self.assertEqual(args[-2:], ['c' * 40, 'b' * 40])
                return ('\0'.join(paths) + '\0').encode()
            with patch.dict(os.environ, env), patch('subprocess.check_output', side_effect=command), patch('subprocess.run') as run:
                revision()
            run.assert_called_once_with(['git', 'fetch', '--no-tags', 'origin', 'a' * 40, 'b' * 40], check=True)
            return (root / 'output').read_text()

    def test_each_calendar_path_triggers_strict_checks_even_among_many_files(self):
        for path in DATA_PATHS:
            self.assertIn('data_changed=true', self.compare([f'code/{i}.py' for i in range(4000)] + [path]))

    def test_workflow_or_code_changes_do_not_load_pr_code(self):
        result = self.compare(['.github/workflows/validate-catalog-pr.yml', 'pilot/validate_draft_prices.py', 'README.md'])
        self.assertIn('data_changed=false', result)
        self.assertIn('sha=' + 'b' * 40, result)

    def test_dispatch_uses_same_comparison(self):
        self.assertIn('data_changed=true', self.compare(['work/race_details.json'], event='workflow_dispatch'))

    def test_invalid_pr_rejected_before_running_commands(self):
        with patch.dict(os.environ, {'PR_NUMBER': '1;echo bad'}), patch('subprocess.run') as run:
            with self.assertRaises(ValueError):
                revision()
            run.assert_not_called()

    def test_failed_fetch_keeps_exact_head_for_failure_reporting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = {'base': {'sha': 'a' * 40, 'ref': 'main', 'repo': {'full_name': 'owner/repo'}}, 'head': {'sha': 'b' * 40}}
            (root / 'event.json').write_text(json.dumps({'pull_request': payload}))
            env = dict(PR_NUMBER='123', GITHUB_EVENT_NAME='pull_request_target', GITHUB_EVENT_PATH=str(root / 'event.json'),
                       GITHUB_REPOSITORY='owner/repo', GITHUB_OUTPUT=str(root / 'output'))
            with patch.dict(os.environ, env), patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'git')):
                with self.assertRaises(subprocess.CalledProcessError):
                    revision()
            self.assertEqual((root / 'output').read_text(), 'sha=' + 'b' * 40 + '\n')
