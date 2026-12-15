"""Same-length child/adult tickets keep their permanent IDs through PR validation."""
from copy import deepcopy
from unittest import TestCase
from pilot.check_sources import load_baselines,configured_sources
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.validate_draft_prices import changed_prices,validate,validate_price_dates


class PriceValidationIds(TestCase):
    def setUp(self):
        self.baselines=load_baselines()
        self.name=next(n for n,r in self.baselines.items() if r['id']==27)
        self.source=next(s for s in configured_sources(self.baselines) if s.key=='russiarunning-commerce-27')
        self.changes=[(self.name,2,1,900),(self.name,3,1,1000)]
        self.report=dict(day='2026-12-11',sources=[dict(source=self.source.key,race=self.name,url=self.source.url,
            checked_at='2026-12-11T11:00:00+00:00',fields=[
                dict(field='date_range',observed=self.baselines[self.name]['dates'],decision='unchanged'),
                *[dict(field='price_rub',slot_id=sid,slot_km=1,observed=amount,decision='candidate',explicit=True)
                  for sid,amount in [(2,900),(3,1000)]]])])

    def test_changed_prices_carries_both_ids_through_the_real_diff_contract(self):
        before={self.name:dict(slots=[dict(id=2,km=1),dict(id=3,km=1)])}
        after=deepcopy(before)
        for slot,amount in zip(after[self.name]['slots'],[900,1000]):slot['price']=amount
        changes=changed_prices(before,after)
        self.assertEqual(changes,self.changes)
        self.assertEqual(validate(self.report,changes,self.baselines),[])

    def test_swapping_prices_or_using_another_id_or_length_is_rejected(self):
        for changes in ([(self.name,2,1,1000),(self.name,3,1,900)],
                        [(self.name,99,1,900)],[(self.name,2,5,900)]):
            with self.subTest(changes=changes):self.assertEqual(len(validate(self.report,changes,self.baselines)),len(changes))

    def test_one_ticket_cannot_confirm_the_other_even_when_prices_match(self):
        self.report['sources'][0]['fields'].pop()
        self.assertTrue(validate(self.report,[(self.name,3,1,900)],self.baselines))
        self.assertEqual(validate(self.report,[(self.name,2,1,900)],self.baselines),[])

    def test_missing_id_and_length_only_changes_fail_closed_for_duplicate_lengths(self):
        for f in self.report['sources'][0]['fields']:f.pop('slot_id',None)
        self.assertEqual(len(validate(self.report,self.changes,self.baselines)),2)
        self.assertTrue(validate(self.report,[(self.name,1,900)],self.baselines))

    def test_same_length_tariff_expiries_require_the_matching_ticket(self):
        for f in self.report['sources'][0]['fields']:
            if f['field']=='price_rub':f.update(tariff_verified=True,valid_through='2027-01-31')
        dates=[(self.name,2,1,900,'2027-01-31'),(self.name,3,1,1000,'2027-01-31')]
        self.assertEqual(validate_price_dates(self.report,dates,self.baselines),[])
        self.assertTrue(validate_price_dates(self.report,[(self.name,3,1,1000,'2027-02-01')],self.baselines))
