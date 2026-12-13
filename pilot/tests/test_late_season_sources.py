from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.discovery_primary import fingerprint
from pilot.late_season_sources import inspect, observed, price_is_current
from pilot.primary_platforms import reviewed_url
from pilot.race_additions import profiles, confirm, prepare, verify_structure, definitions, parse_announcement
from pilot.validate_draft_courses import catalogue

FIXTURES = Path(__file__).parent / 'fixtures/late_season'
NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def sample(rid):
    return (deepcopy(profiles()[rid]),
            (FIXTURES / ('volgograd.source' if rid == '159' else 'otime.source')).read_bytes())


class LateSeasonTests(TestCase):
    def setUp(self):
        # Use the profiles available through this historical batch.
        known = {rid: p for rid, p in profiles().items() if int(rid) <= 160}
        self.enterContext(patch('pilot.race_additions.profiles', return_value=known))

    def test_scoped_explicit_year_announces_only_date_not_old_edition_courses(self):
        p, raw = sample('159')
        facts, proof, reg = observed(raw, p, now=NOW)
        self.assertEqual(facts['dates'], ['2027-11-21'] * 2)
        self.assertEqual(facts['distances_km'], [])
        self.assertEqual(reg['state'], 'unknown')
        baseline = dict(dates=facts['dates'], distances=[], state='unknown')
        self.assertEqual([f['field'] for f in parse_announcement(raw,baseline,profile=p)], ['date_range'])

    def test_footer_year_duplicate_hidden_and_other_calendar_do_not_confirm(self):
        p, raw = sample('159')
        changed = raw.decode()
        versions = [changed.replace('на 2027 год','на 2028 год')+' 2027',
                    changed.replace('на 2027 год','на 2026 год'),
                    changed.replace('21 ноября','22 ноября'),
                    changed.replace('21 ноября','21 октября'),
                    changed.replace('class="t513__row t-row t-clear"','class="t513__row t-row t-clear" hidden'),
                    changed.replace('</body>',changed+'</body>'),
                    changed[:-20]]
        for html in versions:
            with self.subTest(html=html[-45:]), self.assertRaises(ValueError): observed(html.encode(),p,now=NOW)

    def test_otime_current_prices_programme_and_document_identity(self):
        p, raw = sample('160')
        facts, proof, reg = observed(raw,p,now=NOW)
        self.assertEqual(facts['dates'], ['2027-11-21']*2)
        self.assertEqual(facts['distances_km'], [5,10])
        self.assertEqual(proof['prices'], {5:1200,10:1400})
        self.assertEqual(proof['starts'], {5:'10:55',10:'10:35'})
        self.assertEqual(proof['price_until'],'2027-10-01')
        self.assertEqual(reg,dict(state='open',deadline='2027-11-18'))
        russian=raw.replace(b'Entry is open till','Заявка открыта до'.encode())
        self.assertEqual(observed(russian,p,now=NOW),(facts,proof,reg))

    def test_changed_tariff_time_date_document_and_lineup_need_new_review(self):
        p, raw = sample('160')
        text = raw.decode()
        for old,new in [('1400','1500'),('10:55','11:00'),('21.11.2027','22.11.2027'),
                        ('27050.pdf','27051.pdf'),('5 км:','6 км:'),('green.gif','red.gif'),
                        ('background-color:yellow','display:none;background-color:yellow'),
                        ('ДРАЙВ','ДРАЙВ ОТМЕНА')]:
            with self.subTest(change=(old,new)),self.assertRaises(ValueError):
                observed(text.replace(old,new).encode(),p,now=NOW)
        with self.assertRaises(ValueError): observed(raw[:-100],p,now=NOW)

    def test_participant_counts_and_explicitly_crossed_prices_are_not_current_facts(self):
        p, raw = sample('160')
        html=raw.decode().replace('Total participants: <b>2</b>','Total participants: <b>99</b>').replace('(~ 344 days)','(~ 343 days)').replace('1900','9999')
        self.assertEqual(observed(html.encode(),p,now=NOW)[1]['prices'],{5:1200,10:1400})
        # Moscow midnight, even though the UTC date is still 18 November.
        late=datetime(2027,11,18,21,1,tzinfo=timezone.utc)
        self.assertEqual(observed(raw,p,now=late)[2]['state'],'closed')

    def test_live_confirmation_pins_whole_regulation_and_does_not_guess_on_failure(self):
        for rid in ('159','160'):
            p, raw = sample(rid)
            if p['documents']: p['documents'][0]['sha256']=hashlib.sha256(b'reviewed PDF').hexdigest()
            result=confirm(dict(race_id=int(rid),profile=p),lambda url:raw if url==p['url'] else b'reviewed PDF')
            self.assertEqual(result['facts_sha256'],p['facts_sha256'])
            if p['documents']:
                with self.assertRaisesRegex(ValueError,'regulation changed'):
                    confirm(dict(race_id=int(rid),profile=p),lambda url:raw if url==p['url'] else b'changed PDF')
            def fail(url): raise TimeoutError()
            with self.assertRaises(TimeoutError): confirm(dict(race_id=int(rid),profile=p),fail)

    def test_expired_price_is_not_reported_as_fresh_current_tariff(self):
        p, raw = sample('160');facts,proof,reg=observed(raw,p,now=NOW)
        self.assertTrue(price_is_current(proof,now=NOW))
        self.assertFalse(price_is_current(proof,now=datetime(2027,10,1,21,1,tzinfo=timezone.utc)))
        baseline=dict(dates=facts['dates'],distances=[5,10],prices={5:1200,10:1400},state='open')
        with patch('pilot.late_season_sources.price_is_current',return_value=False):
            fields=parse_announcement(raw,baseline,profile=p)
        price=next(f for f in fields if f['field']=='price_rub')
        self.assertEqual(price['decision'],'review')
        self.assertNotIsInstance(price['observed'],dict)

    def test_allowlist_does_not_enable_other_events_or_query_routes(self):
        for url in ('https://volgogradmarathon.ru/','https://reg.o-time.ru/race/27050'):
            self.assertTrue(reviewed_url(url))
        for url in ('https://reg.o-time.ru/race/27051','https://reg.o-time.ru/race/27050?event=1',
                    'https://volgogradmarathon.ru/?year=2026','https://reg.o-time.ru.attacker.test/race/27050'):
            self.assertFalse(reviewed_url(url))

    def test_exact_two_card_data_batch_and_source_checks(self):
        old={rid:p for rid,p in profiles().items() if int(rid)<159}
        rows='\n'.join(p['row'] for p in old.values())+'\n'
        details={p['row'].split('|')[8]:deepcopy(p['detail']) for p in old.values()}
        registry=dict(version=1,races={rid:p.get('distance_ids',[]) for rid,p in old.items()})
        entries={}
        for rid in ('159','160'):
            p,raw=sample(rid);facts,proof,_=observed(raw,p,now=NOW)
            result=dict(status='confirmed_core',url=p['url'],facts=facts,facts_sha256=fingerprint(facts),
                        checked_at=NOW.isoformat(),candidate_signature='editorial-test')
            entries[rid]=dict(latest=result,last_success=result)
        state=dict(active=list(entries),entries=entries)
        result=prepare(state,rows,details,registry,now=NOW)
        self.assertEqual([a['race_id'] for a in result['additions']],[159,160])
        self.assertEqual(result['registry']['races']['159'],[])
        self.assertEqual(result['registry']['races']['160'],[1,2])
        data={('base','work/race_details.json'):json.dumps(details),('head','work/race_details.json'):json.dumps(result['details']),
              ('head','work/races.txt'):result['rows'],('head','work/distance_ids.json'):json.dumps(result['registry']),
              ('head','work/map_locations.json'):'{}'}
        before,after=catalogue(rows,details),catalogue(result['rows'],result['details'])
        with patch('pilot.race_additions.read',side_effect=lambda ref,path:data[ref,path]):
            self.assertEqual(len(verify_structure('base','head',before,after)),2)
            changed=deepcopy(result['details']);changed[profiles()['160']['row'].split('|')[8]]['slots'][0]['price']=1
            data['head','work/race_details.json']=json.dumps(changed)
            with self.assertRaises(ValueError):verify_structure('base','head',before,after)
        source_by_id={s.key:s for s in definitions({profiles()[rid]['row'].split('|')[8]:dict(id=int(rid)) for rid in ('159','160')})}
        self.assertEqual(source_by_id['announcement-159'].checks,('date_range',))
        self.assertIn('price_rub',source_by_id['announcement-160'].checks)
