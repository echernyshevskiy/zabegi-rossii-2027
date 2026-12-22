"""Exercise real detached patches, the ledger and the only merge entry point offline."""
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pilot import auto_apply_live as live
from pilot.auto_apply import classify, digest, rollback_blocks, value_key
from pilot.auto_apply_replay import normalize

BASE, HEAD = 'a' * 40, 'b' * 40
DAY = '2026-12-08'
ROOT = Path(__file__).parents[2]


def saved():
    return json.loads((Path(__file__).parent / 'fixtures/auto-apply-policy.json').read_text(encoding='utf-8'))


def data():
    return {'Проверочный забег': {'state': 'planned', 'regUrl': 'https://myrace.info/events/1',
            'slots': [{'id': 3, 'km': 10, 'price': 1000}]}}, '# calendar\n'


def plan_for(change=None):
    change = deepcopy(change or saved()['price'])
    changes = classify([change], day=DAY, auto_apply='on')['automatic']
    details, races = data()
    files = live.patch_data(changes, details, races)
    plan = dict(base_sha=BASE, changes=changes, files={p: digest(t) for p, t in files.items()})
    return plan, files


def pr_for(plan):
    return dict(number=1, url='https://github.com/owner/repo/pull/1', state='OPEN', isDraft=False,
                author={'login': 'app/catalog-bot', 'is_bot': True}, headRefOid=HEAD, baseRefOid=BASE,
                baseRefName='main', isCrossRepository=False, mergeStateStatus='CLEAN',
                autoMergeRequest=None, headRefName='pilot/auto-' + live.plan_id(plan),
                statusCheckRollup=[dict(__typename='StatusContext', context=name, state='SUCCESS')
                                   for name in live.REQUIRED if name != 'build-and-test'] + [
                    dict(__typename='CheckRun', name='build-and-test', status='COMPLETED', conclusion='SUCCESS')])


class PatchTests(unittest.TestCase):
    def test_all_four_fields_write_only_their_values_and_keep_ids(self):
        original, races = data()
        for name in ['registration', 'price', 'start', 'limit']:
            change = saved()[name]
            if name == 'price':
                change = classify([change], day=DAY, auto_apply='on')['automatic'][0]
            files = live.patch_data([change], original, races)
            after = json.loads(files[live.FILES[0]])
            self.assertEqual(live.field_value(after, change), change['new'])
            self.assertEqual(after[change['race']]['slots'][0]['id'], 3)
            self.assertEqual(files[live.FILES[1]], races)
            self.assertEqual(original, data()[0])
        after = json.loads(live.patch_data([saved()['registration']], original, races)[live.FILES[0]])
        self.assertEqual(after['Проверочный забег']['registrationCheck']['on'], DAY)

    def test_price_deadline_moves_with_price_and_old_deadline_is_not_inherited(self):
        details, races = data()
        details['Проверочный забег']['slots'][0].update(priceUntil='2026-12-07', priceSource='https://old.example')
        c = classify([saved()['price']], day=DAY, auto_apply='on')['automatic'][0]
        after = json.loads(live.patch_data([c], details, races)[live.FILES[0]])
        slot = after[c['race']]['slots'][0]
        self.assertEqual((slot['price'], slot['priceUntil'], slot['priceSource']),
                         (1500, '2026-12-31', 'https://example.org/rules'))
        c.pop('price_until')
        slot = json.loads(live.patch_data([c], details, races)[live.FILES[0]])[c['race']]['slots'][0]
        self.assertNotIn('priceUntil', slot)
        self.assertNotIn('priceSource', slot)

    def test_patch_guard_rejects_any_extra_data_edit_and_wrong_old_value(self):
        plan, files = plan_for()
        details, races = data()
        live.verify_patch(plan, details, races, files, DAY)
        tampered = deepcopy(files)
        obj = json.loads(files[live.FILES[0]])
        obj['Проверочный забег']['name'] = 'unapproved'
        tampered[live.FILES[0]] = json.dumps(obj, ensure_ascii=False, indent=2)+'\n'
        with self.assertRaises(ValueError):
            live.verify_patch(plan, details, races, tampered, DAY)
        details['Проверочный забег']['slots'][0]['price'] = 900
        with self.assertRaises(ValueError):
            live.verify_patch(plan, details, races, files, DAY)

    def test_patch_guard_rejects_stale_evidence_and_nonempty_schedule(self):
        plan, files = plan_for()
        with self.assertRaises(ValueError):
            live.verify_patch(plan, *data(), files, '2026-12-09')
        c = saved()['start']
        c['old'] = '2027-05-01 09:00'
        plan['changes'] = [c]
        with self.assertRaises(ValueError):
            live.verify_patch(plan, *data(), files, DAY)

    def test_rechecking_same_patch_does_not_create_a_new_branch_each_run(self):
        plan, _ = plan_for()
        other = deepcopy(plan)
        other['changes'][0]['evidence'][0]['checked_at'] = '2026-12-08T12:00:00+03:00'
        self.assertEqual(live.plan_id(plan), live.plan_id(other))

    def test_filling_a_time_cannot_move_a_course_to_another_day(self):
        details, races = data()
        c = saved()['start']
        c['end'] = '2027-05-02'
        c['new'] = '2027-05-02 10:00'
        c['evidence'][0]['value'] = c['new']
        with self.assertRaisesRegex(ValueError, 'день дистанции'):
            live.patch_data([c], details, races)

    def test_human_readable_body_contains_each_field_source_and_deadline(self):
        plan, _ = plan_for()
        body = live.render_body(plan, 'https://github.com/owner/repo/actions/runs/1')
        for text in ['Взнос', '1000 → 1500', '2026-12-31', 'https://myrace.info/events/1', 'AUTO_APPLY=off']:
            self.assertIn(text, body)

    def test_body_fits_github_limit_and_summarizes_source_notes(self):
        plan, _ = plan_for()
        note = {f'n{i}': {'kind': 'review', 'url': 'https://example.org/' + 'x' * 200} for i in range(20)}
        base = dict(plan['changes'][0], field='source_notes', subject='event', old=note, new={})
        plan['changes'] = [dict(base, race=f'Старт {i}') for i in range(1500)]
        body = live.render_body(plan, 'https://github.com/owner/repo/actions/runs/1')
        self.assertLess(len(body), 65_536)
        self.assertIn('пометок: 20 → 0', body)
        self.assertIn('полный список в отчёте прогона', body)
        self.assertIn('AUTO_APPLY=off', body)

    def test_real_saved_responses_generate_only_times_that_do_not_change_dates(self):
        samples = json.loads(gzip.decompress((Path(__file__).parent / 'fixtures/auto-apply-responses.json.gz').read_bytes()))
        sample = samples[1]
        details = {name: {k: v for k, v in race.items() if k not in {'dates', 'id'}}
                   for name, race in sample['races'].items()}
        report = sample['report']
        state, preview, plan, files = live.prepare(report, sample['documents'], sample['races'], sample['registry'],
            details, '# calendar\n', live.load_state(), BASE, DAY, 'on', policy_version=1)
        self.assertEqual(len(plan['changes']), 4)
        self.assertEqual(sum('день дистанции' in c['reason'] for c in preview['owner']), 2)
        self.assertEqual({c['field'] for c in plan['changes']}, {'slot_start'})
        self.assertEqual(state['current'], live.plan_id(plan))
        live.verify_patch(plan, details, '# calendar\n', files, DAY)
        state, _, plan, files = live.prepare(report, sample['documents'], sample['races'], sample['registry'],
            details, '# calendar\n', state, BASE, DAY, 'off', policy_version=1)
        self.assertIsNone(plan)
        self.assertEqual(files, {})
        self.assertEqual(state['current'], '')

    def test_raw_price_and_tariff_responses_generate_one_price_pr(self):
        details, races = data()
        proof = saved()['price']
        field = dict(field='price_rub', subject='10 км', observed=1500, baseline=1000,
                     decision='candidate', evidence='1500 руб', slot_km=10,slot_id=3)
        report = dict(input='live', status='complete', sources=[
            dict(source='myrace-1', race=proof['race'], url='https://myrace.info/events/1',
                 checked_at=proof['evidence'][0]['checked_at'], fields=[field, dict(
                 field='course_inventory', observed=[dict(km=10, catalog_id=3)], decision='observed_only')]),
            dict(source='tariffs-1', race=proof['race'], url='https://example.org/rules',
                 checked_at=proof['evidence'][1]['checked_at'], fields=[dict(field,
                 slot_id=3, tariff_verified=True, valid_from=DAY, valid_through='2026-12-31')])])
        races_context = {proof['race']: dict(details[proof['race']], id=1, dates=['2027-05-01']*2)}
        state, preview, plan, files = live.prepare(report, {}, races_context, {}, details, races,
                                                 live.load_state(), BASE, DAY, 'on', policy_version=1)
        self.assertEqual(len(plan['changes']), 1)
        slot = json.loads(files[live.FILES[0]])[proof['race']]['slots'][0]
        self.assertEqual((slot['price'], slot['priceUntil']), (1500, '2026-12-31'))

    def test_too_many_saved_changes_create_no_automatic_patch(self):
        samples = json.loads(gzip.decompress((Path(__file__).parent / 'fixtures/auto-apply-responses.json.gz').read_bytes()))
        sample = samples[2]
        details = {name: {k: v for k, v in race.items() if k not in {'dates', 'id'}}
                   for name, race in sample['races'].items()}
        _, result, plan, files = live.prepare(sample['report'], sample['documents'], sample['races'],
            sample['registry'], details, '# calendar\n', live.load_state(), BASE, DAY, 'on', policy_version=1)
        self.assertTrue(result['alerts'])
        self.assertIsNone(plan)
        self.assertFalse(files)


class FinishTests(unittest.TestCase):
    def setUp(self):
        self.plan, self.files = plan_for()
        self.pr = pr_for(self.plan)
        self.state = live.load_state()
        self.key = live.plan_id(self.plan)
        self.state['proposals'][self.key] = self.plan
        self.state['current'] = self.key
        self.calls = []

    def finish(self, pr=None, enabled='on', later=None, allow=True, main=BASE, completed=None):
        pr = pr or self.pr
        def command(*args):
            self.calls.append(args)
            if args[:3] == ('gh', 'pr', 'list'):
                return json.dumps([pr])
            return ''
        def git(*args):
            return main + '\trefs/heads/main' if args[0] == 'ls-remote' else ''
        with patch.object(live, 'command', side_effect=command), patch.object(live, 'git', side_effect=git), \
             patch.object(live, 'api', return_value={'allow_auto_merge': allow}), \
             patch.object(live, 'read_plan_patch') as validate, \
             patch.object(live, 'view', side_effect=[pr, later or pr, completed or dict(pr, state='MERGED')]):
            live.finish('owner/repo', 'catalog-bot', self.state, enabled)
        return validate

    def merges(self):
        return [c for c in self.calls if c[:3] == ('gh', 'pr', 'merge') and '--auto' in c]

    def test_only_exact_bot_head_is_auto_merged_after_four_results(self):
        validated = self.finish()
        validated.assert_called_once_with(self.plan, HEAD)
        self.assertEqual(len(self.merges()), 1)
        self.assertIn('--match-head-commit', self.merges()[0])
        self.assertIn(HEAD, self.merges()[0])
        self.assertNotIn('--admin', self.merges()[0])

    def test_off_unknown_and_missing_switch_never_access_github(self):
        for enabled in ['off', '', None, 'ON']:
            self.calls.clear()
            self.finish(enabled=enabled)
            self.assertEqual(self.calls, [])

    def test_red_cancelled_skipped_expected_and_unknown_each_block_merge(self):
        for index in range(4):
            for status in ['FAILURE', 'CANCELLED', 'SKIPPED', 'PENDING', 'NEUTRAL', '']:
                pr = deepcopy(self.pr)
                row = pr['statusCheckRollup'][index]
                row['conclusion' if row['__typename'] == 'CheckRun' else 'state'] = status
                self.calls.clear()
                self.finish(pr)
                self.assertFalse(self.merges(), (index, status))
        pr = dict(self.pr, statusCheckRollup=[])
        self.finish(pr)
        self.assertFalse(self.merges())

    def stale_validation(self, *, job_done='2026-12-13T07:01:00Z', status_at='2026-12-13T07:25:00Z', extra=()):
        rows = [dict(row, createdAt=status_at) if row['__typename'] == 'StatusContext' else dict(row)
                for row in self.pr['statusCheckRollup']]
        rows.append(dict(__typename='CheckRun', name='prices', status='COMPLETED', conclusion='FAILURE',
                         startedAt='2026-12-13T06:57:00Z', completedAt=job_done))
        return dict(self.pr, mergeStateStatus='UNSTABLE', statusCheckRollup=rows + list(extra))

    def test_old_red_validation_job_superseded_by_fresh_green_statuses_is_merged(self):
        # Перепроверка идёт от main: зелёные статусы приходят в PR, а красная
        # отметка задания prices остаётся от первой попытки (PR №203, 13.12.2026).
        self.finish(self.stale_validation())
        self.assertEqual(len(self.merges()), 1)

    def test_unstable_is_not_merged_when_the_red_mark_is_newer_or_another_check_is_red(self):
        cases = [
            self.stale_validation(job_done='2026-12-13T07:30:00Z'),  # статусы старше красной попытки
            self.stale_validation(extra=[dict(__typename='CheckRun', name='CodeQL', status='COMPLETED',
                                              conclusion='FAILURE', completedAt='2026-12-13T07:00:00Z')]),
            dict(self.pr, mergeStateStatus='UNSTABLE'),  # нестабильно без объяснимой причины
        ]
        for pr in cases:
            self.calls.clear()
            self.finish(pr)
            self.assertFalse(self.merges())

    def test_green_api_results_are_not_enough_when_branch_protection_is_blocked(self):
        for state in ['BLOCKED', 'BEHIND', 'UNKNOWN', 'UNSTABLE', 'DIRTY']:
            self.calls.clear()
            self.finish(dict(self.pr, mergeStateStatus=state))
            self.assertFalse(self.merges())

    def test_own_pr_other_bot_fork_other_branch_and_draft_are_never_merged(self):
        for changes in [dict(author={'login': 'owner', 'is_bot': False}),
                        dict(author={'login': 'app/other-bot', 'is_bot': True}),
                        dict(headRefName='codex/autoapply-stage2'), dict(isCrossRepository=True),
                        dict(baseRefName='develop'), dict(isDraft=True)]:
            self.calls.clear()
            self.finish(dict(self.pr, **changes))
            self.assertFalse(self.merges())

    def test_modified_head_changed_main_and_disabled_repository_setting_do_not_merge(self):
        with self.assertRaises(ValueError):
            self.finish(later=dict(self.pr, headRefOid='c'*40))
        self.assertFalse(self.merges())
        self.finish(main='c'*40)
        self.assertFalse(self.merges())
        self.finish(allow=False)
        self.assertFalse(self.merges())

    def test_only_current_journal_proposal_is_eligible(self):
        self.state['current'] = ''
        self.finish()
        self.assertFalse(self.merges())

    def test_concurrent_block_after_green_does_not_leave_a_pending_auto_merge(self):
        self.finish(completed=dict(self.pr, autoMergeRequest={'enabledAt': 'now'}, mergeStateStatus='BLOCKED'))
        self.assertTrue(any('--disable-auto' in c for c in self.calls))


class CloseAppliedTests(unittest.TestCase):
    """Настоящая история git: решение зависит от содержимого, а не от номера PR."""
    DATA = 'work/race_details.json'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(folder.name)
        self.run_git('init', '-q', '-b', 'main')
        self.base = self.commit({'a': 4000, 'b': 5000})
        self.head = self.branch({'a': 4500, 'b': 5000})
        plan, _ = plan_for()
        self.pr = dict(pr_for(plan), headRefOid=self.head)

    def run_git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.org', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, prices, extra=None):
        for path, text in {self.DATA: json.dumps(prices, indent=2) + '\n', **(extra or {})}.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text, encoding='utf-8')
        self.run_git('add', '-A')
        self.run_git('commit', '-q', '--allow-empty', '-m', 'x')
        return self.run_git('rev-parse', 'HEAD')

    def branch(self, prices, extra=None):
        self.run_git('checkout', '-q', '--detach', self.base)
        head = self.commit(prices, extra)
        self.run_git('checkout', '-q', 'main')
        return head

    def closed(self, pr=None, later=None, enabled='on', state=None):
        pr, calls = pr or self.pr, []
        def command(*args):
            calls.append(args)
            return json.dumps([pr]) if args[:3] == ('gh', 'pr', 'list') else ''
        def git(*args):
            if args[0] == 'ls-remote':
                return self.run_git('rev-parse', 'main') + '\trefs/heads/main'
            return '' if args[0] == 'fetch' else self.run_git(*args)
        with patch.object(live, 'command', side_effect=command), patch.object(live, 'git', side_effect=git), \
             patch.object(live, 'view', return_value=later or pr):
            live.close_applied('owner/repo', 'catalog-bot', enabled, state)
        self.calls = calls
        return [c for c in calls if c[:3] == ('gh', 'pr', 'close')]

    def test_pr_is_closed_when_main_already_has_all_its_edits(self):
        # PR №357 и №361, 17.12.2026: те же цены влились другим PR от свежей main.
        self.commit({'a': 4500, 'b': 5000}, {'pilot/code.py': 'changed = True\n'})
        self.assertEqual(self.closed(), [('gh', 'pr', 'close', '1', '--repo', 'owner/repo')])

    def test_pr_stays_open_while_main_lacks_or_contradicts_any_edit(self):
        self.assertEqual(self.closed(), [])                      # ещё не влит
        self.commit({'a': 4700, 'b': 5000})
        self.assertEqual(self.closed(), [])                      # в main другая цена
        self.commit({'a': 4500, 'b': 5000})
        self.commit({'a': 4000, 'b': 5000})
        self.assertEqual(self.closed(), [])                      # правку откатили

    def test_partly_applied_pr_stays_open(self):
        head = self.branch({'a': 4500, 'b': 5500})
        self.commit({'a': 4500, 'b': 5000})
        self.assertEqual(self.closed(dict(self.pr, headRefOid=head)), [])

    def superseded(self, *, url='https://example.org/new', head_extra=None, current='', retired=False, price=4500):
        """Старый PR с новым стартом и ценой; в main то же пришло следующим прогоном."""
        def details(checked, price):
            route = {'route': {'url': 'https://example.org/new'}, 'checked_at': checked}
            return {'Старый': {'slots': [{'id': 1, 'price': price}]}, 'Новый': {'newRaceSource': route}}
        races = {'work/races.txt': '1|05-01\n'}
        self.base = self.commit({'Старый': {'slots': [{'id': 1, 'price': 4000}]}}, races)
        old = details('первый прогон', 4500)
        head = self.branch(old, {**races, **(head_extra or {})})
        plan = dict(base_sha=self.base, files={
            self.DATA: live.digest(json.dumps(old, indent=2) + '\n'), 'work/races.txt': live.digest(races['work/races.txt'])},
            changes=[dict(race='Старый', race_id=1, field='price_rub', slot_id=1, subject='slot:1', old=4000, new=4500),
                     dict(race='Новый', race_id=2, field='race_addition', slot_id=None, subject='event', old=None,
                          new=dict(row='2|', detail=old['Новый'], distance_ids=[]))])
        fresh = details('второй прогон', price)
        fresh['Новый']['newRaceSource']['route']['url'] = url
        fresh['Новый']['retiredRace'] = retired
        self.commit(fresh, races)
        key = live.plan_id(plan)
        pr = dict(self.pr, headRefOid=head, headRefName='pilot/auto-' + key)
        return self.closed(pr, state=dict(proposals={key: plan}, current=key if current == 'same' else current))

    def test_pr_replaced_by_the_next_run_is_closed_despite_another_check_time(self):
        # PR №496, 21.12.2026: те же города предложены заново, у карточек другое время проверки.
        self.assertEqual(len(self.superseded()), 1)

    def test_replaced_pr_stays_open_when_anything_differs(self):
        for case in (dict(url='https://example.org/other'), dict(retired=True), dict(price=4700),
                     dict(current='same'), dict(head_extra={'pilot/code.py': 'x = 1\n'})):
            with self.subTest(case):
                self.assertEqual(self.superseded(**case), [])

    def test_files_outside_the_calendar_and_empty_prs_stay_open(self):
        extra = {'pilot/code.py': 'changed = True\n'}
        head = self.branch({'a': 4500, 'b': 5000}, extra)
        self.commit({'a': 4500, 'b': 5000}, extra)
        self.assertEqual(self.closed(dict(self.pr, headRefOid=head)), [])
        self.assertEqual(self.closed(dict(self.pr, headRefOid=self.base)), [])

    def test_other_authors_branches_forks_and_changed_heads_stay_open(self):
        self.commit({'a': 4500, 'b': 5000})
        for changes in [dict(author={'login': 'owner', 'is_bot': False}),
                        dict(author={'login': 'app/other-bot', 'is_bot': True}),
                        dict(headRefName='pilot/owner-1-' + 'a' * 64), dict(isCrossRepository=True),
                        dict(baseRefName='develop'), dict(isDraft=True)]:
            self.assertEqual(self.closed(dict(self.pr, **changes)), [], changes)
        self.assertEqual(self.closed(later=dict(self.pr, headRefOid='c' * 40)), [])
        self.assertEqual(self.closed(later=dict(self.pr, state='MERGED')), [])

    def test_switch_off_never_accesses_github(self):
        self.commit({'a': 4500, 'b': 5000})
        for enabled in ['off', '', None, 'ON']:
            self.assertEqual(self.closed(enabled=enabled), [])
            self.assertEqual(self.calls, [])


class PublishTests(unittest.TestCase):
    def test_saved_price_and_status_proposals_create_only_bot_data_branches(self):
        for category in ['price', 'registration']:
            plan, files = plan_for(saved()[category])
            key = live.plan_id(plan)
            state = dict(live.load_state(), current=key)
            state['proposals'][key] = plan
            details, races = data()
            calls = []
            def command(*args):
                calls.append(args)
                return '[]' if args[:3] == ('gh', 'pr', 'list') else 'https://github.com/owner/repo/pull/1'
            def git(*args):
                if args[:2] == ('ls-remote', '--heads'):
                    return BASE + '\trefs/heads/main' if args[-1] == 'refs/heads/main' else ''
                if args[0] == 'rev-parse':
                    return BASE
                if args[0] == 'show':
                    return json.dumps(details) if args[-1].endswith('.json') else races.rstrip('\n')
                return ''
            original = Path.cwd()
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                folder = root / '.pilot/auto'
                folder.mkdir(parents=True)
                (root / 'work').mkdir()
                for path, text in files.items():
                    (folder / Path(path).name).write_text(text, encoding='utf-8')
                (folder / 'body.md').write_text('Saved body', encoding='utf-8')
                try:
                    os.chdir(root)
                    with patch.object(live, 'git', side_effect=git), patch.object(live, 'command', side_effect=command), \
                         patch.object(live.subprocess, 'run') as run, \
                         patch.object(live, 'datetime', wraps=datetime) as clock:
                        # Saved evidence is from DAY. Publishing intentionally
                        # rechecks the real Moscow day, so freeze only the test.
                        clock.now.return_value = datetime.fromisoformat(DAY+'T12:00:00+00:00')
                        live.publish('owner/repo', 'catalog-bot', folder, state, key, 'on')
                    for path, text in files.items():
                        self.assertEqual((root / path).read_text(encoding='utf-8'), text)
                    self.assertTrue(any(c.args[0][:2] == ['git', 'push'] for c in run.call_args_list))
                    create = next(c for c in calls if c[:3] == ('gh', 'pr', 'create'))
                    self.assertIn('pilot/auto-' + key, create)
                    self.assertIn('--body-file', create)
                    self.assertNotIn('--draft', create)
                    self.assertFalse(any(c[:3] == ('gh', 'pr', 'merge') for c in calls))
                finally:
                    os.chdir(original)

    def test_moscow_midnight_rejects_saved_price_and_status_before_any_external_write(self):
        for category in ['price','registration']:
            plan,files=plan_for(saved()[category]);key=live.plan_id(plan)
            state=dict(live.load_state(),current=key)
            state['proposals'][key]=plan
            details,races=data()
            def git(*args):
                if args[0]=='ls-remote':return BASE+'\trefs/heads/main'
                if args[0]=='show':return json.dumps(details) if args[-1].endswith('.json') else races.rstrip('\n')
                raise AssertionError('После устаревания не должны создаваться ветки')
            with self.subTest(category=category),tempfile.TemporaryDirectory() as directory:
                folder=Path(directory)
                for path,text in files.items():(folder/Path(path).name).write_text(text,encoding='utf-8')
                with patch.object(live,'git',side_effect=git),patch.object(live,'command') as command, \
                     patch.object(live.subprocess,'run') as run,patch.object(live.Path,'write_text') as write, \
                     patch.object(live,'datetime',wraps=datetime) as clock:
                    # Still December 8 in UTC, already December 9 in Moscow.
                    clock.now.return_value=datetime.fromisoformat(DAY+'T21:00:00+00:00')
                    with self.assertRaisesRegex(ValueError,'больше не отвечает'):
                        live.publish('owner/repo','catalog-bot',folder,state,key,'on')
                command.assert_not_called()
                run.assert_not_called()
                write.assert_not_called()

    def test_switch_off_does_not_create_branches_or_prs(self):
        with patch.object(live, 'command') as command, patch.object(live.subprocess, 'run') as run:
            live.publish('owner/repo', 'catalog-bot', Path('.'), live.load_state(), 'key', 'off')
        command.assert_not_called()
        run.assert_not_called()


class LedgerTests(unittest.TestCase):
    def test_real_git_history_detects_manual_rollback_even_if_reapplied_before_next_scan(self):
        # This uses local Git commits only, no GitHub and no network.
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            def git(*args):
                return subprocess.check_output(['git', '-C', str(repo), *args], text=True, encoding='utf-8').strip()
            git('init', '-q')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.org')
            path = repo / 'work/race_details.json'
            path.parent.mkdir()
            details, _ = data()
            change = saved()['price']
            def commit(value):
                details[change['race']]['slots'][0]['price'] = value
                path.write_text(json.dumps(details), encoding='utf-8')
                git('add', '.')
                git('commit', '-qm', str(value))
                return git('rev-parse', 'HEAD')
            applied = commit(1500)
            reverted = commit(1000)
            head = commit(1500)
            state = live.load_state()
            state['tracked'][json.dumps(live.identity(change))] = dict(change=change, since=applied)
            real_run = subprocess.run
            def run(args, **kwargs):
                if args[:2] == ['git', 'merge-base']:
                    args = ['git', '-C', str(repo), *args[1:]]
                return real_run(args, **kwargs)
            with patch.object(live, 'git', side_effect=git), patch.object(live.subprocess, 'run', side_effect=run):
                updated = live.reconcile(state, 'owner/repo', head)
            self.assertEqual(updated['history'][0]['commit'], reverted)
            self.assertIn(value_key(change), rollback_blocks(updated['history']))
            self.assertEqual(updated['tracked'], {})

    def test_merged_squash_is_recorded_before_rollback_inspection(self):
        plan, files = plan_for()
        key = live.plan_id(plan)
        state = live.load_state()
        state['proposals'][key] = plan
        pr = dict(merged_at='2026-12-08T10:00:00Z', merge_commit_sha=HEAD,
                  state='closed', html_url='https://github.com/owner/repo/pull/1')
        def git(*args):
            return files[live.FILES[0]] if args[0] == 'show' else ''
        with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git), \
             patch.object(live.subprocess, 'run'):
            state = live.reconcile(state, 'owner/repo', HEAD)
        self.assertEqual(state['proposals'][key]['outcome'], 'merged')
        self.assertEqual(len(state['tracked']), 1)

    @staticmethod
    def in_repo(directory):
        real_run = subprocess.run
        def run(args, **kwargs):
            if args[:2] == ['git', 'merge-base']:
                args = ['git', '-C', str(directory), *args[1:]]
            return real_run(args, **kwargs)
        return run

    def merged_after_head_repo(self, directory):
        """Настоящий git: head (17:13) и слияние PR (17:21) на следующем коммите."""
        repo = Path(directory)
        def git(*args, when=None):
            env = dict(os.environ, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when) if when else None
            return subprocess.check_output(['git', '-C', str(repo), *args], text=True, encoding='utf-8',
                                           env=env).strip()
        git('init', '-q')
        git('config', 'user.name', 'Fixture')
        git('config', 'user.email', 'fixture@example.org')
        details, _ = data()
        change = classify([deepcopy(saved()['price'])], day=DAY, auto_apply='on')['automatic'][0]
        def commit(value, when):
            details[change['race']]['slots'][0]['price'] = value
            (repo / 'work').mkdir(exist_ok=True)
            (repo / 'work/race_details.json').write_text(json.dumps(details), encoding='utf-8')
            (repo / 'work/races.txt').write_text('# calendar\n', encoding='utf-8')
            git('add', '.')
            git('commit', '-qm', str(value), when=when)
            return git('rev-parse', 'HEAD')
        head = commit(1000, '2026-12-22T17:13:00+00:00')
        merged = commit(change['new'], '2026-12-22T17:21:00+00:00')
        plan = dict(base_sha=head, changes=[change], files={})
        state = live.load_state()
        state['proposals']['key'] = plan
        pr = dict(merged_at='2026-12-22T17:21:00Z', merge_commit_sha=merged, state='closed',
                  html_url='https://github.com/owner/repo/pull/512')
        return git, state, plan, pr, head, merged, change

    def test_merge_after_head_is_left_for_the_next_run(self):
        for known in (True, False):
            with self.subTest(commit_is_in_local_copy=known), tempfile.TemporaryDirectory() as directory:
                git, state, plan, pr, head, merged, change = self.merged_after_head_repo(directory)
                if known:
                    git('update-ref', 'refs/heads/side', merged)
                    git('reset', '-q', '--hard', head)
                else:
                    pr['merge_commit_sha'] = 'c' * 40   # GitHub назвал коммит, которого здесь нет
                before = deepcopy(state)
                with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git):
                    state = live.reconcile(state, 'owner/repo', head)
                self.assertNotIn('outcome', state['proposals']['key'])   # не 'closed' и не 'merged'
                self.assertEqual(state['tracked'], {})        # чужой коммит в историю не попал
                self.assertEqual(state['history'], [])
                self.assertEqual(state['proposals'], before['proposals'])

    def test_next_run_settles_the_proposal_left_by_the_previous_one(self):
        with tempfile.TemporaryDirectory() as directory:
            git, state, plan, pr, head, merged, change = self.merged_after_head_repo(directory)
            with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git), \
                 patch.object(live.subprocess, 'run', side_effect=self.in_repo(directory)):
                state = live.reconcile(state, 'owner/repo', head)
                self.assertNotIn('outcome', state['proposals']['key'])
                state = live.reconcile(state, 'owner/repo', merged)   # следующий прогон: слияние уже в main
            self.assertEqual(state['proposals']['key']['outcome'], 'merged')
            self.assertEqual(state['proposals']['key']['merge_sha'], merged)
            self.assertEqual([t['since'] for t in state['tracked'].values()], [merged])

    def test_owner_rollback_after_a_late_merge_is_still_found(self):
        with tempfile.TemporaryDirectory() as directory:
            git, state, plan, pr, head, merged, change = self.merged_after_head_repo(directory)
            with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git), \
                 patch.object(live.subprocess, 'run', side_effect=self.in_repo(directory)):
                state = live.reconcile(state, 'owner/repo', head)
                details = json.loads((Path(directory) / 'work/race_details.json').read_text(encoding='utf-8'))
                details[change['race']]['slots'][0]['price'] = 1000
                (Path(directory) / 'work/race_details.json').write_text(json.dumps(details), encoding='utf-8')
                git('commit', '-qam', 'rollback', when='2026-12-22T18:00:00+00:00')
                reverted = git('rev-parse', 'HEAD')
                state = live.reconcile(state, 'owner/repo', reverted)
            self.assertEqual(state['proposals']['key']['outcome'], 'merged')
            self.assertEqual(state['history'][0]['kind'], 'rollback')

    def test_values_that_differ_from_a_merge_inside_head_still_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            git, state, plan, pr, head, merged, change = self.merged_after_head_repo(directory)
            plan['changes'][0] = dict(change, new=change['new'] + 1)
            with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git):
                with self.assertRaisesRegex(ValueError, 'не совпадает с записанным'):
                    live.reconcile(state, 'owner/repo', merged)

    def test_missing_commit_that_must_be_in_head_still_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            git, state, plan, pr, head, merged, change = self.merged_after_head_repo(directory)
            pr.update(merge_commit_sha='c' * 40, merged_at='2026-12-22T17:00:00Z')   # старше head
            with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git):
                with self.assertRaisesRegex(ValueError, 'не входит в её историю'):
                    live.reconcile(state, 'owner/repo', head)
            pr.update(merge_commit_sha=merged, merged_at='2026-12-22T17:00:00Z')    # есть, но не предок head
            git('reset', '-q', '--hard', head)
            with patch.object(live, 'api', return_value=[pr]), patch.object(live, 'git', side_effect=git):
                with self.assertRaisesRegex(ValueError, 'не входит в её историю'):
                    live.reconcile(state, 'owner/repo', head)

    def test_package_built_on_an_old_base_is_not_published_after_a_late_merge(self):
        plan, files = plan_for()
        key = live.plan_id(plan)
        state = live.load_state()
        state['proposals'][key] = plan
        state['current'] = key
        def git(*args):
            return 'c' * 40 + '\tHEAD' if args[0] == 'ls-remote' else ''   # main уже ушла вперёд
        with patch.object(live, 'git', side_effect=git), patch.object(live, 'command') as command, \
             patch.object(live.subprocess, 'run') as run:
            live.publish('owner/repo', 'catalog-bot', Path('.'), state, key, 'on')
        command.assert_not_called()
        run.assert_not_called()

    def test_source_change_releases_veto_but_stale_or_uncertain_evidence_does_not(self):
        change = saved()['price']
        state = live.load_state()
        state['history'] = [dict(change, kind='rollback')]
        updated = live.source_history(state, [change], DAY)
        self.assertIn(value_key(change), rollback_blocks(updated['history']))
        different = deepcopy(change)
        different['new'] = 1400
        for e in different['evidence']:
            e['value'] = 1400
        updated = live.source_history(state, [different], DAY)
        self.assertEqual(rollback_blocks(updated['history']), set())
        for e in different['evidence']:
            e['decision'] = 'review'
        updated = live.source_history(state, [different], DAY)
        self.assertIn(value_key(change), rollback_blocks(updated['history']))

    def test_unrecognised_journal_fails_closed(self):
        with self.assertRaises(ValueError):
            live.load_state({'version': 99})


class WorkflowTests(unittest.TestCase):
    def test_only_trusted_main_has_the_merge_token_and_no_pr_code_is_executed(self):
        source = (ROOT / '.github/workflows/auto-apply.yml').read_text(encoding='utf-8')
        self.assertIn('workflow_run:', source)
        self.assertIn('vars.AUTO_APPLY == \'on\'', source)
        self.assertIn('ref: main', source)
        self.assertIn('persist-credentials: false', source)
        self.assertNotIn('download-artifact', source)
        self.assertNotIn('issues: write', source)
        self.assertNotIn('write-all', source)
        self.assertIn('permission-contents: write', source)
        self.assertIn('permission-pull-requests: write', source)
        self.assertIn('pilot.auto_apply_live finish', source)
        self.assertLess(source.index('pilot.auto_apply_live finish'), source.index('pilot.auto_apply_live close-applied'))
        install=source.index('python -m pip install -r requirements-pilot.txt')
        self.assertLess(source.index('ref: main'),install)
        self.assertLess(install,source.index('id: app-token'))
        self.assertLess(install,source.index('pilot.owner_decisions finish'))

    def test_auto_publication_installs_dependencies_before_the_write_token(self):
        source = (ROOT / '.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        auto = source.split('  auto_draft:', 1)[1].split('  draft:', 1)[0]
        install = auto.index('python -m pip install -r requirements-pilot.txt')
        self.assertLess(auto.index('ref: main'), install)
        self.assertLess(auto.index('actions/setup-python@'), install)
        self.assertLess(install, auto.index('actions/create-github-app-token@'))
        self.assertLess(install, auto.index('pilot.auto_apply_live publish'))

    def test_auto_pr_waits_until_the_rollback_ledger_is_saved(self):
        source = (ROOT / '.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        auto = source.split('  auto_draft:', 1)[1].split('  draft:', 1)[0]
        self.assertIn('needs: [compare, review_state]', auto)
        self.assertIn("needs.review_state.outputs.saved == 'true'", auto)
        self.assertIn("vars.AUTO_APPLY == 'on'", auto)
        self.assertIn('!inputs.review_only', auto)
        self.assertIn('cp .pilot/auto-state.json .', source)
        self.assertIn('FETCH_HEAD:auto-state.json', source)


if __name__ == '__main__':
    unittest.main()
