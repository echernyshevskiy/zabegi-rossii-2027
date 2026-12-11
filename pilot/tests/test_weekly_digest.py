"""Weekly accounting: real data, Moscow periods, provenance and isolated writes."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from pilot import weekly_digest as weekly
from pilot.auto_apply import digest

NOW=datetime(2026,12,8,19,tzinfo=timezone.utc)
SHA='a'*40
REPO='owner/repo'
BOT={'login':'app/calendar','is_bot':True}


def race(slots=None,**detail):
    return {1:dict(columns=['1','05-01','','MOS','','','A','R','Забег','Москва','','','','https://example.org',''],
                   detail=dict(slots=slots or [],**detail))}


def snapshot(commits=(),queue=None):
    return weekly.prepare(REPO,NOW,SHA,'b'*40,queue or {'entries':{}},list(commits))


class PeriodTests(unittest.TestCase):
    def test_monday_boundary_is_moscow_and_retry_uses_the_same_complete_week(self):
        a,b=weekly.period(datetime(2026,12,6,21,tzinfo=timezone.utc))
        self.assertEqual((a.isoformat(),b.isoformat()),('2026-11-30T00:00:00+03:00','2026-12-07T00:00:00+03:00'))
        self.assertEqual(weekly.period(NOW),(a,b))
        self.assertEqual(weekly.period(datetime(2026,12,6,20,59,tzinfo=timezone.utc))[1],a)


class ChangeTests(unittest.TestCase):
    def test_counts_actual_fields_combines_tariff_and_ignores_ids_and_check_metadata(self):
        before=race([dict(id=1,km=10,price=1000,time='10:00')],registrationCheck={'date':'old'})
        after=deepcopy(before)
        after[1]['detail']['registrationCheck']={'date':'new'}
        slot=after[1]['detail']['slots'][0]
        slot.update(legacyKeys=[[10,'']],price=1200,priceUntil='2026-12-31',time='10:30')
        changes=weekly.differences(before,after)
        self.assertEqual([c['field'] for c in changes],['tariff','slot_start'])
        self.assertEqual(len(weekly.differences(after,before)),2) # rollback is a real operation
        after[1]['detail']['slots'].append(dict(id=2,km=1,price=300))
        self.assertEqual(len(weekly.differences(before,after)),3)
        self.assertEqual(len(weekly.differences({},after)),1) # whole new event

    def test_historical_id_migration_does_not_create_fake_course_additions(self):
        before=race([dict(km=10,name='Массовый',time='10:00')])
        after=deepcopy(before)
        after[1]['detail']['slots'][0].update(id=1,legacyKeys=[[10,'Массовый']],date='2027-05-01')
        self.assertEqual(weekly.differences(before,after),[])
        ambiguous=race([dict(km=10),dict(km=10)])
        changes=weekly.differences(ambiguous,after)
        self.assertEqual([c['field'] for c in changes],['historical_course_snapshot'])
        self.assertIsNone(changes[0]['slot_id'])

    def test_old_race_rows_map_by_explicit_legacy_key_and_do_not_guess_names(self):
        old='05-01||MOS|||A|R|Забег|Москва||||https://example.org\n'
        parsed=weekly.catalogue(old,{}, {'2027-05-01|MOS|Забег':1})
        self.assertEqual(parsed[1]['columns'][8],'Забег')
        self.assertTrue(next(iter(weekly.catalogue(old,{}))).startswith('legacy:'))

    def test_moving_plain_distances_to_numbered_slots_is_not_calendar_change(self):
        before=race();before[1]['columns'][11]='5,10'
        after=race([dict(id=1,km=5,legacyKeys=[[5,'']]),dict(id=2,km=10)])
        self.assertEqual(weekly.differences(before,after),[])
        after[1]['detail']['slots'][0]['price']=500
        self.assertEqual([c['field'] for c in weekly.differences(before,after)],['historical_course_snapshot'])


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.files={p:'{}\n' for p in weekly.DATA}
        self.key='c'*64
        self.auto={'proposals':{self.key:dict(files={p:digest(t) for p,t in self.files.items()})}}
        self.pr=dict(headRefName='pilot/auto-'+self.key,author=BOT,mergedBy=BOT)

    def classify(self,pr=None,auto=None,owner=None,files=None):
        return weekly.provenance(pr or self.pr,auto or self.auto,owner or {},(files or self.files).__getitem__)

    def test_only_exact_recorded_files_and_same_bot_merge_count_as_safe_automatic(self):
        self.assertEqual(self.classify(),('auto',True))
        self.assertEqual(self.classify(pr=dict(self.pr,mergedBy={'login':'owner'})),('manual',False))
        self.assertEqual(self.classify(files={p:'changed' for p in weekly.DATA}),('unknown',False))
        self.assertEqual(self.classify(auto={'proposals':{}}),('unknown',False))
        self.assertEqual(self.classify(pr=dict(self.pr,headRefName='codex/auto-test')),('unknown',False))
        self.assertEqual(self.classify(pr=dict(self.pr,author={'login':'owner'},mergedBy={'login':'owner'})),('manual',False))

    def test_owner_consent_category_is_distinct_and_manual_merge_is_not_hands_off(self):
        branch='pilot/owner-123-'+self.key
        plan=dict(self.auto['proposals'][self.key],branch=branch,comment_id=123,
                  comment_url='https://github.com/owner/repo/issues/41#issuecomment-123',selected=[{'id':'one'}])
        owner={'proposals':{self.key:plan}}
        pr=dict(self.pr,headRefName=branch)
        self.assertEqual(self.classify(pr=pr,owner=owner),('owner',True))
        self.assertEqual(self.classify(pr=dict(pr,mergedBy={'login':'owner'}),owner=owner),('owner',False))
        plan['comment_id']=None
        self.assertEqual(self.classify(pr=pr,owner=owner),('unknown',False))


class SummaryTests(unittest.TestCase):
    def test_counts_only_changes_and_suppresses_percentage_for_unknown_origin_or_empty_week(self):
        entries=[dict(kind='auto',hands_off=True,changes=[{},{}]),
                 dict(kind='owner',hands_off=True,changes=[{}]),dict(kind='manual',hands_off=False,changes=[{}])]
        self.assertIn('3/4 (75.0%)',snapshot(entries)['body'])
        entries.append(dict(kind='unknown',hands_off=False,changes=[{}]))
        self.assertIn('не рассчитывается: есть изменения',snapshot(entries)['body'])
        self.assertIn('не рассчитывается: изменений не было',snapshot()['body'])

    def test_documents_and_old_pending_questions_are_separate_and_age_is_not_reset_by_revision(self):
        def row(field,age,status='pending'):
            return dict(race='Тест @owner',subject='Проверить | сезон',status=status,field=field,
                        first_seen=(NOW-timedelta(days=age)).isoformat(),last_seen=NOW.isoformat(),observations=[])
        q={'entries':{'a':row('regulation_changes',8),'b':row('price_rub',7),
                      'c':row('regulation_link',1),'d':row('regulation_revision',9,'resolved'),
                      'e':dict(row('slot_start',2),first_seen='invalid')}}
        s=snapshot(queue=q)
        self.assertEqual((s['pending'],s['older_than_7'],s['unknown_age'],len(s['documents'])),(4,1,1,2))
        self.assertIn('@\u200bowner',s['body'])
        self.assertIn('для исполнителя',s['body'])
        self.assertNotIn('принять',s['body'])

    def test_document_task_uses_clear_reason_and_actual_document_url_instead_of_event_label(self):
        row=dict(race='Забег',field='regulation_changes',subject='event',
                 proposed={'needs_review':[{'validation':'season_unconfirmed','url':'https://example.org/rules.pdf'}]},
                 observations=[{'url':'https://example.org/api'}])
        result=weekly.document_task(row)
        self.assertEqual(result['subject'],'Подтвердить сезон 2027')
        self.assertEqual(result['urls'],['https://example.org/rules.pdf'])


class CollectionTests(unittest.TestCase):
    def test_historical_tariff_change_and_current_reader_coverage_are_collected_together(self):
        # Exercise collect/load/catalogue, which helper-only render tests miss.
        parent='c'*40;commit='d'*40
        row='1|05-01||MOS|||A|R|Забег|Москва||10||https://example.org|'
        old=json.dumps({'Забег':dict(slots=[dict(id=1,km=10,price=1000)])})
        new=json.dumps({'Забег':dict(slots=[dict(id=1,km=10,price=1200)])})
        def git(*args):
            if args==('rev-parse','HEAD'):return SHA
            if args[0]=='rev-parse':return 'b'*40
            if args[0]=='log':return commit+'\t2026-12-02T12:00:00+00:00\towner@example.org'
            if args[0]=='rev-list':return commit+' '+parent
            if args[0]=='show':
                ref,path=args[1].split(':',1)
                return row if path==weekly.DATA[0] else old if ref==parent else new
            raise AssertionError(args)
        def saved(ref,path,default=None):
            return {'entries':{}} if path=='queue.json' else default
        with patch.object(weekly,'git',side_effect=git), \
             patch.object(weekly,'command',return_value='[]'), \
             patch.object(weekly,'read_git_json',side_effect=saved), \
             patch.object(weekly,'comments',return_value=[]), \
             patch.object(weekly.subprocess,'run') as exists, \
             patch.object(weekly,'write') as write:
            exists.return_value.returncode=0
            result=weekly.collect(REPO,NOW)
        self.assertEqual(len(result['commits']),1)
        change=result['commits'][0]['changes']
        self.assertEqual([(c['field'],c['old'],c['new']) for c in change],
                         [('tariff',[1000,None],[1200,None])])
        self.assertGreater(result['price_readers']['covered'],0)
        self.assertEqual(result['body'],weekly.render(result))
        self.assertEqual(result['signature'],digest({k:v for k,v in result.items() if k!='signature'}))
        write.assert_not_called()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.issue=patch.object(weekly,'api',return_value={'state':'open','body':'<!-- catalog-review -->'})
        self.api=self.issue.start()
        self.post=patch.object(weekly,'write',return_value={'html_url':'https://example.org/comment'}).start()
        self.comments=patch.object(weekly,'comments',return_value=[]).start()
        self.addCleanup(patch.stopall)

    def test_posts_one_exact_week_and_retry_never_rewrites_published_text(self):
        s=snapshot()
        self.assertEqual(weekly.publish(REPO,s,NOW),'https://example.org/comment')
        self.assertEqual(self.post.call_args.args[0],'POST')
        self.comments.return_value=[dict(user={'login':'github-actions[bot]','type':'Bot'},body=s['marker']+' old body',html_url='old')]
        self.post.reset_mock()
        self.assertEqual(weekly.publish(REPO,s,NOW),'old')
        self.post.assert_not_called()

    def test_forged_comment_does_not_suppress_real_publication_and_daily_marker_is_independent(self):
        s=snapshot()
        self.comments.return_value=[dict(user={'login':'other','type':'User'},body=s['marker']),
                                   dict(user={'login':'github-actions[bot]','type':'Bot'},body='<!-- catalog-digest:daily -->')]
        weekly.publish(REPO,s,NOW)
        self.post.assert_called_once()

    def test_changed_snapshot_wrong_week_wrong_repo_or_closed_issue_cannot_write(self):
        s=snapshot()
        for kind in ('body','count','sha','week','repo','signature'):
            changed=deepcopy(s)
            if kind=='body':changed['body']+='x'
            elif kind=='count':changed['pending']=99
            elif kind=='sha':changed['main_sha']='not a sha'
            elif kind=='week':changed['end']='2026-12-14T00:00:00+03:00'
            elif kind=='repo':changed['repo']='other/repo'
            else:changed['signature']='invalid'
            if kind in ('sha','week','repo'):
                changed['body']=weekly.render(changed)
                changed['signature']=digest({k:v for k,v in changed.items() if k!='signature'})
            with self.subTest(kind=kind),self.assertRaises(ValueError):weekly.publish(REPO,changed,NOW)
        with self.assertRaises(ValueError):weekly.publish(REPO,s,NOW+timedelta(days=7))
        self.api.return_value={'state':'closed','body':'<!-- catalog-review -->'}
        with self.assertRaises(ValueError):weekly.publish(REPO,s,NOW)
        self.post.assert_not_called()


class WorkflowTests(unittest.TestCase):
    def test_schedule_and_main_only_writer_with_no_app_token_or_queue_code_execution(self):
        workflow=(Path(__file__).parents[2]/'.github/workflows/weekly-review.yml').read_text(encoding='utf-8')
        prepare,publish=workflow.split('  publish:',1)
        self.assertIn("'47 1 * * 1'",workflow)
        self.assertNotIn('issues: write',prepare)
        self.assertIn('issues: write',publish)
        self.assertIn('GH_TOKEN: ${{ github.token }}',publish)
        self.assertIn("github.ref == 'refs/heads/main'",publish)
        self.assertIn('ref: main',publish)
        self.assertNotIn('contents: write',workflow)
        self.assertNotIn('create-github-app-token',workflow)
        self.assertNotIn('git checkout',workflow)
        self.assertIn('queue: max',workflow)
        self.assertIn('push:',workflow)
        self.assertIn('branches: [main]',workflow)
        self.assertIn("- 'pilot/weekly_digest.py'",workflow)


if __name__=='__main__':unittest.main()
