"""Protect the app identity, least privileges, and the no-merge agreement."""

import json
from pathlib import Path
import re
import os
import tempfile
import textwrap
from unittest import TestCase
from unittest.mock import patch

from pilot.bot_identity import configure


ROOT = Path(__file__).parents[2]


class BotIdentityTests(TestCase):
    def test_github_confirmed_bot_owns_commits_and_git_auth(self):
        user = {'id': 12345, 'login': 'catalog-bot[bot]', 'type': 'Bot'}
        with patch('subprocess.check_output', return_value=json.dumps(user).encode()) as api, patch('subprocess.run') as run:
            configure('catalog-bot')
        api.assert_called_once_with(['gh', 'api', 'users/catalog-bot[bot]'])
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
            with patch('subprocess.check_output', return_value=json.dumps(user).encode()), patch('subprocess.run') as run:
                with self.assertRaises(ValueError):
                    configure('catalog-bot')
                run.assert_not_called()

    def test_invalid_slug_rejected_before_api_or_git(self):
        with patch('subprocess.check_output') as api:
            with self.assertRaises(ValueError):
                configure('bot;echo bad')
            api.assert_not_called()


class BotWorkflowContractTests(TestCase):
    def setUp(self):
        self.sources = {p.name: p.read_text(encoding='utf-8') for p in (ROOT / '.github/workflows').glob('*.yml')}

    def test_no_workflow_merges_prs_or_enables_auto_merge(self):
        pattern = r'\bgh\s+pr\s+merge\b|mergePullRequest|github\.rest\.pulls\.merge|/pulls/[^\s]+/merge|--auto\b|enablePullRequestAutoMerge'
        for name, source in self.sources.items():
            self.assertIsNone(re.search(pattern, source), name)

    def test_pr_writers_use_app_and_never_dispatch_or_create_drafts(self):
        for name in ('review-decisions.yml', 'source-pilot.yml'):
            source = self.sources[name]
            self.assertIn('actions/create-github-app-token@v3', source)
            self.assertIn('app-id: ${{ secrets.ZABEGI_APP_ID }}', source)
            self.assertIn('private-key: ${{ secrets.ZABEGI_APP_PRIVATE_KEY }}', source)
            self.assertNotIn('actions: write', source)
            self.assertNotIn('gh workflow run', source)
            self.assertNotIn('--draft', source)
            self.assertNotIn('skip-token-revoke: true', source)
            self.assertNotIn('contents: write', source.replace('permission-contents: write', ''))
            for checkout in source.split('uses: actions/checkout@v7')[1:]:
                settings = checkout.split('      - ', 1)[0]
                self.assertIn('ref: main', settings)
                self.assertIn('persist-credentials: false', settings)

    def test_app_scope_is_explicit_and_limited_to_current_repository(self):
        for name in ('review-decisions.yml', 'source-pilot.yml'):
            source = self.sources[name]
            for block in source.split('uses: actions/create-github-app-token@v3')[1:]:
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

    def test_issue_write_is_isolated_to_source_unavailability_job(self):
        source = self.sources['source-pilot.yml']
        self.assertNotIn('issues: write', source.split('jobs:', 1)[0])
        self.assertEqual(source.count('issues: write'), 1)
        notifier = source.split('  unavailable:', 1)[1].split('  review_state:', 1)[0]
        self.assertIn('issues: write', notifier)
        self.assertIn('GH_TOKEN: ${{ github.token }}', notifier)
        for source in self.sources.values():
            self.assertNotIn('permission-issues: write', source)


class AppDiagnosticTests(TestCase):
    def execute(self, mode):
        source = (ROOT / '.github/workflows/source-diagnostics.yml').read_text(encoding='utf-8')
        script = textwrap.dedent(source.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
        calls = []
        def api(command, *, input):
            path = command[2]
            payload = json.loads(input) if input else None
            calls.append((path, payload))
            if path == 'users/catalog-bot[bot]':
                result = {'login': 'catalog-bot[bot]', 'type': 'Bot'}
            elif path == 'installation/repositories':
                result = {'repositories': [{'full_name': 'owner/repo'}]}
            elif path.endswith('/git/ref/heads/main'):
                result = {'object': {'sha': 'a' * 40}}
            elif path.endswith('/contents/work/race_details.json?ref=' + 'a' * 40):
                import base64
                text = '{"SNOWY LYNX 2027": {"slots": [{"price": 800}]}}'
                result = {'sha': 'b' * 40, 'content': base64.b64encode(text.encode()).decode()}
            elif path.endswith('/pulls'):
                result = {'html_url': 'https://github.com/owner/repo/pull/1', 'created_at': '2026-12-08T12:00:00Z'}
            else:
                result = {}
            return json.dumps(result).encode()
        with tempfile.TemporaryDirectory() as directory:
            env = dict(GITHUB_REPOSITORY='owner/repo', TEST=mode, APP_SLUG='catalog-bot',
                       GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', GITHUB_STEP_SUMMARY=str(Path(directory) / 'summary'))
            with patch.dict(os.environ, env), patch('subprocess.check_output', side_effect=api):
                exec(compile(script, 'app-diagnostic', 'exec'), {})
        return calls

    def test_rotation_check_has_no_repository_writes(self):
        self.assertTrue(all(payload is None for _, payload in self.execute('access')))

    def test_test_pr_is_ready_targets_main_and_only_writes_a_test_branch(self):
        calls = self.execute('code-pr')
        ref = next(payload['ref'] for path, payload in calls if path.endswith('/git/refs'))
        self.assertEqual(ref, 'refs/heads/test/catalog-app-code-pr-123-1')
        pr = next(payload for path, payload in calls if path.endswith('/pulls'))
        self.assertFalse(pr['draft'])
        self.assertEqual(pr['base'], 'main')
        self.assertEqual(pr['head'], 'test/catalog-app-code-pr-123-1')
        writes = [payload for path, payload in calls if '/contents/' in path and payload]
        self.assertEqual([p['branch'] for p in writes], [pr['head']])

    def test_negative_test_changes_only_price_on_the_test_branch(self):
        import base64
        calls = self.execute('wrong-price-pr')
        writes = [(path, payload) for path, payload in calls if '/contents/' in path and payload]
        self.assertEqual(len(writes), 1)
        path, payload = writes[0]
        self.assertTrue(path.endswith('/contents/work/race_details.json'))
        self.assertEqual(payload['branch'], 'test/catalog-app-wrong-price-pr-123-1')
        data = json.loads(base64.b64decode(payload['content']))
        self.assertEqual(data['SNOWY LYNX 2027']['slots'][0]['price'], 1)
