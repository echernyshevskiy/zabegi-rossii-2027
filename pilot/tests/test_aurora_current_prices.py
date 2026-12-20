from datetime import datetime, timedelta
import json
from pathlib import Path
import unittest

from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import SourceError, configured_sources


class AuroraCurrentPrices(unittest.TestCase):
    def test_prices_use_live_public_feed_and_exact_course_codes(self):
        fixtures = Path(__file__).parent / 'fixtures/commercial'
        html = (fixtures / 'aurora-92.html').read_bytes()
        payload = json.loads((fixtures / 'aurora-92-prices.source').read_bytes())
        now = datetime.fromisoformat(payload['updated_at']) + timedelta(minutes=5)
        baselines = load_baselines()
        baseline = baselines['Aurora Trail']
        source = next(s for s in configured_sources(baselines) if s.key == 'official-commerce-92')
        self.assertEqual(source.companion(html).url, 'https://api.auroratrail.run/api/prices')
        with self.assertRaises(SourceError):
            source.companion(html.replace(b'api.auroratrail.run', b'example.org'))

        def prices(raw):
            fields = source.parse(html, baseline, companion=json.dumps(raw), now=now)
            return {f['slot_id']: f['observed'] for f in fields if f['decision'] != 'review'}

        self.assertEqual(prices(payload), {1: 2000, 2: 3000, 3: 4000, 4: 4000, 5: 7000})
        payload['prices']['07KM']['distance_id'] = 'meteor_kids'
        self.assertEqual(prices(payload), {2: 3000, 3: 4000, 4: 4000, 5: 7000})
        payload['updated_at'] = (now - timedelta(days=2)).isoformat()
        with self.assertRaises(SourceError):
            prices(payload)
