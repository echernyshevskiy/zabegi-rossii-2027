"""Every live catalogue course crosses the generator, patch and real validators.

Synthetic first-party observations test the full catalogue contract, not network
coverage of unimplemented adapters. No catalogue ID or shared-length case is skipped.
"""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
import json
import os
from unittest import TestCase
from unittest.mock import patch
from pilot.check_sources import load_baselines,SOURCE_REGISTRY
from pilot.autopilot import normalize,classify
from pilot.auto_apply_live import patch_data
from pilot.proposal_validation import failures,partition
from pilot.validate_draft_prices import changed_prices,validate as validate_prices
from pilot.validate_draft_courses import catalogue,changed_fields,validate as validate_courses
from pilot.scope_policy import legacy_scope

DAY='2026-12-11'


@legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
def check_shard(shard,shards):
    """Каждый shards-й старт начиная с shard: старты независимы и проверяются в своих процессах."""
    from pilot.check_sources import configured_sources
    from pilot.document_schedule import definitions
    baselines=load_baselines();sources=list(configured_sources(baselines));documents=list(definitions(baselines))
    # Registries are immutable during one collector run; load the same real
    # definitions once, rather than re-reading their files for every assertion.
    with patch('pilot.prepare_draft.configured_sources',return_value=sources),patch('pilot.validate_draft_courses.configured_sources',return_value=sources),patch('pilot.validate_draft_courses.document_definitions',return_value=documents):
        return Courses().check(baselines,list(baselines)[shard::shards])


class Courses(TestCase):
    """Проверки одного процесса; сам по себе этот класс тестов не содержит."""

    def check(self,baselines,names):
        details=json.loads(Path('work/race_details.json').read_text(encoding='utf-8-sig'));races=Path('work/races.txt').read_text(encoding='utf-8-sig')
        counts=dict(courses=0,positive=0,negative=0,same_length_races=0)
        for name in names:
            race=baselines[name]
            slots=race['slots']
            if len({s['km'] for s in slots})<len(slots):counts['same_length_races']+=1
            fields=[]
            for slot in slots:
                sid=slot['id'];day=slot.get('date',race['dates'][0]);minute=7*60+sid*7
                values=dict(price_rub=1000+sid*137,slot_start=f'{day} {minute//60:02d}:{minute%60:02d}',time_limit_min=60+sid*19)
                current=dict(price_rub=slot.get('price'),slot_start=f"{day} {slot['time']}" if slot.get('time') else None,time_limit_min=slot.get('limit'))
                for key,value in values.items():
                    if value==current[key]:value=(value+1 if type(value) is int else value[:-2]+f'{(minute+1)%60:02d}')
                    fields.append(dict(field=key,slot_id=sid,slot_km=slot['km'],observed=value,baseline=current[key],decision='candidate',subject=slot.get('name','course'),explicit=True))
            report=dict(input='live',status='complete',day=DAY,sources=[dict(source='official-commerce-contract-'+str(race['id']),race=name,url='https://source.example.org/event/'+str(race['id']),checked_at=DAY+'T12:00:00+03:00',fields=fields)])
            changes,_=normalize(report,baselines,SOURCE_REGISTRY,include_confirmed=True)
            changes=[c for c in changes if c['field'] in ('price_rub','slot_start','time_limit_min')]
            by_target={(c['slot_id'],c['field']):c for c in changes}
            self.assertEqual(len(by_target),len(slots)*3,name)
            for index,slot in enumerate(slots):
                counts['courses']+=1;sid=slot['id']
                selected=[by_target[sid,key] for key in ('price_rub','slot_start','time_limit_min')]
                generated=classify(selected,day=DAY,auto_apply='on')['automatic']
                self.assertEqual(len(generated),3,(name,sid))
                files=patch_data(generated,details,races)
                after=json.loads(files['work/race_details.json'])
                self.assertEqual(validate_prices(report,changed_prices(details,after),baselines),[],(name,sid))
                schedule=changed_fields(catalogue(races,details),catalogue(files['work/races.txt'],after))
                refused,_=validate_courses(report,schedule,baselines)
                self.assertEqual(refused,[],(name,sid))
                for c in selected:
                    self.assertEqual(failures(report,c,baselines),[],(name,sid,c['field']));counts['positive']+=1
                if len(slots)>1:
                    other=slots[(index+1)%len(slots)]['id']
                    for c in selected:
                        swapped=dict(c,new=by_target[other,c['field']]['new'])
                        self.assertTrue(failures(report,swapped,baselines),(name,sid,other,c['field']))
                        badfiles=patch_data([swapped],details,races);bad=json.loads(badfiles['work/race_details.json'])
                        if c['field']=='price_rub':self.assertTrue(validate_prices(report,changed_prices(details,bad),baselines))
                        else:
                            wrong=changed_fields(catalogue(races,details),catalogue(badfiles['work/races.txt'],bad));self.assertTrue(validate_courses(report,wrong,baselines)[0])
                        counts['negative']+=1
            if slots:
                good=by_target[slots[0]['id'],'price_rub'];bad=dict(good,new=good['new']+123)
                accepted,refused=partition(report,[bad,good],baselines,details,races)
                self.assertEqual(accepted,[good]);self.assertEqual(len(refused),1)
        return names,counts


class WholeCatalogueContract(TestCase):
    def test_every_course_price_time_limit_and_every_within_race_permutation(self):
        workers=min(os.cpu_count() or 1,4)
        # spawn одинаков на всех системах и не копирует подмены, оставшиеся от других тестов.
        with ProcessPoolExecutor(workers,mp_context=get_context('spawn')) as pool:
            results=list(pool.map(check_shard,range(workers),[workers]*workers))
        baselines=load_baselines()
        self.assertEqual(sorted(name for names,_ in results for name in names),sorted(baselines))
        counts={key:sum(part[key] for _,part in results) for key in results[0][1]}
        self.assertEqual(counts['courses'],sum(len(r['slots']) for r in baselines.values()))
        self.assertEqual(counts['positive'],counts['courses']*3)
        self.assertGreater(counts['same_length_races'],0)
        print('Catalogue identity contract:',json.dumps(counts,sort_keys=True))
