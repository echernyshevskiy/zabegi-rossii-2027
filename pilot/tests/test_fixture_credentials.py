"""Saved public pages must not import unrelated provider credentials."""
from pathlib import Path
import re
import unittest
from bs4 import BeautifulSoup

FIXTURES=Path(__file__).parent/'fixtures'


class FixtureCredentials(unittest.TestCase):
    def test_saved_text_fixtures_have_no_provider_credentials(self):
        patterns={
            'Google API key':rb'AIza[0-9A-Za-z_-]{35}',
            'GitHub token':rb'gh[pousr]_[A-Za-z0-9]{36,}',
            'private key':rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
        }
        violations=[]
        for path in FIXTURES.rglob('*'):
            if path.is_file() and path.suffix in ('.source','.html','.json','.txt'):
                data=path.read_bytes()
                for name,pattern in patterns.items():
                    if re.search(pattern,data):violations.append(str(path.relative_to(FIXTURES))+': '+name)
        # Never include matched material in CI logs.
        self.assertFalse(violations, '\n'.join(violations))

    def test_ironstar_keeps_event_jsonld_without_application_bootstrap(self):
        page=BeautifulSoup((FIXTURES/'new-races/ironstar.source').read_bytes(),'html.parser')
        scripts=page.select('script')
        self.assertEqual(len(scripts),2)
        self.assertTrue(all(s.get('type')=='application/ld+json' for s in scripts))
        self.assertIsNotNone(page.select_one('h1'))
        self.assertIsNotNone(page.select_one('article.article-content'))


if __name__=='__main__':unittest.main()
