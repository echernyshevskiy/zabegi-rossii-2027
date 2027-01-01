"""Tier-A recovery and exact public prices; unknown values never count as fresh."""
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock,Mock,patch
from urllib.error import URLError
from bs4 import BeautifulSoup

from pilot import tier_monitor as health
from pilot.check_sources import configured_sources,load_baselines,Source,check_source,is_temporary,SOURCE_REGISTRY,parse_myrace as legacy_myrace
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.commercial import parse_myrace,parse_golden
from pilot.ironstar_prices import parse as ironstar
from pilot.tests.test_commercial import B,NAMES,NOW,baseline,event,prices
from pilot.tests import test_commercial as commercial_tests
from pilot.tests.test_source_transport import Clock
from pilot.source_transport import Transport

FIX=Path(__file__).parent/'fixtures/tier-a'


class BoundedRecovery(TestCase):
    def test_single_waiting_probe_per_host_and_run(self):
        clock=Clock();policy=Transport(clock=clock.time,sleep=clock.sleep)
        for _ in range(2):
            with self.assertRaises(URLError),policy.request('https://goldenultra.ru/a',temporary=is_temporary):raise URLError(TimeoutError())
        self.assertTrue(policy.recover('https://goldenultra.ru/b'))
        self.assertEqual(sum(clock.waits),61)
        with policy.request('https://goldenultra.ru/b',temporary=is_temporary):pass
        for _ in range(2):
            with self.assertRaises(URLError),policy.request('https://goldenultra.ru/a',temporary=is_temporary):raise URLError(TimeoutError())
        self.assertFalse(policy.recover('https://goldenultra.ru/c'))
        policy.reset();self.assertFalse(policy.recovered_hosts)

    def test_long_pause_and_unrelated_host_never_wait(self):
        clock=Clock();policy=Transport(clock=clock.time,sleep=clock.sleep)
        policy.blocked_until['goldenultra.ru']=121
        self.assertFalse(policy.recover('https://goldenultra.ru/a'))
        self.assertFalse(policy.recover('https://other.example/a'))
        self.assertFalse(clock.waits)

    def test_source_after_transient_failures_can_read_after_cooldown(self):
        clock=Clock();policy=Transport(clock=clock.time,sleep=clock.sleep)
        response=MagicMock();response.__enter__.return_value=response
        response.status=200;response.headers.get_content_type.return_value='text/html';response.headers.get.return_value=None;response.read.return_value=b'fresh'
        opener=Mock();opener.open.side_effect=[URLError(TimeoutError()),URLError(TimeoutError()),response]
        field=dict(field='registration',observed='open',decision='candidate')
        source=Source('first',None,'https://goldenultra.ru/a','text/html',lambda *_:[field],('registration',))
        with patch('pilot.check_sources.TRANSPORT',policy),patch('pilot.check_sources.source_opener',return_value=opener),patch('pilot.check_sources.time.sleep',side_effect=clock.sleep):
            first=check_source(source,{},None);recovered=check_source(source,{},None)
        self.assertEqual(first['status'],'error');self.assertNotIn('error',recovered)
        self.assertEqual(recovered['fields'],[field]);self.assertEqual(opener.open.call_count,3)


class ReviewedMyracePrices(TestCase):
    def fields(self,rid,source):return parse_myrace((FIX/source).read_bytes(),baseline(rid),event=event(rid),today=NOW.date())

    def test_nominal_labels_remain_bound_to_reviewed_course_lengths_and_ids(self):
        for rid,file in [(7,'myrace-2206.source'),(19,'myrace-1900.source')]:
            fs=prices(self.fields(rid,file));adult={s['id'] for s in baseline(rid)['slots'] if s.get('audience')!='kids'}
            self.assertEqual({f['slot_id'] for f in fs},adult)
        fs=prices(self.fields(7,'myrace-2206.source'))
        self.assertEqual({f['slot_km'] for f in fs},{10.3,21.4,33,52})
        changed=deepcopy(baseline(7));changed['slots'][0]['km']=11
        with self.assertRaises(ValueError):parse_myrace((FIX/'myrace-2206.source').read_bytes(),changed,event=event(7))

    def test_reviewed_spelling_alias_restores_same_dagestan_course(self):
        raw=(FIX/'myrace-2062.source').read_bytes();fs=prices(parse_myrace(raw,baseline(11),event=event(11)))
        self.assertEqual({f['slot_id'] for f in fs},set(range(1,8)))
        legacy=legacy_myrace(raw,baseline(11),event=SOURCE_REGISTRY['myrace_events']['11'])
        inventory=next(f for f in legacy if f['field']=='course_inventory')['observed']
        self.assertEqual(next(c['catalog_id'] for c in inventory if c['name']=='RUGUDZHA 55'),5)
        unknown=legacy_myrace(raw.replace(b'RUGUDZHA 55',b'UNREVIEWED 55'),baseline(11),event=SOURCE_REGISTRY['myrace_events']['11'])
        inventory=next(f for f in unknown if f['field']=='course_inventory')['observed']
        self.assertFalse(any(c.get('catalog_id')==5 for c in inventory))

    def test_adult_three_km_does_not_take_child_three_km_price(self):
        fs=prices(self.fields(15,'myrace-2255.source'))
        self.assertEqual(next(f['observed'] for f in fs if f['slot_id']==4),1650)
        self.assertNotIn(1250,[f['observed'] for f in fs])

    def test_free_activity_is_an_explicit_zero_not_missing_price(self):
        fs=prices(self.fields(55,'myrace-2144.source'))
        free=next(f for f in fs if f['slot_id']==1)
        self.assertEqual(free['observed'],0);self.assertEqual(free['slot_km'],2.5)
        self.assertNotIn(11,{f['slot_id'] for f in fs})  # The unlisted 180 km programme remains unconfirmed.


class RussiaRunningTicketScope(TestCase):
    def test_disabled_and_team_tickets_do_not_override_individual_fee(self):
        from pilot.commercial import parse_rr_api
        from pilot.check_sources import parse_russiarunning_api
        meta=json.loads(commercial_tests.data(12));fees=json.loads(commercial_tests.receipt(12))
        fields=parse_russiarunning_api(json.dumps(meta),baseline(12),code=event(12)['code'],now=NOW)
        inventory=next(f['observed'] for f in fields if f['field']=='course_inventory')
        inventory.append(dict(code='alternate',name='5 km',km=5,catalog_id=1))
        extra=dict(meta['races'][0],code='alternate',id='alternate-ticket',name='5 km')
        meta['races'].append(extra)
        batch=next(b for b in fees if b['EventId']==meta['id'])
        batch['RacePrices'].append(dict(RaceId='alternate-ticket',Price=9000,PriceRuleType=0))
        def read():
            with patch('pilot.check_sources.parse_russiarunning_api',return_value=fields):
                return parse_rr_api(json.dumps(fees),baseline(12),event=dict(event(12),event_id=meta['id']),companion=json.dumps(meta),now=NOW)
        # Two active individual tickets with different amounts stay ambiguous.
        self.assertNotIn(1,{f['slot_id'] for f in prices(read())})
        extra['disableRegistration']=True
        self.assertEqual(next(f['observed'] for f in prices(read()) if f['slot_id']==1),2600)
        extra['disableRegistration']=False;extra['name']='Team 5 km'
        self.assertEqual(next(f['observed'] for f in prices(read()) if f['slot_id']==1),2600)


class GoldenBindings(TestCase):
    def test_bilingual_individual_rows_cover_all_adult_ids_without_expo_prices(self):
        for rid,file in [(22,'golden-bud.source'),(77,'golden-wbu.source')]:
            fs=prices(parse_golden((FIX/file).read_bytes(),baseline(rid),event=event(rid),today=NOW.date()))
            self.assertTrue({s['id'] for s in baseline(rid)['slots'] if s.get('audience')!='kids'}<={f['slot_id'] for f in fs})
        fs=prices(parse_golden((FIX/'golden-bud.source').read_bytes(),baseline(22),event=event(22),today=NOW.date()))
        self.assertEqual(next(f['observed'] for f in fs if f['slot_id']==1),3000)


class IronstarOffers(TestCase):
    def raw(self):return (FIX/'ironlady.source').read_bytes()
    def options(self):return dict(title=NAMES[161],url='https://iron-star.com/event/ironlady-nizhniy-novgorod-2027')
    def parse(self,data=None,b=None):return ironstar(data or self.raw(),b or baseline(161),event=self.options(),now=NOW)
    def changed(self,kind,field,new):
        p=BeautifulSoup(self.raw(),'html.parser');tag=p.select_one('#__NUXT_DATA__');a=json.loads(tag.string)
        obj=next(o for o in a if isinstance(o,dict) and '__typename' in o and a[o['__typename']]==kind)
        obj[field]=len(a);a.append(new);tag.string=json.dumps(a)
        return str(p).encode()

    def test_full_ruble_price_and_open_state_match_public_event_and_visible_card(self):
        fs=self.parse();self.assertEqual(next(f['observed'] for f in fs if f['field']=='price_rub'),2500)
        self.assertEqual(next(f['observed'] for f in fs if f['field']=='registration'),'open')
        source=next(s for s in configured_sources(B) if s.race==NAMES[161] and s.key=='official-commerce-161')
        self.assertIn('price_rub',source.checks)

    def test_full_catalogue_place_is_checked_by_the_organizer_wording(self):
        organizer=load_baselines()['MANSTAR Сириус']
        self.assertEqual((organizer['place'],organizer['source_place']),('Федеральная территория Сириус','Сириус (Сочи)'))
        race=dict(baseline(161),place='Нижегородская область, Нижний Новгород',source_place='Нижний Новгород')
        self.assertEqual(prices(self.parse(b=race))[0]['observed'],2500)
        for place in (None,'Казань'):
            with self.assertRaisesRegex(ValueError,'place does not match'):self.parse(b=dict(race,source_place=place))

    def test_countdown_and_blank_registration_link_are_not_sufficient(self):
        p=BeautifulSoup(self.raw(),'html.parser');p.select_one('#__NUXT_DATA__').decompose()
        with self.assertRaises(ValueError):self.parse(str(p).encode())
        fs=self.parse(self.changed('EventDetail','open',False))
        self.assertTrue(any(f['field']=='registration' and f['decision']=='review' for f in fs))

    def test_unavailable_offer_never_becomes_a_price_or_registration_confirmation(self):
        fs=self.parse(self.changed('EventOffer','available',False))
        self.assertFalse(prices(fs));self.assertFalse(any(f['field']=='registration' and f['decision']!='review' for f in fs))

    def test_wrong_event_currency_team_or_partial_payment_is_rejected(self):
        for kind,field,value in [('EventDetail','title','Other event'),('Price','currency','USD'),('EventOffer','members_max',3),('Price','value',625)]:
            with self.subTest(field=field),self.assertRaises(ValueError):self.parse(self.changed(kind,field,value))
        changed=deepcopy(baseline(161));changed['slots'].append(dict(id=2,km=5))
        with self.assertRaises(ValueError):self.parse(b=changed)

    def test_expired_registration_is_not_fresh_even_when_open_flag_was_left_true(self):
        fs=self.parse(self.changed('EventDetail','registration_end','2026-12-01T12:00:00+03:00'))
        self.assertTrue(any(f['field']=='registration' and f['decision']=='review' for f in fs))


class FreshnessEvidence(TestCase):
    def test_age_is_counted_from_source_observation_not_report_processing(self):
        checked=NOW-timedelta(hours=23);report=commercial_tests.TierHealth().report(checked=checked)
        state=health.update(report,B,now=NOW);row=state['races'][str(baseline(12)['id'])]
        self.assertEqual(row['prices_checked_at'],checked.isoformat())
        self.assertEqual(row['registration_checked_at'],checked.isoformat())
        later=health.update({},B,state,now=checked+timedelta(days=3,seconds=1))
        self.assertEqual(later['fresh_prices_and_registration'],0)

    def test_gaps_retain_unmonitored_and_missing_adult_catalogue_cases(self):
        state=health.update({},B,now=NOW)
        unknown=next(g for g in state['gaps'] if g['race_id']==21)
        self.assertFalse(unknown['adult_ids']);self.assertTrue(unknown['price_reader'])
        october=next(g for g in state['gaps'] if g['race_id']==78)
        self.assertFalse(october['price_reader'])
        text=health.render(state);self.assertIn('Нет точного состава взрослых дистанций',text)
        self.assertEqual(state['fresh_prices_and_registration'],0)

    def test_unpublished_runc_prices_do_not_confirm_tier_coverage(self):
        source = next(s for s in configured_sources(B) if s.key == 'runningcommunity-page-31')
        report = dict(input='live', sources=[dict(
            source=source.key, race=commercial_tests.NAMES[31], url=source.url,
            checked_at=NOW.isoformat(), fields=[
                dict(field='price_rub', decision='review', not_published=True)])])
        state = health.update(report, B, now=NOW)
        self.assertEqual(state['fresh_prices_and_registration'], 0)
        self.assertFalse(state['alerts'])
        self.assertIn('Цены ещё не опубликованы', health.render(state))

    def test_only_explicitly_disabled_bound_variants_explain_price_gap(self):
        report = commercial_tests.TierHealth().report()
        result = report['sources'][0]
        result['fields'][1:] = [dict(field='course_inventory', decision='observed_only', observed=[
            dict(code='first', catalog_id=1, variants=[dict(code='first'), dict(code='variant')],
                 registration_disabled={'first': True, 'variant': True}),
            dict(code='second', catalog_id=2, variants=[dict(code='second'), dict(code='unknown')],
                 registration_disabled={'second': True}),
            dict(code='third', catalog_id=3, registration_disabled={'third': True}, mapping_changed=True),
            dict(code='unbound', catalog_id=None, registration_disabled={'unbound': True}),
        ])]
        state = health.update(report, B, now=NOW)
        gap = next(g for g in state['gaps'] if g['race_id'] == 12)
        self.assertEqual(gap['disabled_ticket_ids'], [1])
        self.assertFalse(gap['prices_unpublished'])
        self.assertIn('Отключены привязанные билеты для ID 1', health.render(state))
