from datetime import datetime, timezone
import json
from pathlib import Path
import unittest

from pilot.catalogue_snapshot import load_baselines
from pilot.check_sources import configured_sources


class ArgamakBasicTickets(unittest.TestCase):
    def test_prices_use_exact_no_shirt_variants(self):
        baselines = load_baselines()
        baseline = baselines['Аргамак Трейл']
        source = next(s for s in configured_sources(baselines) if s.key == 'russiarunning-commerce-118')
        fixtures = Path(__file__).parent / 'fixtures/commercial'
        metadata = json.loads((fixtures / 'rr-118.source').read_bytes())
        tariffs = (fixtures / 'rr-118-prices.source').read_bytes()
        now = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)

        def amounts():
            fields = source.parse(json.dumps(metadata), baseline, companion=tariffs, now=now)
            return {f['slot_id']: f['observed'] for f in fields
                    if f['field'] == 'price_rub' and f['decision'] != 'review'}

        self.assertEqual(amounts(), {2: 2200, 3: 3000, 4: 3700})
        ticket = next(row for row in metadata['races'] if row['distance'] == 7 and 'без майки' in row['name'])
        ticket['name'] = ticket['name'].replace('без майки', 'с майкой')
        self.assertEqual(amounts(), {2: 2200, 4: 3700})
