from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from pilot.check_sources import Source, check_source, is_temporary
from pilot.source_transport import HostCooldown, Transport, batches, family


class Clock:
    def __init__(self): self.now = 0; self.waits = []
    def time(self): return self.now
    def sleep(self, delay): self.waits.append(delay); self.now += delay


class SourceTransportTests(TestCase):
    def policy(self):
        clock = Clock()
        return Transport(clock=clock.time, sleep=clock.sleep), clock

    def test_family_scope_and_worker_batches_preserve_shared_url_groups(self):
        self.assertEqual(family('https://video.goldenultra.ru/a'), 'goldenultra.ru')
        self.assertIsNone(family('https://goldenultra.ru.evil.example/a'))
        groups = [[Mock(url='https://goldenultra.ru/a')], [Mock(url='https://other.example/a')],
                  [Mock(url='https://goldenultra.ru/b')], [Mock(url='https://video.goldenultra.ru/c')]]
        scheduled = batches(groups)
        self.assertEqual(scheduled, [[groups[0], groups[2], groups[3]], [groups[1]]])

    def test_request_gap_uses_end_of_response_and_does_not_wait_for_other_hosts(self):
        policy, clock = self.policy()
        with policy.request('https://goldenultra.ru/a', temporary=is_temporary): clock.now += 2
        with policy.request('https://other.example/b', temporary=is_temporary): pass
        self.assertEqual(clock.waits, [])
        with policy.request('https://video.goldenultra.ru/b', temporary=is_temporary): pass
        self.assertEqual(clock.waits, [1])

    def test_connection_failures_open_bounded_cooldown_and_reset_next_run(self):
        policy, clock = self.policy()
        for _ in range(2):
            with self.assertRaises(URLError), policy.request('https://goldenultra.ru/a', temporary=is_temporary):
                raise URLError(TimeoutError('connect'))
        with self.assertRaises(HostCooldown) as caught, policy.request('https://goldenultra.ru/b', temporary=is_temporary):
            self.fail('must not fetch while host is cooling down')
        self.assertTrue(is_temporary(caught.exception))
        with policy.request('https://video.goldenultra.ru/mirror', temporary=is_temporary): pass
        with policy.request('https://other.example/a', temporary=is_temporary): pass
        clock.now += 61
        with policy.request('https://goldenultra.ru/recovered', temporary=is_temporary): pass
        self.assertEqual(policy.failures['goldenultra.ru'], 0)
        policy.reset()
        self.assertEqual(policy.failures, {})

    def test_hung_host_stops_taking_time_when_the_run_budget_is_spent(self):
        policy, clock = self.policy()
        def hang(url):
            with self.assertRaises(URLError) as caught, policy.request(url, temporary=is_temporary):
                clock.now += 30
                raise URLError(TimeoutError('read'))
            return caught.exception
        for number in range(40):  # Every page of the host is tried, as a full run does.
            url = f'https://goldenultra.ru/{number}'
            if isinstance(hang(url), HostCooldown) and policy.recover(url): hang(url)
            clock.now += 61
        self.assertLess(policy.lost, policy.budget + 30)
        self.assertIsInstance(hang('https://goldenultra.ru/last'), HostCooldown)
        self.assertIn('budget', str(hang('https://video.goldenultra.ru/mirror')))
        self.assertFalse(policy.recover('https://goldenultra.ru/last'))
        with policy.request('https://other.example/a', temporary=is_temporary): pass
        policy.reset()
        with policy.request('https://goldenultra.ru/next-run', temporary=is_temporary): pass

    def test_slow_successful_answers_do_not_spend_the_budget(self):
        policy, clock = self.policy()
        for number in range(20):
            with policy.request(f'https://goldenultra.ru/{number}', temporary=is_temporary): clock.now += 25
        self.assertEqual(policy.lost, 0)

    def test_http_429_defers_further_requests_without_sleeping_retry_after(self):
        policy, clock = self.policy()
        headers = Message(); headers['Retry-After'] = '120'
        with self.assertRaises(HTTPError) as failed, policy.request('https://goldenultra.ru/a', temporary=is_temporary):
            raise HTTPError('https://goldenultra.ru/a', 429, 'slow down', headers, None)
        failed.exception.close()
        with self.assertRaises(HostCooldown) as caught, policy.request('https://goldenultra.ru/b', temporary=is_temporary): pass
        self.assertGreaterEqual(caught.exception.retry_after_seconds, 120)
        self.assertEqual(clock.waits, [])

    def test_parse_and_nonretryable_http_failures_never_suspend_a_host(self):
        policy, clock = self.policy()
        for _ in range(3):
            with self.assertRaises(ValueError), policy.request('https://goldenultra.ru/a', temporary=is_temporary):
                raise ValueError('unreviewed content')
        with policy.request('https://goldenultra.ru/other', temporary=is_temporary): pass
        self.assertFalse(policy.blocked_until)
        for _ in range(3):
            with self.assertRaises(HTTPError) as failed, policy.request('https://goldenultra.ru/broken-pdf', temporary=is_temporary):
                raise HTTPError('https://goldenultra.ru/broken-pdf', 500, 'broken document', Message(), None)
            failed.exception.close()
        with policy.request('https://goldenultra.ru/healthy-page', temporary=is_temporary): pass
        self.assertFalse(policy.blocked_until)

    def test_deferred_source_reports_error_and_never_fabricates_fields(self):
        policy, clock = self.policy()
        policy.cooldown = 120  # A long server pause must still defer without probing.
        opener = Mock()
        opener.open.side_effect = URLError(TimeoutError('connect'))
        source = Source('first', None, 'https://goldenultra.ru/a', 'text/html', lambda data, baseline: [], ())
        other = Source('second', None, 'https://goldenultra.ru/b', 'text/html', lambda data, baseline: [], ())
        with patch('pilot.check_sources.TRANSPORT', policy), patch('pilot.check_sources.source_opener', return_value=opener), patch('pilot.check_sources.time.sleep', side_effect=clock.sleep):
            failed = check_source(source, {}, None)
            deferred = check_source(other, {}, None)
        self.assertEqual(opener.open.call_count, 2)
        self.assertEqual((failed['status'], deferred['status']), ('error', 'error'))
        self.assertTrue(deferred['deferred'])
        self.assertTrue(deferred['retryable'])
        self.assertNotIn('fields', deferred)

    def test_regulation_download_respects_the_same_host_cooldown(self):
        from pilot.document_monitor import download
        policy, clock = self.policy()
        for _ in range(2):
            with self.assertRaises(URLError), policy.request('https://goldenultra.ru/a', temporary=is_temporary):
                raise URLError(TimeoutError('connect'))
        opener = Mock()
        with patch('pilot.document_monitor.TRANSPORT', policy), patch('pilot.document_monitor.build_opener', return_value=opener):
            with self.assertRaises(HostCooldown):
                download('https://goldenultra.ru/rules.pdf', {'goldenultra.ru'})
        opener.open.assert_not_called()

    def test_same_family_connections_cannot_overlap(self):
        policy, clock = self.policy()
        first_entered, second_started, release, second_entered = Event(), Event(), Event(), Event()
        def first():
            with policy.request('https://goldenultra.ru/a', temporary=is_temporary):
                first_entered.set()
                self.assertTrue(release.wait(2))
        def second():
            second_started.set()
            with policy.request('https://video.goldenultra.ru/b', temporary=is_temporary): second_entered.set()
        with ThreadPoolExecutor(max_workers=2) as executor:
            a = executor.submit(first)
            self.assertTrue(first_entered.wait(2))
            b = executor.submit(second)
            self.assertTrue(second_started.wait(2))
            self.assertFalse(second_entered.is_set())
            release.set()
            a.result(); b.result()
        self.assertTrue(second_entered.is_set())
