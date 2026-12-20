"""Download public regulations for editorial inspection on a workflow runner."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from bs4 import BeautifulSoup

from pilot.check_sources import MAX_DOCUMENT_BYTES, SOURCE_EXCEPTIONS, SOURCE_REGISTRY, race_name_key, visible_text


def download(url):
    with urlopen(Request(url, headers={'User-Agent': 'ZabegiRossii2027SourceCheck/0.1'}), timeout=20) as response:
        data = response.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES or not data:
        raise ValueError('Document exceeds the size limit or is empty')
    return data


def inspect(race_id, directory):
    result = {'race_id': race_id}
    try:
        if event := SOURCE_REGISTRY['myrace_events'].get(str(race_id)):
            page = BeautifulSoup(download(f'https://myrace.info/events/{event["id"]}'), 'html.parser')
            titles = page.select('.event-header .heading-huge, .event-header .heading-medium')
            if len(titles) != 1 or race_name_key(visible_text(titles[0])) != race_name_key(event['title']):
                raise ValueError('MyRace document event identity does not match')
            links = {a['href'] for a in page.select('a[href]') if re.fullmatch(
                r'Положение(?: .+)?|Регламент участия', visible_text(a))}
            if len(links) != 1:
                raise ValueError('MyRace regulation link is missing or ambiguous')
            url = links.pop()
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or parsed.username or parsed.password:
                raise ValueError('Unsupported regulation URL')
            if parsed.hostname == 'disk.yandex.ru' and parsed.path.startswith('/i/'):
                result['public_url'] = url
                url = json.loads(download('https://cloud-api.yandex.net/v1/disk/public/resources/download?public_key='
                                          + quote(url, safe='')))['href']
                location = urlsplit(url)
                if (location.scheme != 'https' or location.username or location.password
                        or not ((location.hostname or '').endswith('.yandex.net')
                                or location.hostname == 'downloader.disk.yandex.ru')):
                    raise ValueError('Unsupported Yandex download URL')
            elif parsed.hostname != 'myrace.info' or not parsed.path.startswith('/static/'):
                raise ValueError('Unsupported MyRace regulation host')
            filename = parsed.path.rsplit('/', 1)[-1]
        else:
            code = SOURCE_REGISTRY['platform_events'][str(race_id)]['code']
            payload = json.loads(download('https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=' + quote(code)))
            file_code, filename = payload['termsFileCode'], payload['termsFilePath']
            if (not isinstance(file_code, str) or not re.fullmatch(r'[0-9a-fA-F-]{36}', file_code)
                    or not isinstance(filename, str) or not filename):
                raise ValueError('Regulation file identifier is missing')
            url = f'https://reg.russiarunning.com/file/{file_code}/{quote(filename, safe="")}/download'
        data = download(url)
        if data.startswith(b'%PDF-'):
            pdf = PdfReader(BytesIO(data))
            text = '\n\n'.join(page.extract_text() for page in pdf.pages[:30])
            suffix = '.pdf'
            result.update(pages=len(pdf.pages), extracted_pages=min(30, len(pdf.pages)))
        elif data.startswith(b'PK'):
            with ZipFile(BytesIO(data)) as archive:
                if archive.getinfo('word/document.xml').file_size > 10_000_000:
                    raise ValueError('Document XML is too large')
                tree = ElementTree.fromstring(archive.read('word/document.xml'))
                text = '\n'.join(''.join(node.itertext()) for node in tree.iter() if node.tag.endswith('}p'))
            suffix = '.docx'
        elif data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
            suffix = '.doc'
            path = directory / f'{race_id}{suffix}'
            path.write_bytes(data)
            text = subprocess.run(['antiword', '-m', 'UTF-8.txt', str(path)], check=True,
                                  capture_output=True, timeout=30).stdout.decode('utf-8')
        else:
            raise ValueError('Downloaded content is not a PDF, DOCX or legacy DOC')
        (directory / f'{race_id}{suffix}').write_bytes(data)
        (directory / f'{race_id}.txt').write_text(text, encoding='utf-8')
        result.update(url=url, filename=filename, sha256=sha256(data).hexdigest(), status='read')
    except (*SOURCE_EXCEPTIONS, KeyError, BadZipFile, ElementTree.ParseError, subprocess.SubprocessError) as error:
        result.update(status='error', error=str(error)[:200])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--race-id', type=int, nargs='+', required=True)
    args = parser.parse_args()
    root = Path('.pilot/document-inspection')
    root.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda race_id: inspect(race_id, root), args.race_id))
    (root / 'manifest.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(results, ensure_ascii=False))


if __name__ == '__main__':
    main()
