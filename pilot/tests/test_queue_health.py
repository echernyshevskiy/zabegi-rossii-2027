from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
import json
from pathlib import Path
import unittest

from pilot import daily_digest as daily,queue_health as health,weekly_digest as weekly
from pilot.tests.test_daily_decisions import inputs,row,queue,DAY


def many(n=17):
    files,_=inputs();details={};bases={};rows=[];catalog=[]
    for i in range(n,0,-1):
        name=f'Старт {i}';day=f'2027-06-{i:02d}'
        r=row(key=f'{i}:price_rub:10',race_id=i,race=name,start=day,
              first_seen='2026-12-07T09:00:00Z')
        details[name]=dict(slots=[dict(id=3,km=10,price=1000)])
        bases[name]=dict(id=i,dates=[day]*2,slots=details[name]['slots'])
        catalog.append(f'{i}|{day[5:]}||MOS|||||{name}|Москва||10||https://example.org')
        rows.append(r)
    files['work/race_details.json']=json.dumps(details,ensure_ascii=False)
    files['work/races.txt']='\n'.join(catalog)+'\n'
    return queue(*rows),files,bases


def sample(day='2026-12-22',**update):
    result=dict(day=day,checked_at=day+'T12:00:00+03:00',pending=5,ready=3,executor=2,documents=2,
                older_than_14=0,unknown_age=0,complete=True,source_errors=0,sources={'test':5},old_sources={},fields={})
    result.update(update);return result


class DailyPortionTests(unittest.TestCase):
    def test_at_most_three_earliest_real_applicable_questions_and_no_numbers_for_deferred(self):
        q,files,bases=many()
        state,s=daily.prepare(q,None,DAY,files=files,baselines=bases)
        self.assertEqual((len(s['items']),s['ready_count'],len(s['deferred_items'])),(3,17,14))
        self.assertEqual([x['id'] for x in s['items'].values()],[f'{i}:price_rub:10' for i in range(1,4)])
        self.assertEqual(state['next_number'],4)
        self.assertEqual(len(state['numbers']),3)
        self.assertIn('Остальные 14 готовых вопросов отложены',s['body'])
        self.assertFalse(set(s['deferred_items']) & set(s['executor_items']))
        # An immutable, already published day must never be re-limited/reworded.
        old=deepcopy(state);old['days'][DAY]['body']='historical 25 questions'
        self.assertEqual(daily.prepare(q,old,DAY,files=files,baselines=bases)[1]['body'],'historical 25 questions')

    def test_next_day_serves_remaining_questions_and_never_reuses_previous_numbers(self):
        q,files,bases=many()
        state,s=daily.prepare(q,None,DAY,files=files,baselines=bases)
        for item in s['items'].values():q['entries'][item['id']]['status']='resolved'
        for r in q['entries'].values():
            for proof in r['observations']:proof['checked_at']='2026-12-09T09:00:00Z'
        state,s=daily.prepare(q,state,'2026-12-09',files=files,baselines=bases)
        self.assertEqual(list(s['items']),[str(n) for n in range(4,7)])
        self.assertEqual(len(s['deferred_items']),11)


class HealthTests(unittest.TestCase):
    def test_records_entire_ready_inbox_not_the_capped_table_and_keeps_old_age(self):
        q,files,bases=many()
        first=next(iter(q['entries'].values()))
        first['first_seen']='2026-11-20T00:00:00Z'
        first['last_seen']='2026-12-08T18:00:00Z'
        report=dict(day=DAY,input='live',status='complete',sources=[])
        s=health.measure(q,report,files=files,baselines=bases,now=datetime(2026,12,8,19,tzinfo=timezone.utc))
        self.assertEqual((s['ready'],s['older_than_14']),(17,1))
        self.assertTrue(any('Требует внимания' in line for line in health.describe(s,health.update({},s))))
        self.assertTrue(any('MyRace' in line for line in health.describe(s,health.update({},s))))

    def test_same_day_maximum_and_partial_or_older_rerun_cannot_erase_bad_sample(self):
        bad=sample(ready=16,older_than_14=1,complete=False)
        state=health.update({},bad)
        good=sample(checked_at='2026-12-22T18:00:00+03:00')
        state=health.update(state,good)
        result=state['days']['2026-12-22']
        self.assertEqual((result['ready'],result['older_than_14'],result['complete']),(16,1,False))
        self.assertEqual(health.update(state,bad),state)

    def test_only_fourteen_complete_consecutive_days_after_waiting_period_can_pass(self):
        state={}
        for day in range(14):
            stamp=(date(2026,12,22)+timedelta(days=day)).isoformat()
            state=health.update(state,sample(stamp))
        self.assertTrue(health.assessment(state,'2027-01-05')['complete'])
        for kind in ('missing','large','old','unknown','partial'):
            changed=deepcopy(state);target=changed['days']['2026-12-25']
            if kind=='missing':del changed['days']['2026-12-25']
            elif kind=='large':target['ready']=16
            elif kind=='old':target['older_than_14']=1
            elif kind=='unknown':target['unknown_age']=1
            else:target['complete']=False
            self.assertFalse(health.assessment(changed,'2027-01-05')['complete'],kind)
        earlier={}
        for day in range(14):earlier=health.update(earlier,sample((date(2026,12,8)+timedelta(days=day)).isoformat()))
        self.assertFalse(health.assessment(earlier,'2026-12-22')['complete'])


class WeeklyChoicesTests(unittest.TestCase):
    def test_counts_handled_owner_choices_accept_and_reject_once_per_comment_and_revision(self):
        posted=[dict(id=1,body='принять 1, 2',created_at='2026-12-08T09:00:00Z',user={'login':'owner'},author_association='OWNER'),
                dict(id=2,body='отклонить 3',created_at='2026-12-09T09:00:00Z',user={'login':'owner'},author_association='OWNER')]
        p=dict(comment_id=1,comment_body=posted[0]['body'],selected=[dict(id='a',revision='v1'),dict(id='b',revision='v1')])
        second=dict(comment_id=2,comment_body=posted[1]['body'],selected=[dict(id='c',revision='v2')])
        state={'proposals':{'a':p,'duplicate_after_rebase':p,'b':second}}
        start,end=weekly.period(datetime(2026,12,14,tzinfo=timezone.utc))
        self.assertEqual(weekly.count_owner_decisions(state,posted,'owner/repo',start,end),{'choices':3,'replies':2})
        posted[0]['body']='edited'
        posted[1]['user']['login']='other'
        self.assertEqual(weekly.count_owner_decisions(state,posted,'owner/repo',start,end),{'choices':0,'replies':0})


class PersistenceTests(unittest.TestCase):
    def test_samples_are_saved_with_queue_and_previous_health_loaded_without_new_writer(self):
        source=(Path(__file__).parents[2]/'.github/workflows/source-pilot.yml').read_text(encoding='utf-8')
        self.assertIn('FETCH_HEAD:queue-health.json > .pilot/previous-queue-health.json',source)
        self.assertIn('git add -- queue-health.json queue-health.md',source)
        self.assertIn('cp .pilot/queue-health.json .pilot/queue-health.md .',source)


class DocumentIdentityTests(unittest.TestCase):
    def test_three_reviewed_names_confirm_only_identity_and_year_and_do_not_approve_facts(self):
        from pilot.document_monitor import aliases_for,validate
        from pilot.check_sources import load_baselines
        from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
        root=Path(__file__).parents[1]/'tests/fixtures/stage5-document-identities.json'
        fixture=json.loads(root.read_text(encoding='utf-8'))
        baselines=load_baselines();races={str(r['id']):dict(r,name=n) for n,r in baselines.items()}
        for rid,value in fixture.items():
            aliases=aliases_for(races[rid],baselines)
            self.assertEqual(validate(value['text'],aliases)['validation'],'valid',rid)
            self.assertNotEqual(validate(value['text'].replace('2027','2026'),aliases)['validation'],'valid',rid)
            self.assertNotEqual(validate(value['text'],['несуществующийдругойзабег'])['validation'],'valid',rid)
        self.assertNotIn('145',fixture) # SnowRun on March 6 is not the May event.


if __name__=='__main__':unittest.main()
