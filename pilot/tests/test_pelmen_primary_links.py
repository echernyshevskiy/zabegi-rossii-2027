from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest import TestCase

from pilot.check_sources import SOURCE_REGISTRY
from pilot.discovery_primary import target, update
from pilot.race_additions import prepare


FIXTURES = Path(__file__).parent / 'fixtures/pelmen_primary'
CASES = [('95413', 'PelmenGlazov'), ('95412', 'PelmenVotkinsk'), ('95411', 'PelmenIzhevsk')]
NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def candidate(event):
    url = f'https://probeg.org/event/{event}/'
    rule = SOURCE_REGISTRY['discovery_primary_links'][url]
    return dict(status='pending', category='new', start=rule['date'], discovery_members=[
        dict(source='probeg-index', url=url, name=rule['name'], place=rule['place'],
             date=rule['date'], primary_urls=['https://kalashnikov.sport'])])


def raw(code):
    return (FIXTURES / (code + '.json')).read_bytes()


class PelmenPrimaryLinks(TestCase):
    def test_three_exact_stage_links_confirm_core_from_primary_not_index(self):
        for event, code in CASES:
            with self.subTest(code=code):
                row = candidate(event)
                route = target(row)
                self.assertEqual(route['code'], code)
                self.assertEqual(route['url'].split('EventCode=')[-1], code)
                calls = []
                def load(url):
                    calls.append(url)
                    return raw(code)
                state = update(dict(entries={'one': row}), load=load, now=NOW)
                proof = state['entries']['one']['latest']
                self.assertEqual(calls, [route['url']])
                self.assertEqual(proof['status'], 'confirmed_core')
                self.assertEqual(proof['facts']['dates'], [row['start']] * 2)
                self.assertEqual(len(proof['facts']['regulation_links']), 1)

    def test_old_link_does_not_authorize_another_name_city_date_or_source(self):
        for key, value in [('name', 'Другой забег'), ('place', 'Москва'),
                           ('date', '2028-01-03'), ('source', 'unknown-index'),
                           ('url', 'https://probeg.org/event/99999/')]:
            row = candidate('95413')
            row['discovery_members'][0][key] = value
            with self.subTest(key=key):
                self.assertIsNone(target(row))
        row = candidate('95413')
        row['start'] = '2028-01-03'
        self.assertIsNone(target(row))

    def test_other_primary_event_is_a_conflict_not_silently_overridden(self):
        row = candidate('95413')
        row['discovery_members'][0]['primary_urls'].append('https://reg.russiarunning.com/event/Other2027')
        self.assertEqual(target(row)['provider'], 'ambiguous_links')
        row['discovery_members'][0]['primary_urls'][-1] = 'https://events.run-rus.com/event/PelmenGlazov'
        self.assertEqual(target(row)['code'], 'PelmenGlazov')

    def test_mixed_special_provider_cannot_bypass_reviewed_link_conflict(self):
        for source in ('ironstar-index', 'zabeg-index'):
            row = candidate('95413')
            row['discovery_members'].append(dict(source=source, url='https://iron-star.com/event/ironlady-2027',
                                                 name='IRONLADY', place='Сочи'))
            self.assertEqual(target(row)['provider'], 'ambiguous_links')

    def test_changed_primary_code_city_year_or_cancelled_name_requires_review(self):
        original = json.loads(raw('PelmenGlazov'))
        for key, value in [('code', 'PelmenIzhevsk'), ('place', 'Ижевск'),
                           ('beginDate', '2026-01-03T14:00:00'), ('title', 'Другой забег'),
                           ('title', original['title'] + ' отменён')]:
            payload = dict(original, **{key: value})
            state = update(dict(entries={'one': candidate('95413')}),
                           load=lambda url: json.dumps(payload).encode(), now=NOW)
            with self.subTest(key=key, value=value):
                self.assertEqual(state['entries']['one']['latest']['status'], 'needs_review')
        payload = dict(original, beginDate='2027-01-04T14:00:00', endDate='2027-01-04T18:00:00')
        state = update(dict(entries={'one': candidate('95413')}), load=lambda url: json.dumps(payload).encode(), now=NOW)
        self.assertEqual(state['entries']['one']['latest']['status'], 'date_conflict')

    def test_failure_retains_last_good_and_never_becomes_fresh_confirmation(self):
        queue = dict(entries={'one': candidate('95413')})
        first = update(queue, load=lambda url: raw('PelmenGlazov'), now=NOW)
        old = deepcopy(first)
        def failed(url):
            raise OSError('unavailable')
        second = update(queue, first, load=failed, now=NOW + timedelta(hours=7))
        self.assertEqual(second['entries']['one']['latest']['status'], 'unavailable')
        self.assertEqual(second['entries']['one']['last_success'], first['entries']['one']['last_success'])
        self.assertEqual(first, old)

    def test_zero_team_scoring_and_service_hours_are_not_published_core_facts(self):
        entries = {event: candidate(event) for event, code in CASES}
        by_url = {target(candidate(event))['url']: raw(code) for event, code in CASES}
        state = update(dict(entries=entries), load=by_url.__getitem__, now=NOW)
        for event, code in CASES:
            payload = json.loads(raw(code))
            team = [r for r in payload['races'] if r['disciplineCode'] == 'run-relay']
            self.assertEqual(len(team), 1)
            self.assertEqual(team[0]['distance'], 0)
            facts = state['entries'][event]['latest']['facts']
            self.assertEqual(facts['distances_km'], [])
            self.assertFalse({'price', 'registration', 'start_time', 'slots'} & facts.keys())
        # Confirmed core facts alone have no editorial profile, ID or ready
        # catalogue change. In particular 3x5 and 3x3 are not new distances.
        root = Path(__file__).resolve().parents[2]
        plan = prepare(state, (root/'work/races.txt').read_text(encoding='utf-8-sig'),
                       json.loads((root/'work/race_details.json').read_text(encoding='utf-8-sig')),
                       json.loads((root/'work/distance_ids.json').read_text(encoding='utf-8-sig')), now=NOW)
        self.assertEqual(plan['additions'], [])
