from concurrent.futures import Future
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json

from pilot.check_sources import load_baselines,configured_sources,check_source,SOURCE_REGISTRY,parse_reviewed_regulation,make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.auto_apply_replay import normalize
from pilot.auto_apply import classify
from pilot.review_queue import update_queue
from pilot.daily_digest import decision_inbox
from pilot.owner_decisions import FILES,build_patch


class BeshtauSpringProgrammeTests(TestCase):
    def inputs(self):
        b=load_baselines();name=next(n for n,r in b.items() if r['id']==10)
        for slot in b[name]['slots']:
            if slot['id'] in (1,2,3,4):slot.pop('time',None)
        raw=b'complete reviewed spring regulation';doc=deepcopy(SOURCE_REGISTRY['regulations']['10'])
        doc['sha256']=sha256(raw).hexdigest()
        return b,name,raw,doc

    def test_four_exact_empty_times_and_existing_child_time_have_no_other_changes(self):
        b,name,raw,doc=self.inputs();fields=parse_reviewed_regulation(raw,b[name],document=doc)
        self.assertEqual({f['slot_id']:f['observed'] for f in fields if f['decision']=='candidate'},
                         {1:'2027-04-04 11:00',2:'2027-04-04 10:00',3:'2027-04-03 10:00',4:'2027-04-03 09:00'})
        child=next(f for f in fields if f.get('slot_id')==5)
        self.assertEqual((child['observed'],child['decision']),('2027-04-03 10:20','unchanged'))
        self.assertEqual(len(parse_reviewed_regulation(raw+b'new edition',b[name],document=doc)),1)
        for slot in b[name]['slots']:
            fact=next(f for f in doc['facts'] if f['slot_id']==slot['id'])
            slot['time']=fact['value'][-5:]
        self.assertFalse(any(f['decision']=='candidate' for f in parse_reviewed_regulation(raw,b[name],document=doc)))

    def test_platform_clock_conflicts_never_enter_automatic_path(self):
        b,name,raw,doc=self.inputs();registry=deepcopy(SOURCE_REGISTRY);registry['regulations']['10']=doc
        # Пока человек не признал 08:30 служебным временем, расхождение решает он.
        registry['service_times'].pop('10',None)
        with patch.dict(SOURCE_REGISTRY,regulations=registry['regulations']):
            source=next(s for s in configured_sources(b) if s.key=='regulation-10')
            f=Future();f.set_result(raw);row=check_source(source,b[name],None,shared=f)
            row['checked_at']='2026-12-09T12:00:00Z'
            platform=next(s for s in configured_sources(b) if s.key=='russiarunning-10')
            counters=[dict(make_field('slot_start',fact['value'][:10]+' 08:30',None,'counter'),
                           slot_id=fact['slot_id'],slot_km=fact['km'])
                      for fact in doc['facts'] if fact['slot_id'] in (1,2,3,4)]
            reported=dict(source=platform.key,race=name,url=platform.url,
                          checked_at=row['checked_at'],fields=counters)
            report=dict(day='2026-12-09',sources=[row,reported])
            changes,_=normalize(report,b,registry,{})
            policy=classify(changes,day=report['day'],auto_apply='on')
        self.assertFalse(policy['automatic'])
        self.assertEqual({r['slot_id'] for r in policy['owner'] if 'противоречит' in r['reason']},{1,2,3,4})

    def test_owner_proposals_apply_only_four_times_in_memory(self):
        b,name,raw,doc=self.inputs()
        with patch.dict(SOURCE_REGISTRY,regulations={**SOURCE_REGISTRY['regulations'],'10':doc}):
            source=next(s for s in configured_sources(b) if s.key=='regulation-10')
            f=Future();f.set_result(raw);row=check_source(source,b[name],None,shared=f)
            row['checked_at']='2026-12-09T12:00:00Z'
            queue,_=update_queue(dict(day='2026-12-09',sources=[row]),b,{}, {})
        files={path:Path(path).read_text(encoding='utf-8-sig') for path in FILES}
        details=json.loads(files['work/race_details.json'])
        for s in details[name]['slots']:
            if s['id'] in (1,2,3,4):s.pop('time',None)
        files['work/race_details.json']=json.dumps(details,ensure_ascii=False)
        selected,_,_=decision_inbox(queue,'2026-12-09',files=files,baselines=b)
        self.assertEqual(len(selected),4)
        after,changes=build_patch(selected,'принять',files,b,'')
        self.assertEqual(len(changes),4)
        expected=deepcopy(details)
        for fact in doc['facts']:
            if fact['slot_id'] in (1,2,3,4):
                next(s for s in expected[name]['slots'] if s['id']==fact['slot_id'])['time']=fact['value'][-5:]
        self.assertEqual(json.loads(after['work/race_details.json']),expected)
        self.assertEqual(after['work/races.txt'],files['work/races.txt'])
