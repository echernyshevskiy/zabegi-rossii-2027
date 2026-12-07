"""Compare bounded network requests to GRUT from the workflow runner."""

import json
import socket
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen


URLS = ('https://goldenultra.ru/grut/ru', 'https://goldenultra.ru/files/regulations/grut_regulation.pdf',
        'https://video.goldenultra.ru/grut/')
USER_AGENT = 'ZabegiRossii2027SourceCheck/0.1'


def probe(case):
    url, method = case
    result = {'url': url, 'method': method}
    start = time.monotonic()
    try:
        if method == 'python':
            with urlopen(Request(url, headers={'User-Agent': USER_AGENT}), timeout=12) as response:
                result.update(status=response.status, headers_seconds=round(time.monotonic() - start, 3),
                              sample_bytes=len(response.read(1024)))
        else:
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'response'
                process = subprocess.run(
                    ['curl', '-4', '--silent', '--show-error', '--connect-timeout', '10', '--max-time', '18',
                     '--max-filesize', '5000000', '--user-agent', USER_AGENT, '--output', str(output),
                     '--write-out', '%{json}', url], capture_output=True, text=True, timeout=22,
                )
                result.update(exit_code=process.returncode, error=process.stderr[:200])
                metrics = json.loads(process.stdout)
                result.update({key: metrics.get(key) for key in
                               ('http_code', 'remote_ip', 'time_connect', 'time_appconnect',
                                'time_starttransfer', 'time_total', 'size_download', 'content_type')})
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        result['error'] = str(error)[:200]
    result['elapsed_seconds'] = round(time.monotonic() - start, 3)
    return result


def main():
    dns = {}
    for host in ('goldenultra.ru', 'video.goldenultra.ru'):
        try:
            dns[host] = sorted({row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        except OSError as error:
            dns[host] = str(error)
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(probe, [(url, method) for url in URLS for method in ('python', 'curl-ipv4')]))
    output = {'dns': dns, 'probes': results}
    Path('grut-network.json').write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(output, ensure_ascii=False))


if __name__ == '__main__':
    main()
