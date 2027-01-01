import unittest
from datetime import date
from unittest.mock import patch

from pilot.check_sources import Source, make_field
from pilot.field_coverage import build_coverage, render_coverage
from pilot.field_freshness import update_freshness


class CoverageChecks(unittest.TestCase):
    def race(self, **changes):
        return dict(id=900, dates=['2027-05-01']*2, state='open', distances=[5,10],
                    slots=[{'id':1,'km':5,'time':'10:00','price':0}, {'id':2,'km':10}],
                    **changes)

    def fact(self, field, value, *, source='test', at='2026-12-07T06:00:00+00:00',
             confirmed=True, url='https://example.org/race', **extra):
        return dict(race_id=900, target=f'900:{field}:event', field=field, subject='event',
                    source=source, url=url, rank=2, slot_km=None, slot_day=None,
                    last_observed={'value':value,'at':at},
                    last_confirmed={'value':value,'at':at} if confirmed else None, **extra)

    def build(self, checks, facts=(), *, race=None, results=(), queue=None, documents=None, today=date(2026,12,7)):
        source=Source('test','Example','https://example.org/race','text/html',None,checks)
        with patch('pilot.field_coverage.configured_sources',return_value=[source]), patch(
                'pilot.field_coverage.reviewed_regulations',return_value=documents or {}):
            return build_coverage({'fields':{str(i):f for i,f in enumerate(facts)}},
                                  {'Example':race or self.race()}, {'sources':list(results)}, queue or {},today)

    def test_date_only_does_not_imply_other_field_coverage(self):
        c=self.build(('date_range',),[self.fact('date_range',['2027-05-01']*2)])
        fields=c['races'][0]['fields']
        self.assertEqual(fields['dates']['status'],'fresh')
        self.assertEqual(fields['prices']['status'],'unmonitored')
        self.assertEqual(fields['times']['status'],'unmonitored')
        self.assertEqual(c['summary']['dates']['configured'],1)
        self.assertEqual(c['summary']['prices']['configured'],0)
        self.assertIn('Нет автоматики',render_coverage(c))

    def test_registration_signal_and_manual_confirmation_are_not_automatic(self):
        manual=self.fact('registration','open',source='manual')
        result=dict(source='test',url='https://example.org/race',checked_at='2026-12-07T06:00:00Z',
                    fields=[{'field':'registration_signal','observed':'checkout_link'}])
        c=self.build(('registration',),[manual],results=[result])
        cell=c['races'][0]['fields']['registration']
        self.assertEqual(cell['fresh'],0)
        self.assertEqual(cell['status'],'unconfirmed')
        self.assertEqual(cell['signal_sources'],['test'])
        self.assertIn('вручную 2026-12-07',render_coverage(c))

    def test_missing_course_values_stay_in_denominator_and_free_price_is_known(self):
        timing=self.fact('slot_start','2027-05-01 10:00')
        timing.update(slot_id=1,slot_km=5,slot_day='2027-05-01')
        price=self.fact('price_rub',0);price['slot_km']=5;price['slot_id']=1
        c=self.build(('slot_start','price_rub'),[timing,price])
        cells=c['races'][0]['fields']
        for key in ['times','prices']:
            self.assertEqual((cells[key]['known'],cells[key]['fresh'],cells[key]['total']),(1,1,2))
            self.assertEqual(cells[key]['status'],'partial')
        self.assertIn('свежие 1/2, в базе 1/2',render_coverage(c))

    def test_failure_does_not_renew_old_confirmation_and_old_source_url_is_ignored(self):
        old=self.fact('date_range',['2027-05-01']*2,at='2026-11-28T06:00:00Z')
        error=dict(source='test',url='https://example.org/race',checked_at='2026-12-07T06:00:00Z',error='timeout')
        cell=self.build(('date_range',),[old],results=[error])['races'][0]['fields']['dates']
        self.assertEqual(cell['status'],'stale')
        self.assertEqual(cell['oldest_confirmation'],'2026-11-28')
        self.assertEqual(cell['errors'],['test'])
        old['url']='https://example.org/last-year'
        cell=self.build(('date_range',),[old])['races'][0]['fields']['dates']
        self.assertEqual(cell['confirmed'],0)

    def test_ambiguous_same_length_prices_cannot_confirm_two_courses(self):
        race=self.race();race['slots']=[{'id':1,'km':5,'price':1000},{'id':2,'km':5,'price':1000}]
        fact=self.fact('price_rub',1000);fact['slot_km']=5
        cell=self.build(('price_rub',),[fact],race=race)['races'][0]['fields']['prices']
        self.assertEqual((cell['known'],cell['fresh'],cell['total']),(2,0,2))

    def test_coverage_records_only_prices_applicable_when_read(self):
        race = self.race()
        for slot in race['slots']:
            slot['price'] = 2800
        source = Source('test', 'Example', 'https://example.org/race', 'text/html', None, ('price_rub',))

        def tariff(sid, amount, **period):
            slot = race['slots'][sid - 1]
            return dict(make_field('price_rub', amount, slot['price'], 'tariff', f"{slot['km']} км"),
                        slot_id=sid, slot_km=slot['km'], **period)

        # The source sends the current price and other published periods together.
        # 21:00 UTC is already the next day in Moscow.
        result = dict(source=source.key, race=source.race, url=source.url,
                      checked_at='2026-12-06T21:00:00Z', fields=[
                          tariff(1, 2800),
                          tariff(1, 3100, valid_from='2026-12-08', valid_through='2027-01-15'),
                          tariff(1, 2500, valid_through='2026-12-06'),
                          tariff(1, 3200, valid_from='2026-12-01', valid_through='invalid'),
                          tariff(2, 2700, valid_through='2026-12-07'),
                          tariff(2, 2800, valid_from='2026-12-08'),
                      ])
        with patch('pilot.field_freshness.configured_sources', return_value=[source]):
            freshness = update_freshness({'sources': [result]}, {'Example': race}, {}, {})
        # Rebuilding coverage on a later day must not promote a tariff that was
        # still in the future when the response was read.
        cell = self.build(source.checks, freshness['fields'].values(), race=race,
                          today=date(2026, 12, 8))['races'][0]['fields']['prices']
        first, second = cell['units']
        self.assertEqual(cell['fresh'], 1)
        self.assertEqual(first['confirmed_on'], '2026-12-07')
        self.assertFalse(first['conflict'])
        self.assertIsNone(second['confirmed_on'])
        self.assertTrue(second['conflict'])
        self.assertEqual(second['evidence'][0]['last_observed']['value'], 2700)

    def test_midnight_and_unknown_lineup_are_not_misrepresented(self):
        race=self.race();race['slots'][0]['time']='00:00'
        cell=self.build(('slot_start',),race=race)['races'][0]['fields']['times']
        self.assertEqual(cell['known'],1)
        self.assertEqual(cell['fresh'],0)
        race['slots']=[];race['distances']=[]
        cells=self.build(('slot_start','distances_km'),race=race)['races'][0]['fields']
        self.assertEqual(cells['times']['total'],1)
        self.assertEqual(cells['distances']['status'],'missing')

    def test_link_alone_is_not_document_reading_or_revision_verification(self):
        race=self.race();race['regulation_url']='https://example.org/rules.pdf'
        cell=self.build((),race=race)['races'][0]['fields']['regulations']
        self.assertTrue(cell['link_present'])
        self.assertEqual(cell['status'],'unmonitored')
        self.assertIsNone(cell['last_read'])
        self.assertFalse(cell['revision_checked'])

    def test_partial_length_facts_do_not_claim_a_full_list(self):
        race=self.race();race['slots'][0]['name']='Short'
        fact=self.fact('km',5);fact['subject']='Short';fact['slot_id']=1
        cell=self.build(('km',),[fact],race=race)['races'][0]['fields']['distances']
        self.assertEqual((cell['fresh'],cell['total']),(1,2))
        self.assertIsNone(cell['full_list_confirmed_on'])

    def test_matching_known_courses_is_separate_from_checking_full_composition(self):
        fact=self.fact('lineup',[5,10])
        cell=self.build(('lineup',),[fact])['races'][0]['fields']['distances']
        self.assertEqual(cell['status'],'matched')
        self.assertEqual(cell['fresh'],0)
        self.assertEqual(cell['matched_units'],2)
        self.assertIsNone(cell['full_list_confirmed_on'])

    def test_status_counts_partition_all_races(self):
        coverage=self.build(('date_range',))
        for field, summary in coverage['summary'].items():
            self.assertEqual(sum(summary['statuses'].values()),coverage['races_count'],field)

    def test_dismissed_discrepancy_keeps_editorial_context_without_new_queue_issue(self):
        fact=self.fact('date_range',['2027-05-02']*2,confirmed=False)
        queue={'entries':{'decision':dict(id='decision',race_id=900,field='date_range',status='dismissed',
                                         decision_note='В программе два дня',decision_url='https://example.org/programme')}}
        coverage=self.build(('date_range',),[fact],queue=queue)
        cell=coverage['races'][0]['fields']['dates']
        self.assertEqual(cell['status'],'review')
        self.assertEqual(cell['issues'],[])
        self.assertIn('есть решение редактора',render_coverage(coverage))

    def test_changed_document_marks_its_schedule_for_review_without_erasing_history(self):
        source=Source('regulation-900','Example','https://example.org/race','application/pdf',None,('regulation_revision',))
        fact=self.fact('slot_start','2027-05-01 10:00',source=source.key)
        fact.update(slot_id=1,slot_km=5,slot_day='2027-05-01')
        report={'sources':[dict(source=source.key,url=source.url,regulation_current=False,fields=[])]}
        documents={'900':{'sha256':'a'*64,'facts':[{'field':'slot_start'}]}}
        with patch('pilot.field_coverage.configured_sources',return_value=[source]), patch(
                'pilot.field_coverage.reviewed_regulations',return_value=documents):
            coverage=build_coverage({'fields':{'time':fact}}, {'Example':self.race()},report,{},date(2026,12,7))
        cells=coverage['races'][0]['fields']
        self.assertEqual(cells['times']['fresh'],1)
        self.assertEqual(cells['times']['status'],'review')
        self.assertEqual(cells['times']['oldest_confirmation'],'2026-12-07')
        self.assertEqual(cells['regulations']['status'],'review')
