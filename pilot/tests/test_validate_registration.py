import unittest
from pilot.check_sources import configured_sources,load_baselines,make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.validate_draft_registration import changed_states,validate


class RegistrationDraftChecks(unittest.TestCase):
    def setUp(self):
        self.baselines=load_baselines();self.source=next(s for s in configured_sources(self.baselines) if s.key=='myrace-141')
        self.name=self.source.race
        self.result=dict(source=self.source.key,race=self.name,url=self.source.url,fields=[
            make_field('date_range',['2027-01-16']*2,['2027-01-16']*2,'date'),
            make_field('registration','open','unknown','Registration is open')])

    def test_changed_states_and_unsupported_deletion(self):
        self.assertEqual(changed_states({'A':{'state':'unknown'}},{'A':{'state':'open'}}),[('A','open')])
        with self.assertRaises(ValueError):changed_states({'A':{'state':'open'}},{'A':{}})

    def test_explicit_fresh_status_is_required(self):
        self.assertEqual(validate({'sources':[self.result]},[(self.name,'open')],self.baselines),[])
        self.result['fields'][1]=make_field('registration_signal','checkout_link',None,'link')
        self.assertTrue(validate({'sources':[self.result]},[(self.name,'open')],self.baselines))

    def test_new_date_or_changed_status_blocks_old_draft(self):
        self.result['fields'][0]['decision']='candidate'
        self.assertTrue(validate({'sources':[self.result]},[(self.name,'open')],self.baselines))
        self.result['fields'][0]['decision']='unchanged'
        self.result['fields'][1]['observed']='closed'
        self.assertTrue(validate({'sources':[self.result]},[(self.name,'open')],self.baselines))
