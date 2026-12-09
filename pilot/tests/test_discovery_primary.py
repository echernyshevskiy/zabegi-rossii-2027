from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pilot.discovery_primary import HERO_URL, ironstar, request, update, zabeg
from pilot.proposal_inbox import public_target


FIXTURES = Path(__file__).parent / 'fixtures/discovery_primary'
NOW = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)
SLUG = 'manstar-voronezh-2027'
URL = 'https://iron-star.com/event/' + SLUG


def sample():
    return (FIXTURES / (SLUG + '.source')).read_bytes()


def candidate(key='one', *, source='ironstar-index', name='MANSTAR ВОРОНЕЖ 2027', place='Воронеж',
              day='2027-06-05', url=URL):
    return key, dict(status='pending', category='new', start=day,
                     discovery_members=[dict(id=key, source=source, name=name, place=place, date=day, url=url)])


def queue(*entries):
    return dict(entries=dict(entries))


class DiscoveryPrimaryTests(TestCase):
    def route(self):
        return dict(url=URL, name='MANSTAR ВОРОНЕЖ 2027', place='Воронеж')

    def test_real_event_scope_ignores_other_event_cards_and_office_address(self):
        data = sample().replace(b'</body>', '<div class="event-item"><div class="date">24.01.2027</div><div class="place">Москва</div></div></body>'.encode())
        facts = ironstar(data, self.route())
        self.assertEqual(facts['dates'], ['2027-06-05'] * 2)
        self.assertEqual(facts['place'], 'Воронеж')
        self.assertEqual(facts['distances_km'], [5])
        for forbidden in ('price', 'registration', 'time', 'start_time'):
            self.assertNotIn(forbidden, facts)

    def test_identity_date_place_and_complete_html_all_required(self):
        for original, replacement in [(b'</html>', b''), (b'<h1>', b'<h2>'),
                                      (b'2027-06-05', b'2026-06-05'),
                                      (b'05.06.2027', b'06.06.2027'),
                                      (b'+03:00', b''),
                                      ('5 км'.encode(), '7 км'.encode())]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                ironstar(sample().replace(original, replacement), self.route())
        for altered in (dict(self.route(), name='IRONLADY ВОРОНЕЖ 2027'),
                        dict(self.route(), place='Москва'), dict(self.route(), url=URL + '-different')):
            with self.assertRaises(ValueError):
                ironstar(sample(), altered)

    def test_cancelled_event_cannot_prepare_an_addition_from_unchanged_dates(self):
        cancelled = sample().replace(b'"@type": "Event"', b'"@type": "Event", "eventStatus": "https://schema.org/EventCancelled"')
        with self.assertRaisesRegex(ValueError, 'status'):
            ironstar(cancelled, self.route())
        cancelled = sample().replace('ДИСТАНЦИЯ'.encode(), 'Забег отменён. ДИСТАНЦИЯ'.encode())
        with self.assertRaisesRegex(ValueError, 'cancellation'):
            ironstar(cancelled, self.route())

    def test_hero_public_city_not_hidden_hours_or_other_city(self):
        raw = (FIXTURES / 'zabeg.source').read_bytes()
        expected = dict(name='ЗаБег.РФ · Барнаул', place='Барнаул')
        facts = zabeg(raw, expected)
        self.assertEqual(facts['dates'], ['2027-05-22'] * 2)
        self.assertTrue(facts['regulation_links'][0].endswith('.docx'))
        self.assertEqual(facts['distances_km'], [])
        self.assertNotIn('start_time', facts)
        for alter in ('private', 'season', 'duplicate'):
            data = json.loads(raw)
            row = next(x for x in data['values'] if x['city']['name_ru'] == 'Барнаул')
            if alter == 'private': row['public'] = False
            elif alter == 'season': row['event_public_id'] = 'zabeg2026'
            else: data['values'].append(deepcopy(row))
            with self.assertRaises(ValueError):
                zabeg(json.dumps(data).encode(), expected)

    def test_first_success_and_cache_never_refresh_the_confirmation_date(self):
        calls = []
        q = queue(candidate())
        first = update(q, load=lambda url: calls.append(url) or sample(), now=NOW)
        self.assertEqual(calls, [URL])
        row = first['entries']['one']
        self.assertEqual(row['latest']['status'], 'confirmed_core')
        again = update(q, first, load=lambda url: self.fail('cache must not fetch'), now=NOW + timedelta(hours=1))
        self.assertEqual(again['entries']['one']['latest']['status'], 'cached')
        self.assertEqual(again['entries']['one']['latest']['checked_at'], row['last_success']['checked_at'])
        self.assertEqual(again['entries']['one']['last_success'], row['last_success'])

    def test_timeout_bad_page_and_conflicting_date_keep_last_good_facts(self):
        q = queue(candidate())
        first = update(q, load=lambda url: sample(), now=NOW)
        def unavailable(url): raise TimeoutError('private transport internals')
        for loader, expected in [(unavailable, 'unavailable'), (lambda url: b'<html>maintenance</html>', 'needs_review'),
                                 (lambda url: sample().replace(b'2027-06-05', b'2027-06-06').replace(b'05.06.2027', b'06.06.2027'), 'date_conflict')]:
            result = update(q, first, load=loader, now=NOW + timedelta(hours=7))
            row = result['entries']['one']
            self.assertEqual(row['latest']['status'], expected)
            self.assertEqual(row['last_success'], first['entries']['one']['last_success'])
            self.assertNotIn('private transport internals', json.dumps(result))
            self.assertEqual(first['entries']['one']['latest']['status'], 'confirmed_core')

    def test_changed_candidate_then_failed_check_cannot_cache_old_confirmation(self):
        q = queue(candidate())
        first = update(q, load=lambda url: sample(), now=NOW)
        changed = queue(candidate(day='2027-06-06'))
        def fail(url): raise TimeoutError()
        failed = update(changed, first, load=fail, now=NOW + timedelta(minutes=1))
        calls = []
        retried = update(changed, failed, load=lambda url: calls.append(url) or sample(), now=NOW + timedelta(minutes=2))
        self.assertEqual(calls, [URL])
        self.assertEqual(retried['entries']['one']['latest']['status'], 'date_conflict')

    def test_same_primary_url_is_fetched_once_for_multiple_city_candidates(self):
        q = queue(candidate('barnaul', source='zabeg-index', name='ЗаБег.РФ · Барнаул', place='Барнаул', day='2027-05-22'),
                  candidate('tyumen', source='zabeg-index', name='ЗаБег.РФ · Тюмень', place='Тюмень', day='2027-05-22'))
        calls = []
        result = update(q, load=lambda url: calls.append(url) or (FIXTURES / 'zabeg.source').read_bytes(), now=NOW)
        self.assertEqual(calls, [HERO_URL])
        self.assertTrue(all(x['latest']['status'] == 'confirmed_core' for x in result['entries'].values()))

    def test_unknown_sources_children_and_budget_do_not_become_confirmed(self):
        q = queue(candidate('child', url=URL.replace('manstar', 'starkids')),
                  candidate('aggregator', source='probeg-index', url='https://probeg.org/event/1/'),
                  candidate('regular'))
        result = update(q, load=lambda url: self.fail('no requests under zero budget'), max_requests=0, now=NOW)
        self.assertEqual({k: r['latest']['status'] for k, r in result['entries'].items()},
                         {'aggregator': 'needs_adapter', 'child': 'children_only', 'regular': 'deferred'})
        self.assertTrue(all('last_success' not in r for r in result['entries'].values()))

    def test_one_failed_source_does_not_stop_another(self):
        q = queue(candidate(), candidate('hero', source='zabeg-index', name='ЗаБег.РФ · Барнаул', place='Барнаул', day='2027-05-22'))
        def load(url):
            if url == URL: raise TimeoutError()
            return (FIXTURES / 'zabeg.source').read_bytes()
        result = update(q, load=load, now=NOW)
        self.assertEqual(result['entries']['one']['latest']['status'], 'unavailable')
        self.assertEqual(result['entries']['hero']['latest']['status'], 'confirmed_core')

    def test_only_pending_new_candidates_and_no_catalogue_or_queue_mutation(self):
        q = queue(candidate())
        original = deepcopy(q)
        update(q, load=lambda url: sample(), now=NOW)
        self.assertEqual(q, original)
        for field, value in [('status', 'resolved'), ('category', 'ambiguous')]:
            altered = deepcopy(q)
            altered['entries']['one'][field] = value
            result = update(altered, load=lambda url: self.fail('not eligible'), now=NOW)
            self.assertEqual(result['active'], [])

    def test_unreviewed_urls_and_private_dns_rejected_before_connection(self):
        for url in ('https://localhost/', 'http://iron-star.com/event/' + SLUG, URL + '?x=1',
                    'https://iron-star.com.attacker.example/event/' + SLUG,
                    'https://user:password@iron-star.com/event/' + SLUG):
            with self.assertRaises(ValueError): request(url)
        with patch('socket.getaddrinfo', return_value=[(0, 0, 0, '', ('127.0.0.1', 443))]):
            with self.assertRaises(ValueError): request(URL)

    def test_dual_stack_prefers_validated_ipv4_but_rejects_mixed_private_answers(self):
        public = [(0, 0, 0, '', ('2606:4700:4700::1111', 443)), (0, 0, 0, '', ('8.8.8.8', 443))]
        with patch('socket.getaddrinfo', return_value=public):
            self.assertEqual(public_target(URL)[1], '8.8.8.8')
        with patch('socket.getaddrinfo', return_value=public + [(0, 0, 0, '', ('127.0.0.1', 443))]):
            with self.assertRaises(ValueError): public_target(URL)
        with patch('socket.getaddrinfo', return_value=public[:1]):
            self.assertEqual(public_target(URL)[1], '2606:4700:4700::1111')

    def test_connection_errno_is_visible_without_raw_transport_details(self):
        def fail(url): raise OSError(101, 'private diagnostics')
        result = update(queue(candidate()), load=fail, now=NOW)
        self.assertEqual(result['entries']['one']['latest']['reason'], 'OSError errno=101')
        self.assertNotIn('private diagnostics', json.dumps(result))
