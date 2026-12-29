"""Protect app identity and keep mutations behind trusted, narrow entry points."""

import json
from pathlib import Path
import re
import os
import subprocess
import tempfile
import textwrap
from unittest import TestCase
from unittest.mock import patch

from pilot.bot_identity import configure


ROOT = Path(__file__).parents[2]


class BotIdentityTests(TestCase):
    def test_github_confirmed_bot_owns_commits_and_git_auth(self):
        user = {'id': 12345, 'login': 'catalog-bot[bot]', 'type': 'Bot'}
        with patch('pilot.bot_identity.read', return_value=json.dumps(user)) as api, patch('subprocess.run') as run:
            configure('catalog-bot')
        api.assert_called_once_with('users/catalog-bot[bot]')
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            ['git', 'config', 'user.name', 'catalog-bot[bot]'],
            ['git', 'config', 'user.email', '12345+catalog-bot[bot]@users.noreply.github.com'],
            ['gh', 'auth', 'setup-git'],
        ])
        self.assertTrue(all(c.kwargs['check'] for c in run.call_args_list))

    def test_wrong_account_or_non_numeric_id_cannot_set_commit_identity(self):
        for user in ({'id': 12345, 'login': 'owner', 'type': 'User'},
                     {'id': '12345', 'login': 'catalog-bot[bot]', 'type': 'Bot'},
                     {'id': 12345, 'login': 'catalog-bot[bot]', 'type': 'User'}):
            with patch('pilot.bot_identity.read', return_value=json.dumps(user)), patch('subprocess.run') as run:
                with self.assertRaises(ValueError):
                    configure('catalog-bot')
                run.assert_not_called()

    def test_invalid_slug_rejected_before_api_or_git(self):
        with patch('pilot.bot_identity.read') as api:
            with self.assertRaises(ValueError):
                configure('bot;echo bad')
            api.assert_not_called()


class BotWorkflowContractTests(TestCase):
    def setUp(self):
        self.sources = {p.name: p.read_text(encoding='utf-8') for p in (ROOT / '.github/workflows').glob('*.yml')}

    def test_no_inline_workflow_bypasses_the_guarded_auto_apply_module(self):
        pattern = r'\bgh\s+pr\s+merge\b|mergePullRequest|github\.rest\.pulls\.merge|/pulls/[^\s]+/merge|--auto\b|enablePullRequestAutoMerge'
        for name, source in self.sources.items():
            self.assertIsNone(re.search(pattern, source), name)

    def test_pr_writers_use_app_and_never_dispatch_or_create_drafts(self):
        for name in ('review-decisions.yml', 'source-pilot.yml'):
            source = self.sources[name]
            self.assertRegex(source, r'uses:\s*actions/create-github-app-token@[a-f0-9]{40}\b')
            self.assertIn('app-id: ${{ secrets.ZABEGI_APP_ID }}', source)
            self.assertIn('private-key: ${{ secrets.ZABEGI_APP_PRIVATE_KEY }}', source)
            self.assertNotIn('actions: write', source)
            self.assertNotIn('gh workflow run', source)
            self.assertNotIn('--draft', source)
            self.assertNotIn('skip-token-revoke: true', source)
            self.assertNotIn('contents: write', source.replace('permission-contents: write', ''))
            checkouts = re.split(r'uses:\s*actions/checkout@[a-f0-9]{40}\b', source)[1:]
            self.assertTrue(checkouts, name)
            for checkout in checkouts:
                settings = checkout.split('      - ', 1)[0]
                self.assertIn('ref: main', settings)
                self.assertIn('persist-credentials: false', settings)

    def test_app_scope_is_explicit_and_limited_to_current_repository(self):
        for name in ('review-decisions.yml', 'source-pilot.yml'):
            source = self.sources[name]
            tokens = re.split(r'uses:\s*actions/create-github-app-token@[a-f0-9]{40}\b', source)[1:]
            self.assertTrue(tokens, name)
            for block in tokens:
                settings = block.split('      - ', 1)[0]
                # Without owner/repositories inputs the action targets only this repo.
                self.assertNotIn('owner:', settings)
                self.assertNotIn('permission-actions:', settings)
                self.assertNotIn('permission-statuses:', settings)
                self.assertNotIn('permission-workflows:', settings)
                self.assertIn('permission-contents: write', settings)
            queue = source.split('  review_state:', 1)
            if len(queue) == 2:
                queue = queue[1].split('  reliability:', 1)[0]
                self.assertNotIn('permission-pull-requests:', queue)
                self.assertIn('GH_TOKEN: ${{ steps.app-token.outputs.token }}', queue)

    def test_only_owner_comment_can_propose_decisions(self):
        source = self.sources['review-decisions.yml']
        self.assertIn('github.event.comment.user.login == github.repository_owner', source)
        self.assertIn("github.event.comment.author_association == 'OWNER'", source)
        self.assertIn('!github.event.issue.pull_request', source)
        self.assertIn('<!-- catalog-review -->', source)

    def test_migrating_old_drafts_starts_both_normal_checks(self):
        self.assertIn('gh pr ready "$prior"', self.sources['source-pilot.yml'])
        for name in ('build-test-pr.yml', 'validate-catalog-pr.yml'):
            self.assertIn('ready_for_review', self.sources[name])

    def test_decision_workflow_cannot_close_the_permanent_review_issue(self):
        source = self.sources['review-decisions.yml']
        self.assertNotIn('issues: write', source.split('  reply:', 1)[0])
        reply = source.split('  reply:', 1)[1]
        self.assertIn('issues: write', reply)
        self.assertIn('GH_TOKEN: ${{ github.token }}', reply)
        self.assertNotIn('actions/create-github-app-token', reply)
        self.assertNotRegex(source, r'(?i)\bgh\s+issue\s+close\b|closeIssue')
        self.assertNotRegex(source, r'(?i)\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\s*:?\s+(?:#|https://github\.com/|[\w.-]+/[\w.-]+#)')

    def test_actual_pr_guard_rejects_closing_links_and_api_failures(self):
        source = self.sources['review-decisions.yml']
        script = textwrap.dedent(source.split('PR_URL="$url" python - <<\'PY\'\n', 1)[1].split('\n          PY', 1)[0])
        url = 'https://github.com/owner/repo/pull/42'
        with patch.dict(os.environ, {'PR_URL': url}):
            with patch('subprocess.check_output', return_value=b'{"closingIssuesReferences":[]}') as api:
                exec(compile(script, 'permanent-issue-guard', 'exec'), {})
            api.assert_called_once_with(['gh', 'pr', 'view', url, '--json', 'closingIssuesReferences'])
            for response in ({'closingIssuesReferences': [{'number': 41}]}, {}):
                with patch('subprocess.check_output', return_value=json.dumps(response).encode()):
                    with self.assertRaises((ValueError, KeyError)):
                        exec(compile(script, 'permanent-issue-guard', 'exec'), {})
            with patch('subprocess.check_output', side_effect=subprocess.CalledProcessError(1, 'gh')):
                with self.assertRaises(subprocess.CalledProcessError):
                    exec(compile(script, 'permanent-issue-guard', 'exec'), {})

    def test_issue_write_is_isolated_to_source_notifications_and_daily_digest(self):
        source = self.sources['source-pilot.yml']
        self.assertNotIn('issues: write', source.split('jobs:', 1)[0])
        self.assertEqual(source.count('issues: write'), 3)
        # Мэрство: задачи-сигналы пишет токен запуска, а приложению права на задачи не даются.
        mayors = source.split('  mayors:', 1)[1].split('  draft:', 1)[0]
        self.assertIn('issues: write', mayors)
        self.assertIn('continue-on-error: true', mayors)
        sync = mayors.split('python -m pilot.mayors_sync', 1)[0].rsplit('- name:', 1)[1]
        self.assertIn('GH_TOKEN: ${{ github.token }}', sync)
        self.assertNotIn('ZABEGI_APP', mayors.split('python -m pilot.mayors_sync', 1)[0])
        notifier = source.split('  unavailable:', 1)[1].split('  review_state:', 1)[0]
        self.assertIn('issues: write', notifier)
        self.assertIn('GH_TOKEN: ${{ github.token }}', notifier)
        daily = source.split('  daily_digest:', 1)[1].split('  reliability:', 1)[0]
        self.assertIn('issues: write', daily)
        self.assertIn('GH_TOKEN: ${{ github.token }}', daily)
        self.assertNotIn('actions/create-github-app-token', daily)
        # The digest imports the queue and its HTML parser.
        self.assertLess(daily.index('pip install -r requirements-pilot.txt'), daily.index('pilot.daily_digest publish'))
        for source in self.sources.values():
            self.assertNotIn('permission-issues: write', source)


class AppDiagnosticTests(TestCase):
    def execute(self, mode='access', repositories=None):
        source = (ROOT / '.github/workflows/source-diagnostics.yml').read_text(encoding='utf-8')
        script = textwrap.dedent(source.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
        calls = []
        self.calls = calls
        def api(command):
            self.assertEqual(command[:4], ['gh', 'api', '--method', 'GET'])
            path = command[4]
            calls.append(path)
            if path == 'users/catalog-bot[bot]':
                result = {'login': 'catalog-bot[bot]', 'type': 'Bot'}
            elif path == 'installation/repositories':
                result = {'repositories': [{'full_name': name} for name in (
                    repositories if repositories is not None else ['owner/repo'])]}
            else:
                self.fail('Unexpected API endpoint: ' + path)
            return json.dumps(result).encode()
        with tempfile.TemporaryDirectory() as directory:
            env = dict(GITHUB_REPOSITORY='owner/repo', TEST=mode, APP_SLUG='catalog-bot',
                       GITHUB_STEP_SUMMARY=str(Path(directory) / 'summary'))
            with patch.dict(os.environ, env), patch('subprocess.check_output', side_effect=api):
                exec(compile(script, 'app-diagnostic', 'exec'), {})
        return calls

    def test_access_check_only_reads_identity_and_repository_scope(self):
        self.assertEqual(self.execute(), ['users/catalog-bot[bot]', 'installation/repositories'])

    def test_removed_or_unknown_modes_are_rejected_before_api_calls(self):
        for mode in ('code-pr', 'wrong-price-pr', 'unknown'):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.execute(mode)
            self.assertEqual(self.calls, [])

    def test_unexpected_repository_scope_is_rejected(self):
        for repositories in ([], ['other/repo'], ['owner/repo', 'other/repo']):
            with self.subTest(repositories=repositories), self.assertRaises(ValueError):
                self.execute(repositories=repositories)

    def test_diagnostic_token_has_no_write_permissions_and_cannot_load_pr_code(self):
        source = (ROOT / '.github/workflows/source-diagnostics.yml').read_text(encoding='utf-8')
        app = source.split('  check-app:', 1)[1]
        self.assertIn('permission-contents: read', app)
        self.assertNotRegex(app, r'(?m)^\s+[\w-]+:\s*write\s*$')
        self.assertNotIn('actions/checkout', app)
        self.assertNotIn('/pulls', app)
        self.assertNotIn('git/refs', app)
        self.assertIn('options: [none, access]', source)
