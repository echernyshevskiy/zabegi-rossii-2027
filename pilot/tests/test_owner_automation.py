"""Report regressions: configured checks must not overstate automatic publication."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from pilot.check_sources import Source
from pilot.owner_automation import build, render, priority_rows, generate, auto_capable


class OwnerAutomationTests(unittest.TestCase):
    def data(self,enabled='on'):
        rows=[dict(id=1,name='Race',organizer='Org',reg_url='https://events.run-rus.com/event/x'),
              dict(id=2,name='Other',organizer='Alias',reg_url=None)]
        baselines={r['name']:dict(id=r['id'],slots=[dict(id=r['id'],km=10,price=1000)]) for r in rows}
        sources=[Source('russiarunning','Race','https://reg.russiarunning.com/api/x','application/json',None,
                        ('date_range','registration','price_rub','slot_start'))]
        config=dict(aliases={'Alias':'Org'},minimum_races=2,include=[],exclude=[],rule='По числу стартов',notes={})
        return build(rows,baselines,sources,{},config,day='2026-12-10',enabled=enabled,
                     queue=dict(entries={'new':dict(status='pending',category='new',field='date_range'),
                                         'date':dict(status='pending',category='review',field='date_range')}))

    def test_date_and_price_reader_do_not_imply_auto_apply(self):
        d=self.data()
        self.assertEqual(d['counts']['dates'],dict(auto=1,proposal=0,untracked=1))
        self.assertEqual(d['counts']['prices']['auto'],1) # one bound primary source now suffices
        self.assertEqual(d['counts']['times']['auto'],1) # documents no longer block primary facts
        self.assertEqual(d['counts']['registration']['auto'],1)
        for row in d['counts'].values():self.assertEqual(sum(row.values()),2)

    def test_switch_off_or_unknown_does_not_claim_automatic_updates(self):
        for value in ('off','unknown',''):
            self.assertTrue(all(r['auto']==0 for r in self.data(value)['counts'].values()))

    def test_shared_platform_domains_and_organizer_aliases_are_not_double_counted(self):
        d=self.data();p=next(r for r in d['platforms'] if r['name']=='RussiaRunning')
        self.assertEqual((p['count'],p['read'],p['registration']),(1,1,1))
        self.assertEqual(len(d['organizers']),1)
        self.assertTrue(d['organizers'][0]['tier'])
        self.assertEqual(sum(p['count'] for p in d['platforms']),d['total'])

    def test_discovery_dates_are_not_reported_as_existing_event_date_changes(self):
        text=render(self.data())
        self.assertIn('находки новых стартов: **1**; расхождения дат: **1**',text)
        self.assertIn('Полные карточки площадок и организаторов уровня А',text)

    def test_explicit_exclusion_and_unknown_priority(self):
        d=self.data();rows=[r for g in d['organizers'] for r in g['races']]
        config=deepcopy(d['config']);config['exclude']=['Org']
        self.assertFalse(priority_rows(rows,config)[0]['tier'])
        config['include']=['Missing']
        with self.assertRaises(ValueError):priority_rows(rows,config)

    def test_real_catalogue_generation_is_offline_and_covers_all_races(self):
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)/'OWNER-AUTOMATION.md'
            d=generate(output,enabled='off',day='2026-12-10')
            import json
            from pilot.check_sources import ROOT
            details=json.loads((ROOT/'work/race_details.json').read_text(encoding='utf-8-sig'))
            expected=sum(bool(line and not line.startswith('#') and not details.get(line.split('|')[8],{}).get('retiredRace')) for line in (ROOT/'work/races.txt').read_text(encoding='utf-8-sig').splitlines())
            self.assertEqual(d['total'],expected)
            for row in d['counts'].values():self.assertEqual(sum(row.values()),expected)
            self.assertGreaterEqual(d['counts']['prices']['proposal'],95) # per-course platform readers; no requirement that all current prices are published
            self.assertIn('Число находок неизвестно',output.read_text(encoding='utf-8'))

    def test_empty_unrelated_course_does_not_make_document_updates_automatic(self):
        source=Source('regulation-schedule-1','Race','https://example.org/rules','text/plain',None,('slot_start',))
        race=dict(id=1,slots=[dict(id=1,time='10:00'),dict(id=2)])
        profile={'1':dict(times=[dict(slot_id=1)])}
        self.assertFalse(auto_capable('times',[source],race,{},profile))
        profile['1']['times'].append(dict(slot_id=2))
        self.assertFalse(auto_capable('times',[source],race,{},profile)) # auxiliary documents alone do not publish
        # A PDF reader outside the verified-document route cannot auto-apply.
        source=Source('rules','Race','https://example.org/rules','application/pdf',None,('slot_start',))
        self.assertFalse(auto_capable('times',[source],race,{},profile))

    def test_shared_registry_keeps_real_coorganizers_and_deduplicates_brand_legal_aliases(self):
        rows=[dict(id=1,name='One',organizer='Лига Героев / Красмарафон'),
              dict(id=2,name='Two',organizer='Красмарафон'),
              dict(id=3,name='Three',organizer='IRONSTAR / ООО «Архитектура спорта»')]
        config=dict(aliases={},minimum_races=2,include=[],exclude=[],notes={})
        groups={r['name']:r for r in priority_rows(rows,config)}
        self.assertEqual([r['id'] for r in groups['Красмарафон']['races']],[1,2])
        self.assertEqual(len(groups['Лига Героев']['races']),1)
        self.assertEqual(len(groups['IRONSTAR']['races']),1)
        tiers={r['id'] for group in groups.values() if group['tier'] for r in group['races']}
        self.assertEqual(tiers,{1,2})

    def test_owner_organizer_counts_match_the_site_registry_and_detail_overrides(self):
        import csv,json
        from work.organizer_data import OrganizerRegistry,statistics
        root=Path(__file__).parents[2]
        details=json.loads((root/'work/race_details.json').read_text(encoding='utf-8-sig'))
        rows=[];registry=OrganizerRegistry.load()
        for row in csv.reader((root/'work/races.txt').read_text(encoding='utf-8-sig').splitlines(),delimiter='|'):
            if row and not row[0].startswith('#'):
                record=dict(id=int(row[0]),name=row[8],org=details.get(row[8],{}).get('organizer',row[10]))
                registry.apply(record);rows.append(record)
        expected=statistics(rows)
        with tempfile.TemporaryDirectory() as folder:
            report=generate(Path(folder)/'OWNER-AUTOMATION.md',enabled='on')
        actual={g['name']:sorted(r['id'] for r in g['races']) for g in report['organizers'] if g['name']!='Не указан'}
        self.assertEqual(actual,{r['name']:r['race_ids'] for r in expected['organizers']})
        missing=[g for g in report['organizers'] if g['name']=='Не указан']
        self.assertEqual(sorted(r['id'] for g in missing for r in g['races']),
                         sorted(r['id'] for r in expected['missing_organizer']))
        self.assertTrue(all(not g['tier'] for g in missing))

    def test_weekly_report_pr_cannot_merge_or_modify_catalogue(self):
        workflow=(Path(__file__).parents[2]/'.github/workflows/owner-automation-report.yml').read_text(encoding='utf-8')
        self.assertIn('workflows: [Weekly calendar review]',workflow)
        self.assertIn('ref: main',workflow)
        self.assertIn('git add -- OWNER-AUTOMATION.md',workflow)
        self.assertNotIn('gh pr merge',workflow)
        self.assertNotIn('issues: write',workflow)
        self.assertNotIn('permission-actions:',workflow)
        self.assertIn('permission-pull-requests: write',workflow)


if __name__=='__main__':unittest.main()
