"""Execute the workflow's real reporting scripts with an offline GitHub API."""

import json
from pathlib import Path
import subprocess
import textwrap
from unittest import TestCase
from unittest.mock import patch


WORKFLOW = Path(__file__).parents[2] / '.github/workflows/validate-catalog-pr.yml'
SHA = 'a' * 40
CONTEXTS = ['Current catalogue prices', 'Current registration status', 'Current schedule and course facts']


def script(source, marker):
    return textwrap.dedent(source.split(marker, 1)[1].split('\n          PY', 1)[0])


class PullRequestStatusReporting(TestCase):
    def setUp(self):
        self.source = WORKFLOW.read_text(encoding='utf-8')
        self.data_script = script(self.source, "cat > .pilot/report-pr-status.py <<'PY'\n")
        self.env = {'GITHUB_REPOSITORY': 'owner/repo', 'PR_SHA': SHA,
                    'PR_STATUS_PHASE': 'complete', 'RUN_URL': 'https://github.com/owner/repo/actions/runs/1'}

    def report(self, code=None, **env):
        with patch.dict('os.environ', dict(self.env, **env), clear=True), patch('subprocess.run') as run:
            exec(compile(code or self.data_script, str(WORKFLOW), 'exec'), {})
        calls = run.call_args_list
        for call in calls:
            self.assertEqual(call.args[0], ['gh', 'api', '--method', 'POST', f'repos/owner/repo/statuses/{SHA}', '--input', '-'])
            self.assertTrue(call.kwargs['check'])
        return [json.loads(call.kwargs['input']) for call in calls]

    def test_begin_marks_only_owned_data_contexts_pending(self):
        for build in ('no', 'yes'):
            result = self.report(PR_STATUS_PHASE='pending', CHECK_BUILD=build)
            self.assertEqual([r['context'] for r in result], CONTEXTS)
            self.assertTrue(all(r['state'] == 'pending' for r in result))
            self.assertTrue(all(r['target_url'] == self.env['RUN_URL'] for r in result))

    def test_independent_results_are_preserved(self):
        result = self.report(OUTCOME='success', REGISTRATION_OUTCOME='failure', COURSES_OUTCOME='success')
        self.assertEqual([r['context'] for r in result], CONTEXTS)
        self.assertEqual([r['state'] for r in result], ['success', 'failure', 'success'])

    def test_no_data_changes_publish_three_successes_with_an_explanation(self):
        result = self.report(PR_STATUS_PHASE='unchanged', DATA_CHANGED='false')
        self.assertEqual([r['context'] for r in result], CONTEXTS)
        self.assertTrue(all(r['state'] == 'success' for r in result))
        self.assertTrue(all(r['description'] == 'Данные календаря не менялись' for r in result))

    def test_missing_or_positive_data_comparison_cannot_skip_verification(self):
        for changed in ('', 'true'):
            with self.assertRaises(ValueError):
                self.report(PR_STATUS_PHASE='unchanged', DATA_CHANGED=changed)

    def test_missing_cancelled_or_skipped_verification_cannot_publish_success(self):
        for outcome in ('', 'cancelled', 'skipped', 'unknown'):
            result = self.report(OUTCOME=outcome, REGISTRATION_OUTCOME=outcome, COURSES_OUTCOME=outcome)
            self.assertTrue(all(r['state'] == 'failure' for r in result))

    def test_data_workflow_never_posts_a_build_result(self):
        self.assertNotIn('build-and-test', self.source)
        self.assertNotIn('dispatched-build', self.source)
        for phase in ('pending', 'complete', 'unchanged'):
            result = self.report(PR_STATUS_PHASE=phase, DATA_CHANGED='false', CHECK_BUILD='yes', BUILD_RESULT='success')
            self.assertEqual([r['context'] for r in result], CONTEXTS)

    def test_bad_head_repository_or_phase_is_rejected_before_api_call(self):
        for env in ({'PR_SHA': 'main'}, {'PR_SHA': SHA + ';anything'},
                    {'GITHUB_REPOSITORY': '../owner/repo'}, {'PR_STATUS_PHASE': 'unknown'}):
            with patch.dict('os.environ', dict(self.env, **env), clear=True), patch('subprocess.run') as run:
                with self.assertRaises(ValueError):
                    exec(compile(self.data_script, str(WORKFLOW), 'exec'), {})
                run.assert_not_called()

    def test_api_failure_is_not_ignored(self):
        with patch.dict('os.environ', self.env, clear=True), patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'gh')):
            with self.assertRaises(subprocess.CalledProcessError):
                exec(compile(self.data_script, str(WORKFLOW), 'exec'), {})

    def test_rerun_replaces_previous_success_with_pending_then_the_real_failure(self):
        statuses = {}
        def api(command, **kwargs):
            payload = json.loads(kwargs['input'])
            statuses[(command[4], payload['context'])] = payload['state']
        def execute(**env):
            with patch.dict('os.environ', dict(self.env, **env), clear=True), patch('subprocess.run', side_effect=api):
                exec(compile(self.data_script, str(WORKFLOW), 'exec'), {})
        execute(OUTCOME='success', REGISTRATION_OUTCOME='success', COURSES_OUTCOME='success')
        self.assertEqual(set(statuses.values()), {'success'})
        execute(PR_STATUS_PHASE='pending')
        self.assertEqual(set(statuses.values()), {'pending'})
        execute(OUTCOME='success', REGISTRATION_OUTCOME='failure', COURSES_OUTCOME='success')
        self.assertEqual(statuses[(f'repos/owner/repo/statuses/{SHA}', CONTEXTS[1])], 'failure')
        new_sha = 'b' * 40
        execute(PR_SHA=new_sha, PR_STATUS_PHASE='pending')
        self.assertEqual(statuses[(f'repos/owner/repo/statuses/{SHA}', CONTEXTS[1])], 'failure')
        self.assertTrue(all(statuses[(f'repos/owner/repo/statuses/{new_sha}', name)] == 'pending' for name in CONTEXTS))

    def test_head_code_has_read_only_permissions_and_no_manual_check_runs_remain(self):
        self.assertIn('  pull_request_target:', self.source)
        self.assertNotIn('  pull_request:', self.source)
        self.assertIn('ref: ${{ github.workflow_sha }}', self.source)
        self.assertNotIn('ref: ${{ steps.revision.outputs.sha }}', self.source)
        build = (WORKFLOW.parent / 'build-test-pr.yml').read_text(encoding='utf-8')
        self.assertIn('contents: read', build)
        self.assertNotIn('write', build)
        self.assertIn('statuses: write', self.source)
        self.assertNotIn('/check-runs', self.source)
        self.assertNotIn('checks: write', self.source)
