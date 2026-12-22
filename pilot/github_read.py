"""Read GitHub through gh, repeating only a temporary server or network failure.

Only reads are repeated: a write that timed out may already have been performed.
"""
import re
import subprocess
import sys
import time

DELAYS = (3, 10)
TEMPORARY = re.compile(r'\bHTTP 5\d\d\b|timeout|timed out|connection reset|connection refused|'
                       r'error connecting|unexpected EOF|TLS handshake|temporary failure', re.I)


def read(*args):
    """Output of `gh api` for a GET request; a refusal (403, 404…) fails at once."""
    command = ['gh', 'api', '--method', 'GET', *args]
    for delay in (*DELAYS, None):
        try:
            return subprocess.run(command, check=True, capture_output=True, text=True,
                                  encoding='utf-8', timeout=60).stdout
        except subprocess.TimeoutExpired:
            if delay is None:
                raise
            reason = 'timeout'
        except subprocess.CalledProcessError as error:
            reason = (error.stderr or '').strip()
            print(reason[:500], file=sys.stderr)
            if delay is None or not TEMPORARY.search(reason):
                raise
        print(f'GitHub временно не ответил, повтор через {delay} с', file=sys.stderr)
        time.sleep(delay)
