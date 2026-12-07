"""Recheck changed prices against live sources before a catalogue PR is merged."""

import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from pilot.check_sources import MOSCOW, check_source, configured_sources, load_baselines
from pilot.prepare_draft import price_observations, tariff_allows_price


def changed_prices(before, after):
    changes = []
    for race, detail in after.items():
        old_slots = {slot['id']: slot for slot in before.get(race, {}).get('slots', [])}
        for slot in detail.get('slots', []):
            old = old_slots.get(slot.get('id'))
            if old and 'price' in slot and old.get('price') != slot['price']:
                if old['km'] != slot['km']:
                    raise ValueError(f'{race}: distance and price changed together; editorial review required')
                changes.append((race, slot['km'], slot['price']))
    return changes


def validate(report, changes, baselines):
    observed = price_observations(report, baselines)
    failures = []
    for race, km, expected in changes:
        fields = [field for _, field in observed.get((race, km), [])]
        if (len(fields) != 1 or fields[0]['decision'] not in ('candidate', 'unchanged', 'observed_only')
                or fields[0]['observed'] != expected
                or not tariff_allows_price(report, race, km, expected, baselines)):
            failures.append(f'{race} · {km:g} км · {expected} ₽')
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', default='FETCH_HEAD')
    args = parser.parse_args()
    head = subprocess.check_output(['git', 'rev-parse', '--verify', f'{args.head}^{{commit}}'], text=True).strip()
    base = subprocess.check_output(['git', 'merge-base', 'origin/main', head], text=True).strip()
    def details(ref):
        return json.loads(subprocess.check_output(['git', 'show', f'{ref}:work/race_details.json']))
    changes = changed_prices(details(base), details(head))
    if not changes:
        print('No existing course prices were changed.')
        return
    baselines = load_baselines()
    names = {race for race, _, _ in changes}
    selected = [source for source in configured_sources(baselines)
                if source.race in names and ('price_rub' in source.checks or 'tariff_rub' in source.checks)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda source: check_source(source, baselines[source.race], None), selected))
    report = {'day': datetime.now(MOSCOW).date().isoformat(), 'sources': results}
    failures = validate(report, changes, baselines)
    if failures:
        raise ValueError('Prices need fresh confirmation: ' + '; '.join(failures))
    print(f'Confirmed current prices for {len(changes)} courses.')


if __name__ == '__main__':
    main()
