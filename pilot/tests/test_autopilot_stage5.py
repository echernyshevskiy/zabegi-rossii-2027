"""News, bounded owner decisions and measured comparisons; no network writes."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

from pilot import daily_digest as daily,autopilot_metrics as metrics
from pilot.daily_news import full_document
from pilot.auto_apply import digest
from pilot.rollback import select as rollback_select
from pilot.tests.test_daily_decisions import row,queue,inputs,prepare_digest

DAY='2026-12-10';NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
KEY='a'*64


def original(sid=1,field='price_rub',old=1000,new=1500):
    return dict(policy_version=2,race='Старт',race_id=900,field=field,slot_id=sid,subject=f'{sid} км',old=old,new=new,
        start='2027-05-01',end='2027-05-01',evidence=[dict(source='myrace-900',url='https://myrace.info/events/900',rank=1,value=new,checked_at=NOW.isoformat())])


def applied(c=None,**extra):
    c=c or original()
    return dict(c,auto_key=KEY,change_digest=digest(c),origin='automatic',url='https://github.com/owner/repo/pull/1',merged_at=NOW.isoformat(),**extra)


def post(s):return dict(id=1,body=s['body'],user=dict(login='github-actions[bot]',type='Bot'),created_at=NOW.isoformat())


class News(unittest.TestCase):
    def test_four_sections_and_only_required_attention(self):
        opening=applied(original(field='registration',old='planned',new='open'))
        price=applied(original(new=3000))
        conflict=dict(race='Большой старт',conflict_since='2026-12-01',new='open')
        q=queue();q['autopilot']=dict(policy_version=2,owner_conflicts=[],conflict_questions=[conflict])
        _,s=daily.prepare(q,None,DAY,applied=[price,opening],attention=[dict(source_outage=True,race='Крупный старт',hours=49,url='https://example.org'),dict(url='https://example.org/failing-pr')])
        b=s['body']
        self.assertLess(b.index('**Новое**'),b.index('**Обновлено автоматически'))
        self.assertLess(b.index('**Обновлено автоматически'),b.index('**Требует внимания**'))
        self.assertLess(b.index('**Требует внимания**'),b.index('**Вопросы**'))
        self.assertIn('Открылась регистрация',b);self.assertIn('Резкое изменение цены',b)
        self.assertNotIn('failing-pr',b);self.assertEqual(s['question_count'],1)

    def test_more_than_fifteen_keeps_every_rollback_number_in_full_file(self):
        changes=[original(sid=i) for i in range(1,21)]
        state,s=daily.prepare(queue(),None,DAY,applied=[applied(c) for c in changes],repo='owner/repo')
        self.assertEqual(len(s['automatic_items']),20)
        self.assertIn('<details>',s['body']);self.assertIn('daily-changes/2026-12-10.md',s['body'])
        self.assertNotIn('**№20**',s['body']);self.assertIn('**№20**',full_document(s))
        self.assertEqual(digest(full_document(s)),s['full_changes_digest'])
        action,selected=rollback_select('откатить 20',state,[post(s)],NOW.isoformat(),dict(proposals={KEY:dict(changes=changes)}))
        self.assertEqual(action,'откатить');self.assertEqual(selected[0]['slot_id'],20)

    def test_published_same_day_is_frozen_and_an_empty_observation_can_gain_news(self):
        state,empty=daily.prepare(queue(),None,DAY)
        self.assertFalse(empty['body'])
        state,first=daily.prepare(queue(),state,DAY,applied=[applied()])
        self.assertTrue(first['body'])
        unchanged,second=daily.prepare(queue(),state,DAY,applied=[applied(original(new=5000))])
        self.assertEqual(first,second);self.assertEqual(state,unchanged)

    def test_closed_later_registration_is_not_forwarded_as_open(self):
        opened=applied(original(field='registration',old='planned',new='open'))
        closed=applied(original(field='registration',old='open',new='closed'))
        closed['merged_at']=(NOW+timedelta(hours=1)).isoformat()
        _,s=daily.prepare(queue(),None,DAY,applied=[closed,opened])
        self.assertNotIn('**Новое**',s['body'])
        self.assertNotIn('**Вопросы**',s['body']);self.assertNotIn('Новых вопросов к вам нет',s['body'])

    def test_legacy_and_conflict_questions_share_the_same_three_slots(self):
        q=queue();q['autopilot']=dict(conflict_questions=[dict(race='А',conflict_since='2026-12-01',new='open')])
        candidates=[row(str(i),checked_day=DAY) for i in range(6)]
        with patch.object(daily,'decision_inbox',return_value=(candidates,{},[])):
            _,s=daily.prepare(q,None,DAY)
        self.assertEqual(s['question_count'],3);self.assertEqual(len(s['items']),2)
        self.assertEqual(len(s['deferred_items']),4)

    def test_new_start_uses_real_card_fields_and_rollback_does_not_crash(self):
        new=dict(row='901|05-01||MOS||||R|Новый старт|Москва||10|||',detail=dict(slots=[dict(id=1,km=10)],regUrl='https://example.org/registration'))
        c=original(field='race_addition',old=None,new=new)
        _,s=daily.prepare(queue(),None,DAY,applied=[applied(c)])
        self.assertIn('Новый старт:',s['body']);self.assertIn('https://example.org/registration',s['body'])
        inverse=applied(original(field='race_addition',old=new,new=None))
        inverse['merged_at']=(NOW+timedelta(hours=1)).isoformat()
        _,s=daily.prepare(queue(),None,DAY,applied=[applied(c),inverse])
        self.assertNotIn('**Новое**',s['body']);self.assertIn('снят после отката',s['body'])

    def test_unknown_distances_and_cancelled_card_are_not_advertised_as_known_running_options(self):
        new=dict(row='901|05-01||MOS||||R|Старт|Москва|||||',detail=dict(slots=[]))
        _,s=daily.prepare(queue(),None,DAY,applied=[applied(original(field='race_addition',old=None,new=new))])
        self.assertIn('Дистанции уточняются',s['body']);self.assertNotIn('. .',s['body'])
        files,b=inputs();detail=json.loads(files['work/race_details.json']);detail['Старт']=dict(cancelled=True)
        files['work/race_details.json']=json.dumps(detail)
        _,s=daily.prepare(queue(),None,DAY,applied=[applied(original(field='registration',old='planned',new='open'))],files=files)
        self.assertNotIn('Открылась регистрация',s['body'])

    def test_full_list_does_not_get_redrawn_by_a_later_formatter(self):
        _,s=daily.prepare(queue(),None,DAY,applied=[applied()])
        saved=full_document(s)
        with patch('pilot.daily_news.change_line',return_value='future formatting'):
            self.assertEqual(full_document(s),saved)

    def test_frozen_snapshot_cannot_change_the_output_day_or_escape_its_directory(self):
        from pilot import owner_decisions
        text='Saved full list'
        bad=dict(format_version=3,day='../../unexpected',body='Frozen body',items={},applied=[],
                 full_changes_path='daily-changes/../../unexpected.md',full_changes_text=text,full_changes_digest=digest(text))
        previous=dict(version=1,next_number=1,numbers={},days={DAY:bad})
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'report.json').write_text(json.dumps(dict(day=DAY,sources=[])),encoding='utf-8')
            (folder/'previous-digests.json').write_text(json.dumps(previous),encoding='utf-8')
            (folder/'review-state.json').write_text(json.dumps(queue()),encoding='utf-8')
            with patch.object(owner_decisions,'base_data',return_value=inputs()),patch.object(daily,'comments',return_value=[]),patch.object(daily,'recent_changes',return_value=([],[])),patch.object(daily,'last_scheduled_run',return_value=None),patch('sys.argv',['daily_digest','prepare','--repo','owner/repo','--out-dir',tmp]):
                with self.assertRaisesRegex(ValueError,'Неверный путь'):daily.main()

    def test_full_list_is_verified_before_publication(self):
        from pilot.daily_news import verify_full_changes
        _,s=daily.prepare(queue(),None,DAY,applied=[applied()])
        verify_full_changes(s,lambda path:full_document(s))
        with self.assertRaises(ValueError):verify_full_changes(s,lambda path:'wrong content')
        broken=deepcopy(s);broken['full_changes_path']='../unexpected.md'
        with self.assertRaises(ValueError):verify_full_changes(broken,lambda path:full_document(s))

    def test_editorial_addition_is_read_from_main_without_fabricating_auto_provenance(self):
        from pilot.daily_news import editorial_changes
        commit='c'*40;parent='b'*40
        rowtext='901|05-01||MOS||||R|Новый старт|Москва||10||https://example.org/register|'
        def cmd(*args):
            if args[:3]==('gh','pr','list'):
                return json.dumps([dict(url='https://github.com/owner/repo/pull/7',mergeCommit=dict(oid=commit),mergedAt=NOW.isoformat(),mergedBy=dict(login='owner'))])
            if args[1]=='log':return commit+'\t'+NOW.isoformat()
            if args[1]=='rev-list':return commit+' '+parent
            if args[1]=='show':
                ref,path=args[2].split(':',1)
                if path=='work/legacy_race_ids.json':return '{}'
                if path=='work/races.txt':return '' if ref==parent else rowtext
                return '{}' if ref==parent else json.dumps({'Новый старт':dict(state='open',slots=[dict(id=1,km=10)])})
            raise AssertionError(args)
        with patch('pilot.review_transport.command',side_effect=cmd),patch('subprocess.run') as exists:
            exists.return_value.returncode=0
            rows=editorial_changes('owner/repo',NOW)
            suppressed=editorial_changes('owner/repo',NOW,covered_urls={'https://github.com/owner/repo/pull/7'})
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['origin'],'manual')
        self.assertEqual(rows[0]['field'],'race_addition');self.assertFalse(suppressed)

    def test_non_tier_failure_and_short_outage_never_create_daily_noise(self):
        _,s=daily.prepare(queue(),None,DAY,attention=[dict(url='https://example.org/pr'),dict(source_outage=True,race='А',hours=20,url='https://example.org')],failures=['https://example.org'])
        self.assertFalse(s['body']);self.assertFalse(s['automatic_items'])


class Progress(unittest.TestCase):
    def test_deferred_documents_are_counted_and_duplicate_document_rows_are_one_case(self):
        q=dict(executor_documents=[dict(race_id=1,due=False)],entries={
            'a':dict(id='a',race_id=1,status='pending',field='regulation_changes'),
            'b':dict(id='b',race_id=2,status='pending',field='km')})
        self.assertEqual(metrics.executor_count(q),2)

    def test_explicit_owner_conflict_is_not_counted_as_executor_work(self):
        q=dict(autopilot=dict(owner_conflicts=[[1,'date_range']]),entries={
            'owner':dict(id='owner',race_id=1,field='date_range',status='pending'),
            'executor':dict(id='executor',race_id=2,field='km',status='pending')})
        self.assertEqual(metrics.executor_count(q),1)

    def test_out_of_order_samples_and_missing_last_week_are_not_fabricated(self):
        s=dict(day=DAY,checked_at=NOW.isoformat(),executor_pending=38)
        history=metrics.update({},s)
        older=dict(s,checked_at=(NOW-timedelta(hours=1)).isoformat(),executor_pending=1)
        self.assertEqual(metrics.update(history,older),history)
        self.assertEqual(metrics.before_week(history,NOW),{})

    def test_all_six_targets_have_real_deltas_and_unknowns_stay_unknown(self):
        current=dict(price_coverage=70.6,tier_fresh=None,executor_pending=38,review_minutes=None,recorded_reviews=0)
        old=dict(day='2026-12-03',checked_at=(NOW-timedelta(days=7)).isoformat(),price_coverage=20,tier_fresh=None,executor_pending=60,review_minutes=None)
        start=NOW-timedelta(days=10);end=start+timedelta(days=7)
        commits=[dict(kind='auto',hands_off=True,changes=[{}]*8),dict(kind='manual',hands_off=False,changes=[{}]*2)]
        previous=[dict(kind='manual',hands_off=False,changes=[{}]*5)]
        result=metrics.comparison(current,dict(days={'2026-12-03':old}),commits,previous,{},[],start,end,NOW)
        rows={r['key']:r for r in result['rows']}
        self.assertEqual(len(rows),6);self.assertEqual(rows['price_coverage']['delta'],50.6)
        self.assertEqual(rows['auto_share']['value'],80);self.assertEqual(rows['executor_pending']['delta'],-22)
        self.assertIsNone(rows['tier_fresh']['value']);self.assertIsNone(rows['review_minutes']['delta'])
        self.assertIn('нет данных','\n'.join(metrics.render(result)))

    def test_question_metric_requires_exact_published_body_and_counts_actual_duplicates(self):
        _,s=daily.prepare(queue(),None,DAY,applied=[applied()])
        s['question_count']=3
        posted=post(s);start=NOW-timedelta(days=1);end=NOW+timedelta(days=1)
        self.assertEqual(metrics.questions(dict(days={DAY:s}),[posted],start,end),3)
        missing=dict(posted,body=s['body']+' changed')
        self.assertIsNone(metrics.questions(dict(days={DAY:s}),[missing],start,end))
        self.assertIsNone(metrics.share([dict(kind='unknown',hands_off=False,changes=[{}])]))

    def test_readers_and_review_session_are_measured_without_zero_for_missing_timer(self):
        b={'А':dict(id=1,links=[],slots=[],dates=['2027-05-01']*2)}
        with patch('pilot.check_sources.configured_sources',return_value=[]):
            first=metrics.sample(dict(entries={}),b,{},dict(races={}),NOW)
            documents=dict(races={'1':dict(executor=dict(last_manual_review=dict(ended_at=NOW.isoformat(),seconds=960)))})
            late=metrics.sample(dict(entries={}),b,{},documents,NOW)
        self.assertIsNone(first['review_minutes']);self.assertIsNone(first['tier_fresh'])
        self.assertEqual(late['review_minutes'],16);self.assertEqual(late['recorded_reviews'],1)


if __name__=='__main__':unittest.main()
