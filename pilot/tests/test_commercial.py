"""Real public fee pages plus independent negative identity and tariff cases."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timezone,date,timedelta
from email.message import Message
from functools import partial
import json,unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from pilot.check_sources import load_baselines,configured_sources,check_source,fetch_remote,SourceError
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.commercial import config,parse_rr_fresh,parse_myrace,parse_golden,rr_prices,matrix,price_fields
from pilot import tier_monitor as health
from pilot.autopilot import normalize
from bs4 import BeautifulSoup

FIX=Path(__file__).parent/'fixtures/commercial'
NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
B=load_baselines();NAMES={r['id']:name for name,r in B.items()}
def event(rid):return config()['events'][str(rid)]
def baseline(rid):return B[NAMES[rid]]
def data(rid):return (FIX/f'rr-{rid}.source').read_bytes()
def receipt(rid):return (FIX/f'rr-{rid}-prices.source').read_bytes()
def prices(fields):return [f for f in fields if f['field']=='price_rub' and f.get('decision')!='review']

class PublicFees(unittest.TestCase):
    def test_kazan_start_waves_use_their_own_registration_codes(self):
        raw = (FIX / 'rr-17.html').read_text(encoding='utf-8')
        source = next(s for s in configured_sources(B) if s.key == 'russiarunning-commerce-17')
        with patch('pilot.check_sources.fetch', return_value=raw.encode()):
            result = check_source(source, baseline(17), None)
        self.assertNotIn('error', result)
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])},
                         {1: 2900, 2: 2900, 3: 2900, 4: 3700, 5: 4200, 6: 4700})
        self.assertEqual(next(f['observed'] for f in result['fields'] if f['field'] == 'registration'), 'open')
        changed = raw.replace('/3km1/Register', '/3km2/Register')
        with patch('pilot.check_sources.fetch', return_value=changed.encode()):
            result = check_source(source, baseline(17), None)
        self.assertNotIn(1, {f['slot_id'] for f in prices(result['fields'])})

    def test_rr_real_price_uuid_binding_and_public_integer_rubles(self):
        fields=parse_rr_fresh(data(12),baseline(12),event=event(12),companion=receipt(12),now=NOW)
        found={f['slot_km']:f['observed'] for f in prices(fields)}
        self.assertEqual(found,{5:2600,10:2750,21.1:3500})
        self.assertTrue(all(type(f['slot_id']) is int for f in prices(fields)))
        self.assertEqual(rr_prices(data(12),event=event(12),key='rr',race=NAMES[12]).url,'https://reg.russiarunning.com/api/EventPrice/getPersonalPrices?eventIds='+json.loads(data(12))['id'])

    def test_rr_public_prices_use_the_same_event_admission_bindings(self):
        source = next(s for s in configured_sources(B) if s.key == 'russiarunning-commerce-198')
        with patch('pilot.check_sources.fetch', side_effect=[data(198), receipt(198)]):
            result = check_source(source, baseline(198), None)
        self.assertNotIn('error', result)
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])},
                         {1: 850, 2: 850, 3: 850})

        own_binding = deepcopy(baseline(198))
        own_binding['slots'][0]['sourceBinding']['source'] = source.key
        with patch('pilot.check_sources.fetch', side_effect=[data(198), receipt(198)]):
            result = check_source(source, own_binding, None)
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])},
                         {1: 850, 2: 850, 3: 850})

        changed = deepcopy(baseline(198))
        changed['slots'][0]['sourceBinding']['url'] = source.url.replace('ARBATSKIYMARAFON2027', 'OTHER')
        changed['slots'][1]['name'] = 'Другая дистанция той же длины'
        with patch('pilot.check_sources.fetch', side_effect=[data(198), receipt(198)]):
            result = check_source(source, changed, None)
        self.assertNotIn('error', result)
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])}, {3: 850})

    def test_tariff_dates_are_real_and_current_price_matches_active_period(self):
        fields=parse_rr_fresh(data(112),baseline(112),event=event(112),companion=receipt(112),now=NOW)
        dated=[f for f in prices(fields) if f.get('valid_through')=='2026-12-31']
        self.assertTrue(dated);self.assertTrue(all(f['valid_from']=='2026-12-01' for f in dated))
        self.assertTrue(all(f['tariff_verified'] for f in dated))

    def test_cross_event_or_repeated_price_race_is_rejected(self):
        payload=json.loads(receipt(12));identifier=json.loads(data(12))['id'];row=next(p for p in payload if p['EventId']==identifier)
        for changed in [[],[dict(row,EventId='other')],[dict(row,RacePrices=row['RacePrices']*2)]]:
            with self.subTest(value=changed[:1]),self.assertRaises(ValueError):parse_rr_fresh(data(12),baseline(12),event=event(12),companion=json.dumps(changed),now=NOW)

    def test_changed_course_length_and_unknown_uuid_never_reuse_old_price(self):
        meta=json.loads(data(12));meta['races'][0]['distance']=6
        fields=parse_rr_fresh(json.dumps(meta),baseline(12),event=event(12),companion=receipt(12),now=NOW)
        self.assertNotIn(5,[f['slot_km'] for f in prices(fields)])
        meta=json.loads(data(12));meta['races'][0]['id']='unseen'
        fields=parse_rr_fresh(json.dumps(meta),baseline(12),event=event(12),companion=receipt(12),now=NOW)
        self.assertNotIn(5,[f['slot_km'] for f in prices(fields)])

    def test_personal_discount_negative_and_fractional_prices_not_published(self):
        identifier=json.loads(data(12))['id'];base=next(p for p in json.loads(receipt(12)) if p['EventId']==identifier)
        for value in (-1,1.99):
            changed=deepcopy(base);changed['RacePrices'][0]['Price']=value
            with self.assertRaises(ValueError):parse_rr_fresh(data(12),baseline(12),event=event(12),companion=json.dumps([changed]),now=NOW)
        changed=deepcopy(base);changed['RacePrices'][0]['PriceRuleType']=2
        fields=parse_rr_fresh(data(12),baseline(12),event=event(12),companion=json.dumps([changed]),now=NOW)
        self.assertNotIn(5,[f['slot_km'] for f in prices(fields)])

    def test_both_fresh_responses_required_through_real_transport_entrypoint(self):
        source=next(s for s in configured_sources(B) if s.key=='russiarunning-commerce-12')
        with patch('pilot.check_sources.fetch',side_effect=[data(12),receipt(12)]):result=check_source(source,baseline(12),None)
        self.assertNotIn('error',result);self.assertTrue(prices(result['fields']));self.assertIn('companion',result)
        with patch('pilot.check_sources.fetch',side_effect=[data(12),ValueError('unreachable')]):result=check_source(source,baseline(12),None)
        self.assertIn('error',result);self.assertNotIn('fields',result)

    def test_myrace_concrete_activity_and_package_variants(self):
        fields=parse_myrace((FIX/'myrace-80.source').read_bytes(),baseline(80),event=event(80));self.assertTrue(prices(fields))
        fields=parse_myrace((FIX/'myrace-43.source').read_bytes(),baseline(43),event=event(43))
        self.assertFalse(any(f['observed']==0 for f in prices(fields)))
        self.assertFalse(any(f.get('slot_km')==40 for f in prices(fields)))

    def test_fury_toplist_prices_only_reviewed_in_person_tickets(self):
        source = next(s for s in configured_sources(B) if s.key == 'toplist-commerce-122')
        raw = (FIX / 'toplist-122.html').read_bytes()
        with patch('pilot.check_sources.fetch', return_value=raw):
            result = check_source(source, baseline(122), None)
        self.assertNotIn('error', result)
        self.assertEqual(next(f['observed'] for f in result['fields'] if f['field'] == 'registration'), 'open')
        self.assertEqual({f['slot_id']: (f['slot_km'], f['observed']) for f in prices(result['fields'])},
                         {2: (12, 2250), 3: (22.3, 2400)})
        courses = next(f['observed'] for f in result['fields'] if f['field'] == 'course_inventory')
        self.assertEqual({c.get('reviewed_original', c)['km'] for c in courses}, {0.6, 1.3, 5, 6, 12.7, 22.4})
        self.assertEqual({c['code']: (c['catalog_id'], c['km']) for c in courses if c['catalog_id']},
                         {'46203': (1, 6), '46204': (2, 12), '46205': (3, 22.3)})
        self.assertEqual({c['code'] for c in courses if c.get('exclude_from_catalogue')}, {'46207', '46209'})
        for changed in (raw.replace(b'46204', b'56204'), raw.replace(b'+405', b'+410')):
            with patch('pilot.check_sources.fetch', return_value=changed):
                result = check_source(source, baseline(122), None)
            self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])}, {3: 2400})

    def test_golden_current_individual_fee_excludes_corporate_and_transfer(self):
        fields=parse_golden((FIX/'golden-67.source').read_bytes(),baseline(67),event=event(67),today=date(2026,12,10))
        self.assertEqual({f['slot_km']:f['observed'] for f in prices(fields)},{10:3000,20:4000,30:5000})
        self.assertTrue(all(f['valid_through']=='2027-01-30' for f in prices(fields)))
        self.assertFalse(prices(parse_golden((FIX/'golden-67.source').read_bytes(),baseline(67),event=event(67),today=date(2027,2,1))))

    def test_drift_prices_are_scoped_to_spring_individual_registration(self):
        raw = (FIX / 'golden-68.html').read_bytes()
        fields = parse_golden(raw, baseline(68), event=event(68), today=date(2026, 12, 18))
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(fields)}, {3: 5500, 4: 15000})
        without_team_amount = parse_golden(raw.replace('15 000 рублей за команду'.encode(), b''),
                                          baseline(68), event=event(68), today=date(2026, 12, 18))
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(without_team_amount)}, {3: 5500})
        self.assertEqual(next(f['decision'] for f in fields if f['field'] == 'registration'), 'review')
        expired = parse_golden(raw, baseline(68), event=event(68), today=date(2027, 2, 15))
        self.assertFalse(prices(expired))
        with self.assertRaises(ValueError):
            parse_golden(raw.replace(b'20.03.2027', b'20.03.2026'), baseline(68),
                         event=event(68), today=date(2026, 12, 18))

    def test_golden_distinguishes_unpublished_offer_missing_block_and_soldout(self):
        from pilot.check_sources import SOURCE_REGISTRY
        from pilot.official_pages import parse_page
        page = BeautifulSoup((FIX/'golden-67.source').read_bytes(), 'html.parser')
        registration = page.select_one('#registration')
        # No fee heading and an explicit announcement in the current event's block.
        registration.clear()
        registration.append('Регистрация ещё не открыта')
        raw = str(page).replace('Размер регистрационного взноса составляет', 'Тарифы')
        def read(raw):
            return parse_golden(raw, baseline(67), event=event(67), today=NOW.date())
        self.assertEqual({f['field'] for f in read(raw) if f.get('not_published')},
                         {'price_rub', 'registration'})
        self.assertFalse(any(f.get('not_published') for f in read(raw.replace('Регистрация ещё не открыта', 'Регистрация'))))
        registration.clear()
        registration.append('Регистрация на гонку «Зимний вальс. Чаепитие в Коломне» закрыта по достижению лимита участников!')
        fields = parse_page(str(page), baseline(67), event=SOURCE_REGISTRY['official_events']['67'])
        self.assertEqual(next(f['observed'] for f in fields if f['field']=='registration'), 'soldout')

    def test_explicit_matrix_rejects_overlap_and_preserves_future_period(self):
        b=dict(slots=[dict(id=1,km=10,name='10 км')],dates=['2027-05-01']*2)
        html='<table><tr><th>Период</th><th>10 км</th></tr><tr><td>2026-12-01 — 2026-12-31</td><td>1000 руб</td></tr><tr><td>2027-01-01 — 2027-04-30</td><td>1500 руб</td></tr></table>'
        observed=matrix(BeautifulSoup(html,'html.parser'),b,{'10 км':1});self.assertEqual(len(observed),2)
        with self.assertRaises(ValueError):matrix(BeautifulSoup(html.replace('2027-01-01','2026-12-31'),'html.parser'),b,{'10 км':1})

class Krasmarafon(unittest.TestCase):
    def test_public_catalogue_json_uses_tildas_response_content_type(self):
        configured = next(s for s in configured_sources(B) if s.key == 'official-commerce-93')
        source = replace(configured, parse=partial(configured.parse, today=NOW.date()))
        page = (FIX / 'kras-93.html').read_bytes()
        catalogue = (FIX / 'kras-93.json').read_bytes()
        response = MagicMock(status=200)
        response.headers = Message()
        response.headers['Content-Type'] = 'text/html; charset=utf-8'
        response.read.return_value = catalogue
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        companion = source.companion(page)
        self.assertEqual(fetch_remote(companion, opener), catalogue)
        with self.assertRaises(SourceError):
            fetch_remote(replace(companion, extra_media_types=()), opener)
        with patch('pilot.check_sources.fetch', side_effect=[page, b'<html>Unavailable</html>']):
            self.assertEqual(check_source(source, baseline(93), None)['error_phase'], 'parse')

    def test_normal_category_prices_and_stock_for_current_events(self):
        expected = {
            93: {1: 990, 2: 2790}, 99: {2: 2890, 3: 3490, 4: 3990},
            100: {1: 990, 2: 1740}, 102: {1: 990, 2: 1740},
            108: {1: 990, 2: 1940, 3: 2490}, 110: {1: 990, 2: 1590},
        }
        sources = {s.key: s for s in configured_sources(B)}
        for rid, fees in expected.items():
            with self.subTest(rid=rid):
                page = (FIX / f'kras-{rid}.html').read_bytes()
                catalog = (FIX / f'kras-{rid}.json').read_bytes()
                configured = sources[f'official-commerce-{rid}']
                source = replace(configured, parse=partial(configured.parse, today=NOW.date()))
                with patch('pilot.check_sources.fetch', side_effect=[page, catalog]):
                    result = check_source(source, baseline(rid), None)
                self.assertNotIn('error', result)
                self.assertEqual({f['slot_id']: f['observed'] for f in prices(result['fields'])}, fees)
                self.assertEqual(next(f['observed'] for f in result['fields'] if f['field']=='registration'), 'open')

    def test_changed_catalogue_and_sold_out_regular_ticket_do_not_use_discount(self):
        from pilot.commercial import parse_krasmarafon
        page = (FIX / 'kras-93.html').read_bytes()
        catalog = json.loads((FIX / 'kras-93.json').read_bytes())
        wrong = dict(catalog, partuid='other')
        with self.assertRaises(ValueError):
            parse_krasmarafon(page, baseline(93), event=event(93), companion=json.dumps(wrong), today=NOW.date())
        row = next(r for r in catalog['products'] if r['uid'] == 474017983551)
        normal = next(e for e in row['editions'] if e.get('Выберите категорию') == 'Основная категория')
        normal['quantity'] = '0'
        fields = parse_krasmarafon(page, baseline(93), event=event(93), companion=json.dumps(catalog), today=NOW.date())
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(fields)}, {1: 990})


class TierHealth(unittest.TestCase):
    def report(self,failed=False,checked=NOW):
        source=next(s for s in configured_sources(B) if s.key=='russiarunning-commerce-12')
        fields=[dict(field='registration',observed='open',decision='candidate')]
        fields.extend(dict(field='price_rub',slot_id=s['id'],slot_km=s['km'],observed=1000,decision='candidate')
                      for s in baseline(12)['slots'])
        result=dict(source=source.key,url=source.url,race=NAMES[12],checked_at=checked.isoformat())
        result.update(dict(error='timeout') if failed else dict(fields=fields))
        return dict(input='live',sources=[result])

    def test_48_hours_are_continuous_failures_not_age_of_an_old_success(self):
        before=health.update(self.report(),B,now=NOW)
        failed=health.update(self.report(True,NOW+timedelta(days=10)),B,before,now=NOW+timedelta(days=10))
        self.assertFalse(failed['alerts'])
        later=health.update(self.report(True,NOW+timedelta(days=12,hours=1)),B,failed,now=NOW+timedelta(days=12,hours=1))
        self.assertEqual(later['alerts'][0]['hours'],49)
        fixed=health.update(self.report(False,NOW+timedelta(days=12,hours=2)),B,later,now=NOW+timedelta(days=12,hours=2))
        self.assertFalse(fixed['alerts'])

    def test_previously_read_price_still_alerts_when_registration_is_readable(self):
        before = health.update(self.report(), B, now=NOW)
        checked = NOW + timedelta(hours=1)
        def unpublished(checked):
            report = self.report(checked=checked)
            report['sources'][0]['fields'][1:] = [dict(field='price_rub', decision='review',
                                                        observed=None, not_published=True)]
            return report
        failing = health.update(unpublished(checked), B, before, now=checked)
        later = checked + timedelta(hours=73)
        state = health.update(unpublished(later), B, failing, now=later)
        self.assertIn('Пропали ранее прочитанные цены', state['alerts'][0]['error'])
        self.assertEqual(state['alerts'][0]['price_history'], next(iter(before['sources'].values()))['price_history'])
        row = state['races']['12']
        self.assertEqual(row['registration_checked_at'], later.isoformat())
        self.assertEqual(row['prices_checked_at'], NOW.isoformat())
        gap = next(g for g in state['gaps'] if g['race_id'] == 12)
        self.assertEqual(gap['missing'], ['prices_checked_at'])
        self.assertFalse(gap['prices_unpublished'])
        self.assertFalse(health.update(self.report(checked=later), B, state, now=later)['alerts'])

    def test_partial_price_read_keeps_current_observations_by_distance(self):
        before = health.update(self.report(), B, now=NOW)
        checked = NOW + timedelta(days=4)
        report = self.report(checked=checked)
        result = report['sources'][0]
        result['fields'] = result['fields'][:2]
        confirmed = result['fields'][1]['slot_id']
        state = health.update(report, B, before, now=checked)
        gap = next(g for g in state['gaps'] if g['race_id'] == 12)
        self.assertNotIn(confirmed, gap['missing_price_ids'])
        self.assertEqual(gap['disappeared_price_ids'], gap['missing_price_ids'])
        self.assertEqual(gap['missing'], ['prices_checked_at'])

    def test_bad_registration_does_not_confirm_status_or_discard_prices(self):
        for changes in (dict(observed='unknown'), dict(decision='review'), dict(suspicious=True),
                        dict(identity_error='Wrong event')):
            with self.subTest(changes=changes):
                report = self.report()
                report['sources'][0]['fields'][0].update(changes)
                row = health.update(report, B, now=NOW)['races']['12']
                self.assertNotIn('registration_checked_at', row)
                self.assertEqual(row['prices_checked_at'], NOW.isoformat())

    def test_whole_response_failure_never_uses_fields_or_refreshes_price_history(self):
        for changes in (dict(checked_at=(NOW-timedelta(hours=24, seconds=1)).isoformat()),
                        dict(checked_at=(NOW+timedelta(seconds=1)).isoformat()),
                        dict(reused=True), dict(evening_error='Late retry failed'),
                        dict(error='timeout', error_phase='companion'),
                        dict(primary_error='Primary source timed out'),
                        dict(error='RussiaRunning event dates are inconsistent with the season'),
                        dict(url='https://reg.russiarunning.com/event/another-event')):
            with self.subTest(changes=changes):
                report = self.report()
                report['sources'][0].update(changes)
                state = health.update(report, B, now=NOW)
                self.assertNotIn('registration_checked_at', state['races']['12'])
                self.assertNotIn('prices_checked_at', state['races']['12'])
                self.assertNotIn('price_history', next(iter(state['sources'].values())))
                if 'checked_at' not in changes:
                    gap = next(g for g in state['gaps'] if g['race_id'] == 12)
                    self.assertEqual(gap['source_error_fields'], ['price_rub', 'registration'])

    def test_inactive_prices_do_not_count_with_a_fresh_registration(self):
        for dates in (dict(valid_through='2026-12-01'), dict(valid_from='2027-01-01')):
            with self.subTest(dates=dates):
                report = self.report()
                for field in report['sources'][0]['fields'][1:]:
                    field.update(dates)
                row = health.update(report, B, now=NOW)['races']['12']
                self.assertNotIn('prices_checked_at', row)
                self.assertEqual(row['registration_checked_at'], NOW.isoformat())

    def test_fixture_or_partial_prices_do_not_claim_full_three_day_read(self):
        report=self.report();report['input']='fixtures'
        state=health.update(report,B,now=NOW);self.assertEqual(state['fresh_prices_and_registration'],0)
        report=self.report();report['sources'][0]['fields']=report['sources'][0]['fields'][:2]
        state=health.update(report,B,now=NOW);self.assertEqual(state['fresh_prices_and_registration'],0)
        self.assertEqual(state['races']['12']['registration_checked_at'],NOW.isoformat())
        self.assertNotIn('prices_checked_at',state['races']['12'])
        state=health.update(self.report(),B,now=NOW);self.assertGreaterEqual(state['fresh_prices_and_registration'],1)

    def test_tier_sources_are_attempted_first_without_dropping_any_source(self):
        sources=list(configured_sources(B));ordered=health.prioritize(sources,B)
        self.assertEqual({s.key for s in ordered},{s.key for s in sources})
        self.assertEqual(len(ordered),len(sources));self.assertIn(B[ordered[0].race]['id'],health.tier_ids(B))

class Limetime(unittest.TestCase):
    def test_rostov_handicap_prices_follow_exact_tickets_and_permanent_ids(self):
        from pilot.commercial import parse_limetime

        raw = (FIX / 'limetime-178.html').read_text(encoding='utf-8')
        race = dict(baseline(178), slots=[dict(id=2, km=11.5, name='11,5 км'),
                                         dict(id=3, km=21.1, name='Полумарафон')])
        fields = parse_limetime(raw, race, event=event(178))
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(fields)}, {2: 1500, 3: 1500})

        changed = raw.replace('11,5 км-гандикап — 1500 ₽', 'другой билет — 1500 ₽')
        fields = parse_limetime(changed, race, event=event(178))
        self.assertEqual({f['slot_id']: f['observed'] for f in prices(fields)}, {3: 1500})

    def test_actual_named_prices_not_the_cheapest_childs_offer(self):
        from pilot.commercial import parse_limetime
        fields=parse_limetime((FIX/'limetime-0.source').read_bytes(),baseline(14),event=event(14))
        self.assertEqual({f['slot_km']:f['observed'] for f in prices(fields)},{3:1700,10:2000,21.1:2500})

    def test_actual_length_wins_nominal_code_and_multisport_and_relay_are_excluded(self):
        from pilot.commercial import parse_limetime
        fields=parse_limetime((FIX/'limetime-1.source').read_bytes(),baseline(101),event=event(101))
        found={f['slot_km']:f['observed'] for f in prices(fields)}
        self.assertEqual(found[12],3500);self.assertEqual(found[113],7500);self.assertEqual(found[3],2500)
        self.assertNotIn(10,found)

class Publication(unittest.TestCase):
    def test_unchanged_price_gets_new_expiry_and_pr_validator_checks_it(self):
        from pilot.validate_draft_prices import supports_price_dates

        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz):
                return NOW.astimezone(tz)

        race = deepcopy(baseline(112))
        parse_source = partial(parse_rr_fresh, data(112), event=event(112), companion=receipt(112), now=NOW)
        # Price expiry uses the commercial module's Moscow clock.
        with patch('pilot.commercial.datetime', FixedDatetime):
            fields = parse_source(race)
            current = next(f for f in prices(fields) if f.get('valid_through') == '2026-12-31')
            slot = next(s for s in race['slots'] if s['id'] == current['slot_id'])
            slot['price'] = current['observed']
            fields = parse_source(race)

        self.assertTrue(any(f['field'] == 'price_until' and f['slot_id'] == slot['id']
                            and f['observed'] == '2026-12-31' for f in fields))
        self.assertTrue(supports_price_dates(NAMES[112], B))

    def test_full_tariff_bundles_for_thirteen_courses_fit_the_per_race_guard(self):
        from pilot.autopilot import classify
        changes=[]
        for sid in range(1,14):
            for field,new in [('price_rub',2000),('tariff_schedule',[dict(price=2000,through='2027-01-01')])]:
                proof=dict(source='myrace-commerce-1',url='https://myrace.info/events/1',rank=1,value=new,checked_at=NOW.isoformat())
                changes.append(dict(policy_version=2,race='Event',race_id=1,field=field,slot_id=sid,old=None if field=='price_rub' else [],new=new,evidence=[proof],binding_verified=True,start='2027-05-01',end='2027-05-01',subject='course'))
        result=classify(changes,day='2026-12-10',auto_apply='on')
        self.assertEqual(len(result['automatic']),26)
        for c in changes:c['race_id']=c['slot_id']
        result=classify(changes*3,day='2026-12-10',auto_apply='on');self.assertLessEqual(len(result['automatic']),60)

    def test_tier_outage_is_news_with_no_owner_question(self):
        from pilot.daily_digest import prepare
        alert=dict(source_outage=True,race='Крупный старт',hours=49,url='https://example.org/event')
        state,snap=prepare(dict(entries={},autopilot=dict(policy_version=2)),None,'2026-12-10',attention=[alert])
        self.assertIn('Сбой источника уровня А',snap['body']);self.assertFalse(snap['items']);self.assertNotIn('Ждёт вашего решения',snap['body'])

    def test_old_health_is_not_reported_as_fresh_next_week(self):
        t=TierHealth();state=health.update(t.report(),B,now=NOW)
        later=health.update({},B,state,now=NOW+timedelta(days=4))
        self.assertEqual(later['fresh_prices_and_registration'],0)

class ConfirmationIdentity(unittest.TestCase):
    def test_duplicate_lengths_are_confirmed_by_permanent_id(self):
        from pilot.field_coverage import units_for
        race=dict(dates=['2027-05-01']*2,slots=[dict(id=1,km=5,price=1000),dict(id=2,km=5,price=2000)])
        facts=[dict(field='price_rub',slot_id=sid,slot_km=5,value=amount,rank=2,last_confirmed=dict(value=amount,at='2026-12-10T12:00:00+00:00'),last_observed=dict(value=amount,at='2026-12-10T12:00:00+00:00'),source='test',url='https://example.org') for sid,amount in [(1,1000),(2,2000)]]
        units=units_for('prices',race,facts,[],date(2026,12,10));self.assertTrue(all(u['fresh'] for u in units))

class AddedCardLifecycle(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_new_race_can_be_retired_after_automatic_price_updates_without_losing_ids(self):
        from pilot.autopilot_data import patch as patch_data
        from pilot.tests.test_new_races import card,ROUTE,RACES
        from pilot.new_races import change
        c=change(card(),2,'2026-12-10',ROUTE,NOW.isoformat())
        added=patch_data([c],{},RACES,dict(version=1,races={'1':[]}))
        details=json.loads(added['work/race_details.json']);details[c['race']]['slots'][0]['price']=3000
        rolled=patch_data([dict(c,old=c['new'],new=None)],details,added['work/races.txt'],json.loads(added['work/distance_ids.json']),rollback=True)
        result=json.loads(rolled['work/race_details.json'])[c['race']]
        self.assertTrue(result['retiredRace']);self.assertEqual(result['slots'][0]['price'],3000)
        self.assertEqual(rolled['work/races.txt'],added['work/races.txt']);self.assertNotIn('work/distance_ids.json',rolled)

class TopListPublicFees(unittest.TestCase):
    def test_named_current_and_future_fees_ignore_footer_donations(self):
        from pilot.commercial import parse_toplist_public
        event=dict(url='https://toplist.run/race/khimkinskii-les-2027-yubilei-2027')
        fields=parse_toplist_public((FIX/'toplist-95.source').read_bytes(),baseline(95),event=event)
        current={f['slot_km']:f['observed'] for f in prices(fields) if not f.get('valid_from')}
        future={f['slot_km']:f['observed'] for f in prices(fields) if f.get('valid_from')=='2027-03-15'}
        self.assertEqual(current,{1.1:1500,7.8:3000,13.1:3800,27.2:4500})
        self.assertEqual(future,{1.1:2000,7.8:4000,13.1:4500,27.2:5500})
        self.assertTrue(all(f['valid_through']=='2027-03-14' for f in prices(fields) if not f.get('valid_from')))
        self.assertTrue(all(type(f['slot_id']) is int for f in prices(fields)))

    def test_approved_new_toplist_link_joins_reader_and_old_season_is_rejected(self):
        b=deepcopy(baseline(95));b['id']=999
        source=next(s for s in configured_sources({'New':b}) if s.key=='toplist-commerce-999')
        raw=(FIX/'toplist-95.source').read_bytes()
        self.assertFalse(prices(source.parse(raw,b)))  # A new race ID needs its own explicit course binding.
        with self.assertRaises(ValueError):source.parse(raw.replace(b'2027-04-11',b'2026-04-11'),b)

if __name__=='__main__':unittest.main()


class GromRegistration(unittest.TestCase):
    def test_grom_free_race_checks_only_event_registration(self):
        from pilot.commercial import parse_grom
        raw = (FIX / 'grom-1.html').read_text(encoding='utf-8')
        source = next(s for s in configured_sources(B) if s.key == 'official-commerce-1')
        self.assertEqual(source.checks, ('registration',))
        fields = parse_grom(raw, baseline(1), event=event(1), today=date(2026, 12, 18))
        self.assertEqual([(f['field'], f['observed'], f['explicit']) for f in fields],
                         [('registration', 'open', True)])
        for page, day in [(raw.replace('/240-', '/241-'), date(2026, 12, 18)),
                          (raw.replace('registration-active', 'registration-disabled'), date(2026, 12, 18)),
                          (raw, date(2026, 12, 28))]:
            with self.subTest(day=day):
                fields = parse_grom(page, baseline(1), event=event(1), today=day)
                self.assertEqual(fields[0]['decision'], 'review')
        with self.assertRaises(ValueError):
            parse_grom(raw.replace('01 января 2027', '01 января 2026'), baseline(1),
                       event=event(1), today=date(2026, 12, 18))
