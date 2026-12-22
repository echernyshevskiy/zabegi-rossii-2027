"""Temporary GitHub failures are repeated for reads only."""
import subprocess
import unittest
from unittest.mock import patch

from pilot import github_read


def failure(text):
    return subprocess.CalledProcessError(1, ['gh'], stderr=text)


class GithubRead(unittest.TestCase):
    def run_read(self, *results):
        done = [subprocess.CompletedProcess([], 0, stdout=r) if isinstance(r, str) else r for r in results]
        with patch('pilot.github_read.subprocess.run', side_effect=done) as run, \
             patch('pilot.github_read.time.sleep') as sleep, patch('sys.stderr'):
            try:
                return github_read.read('repos/o/r/issues/1'), run.call_count, sleep.call_count
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                return type(error), run.call_count, sleep.call_count

    def test_temporary_failure_is_repeated(self):
        # 21.12.2026: обработка заявок упала из-за одного ответа 504.
        for problem in (failure('gh: HTTP 504'), failure('error connecting to api.github.com'),
                        subprocess.TimeoutExpired('gh', 60)):
            with self.subTest(problem):
                self.assertEqual(self.run_read(problem, '{}'), ('{}', 2, 1))

    def test_refusal_is_not_repeated(self):
        for text in ('gh: Not Found (HTTP 404)', 'gh: rate limit exceeded (HTTP 403)', 'gh: Bad credentials (HTTP 401)'):
            with self.subTest(text):
                self.assertEqual(self.run_read(failure(text)), (subprocess.CalledProcessError, 1, 0))

    def test_lasting_failure_is_reported(self):
        self.assertEqual(self.run_read(*[failure('gh: HTTP 502')] * 3), (subprocess.CalledProcessError, 3, 2))

    def test_only_get_requests(self):
        with patch('pilot.github_read.subprocess.run', return_value=subprocess.CompletedProcess([], 0, stdout='1')) as run:
            github_read.read('--paginate', 'x')
        self.assertEqual(run.call_args.args[0], ['gh', 'api', '--method', 'GET', '--paginate', 'x'])


if __name__ == '__main__':
    unittest.main()
