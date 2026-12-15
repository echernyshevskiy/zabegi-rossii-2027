from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines, make_field, parse_html_programme, parse_api_programme
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import update_queue
from pilot.scope_policy import legacy_scope


class ReviewedProgrammeTests(TestCase):
    def setUp(self):
        self.fixture=json.loads((Path(__file__).parent/'fixtures/review19-programmes.json').read_text(encoding='utf-8'))
        self.b=load_baselines();self.r={str(r['id']):dict(r,name=n) for n,r in self.b.items()}
        self.b[self.r['70']['name']]['dates']=['2027-04-24']*2
        self.r['70']['dates']=['2027-04-24']*2
        self.r['70']['slots'][0]['date']='2027-04-24'
        self.sources={s.key:s for s in configured_sources(self.b)}

    def parse(self,rid,html=None,race=None):
        return parse_html_programme(html or self.fixture[rid]['html'],race or self.r[rid],event=SOURCE_REGISTRY['html_programmes'][rid])

    def result(self,key,fields,at='2026-12-08T18:30:00Z'):
        s=self.sources[key]
        return dict(source=key,race=s.race,url=s.url,checked_at=at,fields=fields)

    def test_three_primary_programmes_confirm_four_original_time_questions(self):
        expected={'89':[(5,'2027-02-13 10:00')],'9':[(6,'2027-04-03 14:10')]*2,'10':[(5,'2027-04-03 10:20')]}
        for rid,times in expected.items():
            fields=self.parse(rid)
            self.assertEqual([(f['slot_id'],f['observed']) for f in fields if f['field']=='slot_start'],times)
            self.assertTrue(all(f['decision']=='unchanged' for f in fields))

    def test_changed_time_is_read_from_source_and_wrong_year_or_binding_never_confirms(self):
        changed=self.fixture['89']['html'].replace('10:00','10:07')
        self.assertEqual(next(f['observed'] for f in self.parse('89',changed) if f['field']=='slot_start'),'2027-02-13 10:07')
        wrong=self.fixture['89']['html'].replace('2027','2026')
        with self.assertRaises(ValueError):self.parse('89',wrong)
        race=deepcopy(self.r['9']);next(s for s in race['slots'] if s['id']==6)['km']=1.3
        self.assertFalse(any(f['field']=='slot_start' and f['decision']=='unchanged' for f in self.parse('9',race=race)))

    def test_missing_duplicate_conflicting_or_other_day_programme_fails_closed(self):
        for html in [self.fixture['89']['html'].replace('class="schedule"','class="other"'),
                     self.fixture['89']['html']+'<div class="schedule">10:00 старт</div>']:
            with self.assertRaises(ValueError):self.parse('89',html)
        html=self.fixture['89']['html'].replace('</div>',' 11:00– старт дистанции 1 км;</div>')
        self.assertFalse(any(f['field']=='slot_start' and f['decision']=='unchanged' for f in self.parse('89',html)))
        other=self.fixture['9']['html'].replace('03.04.2027','02.04.2027')
        self.assertFalse(any(f['field']=='slot_start' and f['decision']=='unchanged' for f in self.parse('9',other)))

    def test_api_programme_confirms_scarlet_and_requires_matching_code_and_explicit_day(self):
        e=SOURCE_REGISTRY['api_programmes']['119'];payload=self.fixture['119']['payload']
        fields=parse_api_programme(json.dumps(payload),self.r['119'],event=e)
        self.assertEqual({f['slot_id']:f['observed'] for f in fields if f['field']=='slot_start'},
                         {1:'2027-06-27 11:35',8:'2027-06-27 11:30'})
        for kind in ['code','day','no_date','multi_day']:
            p=deepcopy(payload)
            if kind=='code':p['code']='other'
            elif kind=='day':p['programHtml']=p['programHtml'].replace('27 июня','28 июня')
            elif kind=='no_date':p['programHtml']=p['programHtml'].replace('Тайминг мероприятия','Расписание')
            else:p['endDate']='2027-06-28T23:00:00'
            with self.subTest(kind=kind),self.assertRaises(ValueError):parse_api_programme(json.dumps(p),self.r['119'],event=e)

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_legacy_shirt_key_resolves_only_for_same_explicit_id_current_value_and_fresh_programme(self):
        original=self.fixture['legacy7'];key=original['id']
        for kind in ['good','unknown_id','other_id','other_current','older_source','wrong_url']:
            old=deepcopy(original)
            if kind=='unknown_id':old['observations'][0]['slot_id']=None
            elif kind=='other_id':old['observations'][0]['slot_id']=7
            elif kind=='other_current':old['current']='2027-04-03 14:11'
            r=self.result('programme-9',self.parse('9'),at='2026-12-07T18:00:00Z' if kind=='older_source' else '2026-12-08T18:30:00Z')
            if kind=='wrong_url':r['url']='https://example.org/forged'
            q,fresh=update_queue(dict(sources=[r]),self.b,dict(version=1,entries={key:old}),{})
            self.assertEqual(q['entries'][key]['status'],'resolved' if kind=='good' else 'pending',kind)
            self.assertEqual(original,self.fixture['legacy7'])

    def test_kazan_rule_is_scoped_to_the_reviewed_article_and_exact_date(self):
        old=self.fixture['legacy11'];key=old['id'];name=self.r['17']['name']
        for kind in ['reviewed','new_date','other_article']:
            lead=dict(date='2027-04-29' if kind=='new_date' else '2027-04-30',
                      link='https://example.org/other' if kind=='other_article' else old['observations'][0]['url'],
                      category='date_conflict',race_id=17,name=old['race'],possible_matches=[name],place='Казань',distances='10 км')
            r=self.result('marathonec',[make_field('race_lead',lead,None,'discovery')])
            q,_=update_queue(dict(sources=[r]),self.b,dict(version=1,entries={key:deepcopy(old)}),{})
            self.assertEqual(q['entries'][key]['status'],'resolved' if kind=='reviewed' else 'pending',kind)

    def test_chocolate_move_is_one_exact_day_change_with_preserved_times_ids_and_keys(self):
        from pilot.catalog_patch import apply_field
        from pilot.validate_draft_courses import changed_fields,validate
        fields=self.parse('70')
        r=self.result('programme-70',fields)
        q,_=update_queue(dict(sources=[r]),self.b,{}, {})
        row=q['entries']['70:date_range:event']
        detail=dict(slots=deepcopy(self.r['70']['slots']))
        old=deepcopy(detail);columns=['70','04-24','']+['']*12
        self.assertTrue(apply_field(row,columns,detail,self.r['70']))
        self.assertEqual(detail['slots'][0]['date'],'2027-04-18')
        for key in ('id','km','name','time','price','legacyKeys'):
            self.assertEqual(detail['slots'][0].get(key),old['slots'][0].get(key))
        before={70:dict(self.r['70'],slots=old['slots'])}
        after={70:dict(self.r['70'],dates=['2027-04-18']*2,slots=detail['slots'])}
        changes=changed_fields(before,after)
        self.assertEqual({c['field'] for c in changes},{'date_range'})
        self.assertEqual(validate(dict(day='2026-12-08',sources=[r]),changes,self.b)[0],[])
        old_style=deepcopy(row);old_style['proposal_evidence'].pop('move_single_day_courses')
        self.assertFalse(apply_field(old_style,columns,deepcopy(old),self.r['70']))

    def test_chocolate_stale_schedule_unmapped_course_and_changed_clock_cannot_be_moved(self):
        from pilot.catalog_patch import apply_field
        wrong=self.fixture['70']['html'].replace('18.04.2027','24.04.2027')
        with self.assertRaises(ValueError):self.parse('70',wrong)
        for kind in ('other_clock','unmapped','old_day'):
            r=self.result('programme-70',self.parse('70'))
            q,_=update_queue(dict(sources=[r]),self.b,{}, {})
            row=q['entries']['70:date_range:event']
            detail=dict(slots=deepcopy(self.r['70']['slots']))
            if kind=='other_clock':row['proposal_evidence']['shift_times']['1']='12:20'
            elif kind=='unmapped':detail['slots'].append(dict(detail['slots'][0],id=2))
            else:detail['slots'][0]['date']='2027-04-23'
            old=deepcopy(detail)
            self.assertFalse(apply_field(row,['70','04-24','']+['']*12,detail,self.r['70']))
            self.assertEqual(detail,old)

    def test_day_move_capability_and_confirmed_clock_are_part_of_the_question_revision(self):
        r=self.result('programme-70',self.parse('70'))
        q,_=update_queue(dict(sources=[r]),self.b,{}, {})
        key='70:date_range:event';revision=q['entries'][key]['revision']
        for kind in ('clock','flag'):
            changed=deepcopy(r)
            if kind=='clock':changed['fields'][0]['shift_times']['1']='12:20'
            else:changed['fields'][0].pop('move_single_day_courses')
            updated,_=update_queue(dict(sources=[changed]),self.b,q,{})
            self.assertNotEqual(updated['entries'][key]['revision'],revision)
