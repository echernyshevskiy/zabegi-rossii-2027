from copy import deepcopy
from datetime import datetime,timezone
import json
from pathlib import Path
import tempfile
import unittest

from work.freshness_data import load_freshness,project_freshness

NOW=datetime(2026,12,8,19,tzinfo=timezone.utc)


def row(**updates):
    r=dict(race_id=1,field='price_rub',source='myrace-1',rank=3,url='https://example.org/event',
        slot_km=10,slot_id=1,last_observed=dict(value=1000,at='2026-12-08T12:00:00Z'),
        last_confirmed=dict(value=1000,at='2026-12-08T12:00:00Z'))
    r.update(updates);return r


def race():
    return dict(id=1,start='2027-05-01',detail=dict(slots=[dict(id=1,km=10,price=1000,time='10:00')]))


def project(*rows,record=None):
    r=deepcopy(record or race())
    project_freshness([r],dict(fields={str(i):v for i,v in enumerate(rows)}),NOW)
    return r['fieldChecks']


class FreshnessDataTests(unittest.TestCase):
    def test_missing_unreadable_or_wrong_shape_is_optional_and_preserves_record_exactly(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'freshness.json'
            self.assertIsNone(load_freshness(p))
            for data in ['not json','[]','null','{"version":2,"fields":{}}','{"version":1,"fields":[]}']:
                p.write_text(data,encoding='utf-8')
                self.assertIsNone(load_freshness(p),data)
            p.write_bytes(b'\xff\xff')
            self.assertIsNone(load_freshness(p))
            r=race();before=deepcopy(r);project_freshness([r],None,NOW)
            self.assertEqual(r,before)
            p.write_text('{"version":1,"fields":{}}',encoding='utf-8')
            self.assertEqual(load_freshness(p),{'version':1,'fields':{}})

    def test_only_current_confirmed_value_can_gain_a_date_and_zero_is_a_real_price(self):
        self.assertEqual(project(row())['price']['1']['on'],'2026-12-08')
        for key,value in [('race_id',2),('slot_id',2),('slot_id',True),('slot_km',9),('slot_km',True),
                          ('rank',0),('url','http://example.org'),('last_confirmed',None)]:
            with self.subTest(key=key,value=value):self.assertEqual(project(row(**{key:value}))['price'],{})
        r=race();r['detail']['slots'][0]['price']=0
        proof=row(last_observed=dict(value=0,at='2026-12-08T12:00:00Z'),last_confirmed=dict(value=0,at='2026-12-08T12:00:00Z'))
        self.assertIn('1',project(proof,record=r)['price'])
        r['detail']['slots'][0]['price']=1200
        self.assertEqual(project(row(),record=r)['price'],{})

    def test_legacy_distance_is_used_only_when_unique_and_day_audience_relay_match(self):
        proof=row(slot_id=None)
        self.assertIn('1',project(proof)['price'])
        r=race();r['detail']['slots'].append(dict(id=2,km=10,price=1000))
        self.assertEqual(project(proof,record=r)['price'],{})
        self.assertEqual(list(project(row(),record=r)['price']),['1'])
        for updates in [dict(slot_day='2027-05-02'),dict(slot_audience='kids'),dict(slot_relay=True)]:
            self.assertEqual(project(row(**updates))['price'],{})

    def test_conflict_with_senior_source_is_not_replaced_by_a_weaker_confirmation(self):
        weaker=row(rank=1,source='regulation-1')
        bad=row(last_observed=dict(value=1500,at='2026-12-08T12:00:00Z'))
        check=project(weaker,bad)['price']['1']
        self.assertTrue(check['uncertain'])
        bad['last_confirmed']=None
        self.assertEqual(project(weaker,bad)['price'],{})

    def test_start_requires_exact_timestamp_and_future_or_naive_checks_are_not_fresh(self):
        proof=row(field='slot_start',source='regulation-schedule-1',rank=3,
                  last_observed=dict(value='2027-05-01 10:00',at='2026-12-08T12:00:00Z'),
                  last_confirmed=dict(value='2027-05-01 10:00',at='2026-12-08T12:00:00Z'))
        self.assertTrue(project(proof)['start']['1']['regulation'])
        changed=race();changed['detail']['slots'][0]['time']='11:00'
        self.assertEqual(project(proof,record=changed)['start'],{})
        for stamp in ['2026-12-09T12:00:00Z','2026-12-08T12:00:00','invalid']:
            bad=row(last_observed=dict(value=1000,at=stamp),last_confirmed=dict(value=1000,at=stamp))
            self.assertEqual(project(bad)['price'],{})

    def test_pages_reads_queue_only_as_data_and_passes_optional_path(self):
        workflow=(Path(__file__).parents[2]/'.github/workflows/pages.yml').read_text(encoding='utf-8')
        self.assertIn('git show "$ref:freshness.json"',workflow)
        self.assertIn('--freshness .pilot/site-freshness.json',workflow)
        self.assertNotIn('ref: pilot/review-state',workflow)


if __name__=='__main__':unittest.main()
