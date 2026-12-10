from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
import json,subprocess,unittest
from unittest.mock import patch
from pilot import daily_digest as daily

def change(**overrides):
    return dict(race='Старт',field='price_rub',slot_id=1,subject='10 км',old=100,new=200,url='https://github.com/owner/repo/pull/1',**overrides)

def queue():return dict(entries={})

class DigestReporting(unittest.TestCase):
    def test_real_pr55_is_owner_decision_with_two_distinct_distances(self):
        state=json.loads(Path('pilot/tests/fixtures/digest-pr55.json').read_text(encoding='utf-8'))
        with patch.object(daily,'command') as command:
            applied,_=daily.recent_changes('owner/repo',{},state,datetime(2026,12,9,3,tzinfo=timezone.utc))
        command.assert_not_called();self.assertEqual(len(applied),2);self.assertEqual({r['origin'] for r in applied},{'owner'})
        _,snapshot=daily.prepare(queue(),None,'2026-12-09',applied=applied)
        from pilot.daily_news import full_document
        automatic,owner=full_document(snapshot).split('## По решению владельца')
        self.assertNotIn('Altai Ultra-Trail',automatic)
        self.assertEqual(owner.count('Детский · 1 км'),1);self.assertEqual(owner.count('Детский · 2 км'),1)
    def test_true_duplicate_from_two_journals_prefers_owner_origin(self):
        a=change(origin='automatic');b=dict(a,origin='owner')
        result=daily.unique_applied([a,b,b,deepcopy(a)])
        self.assertEqual(len(result),1);self.assertEqual(result[0]['origin'],'owner')
        self.assertEqual(len(daily.unique_applied([a,dict(a,slot_id=2,subject='20 км')])),2)
        self.assertEqual(len(daily.unique_applied([a,dict(a,url='https://github.com/owner/repo/pull/2')])),2)
    def test_duplicate_cached_pr_records_do_not_repeat_the_actual_changes(self):
        state=json.loads(Path('pilot/tests/fixtures/digest-pr55.json').read_text(encoding='utf-8'))
        state['proposals']['duplicate']=deepcopy(state['proposals']['reviewed-price-change'])
        applied,_=daily.recent_changes('owner/repo',{},state,datetime(2026,12,9,3,tzinfo=timezone.utc))
        self.assertEqual(len(applied),2)
    def test_cached_manual_auto_merge_is_separate_and_owner_manual_merge_is_not_lost(self):
        now=datetime(2026,12,9,3,tzinfo=timezone.utc)
        base=dict(outcome='merged',merged_at='2026-12-09T00:00:00Z',merged_automatically=False,url=change()['url'],changes=[change()])
        for kind in ('auto','owner'):
            auto={'proposals':{'a':deepcopy(base)}} if kind=='auto' else {}
            owner={'proposals':{'a':deepcopy(base)}} if kind=='owner' else {}
            rows,_=daily.recent_changes('owner/repo',auto,owner,now)
            self.assertEqual(rows[0]['origin'],'manual' if kind=='auto' else 'owner')
    def test_failed_last_schedule_is_explicit_and_linked(self):
        run=dict(event='schedule',head_branch='main',created_at='2026-12-09T02:32:31Z',status='completed',conclusion='failure',html_url='https://github.com/owner/repo/actions/runs/9')
        _,snapshot=daily.prepare(queue(),None,'2026-12-09',applied=[change()],last_scheduled=run)
        self.assertNotIn('/actions/runs/9',snapshot['body'])
        self.assertIn('05:32 МСК — **завершился с ошибкой**',daily.scheduled_line(snapshot['last_scheduled']))
        self.assertEqual(snapshot['last_scheduled']['conclusion'],'failure')
    def test_manual_success_cannot_hide_a_later_failed_schedule(self):
        failed=dict(event='schedule',head_branch='main',created_at='2026-12-09T02:32:31Z',status='completed',conclusion='failure')
        old=dict(failed,created_at='2026-12-08T01:00:00Z',conclusion='success')
        manual=dict(failed,event='workflow_dispatch',created_at='2026-12-09T15:00:00Z',conclusion='success')
        with patch.object(daily,'api',return_value=dict(workflow_runs=[manual,old,failed])):
            self.assertEqual(daily.last_scheduled_run('owner/repo'),failed)
    def test_in_progress_unknown_and_failure_variants_are_not_success(self):
        for conclusion,label in [('cancelled','отменён'),('timed_out','превышено'),('startup_failure','ошибка запуска')]:
            self.assertIn(label,daily.scheduled_line(dict(created_at='2026-12-09T01:00:00Z',status='completed',conclusion=conclusion)))
        self.assertIn('итог ещё неизвестен',daily.scheduled_line(dict(created_at='2026-12-09T01:00:00Z',status='in_progress',conclusion=None)))
        with patch.object(daily,'api',side_effect=subprocess.CalledProcessError(1,['gh'])):
            self.assertIsNone(daily.last_scheduled_run('owner/repo'))
        self.assertIn('нет подтверждённых',daily.scheduled_line(None))
    def test_rerunning_an_older_scheduled_event_does_not_hide_newer_failure(self):
        old=dict(event='schedule',head_branch='main',created_at='2026-12-08T01:00:00Z',run_started_at='2026-12-09T15:00:00Z',status='completed',conclusion='success')
        latest=dict(old,created_at='2026-12-09T02:00:00Z',run_started_at='2026-12-09T02:00:00Z',conclusion='failure')
        with patch.object(daily,'api',return_value=dict(workflow_runs=[old,latest])):
            self.assertEqual(daily.last_scheduled_run('owner/repo'),latest)
    def test_same_day_snapshot_and_question_numbers_remain_immutable(self):
        state,first=daily.prepare(queue(),None,'2026-12-09',applied=[change(origin='owner')])
        old=deepcopy(state)
        again,second=daily.prepare(queue(),state,'2026-12-09',applied=[change(origin='automatic')])
        self.assertEqual(again,old);self.assertEqual(first,second)
    def test_historical_replay_never_includes_a_future_merge(self):
        plan=dict(outcome='merged',merged_at='2026-12-09T20:00:00Z',merged_automatically=True,url=change()['url'],changes=[change()])
        rows,_=daily.recent_changes('owner/repo',{'proposals':{'a':plan}},{},datetime(2026,12,9,3,tzinfo=timezone.utc))
        self.assertEqual(rows,[])

if __name__=='__main__':unittest.main()
