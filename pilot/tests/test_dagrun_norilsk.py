from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

from bs4 import BeautifulSoup
from pilot.check_sources import (SOURCE_REGISTRY,load_baselines,configured_sources,make_field,
    myrace_prices,myrace_inventory,SourceError,parse_russiarunning_api)
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_schedule import profiles,extract_schedule
from pilot.document_monitor import update
from pilot.review_queue import update_queue
from pilot.owner_decisions import FILES,build_patch,confirm_revision
from pilot.tests.course_baseline import before_measurement_proposals
from pilot.validate_draft_courses import catalogue,changed_fields,validate
from pilot.daily_digest import change_value,decision_inbox

FIXTURES=Path(__file__).parent/'fixtures'


class DagrunNorilskTests(TestCase):
    def setUp(self):
        self.b=before_measurement_proposals(load_baselines());self.r={r['id']:dict(r,name=n) for n,r in self.b.items()}
        self.p=profiles()
        self.text={113:(FIXTURES/'dagrun-measurements-2027.txt').read_text(encoding='utf-8'),
                   51:(FIXTURES/'norilsk-regulation-2027.txt').read_text(encoding='utf-8')}
        self.report=dict(sources=[],day='2026-12-09',document_schedules=[])
        for rid in (113,51):
            p=self.p[str(rid)];parsed=extract_schedule(self.text[rid],self.r[rid],p)
            self.assertFalse(parsed['issues'])
            self.report['document_schedules'].append(dict(source=f'regulation-schedule-{rid}',race=self.r[rid]['name'],
                url=p['url'],checked_at='2026-12-09T13:00:00Z',document_edition='a'*64,
                extractor_signature='b'*64,fields=parsed['fields']))
        self.queue,_=update_queue(self.report,self.b,{}, {})
        self.selected=[r for r in self.queue['entries'].values() if r['status']=='pending']
        self.base=deepcopy(self.b)
        self.files={p:Path(p).read_text(encoding='utf-8-sig') for p in FILES}
        details=json.loads(self.files['work/race_details.json'])
        for rid in (113,51):details[self.r[rid]['name']]['slots']=deepcopy(self.r[rid]['slots'])
        self.files['work/race_details.json']=json.dumps(details,ensure_ascii=False,indent=2)+'\n'
        decisions=json.loads(self.files['pilot/review_decisions.json'])
        for row in self.selected:decisions.pop(row['id'],None)
        self.files['pilot/review_decisions.json']=json.dumps(decisions,ensure_ascii=False,indent=2)+'\n'

    def patch(self,selected=None):
        return build_patch(self.selected if selected is None else selected,'принять',self.files,self.base,'https://example.org/preview')

    def changes(self,after):
        return changed_fields(catalogue(self.files['work/races.txt'],json.loads(self.files['work/race_details.json'])),
                              catalogue(after['work/races.txt'],json.loads(after['work/race_details.json'])))

    def test_seven_concrete_changes_validate_and_keep_ids_prices_times_and_legacy(self):
        self.assertEqual(len(self.selected),7)
        after,_=self.patch();actual=self.changes(after)
        self.assertEqual(len(actual),7);self.assertFalse(validate(self.report,actual,self.b)[0])
        old=json.loads(self.files['work/race_details.json']);new=json.loads(after['work/race_details.json'])
        for name,detail in old.items():
            for before,target in zip(detail.get('slots',[]),new[name].get('slots',[])):
                for key in ('id','legacyKeys','price','date','time','audience'):
                    self.assertEqual(before.get(key),target.get(key),(name,key))
        self.assertEqual(after['work/distance_ids.json'],self.files['work/distance_ids.json'])
        relay=new[self.r[113]['name']]['slots'][1]
        self.assertEqual((relay['km'],relay['name']),(11.5,'Эстафета · 11,5 км на команду'))

    def test_any_selection_and_order_of_same_id_limit_and_km_is_executable(self):
        rows=[r for r in self.selected if r['race_id']==51 and r['proposal_evidence']['slot_id']==3]
        for chosen in (rows,rows[::-1],rows[:1],rows[1:]):
            after,changes=self.patch(chosen)
            self.assertEqual(len(changes),len(chosen))
            self.assertFalse(validate(self.report,self.changes(after),self.b)[0])
        self.assertEqual(len(decision_inbox(self.queue,self.report['day'],files=self.files,baselines=self.base)[0]),7)

    def test_rename_is_visible_and_bound_to_revision(self):
        row=next(r for r in self.selected if r['race_id']==113 and r['proposal_evidence']['slot_id']==2)
        self.assertIn('12 км на команду',change_value(row))
        self.assertIn('11,5 км на команду',change_value(row,True))
        changed=deepcopy(self.report)
        field=next(f for f in changed['document_schedules'][0]['fields'] if f.get('slot_id')==2)
        field['name_change']['new']='Another name'
        q,_=update_queue(changed,self.b,self.queue,{})
        self.assertNotEqual(q['entries'][row['id']]['revision'],row['revision'])
        with self.assertRaises(ValueError):confirm_revision([row],self.queue,changed,self.b)
        with self.assertRaises(ValueError):self.patch([q['entries'][row['id']]])

    def test_half_rename_wrong_name_or_unrelated_identity_change_cannot_validate(self):
        after,_=self.patch();details=json.loads(after['work/race_details.json'])
        relay=details[self.r[113]['name']]['slots'][1]
        relay['name']='Эстафета · 12 км на команду'
        half=dict(after);half['work/race_details.json']=json.dumps(details,ensure_ascii=False)
        self.assertTrue(validate(self.report,self.changes(half),self.b)[0])
        relay['name']='Arbitrary rename'
        with self.assertRaises(ValueError):self.changes(dict(after,**{'work/race_details.json':json.dumps(details,ensure_ascii=False)}))
        for key,value in [('audience','kids'),('relay',False),('nominalKm',11.5)]:
            changed=json.loads(after['work/race_details.json']);changed[self.r[113]['name']]['slots'][1][key]=value
            with self.assertRaises(ValueError):self.changes(dict(after,**{'work/race_details.json':json.dumps(changed,ensure_ascii=False)}))

    def test_missing_renaming_capability_or_changed_measurement_fails_closed(self):
        row=deepcopy(next(r for r in self.selected if r['race_id']==113 and r['proposal_evidence']['slot_id']==2))
        row['proposal_evidence'].pop('name_change')
        with self.assertRaises(ValueError):self.patch([row])
        for old,new in [('11 км 500 м','11 км 1500 м'),('11 км 500 м','11 км 600 м')]:
            parsed=extract_schedule(self.text[113].replace(old,new),self.r[113],self.p['113'])
            self.assertFalse(any(f.get('slot_id')==2 for f in parsed['fields']))

    def test_rejecting_proposals_keeps_all_calendar_and_registry_files(self):
        after,changes=build_patch(self.selected,'отклонить',self.files,self.base,'https://example.org/preview')
        self.assertEqual(changes,[])
        for path in ('work/races.txt','work/race_details.json','work/distance_ids.json'):
            self.assertEqual(after[path],self.files[path])

    def test_changed_course_length_binding_does_not_reuse_a_measurement_or_limit(self):
        for rid,sid in ((51,3),(113,2)):
            race=deepcopy(self.r[rid]);next(s for s in race['slots'] if s['id']==sid)['km']=99
            parsed=extract_schedule(self.text[rid],race,self.p[str(rid)])
            self.assertFalse(any(f.get('slot_id')==sid for f in parsed['fields']))

    def test_same_distance_and_name_on_next_scan_resolve_both_proposals(self):
        after,_=self.patch();details=json.loads(after['work/race_details.json'])
        b=deepcopy(self.b);r=self.r[113];b[r['name']]['slots']=details[r['name']]['slots']
        report=deepcopy(self.report);report['document_schedules']=report['document_schedules'][:1]
        report['document_schedules'][0]['fields']=extract_schedule(self.text[113],dict(b[r['name']],name=r['name']),self.p['113'])['fields']
        q,_=update_queue(report,b,self.queue,{})
        self.assertEqual([q['entries'][f'113:km:course-{i}']['status'] for i in (1,2)],['resolved','resolved'])

    def norilsk(self,after=False):
        b=deepcopy(self.b);race=b[self.r[51]['name']]
        if after:
            files,_=self.patch();race['slots']=json.loads(files['work/race_details.json'])[self.r[51]['name']]['slots']
            race['prices']={s['km']:s['price'] for s in race['slots'] if 'price' in s}
        return race,SOURCE_REGISTRY['myrace_events']['51'],BeautifulSoup((FIXTURES/'norilsk-activities-2027.html').read_text(encoding='utf-8'),'html.parser')

    def test_five_norilsk_prices_and_inventory_keep_ids_before_and_after_km_changes(self):
        for after in (False,True):
            race,event,page=self.norilsk(after)
            prices=myrace_prices(page,race,event['price_slots'],event['activity_ids'])
            self.assertEqual({p['slot_id'] for p in prices},{1,2,3,4,5})
            self.assertTrue(all(p['decision']=='unchanged' for p in prices))
            inventory=myrace_inventory(page,race,event)
            self.assertEqual({r['catalog_id'] for r in inventory['observed'] if r['catalog_id'] is not None},{1,2,3,4,5})

    def test_binding_rejects_unreviewed_km_names_ids_duplicates_and_age(self):
        for kind in ('km','name','id','duplicate','audience'):
            race,event,page=self.norilsk()
            if kind=='km':race['slots'][0]['km']=7
            if kind=='name':race['slots'][0]['name']='Changed identity'
            if kind=='id':race['slots'][0]['id']=99
            if kind=='duplicate':race['slots'].append(deepcopy(race['slots'][0]))
            if kind=='audience':race['slots'][0]['audience']='kids'
            with self.subTest(kind=kind),self.assertRaises(SourceError):myrace_prices(page,race,event['price_slots'],event['activity_ids'])

    def test_missing_or_duplicate_activity_is_not_a_price_confirmation(self):
        race,event,page=self.norilsk()
        row=page.select_one('.event-details-amount');row.decompose()
        with self.assertRaises(SourceError):myrace_prices(page,race,event['price_slots'],event['activity_ids'])
        race,event,page=self.norilsk();row=page.select_one('.event-details-amount');row.insert_after(deepcopy(row))
        with self.assertRaises(SourceError):myrace_prices(page,race,event['price_slots'],event['activity_ids'])

    def test_dagrun_platform_keeps_all_ids_after_two_equal_length_corrections(self):
        after,_=self.patch();race=deepcopy(self.r[113]);race['slots']=json.loads(after['work/race_details.json'])[race['name']]['slots'];race['distances']=[11.5]
        event=SOURCE_REGISTRY['platform_events']['113']
        fields=parse_russiarunning_api((FIXTURES/'dagrun-courses-2027.json').read_bytes(),race,code=event['code'],course_map=event['course_map'])
        self.assertFalse(any(f['decision']=='review' for f in fields if f['field'] in ('slot_start','course_binding','registration')))
        payload=json.loads((FIXTURES/'dagrun-courses-2027.json').read_bytes());payload['races'][0]['distance']=12
        fields=parse_russiarunning_api(json.dumps(payload).encode(),race,code=event['code'],course_map=event['course_map'])
        self.assertTrue(any(f['decision']=='review' for f in fields if f['field']=='slot_start'))

    def test_generic_document_title_needs_exact_pinned_bytes_and_url(self):
        stream=BytesIO()
        with ZipFile(stream,'w') as z:
            z.writestr('word/document.xml','<w:document xmlns:w="urn:word">'+''.join('<w:p><w:t>'+escape(line)+'</w:t></w:p>' for line in self.text[113].splitlines())+'</w:document>')
        raw=stream.getvalue();source=next(s for s in configured_sources(self.b) if s.key=='russiarunning-113')
        original=deepcopy(SOURCE_REGISTRY['document_identity'])
        for case in ('match','changed_sha','other_url'):
            identity=deepcopy(original);rule=identity['113']['documents'][0];rule['sha256']=sha256(raw).hexdigest()
            if case=='changed_sha':rule['sha256']='0'*64
            if case=='other_url':rule['url']='https://example.org/other.docx'
            report=dict(day='2026-12-09',snapshot='test',trigger='manual',status='complete',sources=[dict(source=source.key,race=source.race,url=source.url,
                checked_at='2026-12-09T13:00:00Z',fields=[make_field('regulation_links',[dict(url=self.p['113']['url'])],None,'current')])])
            with patch.dict(SOURCE_REGISTRY,document_identity=identity):update(report,{source.race:self.b[source.race]},{},{},loader=lambda *a:(raw,'application/octet-stream'))
            fields=[f for r in report['document_schedules'] for f in r['fields'] if f['field']=='km']
            self.assertEqual(len(fields),2 if case=='match' else 0,case)
