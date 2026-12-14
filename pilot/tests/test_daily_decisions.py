"""Offline daily digest, current source revisions, exact consent and scoped writes."""
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pilot import daily_digest as daily, owner_decisions as owner, review_transport as transport
from pilot.auto_apply import digest
from pilot.scope_policy import legacy_scope

DAY = '2026-12-08'
BASE, HEAD = 'a'*40, 'b'*40
ROOT = Path(__file__).parents[2]


def row(key='1:price_rub:10', *, checked_day=DAY, **update):
    proof = dict(source='myrace-1', url='https://example.org/registration', value=1200, rank=3,
                 decision='candidate', checked_at=checked_day+'T09:00:00+03:00',
                 slot_id=4 if key == 'second' else 3, slot_km=20 if key == 'second' else 10)
    item = dict(id=key, race_id=1, race='Проверочный забег', start='2027-05-01', subject='10 км',
                category='change', status='pending', field='price_rub', current=1000, proposed=1200,
                revision=key+'-revision', observations=[proof], proposal_evidence=proof)
    item.update(update)
    return item


def queue(*rows):
    return dict(version=1, entries={r['id']: r for r in rows})


def posted(snapshot, **update):
    result = dict(body=snapshot['body'], user={'login': 'github-actions[bot]', 'type': 'Bot'},
                  created_at='2026-12-08T05:00:00Z', html_url='https://github.com/owner/repo/issues/41#issuecomment-1')
    result.update(update)
    return result


def inputs():
    details = {'Проверочный забег': dict(state='planned', regUrl='https://example.org/register',
               slots=[dict(id=3, km=10, price=1000), dict(id=4, km=20, price=1000)])}
    races = '1|05-01||MOS|||||Проверочный забег|Москва||10||https://example.org\n'
    files = {owner.FILES[0]: '{}\n', owner.FILES[1]: json.dumps(details, ensure_ascii=False, indent=2)+'\n',
             owner.FILES[2]: races,owner.FILES[3]: json.dumps(dict(version=1,races={'1':[3,4]}))+'\n'}
    baselines = {'Проверочный забег': dict(id=1, dates=['2027-05-01']*2, slots=details['Проверочный забег']['slots'])}
    return files, baselines


def prepare_digest(q, before, day, **options):
    files, baselines = inputs()
    return daily.prepare(q, before, day, files=files, baselines=baselines, **options)


def comment(**update):
    result = dict(id=100, body='принять 1', html_url='https://github.com/owner/repo/issues/41#issuecomment-100',
                  created_at='2026-12-08T09:00:00Z', author_association='OWNER',
                  user={'login': 'owner'}, issue_url='https://api.github.com/repos/owner/repo/issues/41')
    result.update(update)
    return result


def plan_for(selected=None, action='принять'):
    files, baselines = inputs()
    key, plan, output = owner.make_plan(selected or [row()], action, files, baselines, comment(body=f'{action} 1'), BASE, 'policy')
    return key, plan, output


class DigestTests(unittest.TestCase):
    def test_no_news_means_no_comment_even_with_documents_and_a_schedule_stamp(self):
        document = row('doc', field='regulation_changes', proposed={'needs_review': []})
        state, snapshot = prepare_digest(queue(document), None, DAY, last_scheduled='2026-12-08T01:17:00Z')
        self.assertEqual(snapshot['body'], '')
        self.assertEqual(snapshot['items'], {})

    def test_actionable_comment_is_human_readable_and_has_recommendation_sources_and_health(self):
        q = queue(row())
        _, s = prepare_digest(q, None, DAY, failures=['https://unavailable.example'], last_scheduled='2026-12-08T01:17:00Z')
        for text in ['| **1** |', 'Проверочный забег', '| 1000 | 1200 |', 'https://example.org/registration',
                     'рекомендация |', 'принять',
                     'Принять', 'Отклонить', 'Рекомендация — подсказка']:
            self.assertIn(text, s['body'])
        self.assertNotIn('1:price_rub:10', s['body'])
        self.assertNotIn('myrace-1', s['body'])
        self.assertEqual(s['items']['1']['revision'], q['entries'][row()['id']]['revision'])

    def test_numbers_never_move_to_a_different_question_or_revision_tomorrow(self):
        state, first = prepare_digest(queue(row()), None, DAY)
        for changed in [row('2:price_rub:10'), row(revision='new-revision')]:
            changed['observations'][0]['checked_at'] = '2026-12-09T09:00:00+03:00'
            next_state, second = prepare_digest(queue(changed), state, '2026-12-09')
            self.assertNotIn('1', second['items'])
            self.assertEqual(list(second['items']), ['2'])
            bot = posted(second, created_at='2026-12-09T05:00:00Z')
            with self.assertRaisesRegex(ValueError, 'вчерашний'):
                daily.resolve_numbers(queue(changed), 'принять 1', next_state, [bot], '2026-12-09T06:00:00Z')

    def test_unchanged_question_keeps_its_number_across_days(self):
        state, _ = prepare_digest(queue(row()), None, DAY)
        _, tomorrow = prepare_digest(queue(row(checked_day='2026-12-09')), state, '2026-12-09')
        self.assertEqual(list(tomorrow['items']), ['1'])

    def test_same_day_snapshot_is_immutable_and_rerun_cannot_renumber_it(self):
        state, first = prepare_digest(queue(row()), None, DAY)
        _, again = prepare_digest(queue(row('different')), state, DAY)
        self.assertEqual(first, again)

    def test_visible_numbers_are_literal_so_markdown_cannot_renumber_a_gap(self):
        q=queue(row(),row('second'))
        state,_=prepare_digest(q,None,DAY)
        _,next_day=prepare_digest(queue(row('second',checked_day='2026-12-09')),state,'2026-12-09')
        self.assertIn('| **2** |',next_day['body'])
        self.assertNotRegex(next_day['body'],r'(?m)^2\. ')

    def test_table_escapes_cells_and_describes_a_concrete_action(self):
        r = row(subject='Забег | <img>\n@owner')
        _, s = prepare_digest(queue(r), None, DAY)
        line = next(line for line in s['body'].splitlines() if line.startswith('| **1** |'))
        self.assertEqual(line.count('|'), 8)
        self.assertIn('| 1000 | 1200 |', line)
        self.assertIn('Изменить взнос', line)
        self.assertIn('&#124;', line)
        self.assertNotIn('<img>', line)
        self.assertNotIn('@owner', line)

    def test_inventory_findings_and_unverified_times_remain_with_executor_without_numbers(self):
        inventory = row('inventory', field='lineup', current=None, proposed='Не найдено 0.8 км')
        time = row('time', field='slot_start', current='2027-05-01 10:00', proposed='2027-05-01 11:00')
        time['observations'][0].update(value=time['proposed'], rank=1)
        q = queue(row(), inventory, time)
        before = deepcopy(q)
        state, s = prepare_digest(q, None, DAY)
        self.assertEqual(q, before)
        self.assertEqual(list(s['items']), ['1'])
        self.assertEqual(set(s['executor_items']), {'inventory', 'time'})
        self.assertEqual(state['next_number'], 2)
        self.assertNotIn('Не найдено 0.8 км', s['body'])

    def test_only_unfinished_cases_do_not_send_a_request_or_allocate_numbers(self):
        r = row(field='course_changes', current={}, proposed={'added': [{'name': '0.8 км'}]})
        state, s = prepare_digest(queue(r), None, DAY)
        self.assertFalse(s['body'])
        self.assertEqual(state['numbers'], {})
        self.assertIn(r['id'], s['executor_items'])

    def test_conflicting_review_or_suspicious_evidence_cannot_be_asked_as_a_ready_patch(self):
        for kind in ('conflict', 'review', 'suspicious', 'no-url'):
            r = row()
            if kind == 'conflict':
                r['observations'].append(dict(r['observations'][0], value=1300))
            elif kind == 'review':
                r['observations'][0]['decision'] = 'review'
            elif kind == 'suspicious':
                r['observations'][0]['suspicious'] = True
            else:
                r['observations'][0]['url'] = 'javascript:bad'
            _, s = prepare_digest(queue(r), None, DAY)
            self.assertFalse(s['body'], kind)
            self.assertIn(r['id'], s['executor_items'])

    def test_exact_patch_is_preflighted_against_current_data_and_other_selected_changes(self):
        missing_slot = row('missing')
        missing_slot['observations'][0]['slot_id'] = 999
        _, s = prepare_digest(queue(missing_slot), None, DAY)
        self.assertFalse(s['body'])
        duplicate = row('duplicate')
        _, s = prepare_digest(queue(row(), duplicate), None, DAY)
        self.assertEqual(len(s['items']), 1)
        self.assertEqual(len(s['executor_items']), 1)
        _, s = daily.prepare(queue(row()), None, DAY)
        self.assertFalse(s['body'])

    def test_no_owner_request_for_a_change_already_assigned_to_automatic_pipeline(self):
        automatic = dict(race_id=1, field='price_rub', slot_id=3, new=1200)
        _, s = prepare_digest(queue(row(), row('second')), None, DAY, automatic=[automatic])
        self.assertEqual([i['id'] for i in s['items'].values()], ['second'])
        self.assertEqual(s['executor_items'], {})

    def test_owner_is_not_asked_again_while_the_exact_decision_pr_is_open(self):
        _, s = prepare_digest(queue(row()), None, DAY, in_progress=[row()])
        self.assertFalse(s['body'])
        _, s = prepare_digest(queue(row()), None, DAY, in_progress=[row(revision='older')])
        self.assertTrue(s['body'])

    def test_date_change_is_shown_only_when_the_actual_patch_can_preserve_course_dates(self):
        r = row(field='date_range', current=['2027-05-01']*2, proposed=['2027-05-02']*2)
        r['observations'][0]['value'] = r['proposed']
        _, s = prepare_digest(queue(r), None, DAY)
        self.assertIn('Изменить даты забега', s['body'])
        files, baselines = inputs()
        details = json.loads(files[owner.FILES[1]])
        details[r['race']]['slots'][0]['date'] = '2027-05-01'
        files[owner.FILES[1]] = json.dumps(details)
        _, s = daily.prepare(queue(r), None, DAY, files=files, baselines=baselines)
        self.assertFalse(s['body'])

    def test_accepting_a_shown_row_changes_exactly_the_displayed_value(self):
        r = row()
        _, s = prepare_digest(queue(r), None, DAY,
                              owner_changes=[dict(race_id=1, field='price_rub', slot_id=3, new=1200,
                                                  reason='Рост цены требует согласия владельца')])
        self.assertIn('Рост цены требует согласия владельца', s['body'])
        output, changes = owner.build_patch([r], 'принять', *inputs(), comment()['html_url'])
        self.assertEqual(changes[0]['old'], 1000)
        self.assertEqual(changes[0]['new'], 1200)
        self.assertEqual(json.loads(output[owner.FILES[1]])[r['race']]['slots'][0]['price'], 1200)

    def test_prepare_command_saves_executor_queue_without_changing_the_input_queue(self):
        r = row('inventory', field='lineup', current=None, proposed='Не найдено 0.8 км')
        r['observations'][0]['value'] = r['proposed']
        q = queue(row(), r)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'report.json').write_text(json.dumps(dict(day=DAY, sources=[])), encoding='utf-8')
            source = json.dumps(q, ensure_ascii=False)
            (folder/'review-state.json').write_text(source, encoding='utf-8')
            with patch.object(owner, 'base_data', return_value=inputs()), \
                    patch.object(daily, 'recent_changes', return_value=([], [])), \
                    patch.object(daily, 'last_scheduled_run', return_value=None), \
                    patch('sys.argv', ['daily_digest', 'prepare', '--repo', 'owner/repo', '--out-dir', tmp]):
                daily.main()
            saved = json.loads((folder/'daily-digests.json').read_text(encoding='utf-8'))['days'][DAY]
            self.assertEqual([i['id'] for i in saved['items'].values()], [row()['id']])
            self.assertIn(r['id'], saved['executor_items'])
            self.assertIn('0.8 км', (folder/'executor-review.md').read_text(encoding='utf-8'))
            self.assertNotIn('0.8 км', (folder/'daily-digest.md').read_text(encoding='utf-8'))
            self.assertEqual((folder/'review-state.json').read_text(encoding='utf-8'), source)

    def test_numbers_require_the_actual_unchanged_bot_post_before_owner_reply(self):
        q = queue(row())
        state, s = prepare_digest(q, None, DAY)
        for post in [posted(s, user={'login': 'owner', 'type': 'User'}), posted(s, body=s['body']+'edited'),
                     posted(s, created_at='2026-12-08T12:00:00Z')]:
            with self.assertRaises(ValueError):
                daily.resolve_numbers(q, 'принять 1', state, [post], '2026-12-08T09:00:00Z')
        with self.assertRaises(ValueError):
            daily.resolve_numbers(q, 'принять 1', state, [], '2026-12-08T09:00:00Z')

    def test_multi_select_deduplicates_and_never_applies_an_unknown_number_partly(self):
        q = queue(row(), row('second', subject='20 км'))
        state, s = prepare_digest(q, None, DAY)
        action, rows = daily.resolve_numbers(q, 'принять 1, 2, 1', state, [posted(s)], '2026-12-08T09:00:00Z')
        self.assertEqual(action, 'принять')
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            daily.resolve_numbers(q, 'принять 1, 99', state, [posted(s)], '2026-12-08T09:00:00Z')

    def test_changed_or_closed_question_cannot_use_an_old_posted_number(self):
        state, s = prepare_digest(queue(row()), None, DAY)
        for changed in [row(revision='changed'), row(status='resolved')]:
            with self.assertRaisesRegex(ValueError, 'обновился'):
                daily.resolve_numbers(queue(changed), 'отклонить 1', state, [posted(s)], '2026-12-08T09:00:00Z')

    def test_full_id_commands_continue_without_daily_numbers(self):
        action, rows = owner.select(queue(row()), 'принять 1:price_rub:10', {}, [], '2026-12-08T09:00:00Z')
        self.assertEqual((action, len(rows)), ('принять', 1))

    def test_old_full_id_comment_is_not_reinterpreted_against_a_later_queue_revision(self):
        with self.assertRaisesRegex(ValueError, 'обновилась'):
            owner.select(queue(row(last_seen='2026-12-08T10:00:00Z')), 'принять 1:price_rub:10', {}, [],
                         '2026-12-08T09:00:00Z')

    def test_source_faults_and_recovery_alone_do_not_ask_the_owner_to_respond(self):
        state, s = prepare_digest(queue(), None, DAY, failures=['https://error.example'])
        self.assertFalse(s['body'])
        state, s = prepare_digest(queue(), state, '2026-12-09', failures=['https://error.example'])
        self.assertFalse(s['body'])
        _, s = prepare_digest(queue(), state, '2026-12-10')
        self.assertFalse(s['body'])

    def test_stale_or_currently_failed_source_is_not_recommended_for_acceptance(self):
        for day,failures in [('2026-12-09',[]),(DAY,['https://example.org/registration'])]:
            _,s=prepare_digest(queue(row()),None,day,failures=failures)
            self.assertFalse(s['body'])
            self.assertIn(row()['id'], s['executor_items'])
            self.assertEqual(s['items'], {})

    def test_applied_changes_and_failed_pr_are_visible_without_questions(self):
        _, s = prepare_digest(queue(), None, DAY, applied=[dict(race='Старт', field='price_rub', old=1000,
                            new=1200, url='https://github.com/owner/repo/pull/1')],
                             attention=[{'url':'https://github.com/owner/repo/pull/2','failed_checks':['Current catalogue prices']}])
        self.assertIn('1000 ₽ → 1200 ₽', s['body'])
        self.assertIn('Требует внимания', s['body'])
        self.assertNotIn('Ответьте', s['body'])

    def test_untrusted_source_text_is_escaped_and_body_is_bounded(self):
        r = row(subject='<script>alert(1)</script>'+('x'*100000))
        _, s = prepare_digest(queue(r), None, DAY)
        self.assertNotIn('<script>', s['body'])
        self.assertNotIn('<img', s['body'])
        self.assertLess(len(s['body']), 60000)

    def test_corrupt_or_reused_numbers_fail_closed(self):
        for before in [{},dict(version=1, next_number=1, numbers={'a':1}, days={}),
                       dict(version=1, next_number=3, numbers={'a':1, 'b':1}, days={})]:
            with self.assertRaises(ValueError):
                prepare_digest(queue(row()), before, DAY)

    def test_owner_consent_is_owner_origin_regardless_of_who_merges(self):
        key,plan,_=plan_for()
        pr=dict(url='https://github.com/owner/repo/pull/10',state='MERGED',mergedAt='2026-12-08T09:00:00Z',
                author={'login':'app/catalog-bot','is_bot':True},statusCheckRollup=[])
        for merger in [{'login':'owner','is_bot':False},{'login':'catalog-bot[bot]','is_bot':True}]:
            state=dict(proposals={key:deepcopy(plan)})
            with patch.object(daily,'command',return_value=json.dumps([dict(pr,mergedBy=merger)])):
                applied,_=daily.recent_changes('owner/repo',{},state,datetime(2026,12,8,12,tzinfo=timezone.utc))
            self.assertEqual(len(applied),1)
            self.assertEqual(applied[0]['origin'],'owner')


class ExactDecisionTests(unittest.TestCase):
    def test_one_patch_contains_decision_and_data_together(self):
        _, plan, output = plan_for()
        files, baselines = inputs()
        decisions = json.loads(output[owner.FILES[0]])
        self.assertEqual(decisions[row()['id']]['outcome'], 'approve')
        self.assertEqual(decisions[row()['id']]['revision'], row()['revision'])
        self.assertEqual(json.loads(output[owner.FILES[1]])['Проверочный забег']['slots'][0]['price'], 1200)
        owner.verify_plan(plan, files, baselines, output)
        self.assertEqual(plan['comment_body'], 'принять 1')

    def test_same_comment_does_not_create_another_branch_after_an_unrelated_main_update(self):
        first,_,_=plan_for()
        files,baselines=inputs()
        second,_,_=owner.make_plan([row()],'принять',files,baselines,comment(),'c'*40,'policy')
        self.assertEqual(first,second)

    def test_rejection_records_only_the_decision_and_keeps_the_data(self):
        _, plan, output = plan_for(action='отклонить')
        self.assertEqual(json.loads(output[owner.FILES[0]])[row()['id']]['outcome'], 'dismiss')
        self.assertEqual(output[owner.FILES[1]], inputs()[0][owner.FILES[1]])
        self.assertEqual(plan['changes'], [])

    def test_explicit_owner_consent_can_accept_a_price_drop_free_or_large_increase(self):
        for price in [500, 0, 5000]:
            r = row(proposed=price)
            r['proposal_evidence']['value'] = price
            _, _, output = plan_for([r])
            self.assertEqual(json.loads(output[owner.FILES[1]])[r['race']]['slots'][0]['price'], price)

    def test_explicit_owner_date_change_is_not_mistaken_for_safe_automatic_policy(self):
        r = row(field='date_range', current=['2027-05-01']*2, proposed=['2027-05-02']*2)
        _, plan, output = plan_for([r])
        self.assertIn('1|05-02|', output[owner.FILES[2]])
        self.assertEqual(plan['changes'][0]['field'], 'date_range')

    def test_unsupported_changes_cannot_create_a_decision_only_approval(self):
        for field in ['new_start', 'course_binding', 'registration_signal']:
            with self.assertRaises(ValueError):
                plan_for([row(field=field)])

    def test_multi_selection_is_all_or_none(self):
        files, baselines = inputs()
        old = deepcopy(files)
        with self.assertRaises(ValueError):
            owner.build_patch([row(), row('other', field='unsupported')], 'принять', files, baselines, comment()['html_url'])
        self.assertEqual(files, old)

    def test_any_extra_data_or_decision_is_rejected_before_merge(self):
        _, plan, output = plan_for()
        for path in owner.FILES:
            tampered = dict(output)
            tampered[path] += 'unapproved'
            with self.assertRaises(ValueError):
                owner.verify_plan(plan, *inputs(), tampered)

    def test_approval_cannot_be_substituted_for_rejection_in_the_recorded_consent(self):
        key,plan,_=plan_for(action='отклонить')
        # Construct an actual rejection comment and branch key first.
        plan['comment_body']='отклонить 1'
        key=digest([plan['comment_id'],plan['comment_body'],[(r['id'],r['revision']) for r in plan['selected']]])
        plan['branch']=f"pilot/owner-{plan['comment_id']}-{key}"
        owner.verify_consent_shape(key,plan)
        plan['action']='принять'
        with self.assertRaises(ValueError):
            owner.verify_consent_shape(key,plan)

    def test_current_price_change_or_removed_course_blocks_old_consent(self):
        _, plan, output = plan_for()
        for slots in [[dict(id=3, km=10, price=900)], []]:
            files, baselines = inputs()
            detail = json.loads(files[owner.FILES[1]])
            detail['Проверочный забег']['slots'] = slots
            files[owner.FILES[1]] = json.dumps(detail)
            with self.assertRaises(ValueError):
                owner.build_patch(plan['selected'], plan['action'], files, baselines, plan['comment_url'])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_real_saved_price_response_is_accepted_only_at_its_exact_revision(self):
        fixture = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/owner-decision-responses.json.gz').read_bytes()))
        selected = list(fixture['queue']['entries'].values())
        self.assertEqual(len(selected), 2)
        fresh = owner.confirm_revision(selected, fixture['queue'], fixture['report'], fixture['baselines'])
        self.assertEqual([r['proposed'] for r in fresh], [1750, 1750])
        for source in fixture['report']['sources']:
            for field in source.get('fields', []):
                if field['field'] in ('price_rub', 'tariff_rub') and field.get('slot_km') in (1,2):
                    field['observed'] = 1850
        with self.assertRaisesRegex(ValueError, 'обновился'):
            owner.confirm_revision(selected, fixture['queue'], fixture['report'], fixture['baselines'])

    def test_unavailable_selected_source_does_not_reuse_an_old_queue_observation(self):
        fixture = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/owner-decision-responses.json.gz').read_bytes()))
        for source in fixture['report']['sources']:
            source.update(error='network unavailable', fields=[])
        with self.assertRaises(ValueError):
            owner.confirm_revision(list(fixture['queue']['entries'].values()), fixture['queue'], fixture['report'], fixture['baselines'])

    def test_old_inventory_question_is_not_reused_after_identity_schema_migration(self):
        from pilot.course_inventory import update_inventory
        fixture=json.loads(gzip.decompress((Path(__file__).parent/'fixtures/owner-decision-responses.json.gz').read_bytes()))
        report=fixture['inventory_report']
        update_inventory(report,fixture['baselines'],fixture['inventory'],{})
        q=fixture['inventory_queue']
        with self.assertRaisesRegex(ValueError,'обновился'):
            owner.confirm_revision(list(q['entries'].values()),q,report,fixture['baselines'])

    def test_new_main_refreshes_the_same_pr_and_triggers_normal_checks_without_force(self):
        key,plan,_=plan_for()
        pr=dict(headRefOid=HEAD,url='https://github.com/owner/repo/pull/10')
        writes=[]
        def write(method,path,value):
            writes.append((method,path,value))
            return {'sha':'d'*40}
        with patch.object(owner,'api',return_value={'tree':{'sha':'tree'}}),patch.object(owner,'write',side_effect=write), \
             patch.object(owner,'save_owner_plan') as save:
            owner.refresh_base('owner/repo',key,plan,pr,'c'*40,*inputs())
        self.assertEqual(save.call_args.args[1],key)
        self.assertEqual(save.call_args.args[2]['branch'],plan['branch'])
        self.assertEqual(writes[1][2]['parents'],[HEAD,'c'*40])
        self.assertFalse(writes[-1][2]['force'])
        self.assertTrue(writes[-1][1].endswith(plan['branch']))


class TransportTests(unittest.TestCase):
    def test_repeated_daily_or_feedback_post_is_not_sent_twice(self):
        marker = '<!-- catalog-owner-reply:100 -->'
        existing = posted({'body':marker+'\n\nDone'})
        with patch.object(transport, 'comments', return_value=[existing]), patch.object(transport, 'write') as write:
            transport.post_once('owner/repo', marker, 'Done')
        write.assert_not_called()
        with patch.object(transport, 'comments', return_value=[]), patch.object(transport, 'write', return_value={'html_url':'url'}) as write:
            self.assertEqual(transport.post_once('owner/repo', marker, 'Done'), 'url')
        self.assertEqual(write.call_args.args[:2], ('POST', 'repos/owner/repo/issues/41/comments'))

    def test_untrusted_marker_cannot_suppress_a_real_notification(self):
        marker = '<!-- catalog-owner-reply:100 -->'
        fake = posted({'body':marker}, user={'login':'owner','type':'User'})
        with patch.object(transport, 'comments', return_value=[fake]), patch.object(transport, 'write', return_value={'html_url':'url'}) as write:
            transport.post_once('owner/repo', marker, 'Done')
        write.assert_called_once()

    def test_only_unchanged_actual_owner_comment_in_issue_41_is_consent(self):
        good = comment()
        issue = {'state':'open','body':'<!-- catalog-review -->'}
        with patch.object(transport, 'api', side_effect=[good,issue]):
            self.assertEqual(transport.owner_comment('owner/repo',100,'принять 1')['id'],100)
        for change in [dict(user={'login':'other'}), dict(author_association='COLLABORATOR'),
                       dict(body='принять 2'), dict(issue_url='https://api.github.com/repos/owner/repo/issues/42')]:
            with patch.object(transport,'api',return_value=dict(good,**change)):
                with self.assertRaises(ValueError):
                    transport.owner_comment('owner/repo',100,'принять 1')

    def test_queue_write_preserves_other_records_and_never_forces_or_touches_main(self):
        key, plan, _ = plan_for()
        old = {'version':1,'proposals':{'old':{'preserved':True}},'latest':{}}
        writes=[]
        def write(method,path,value):
            writes.append((method,path,value))
            return {'sha':'c'*40}
        with patch.object(transport,'api',side_effect=[{'object':{'sha':BASE}},{'tree':{'sha':'tree'}}]), \
             patch.object(transport,'command'), patch.object(transport,'read_git_json',return_value=old), \
             patch.object(transport,'write',side_effect=write):
            transport.save_owner_plan('owner/repo',key,plan)
        saved = json.loads(writes[0][2]['tree'][0]['content'])
        self.assertIn('old',saved['proposals'])
        self.assertEqual(saved['latest'][row()['id']],100)
        self.assertEqual(writes[-1][2]['force'],False)
        self.assertTrue(writes[-1][1].endswith('heads/pilot/review-state'))
        self.assertNotIn('heads/main',str(writes))

    def test_older_comment_cannot_replace_a_newer_explicit_decision(self):
        key,plan,_=plan_for()
        old={'version':1,'proposals':{},'latest':{row()['id']:101}}
        with patch.object(transport,'api',return_value={'object':{'sha':BASE}}), patch.object(transport,'command'), \
             patch.object(transport,'read_git_json',return_value=old), patch.object(transport,'write') as write:
            with self.assertRaises(ValueError):
                transport.save_owner_plan('owner/repo',key,plan)
        write.assert_not_called()


class DecisionPublishTests(unittest.TestCase):
    def test_one_immutable_pr_contains_both_files_and_consent_is_saved_before_creation(self):
        key,plan,output=plan_for()
        calls=[]
        def command(*args):
            calls.append(args)
            return '[]' if args[:3]==('gh','pr','list') else 'https://github.com/owner/repo/pull/10'
        original=Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            folder=root/'.pilot/owner'
            folder.mkdir(parents=True)
            (root/'pilot').mkdir()
            (root/'work').mkdir()
            for path,text in output.items():
                (folder/Path(path).name).write_text(text,encoding='utf-8')
            (folder/'body.md').write_text(owner.render_body(plan),encoding='utf-8')
            try:
                os.chdir(root)
                with patch.object(owner,'owner_comment',return_value=comment()), \
                     patch.object(owner,'base_data',return_value=inputs()), \
                     patch.object(owner,'git',side_effect=lambda *a: BASE if a[0]=='rev-parse' else ''), \
                     patch.object(owner,'command',side_effect=command), \
                     patch.object(owner,'save_owner_plan',side_effect=lambda *a:calls.append(('saved',key))), \
                     patch('subprocess.run') as run:
                    url=owner.publish('owner/repo','catalog-bot',folder,plan,key,'on')
                self.assertTrue(url.endswith('/10'))
                create=next(c for c in calls if c[:3]==('gh','pr','create'))
                self.assertLess(calls.index(('saved',key)),calls.index(create))
                self.assertIn(plan['branch'],create)
                self.assertIn('--body-file',create)
                self.assertFalse(any(c[:3]==('gh','pr','merge') for c in calls))
                self.assertTrue(any(c.args[0][:2]==['git','push'] and c.args[0][-1].endswith(plan['branch'])
                                    for c in run.call_args_list))
                self.assertEqual(json.loads((root/owner.FILES[0]).read_text(encoding='utf-8'))[row()['id']]['outcome'],'approve')
                self.assertEqual(json.loads((root/owner.FILES[1]).read_text(encoding='utf-8'))[row()['race']]['slots'][0]['price'],1200)
            finally:
                os.chdir(original)


class DecisionFinishTests(unittest.TestCase):
    def setUp(self):
        self.key,self.plan,self.output=plan_for()
        self.pr=dict(number=10,url='https://github.com/owner/repo/pull/10',state='OPEN',isDraft=False,
            isCrossRepository=False,baseRefName='main',baseRefOid=BASE,headRefName=self.plan['branch'],
            headRefOid=HEAD,mergeStateStatus='CLEAN',autoMergeRequest=None,
            author={'login':'app/catalog-bot','is_bot':True},statusCheckRollup=[
                dict(__typename='StatusContext',context=n,state='SUCCESS') for n in [
                    'build-and-test','Current catalogue prices','Current registration status','Current schedule and course facts']])
        self.state=dict(version=1,proposals={self.key:self.plan},latest={row()['id']:100})
        self.calls=[]

    def run_finish(self,pr=None,later=None,enabled='on',head_files=None,newest=None):
        pr=pr or self.pr
        def command(*args):
            self.calls.append(args)
            return json.dumps([pr]) if args[:3]==('gh','pr','list') else ''
        def git(*args):
            if args[0]=='ls-remote':return BASE+'\trefs/heads/main'
            if args[0]=='merge-base':return BASE
            if args[0]=='diff':return '\n'.join(owner.FILES)
            if args[0]=='show':
                path=args[1].split(':',1)[1]
                return (head_files or self.output)[path].rstrip('\n')
            return ''
        def api(path):
            return {'object':{'sha':'c'*40}} if '/git/ref/' in path else {'allow_auto_merge':True}
        with patch.object(owner,'command',side_effect=command),patch.object(owner,'git',side_effect=git), \
             patch.object(owner,'api',side_effect=api),patch.object(owner,'base_data',return_value=inputs()), \
             patch.object(owner,'owner_comment',return_value=comment()) as consent, \
             patch.object(owner,'policy_signature',return_value='policy'), \
             patch.object(owner,'read_git_json',return_value=newest or self.state), \
             patch('pilot.auto_apply_live.view',side_effect=[pr,later or pr,dict(pr,state='MERGED')]):
            owner.finish('owner/repo','catalog-bot',self.state,enabled)
        return consent

    def merges(self):
        return [c for c in self.calls if c[:3]==('gh','pr','merge') and '--auto' in c]

    def test_exact_owner_consent_and_all_checks_allow_only_the_recorded_head(self):
        consent=self.run_finish()
        self.assertEqual(consent.call_count,2)
        self.assertEqual(len(self.merges()),1)
        self.assertIn('--match-head-commit',self.merges()[0])
        self.assertIn(HEAD,self.merges()[0])

    def test_switch_off_never_accesses_github_or_merges(self):
        self.run_finish(enabled='off')
        self.assertEqual(self.calls,[])

    def test_each_red_missing_cancelled_or_expected_result_prevents_merge(self):
        for index in range(4):
            for state in ['FAILURE','PENDING','CANCELLED','SKIPPED','UNKNOWN']:
                pr=deepcopy(self.pr)
                pr['statusCheckRollup'][index]['state']=state
                self.calls.clear()
                self.run_finish(pr)
                self.assertFalse(self.merges())
        self.run_finish(dict(self.pr,statusCheckRollup=[]))
        self.assertFalse(self.merges())

    def test_executor_pr_other_bot_fork_or_other_branch_cannot_use_owner_merge_path(self):
        for update in [dict(author={'login':'owner','is_bot':False}),dict(author={'login':'app/other','is_bot':True}),
                       dict(isCrossRepository=True),dict(headRefName='codex/autoapply-stage3'),dict(isDraft=True)]:
            self.calls.clear()
            self.run_finish(dict(self.pr,**update))
            self.assertFalse(self.merges())

    def test_green_statuses_still_require_clean_protected_branch(self):
        self.run_finish(dict(self.pr,mergeStateStatus='BLOCKED'))
        self.assertFalse(self.merges())

    def test_changed_head_and_more_recent_consent_are_not_merged(self):
        self.run_finish(later=dict(self.pr,headRefOid='d'*40))
        self.assertFalse(self.merges())
        self.run_finish(newest=dict(self.state,latest={row()['id']:101}))
        self.assertFalse(self.merges())

    def test_any_extra_payload_is_rejected_before_merge(self):
        bad=dict(self.output)
        bad[owner.FILES[0]]+='bad'
        with self.assertRaises(ValueError):
            self.run_finish(head_files=bad)
        self.assertFalse(self.merges())


class WorkflowTests(unittest.TestCase):
    def test_writer_permissions_are_isolated_and_never_granted_to_the_app(self):
        source=(ROOT/'.github/workflows/review-decisions.yml').read_text(encoding='utf-8')
        propose,reply=source.split('  reply:',1)
        self.assertNotIn('issues: write',propose)
        self.assertIn('permission-issues: read',propose)
        self.assertIn('GH_TOKEN: ${{ github.token }}',reply)
        self.assertNotIn('actions/create-github-app-token',reply)
        self.assertIn("&& 'source-pilot'",source)
        self.assertIn('queue: max',source)
        self.assertIn('ignored-review-',source)
        self.assertIn('cancel-in-progress: false',source.split('jobs:',1)[0])
        self.assertIn('github.event.issue.number == 41',source)

    def test_daily_post_waits_for_saved_mapping_and_only_morning_prepares_by_default(self):
        source=(ROOT/'.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        self.assertIn("github.event.schedule == '17 1 * * *'",source)
        self.assertIn('queue: max',source.split('jobs:',1)[0])
        self.assertIn('git add -- daily-digests.json',source)
        daily_job=source.split('  daily_digest:',1)[1].split('  reliability:',1)[0]
        self.assertIn("needs.review_state.outputs.saved == 'true'",daily_job)
        self.assertIn('GH_TOKEN: ${{ github.token }}',daily_job)
        self.assertNotIn('actions/create-github-app-token',daily_job)


if __name__=='__main__':
    unittest.main()
