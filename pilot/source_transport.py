"""Per-run pacing and bounded cooldown for the intermittently slow GoldenUltra host."""
from contextlib import contextmanager
from threading import Lock
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit


def family(url):
    host = urlsplit(url).hostname or ''
    return 'goldenultra.ru' if host == 'goldenultra.ru' or host.endswith('.goldenultra.ru') else None


class HostCooldown(URLError):
    def __init__(self, seconds, *, exhausted=False):
        self.retry_after_seconds = max(1, int(seconds) + 1)
        super().__init__('Host waiting budget exhausted; source not downloaded in this run' if exhausted else
                         f'Temporary host cooldown; source not downloaded; retry after {self.retry_after_seconds}s')


class Transport:
    def __init__(self, *, interval=1.0, cooldown=60.0, budget=150.0, clock=time.monotonic, sleep=time.sleep):
        self.interval, self.cooldown = interval, cooldown
        # Seconds one run may lose on hung connections and cooldown waits of the family
        # (20.12.2026: an unresponsive host used to take 9 of the 18 minutes of a run).
        self.budget = budget
        self.clock, self.sleep = clock, sleep
        self.lock = Lock()
        self.reset()

    def reset(self):
        # Called before workers start a new full run; no old result is reused.
        self.finished = None
        self.failures = {}
        self.blocked_until = {}
        self.recovered_hosts = set()
        self.lost = 0.0

    def recover(self, url, *, max_wait=60):
        """One bounded probe per host/run; never bypass a longer Retry-After."""
        if family(url) is None:return False
        host=urlsplit(url).hostname
        with self.lock:
            remaining=self.blocked_until.get(host,0)-self.clock()
            if remaining<=0 or remaining>max_wait or host in self.recovered_hosts:return False
            if self.lost+remaining>=self.budget:return False
            self.recovered_hosts.add(host)
            self.lost+=remaining
            self.sleep(remaining)
            return True

    @contextmanager
    def request(self, url, *, temporary):
        if family(url) is None:
            yield
            return
        host = urlsplit(url).hostname
        with self.lock:
            if self.lost >= self.budget:
                raise HostCooldown(self.cooldown, exhausted=True)
            remaining = self.blocked_until.get(host, 0) - self.clock()
            if remaining > 0:
                raise HostCooldown(remaining)
            if self.finished is not None:
                delay = self.interval - (self.clock() - self.finished)
                if delay > 0:
                    self.sleep(delay)
            started = self.clock()
            try:
                yield
            except Exception as error:
                headers = error.headers if isinstance(error, HTTPError) and error.headers else {}
                rate_limited = isinstance(error, HTTPError) and (
                    error.code == 429 or error.code == 503 and bool(headers.get('Retry-After')))
                # An individual broken page (e.g. HTTP 500/404) must not suspend
                # otherwise reachable documents on the same host.
                if temporary(error) and not isinstance(error, HTTPError):
                    self.lost += self.clock() - started
                if (temporary(error) and not isinstance(error, HTTPError)) or rate_limited:
                    self.failures[host] = self.failures.get(host, 0) + 1
                    if self.failures[host] >= 2 or rate_limited:
                        wait = self.cooldown
                        if isinstance(error, HTTPError):
                            value = headers.get('Retry-After', '').strip()
                            if value.isdecimal() and len(value) <= 6:
                                wait = min(86400, max(wait, int(value)))
                        self.blocked_until[host] = self.clock() + wait
                else:
                    self.failures[host] = 0
                raise
            else:
                self.failures[host] = 0
                self.blocked_until.pop(host, None)
            finally:
                self.finished = self.clock()


def batches(groups, *, url_of=lambda group: group[0].url):
    """One worker handles the family in sequence; other workers remain available.

    URL/media grouping is retained inside each batch, so shared reads still happen
    once and report ordering can still be reconstructed from configured sources.
    """
    output, slow = [], []
    for group in groups:
        if family(url_of(group)):
            if not slow:
                output.append(slow)
            slow.append(group)
        else:
            output.append([group])
    return output
