"""Recheck changed prices against live sources before a catalogue PR is merged."""

import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from pilot.check_sources import MOSCOW, check_source, configured_sources, load_baselines
from pilot.prepare_draft import price_observations, tariff_allows_price
from pilot.check_sources import SOURCE_REGISTRY
from work.price_data import price_day
from pilot.pr_validation import collect_with_retry, RECHECK


def changed_price_dates(before, after):
    changes = []
    for race, detail in after.items():
        old_slots = {s['id']:s for s in before.get(race, {}).get('slots', [])}
        for slot in detail.get('slots', []):
            old = old_slots.get(slot['id'])
            if old and old.get('priceUntil') != slot.get('priceUntil') and slot.get('priceUntil'):
                changes.append((race, slot['id'], slot['km'], slot.get('price'), slot['priceUntil']))
    return changes


def supports_price_dates(race, baselines):
    rid = baselines[race]['id']
    return (str(rid) in SOURCE_REGISTRY.get('tariff_sources', {}) or rid in SOURCE_REGISTRY['toplist_price_events']
            or any(s.race==race and ('tariff_schedule' in s.checks or '-commerce-' in s.key and 'price_rub' in s.checks) for s in configured_sources(baselines)))


def validate_price_dates(report, changes, baselines):
    observed = price_observations(report, baselines)
    failures = []
    for race, sid, km, price, until in changes:
        price_day(until)
        from pilot.autopilot_validation import conflict_reason, selected
        choice=selected(report,baselines,race,'price_until',sid=sid)
        if choice is not None:
            conflict = conflict_reason(choice)
            if conflict or choice['new']!=until:
                failures.append(f'{race}/{sid}: ' + (conflict or 'срок цены расходится с выбранным источником'))
            continue
        if not supports_price_dates(race, baselines) or until < report['day']:
            continue  # Manual source review / an already expired historical price.
        fields = [f for _,f in observed.get((race, sid), []) if f.get('slot_id') == sid
                  and f.get('tariff_verified') and f.get('valid_through') == until and f['observed'] == price]
        if len(fields) != 1 or validate(report, [(race, sid, km, price)], baselines):
            failures.append(f'{race} · #{sid} · priceUntil={until}')
    return failures


def changed_prices(before, after):
    changes = []
    for race, detail in after.items():
        old_slots = {slot['id']: slot for slot in before.get(race, {}).get('slots', [])}
        for slot in detail.get('slots', []):
            old = old_slots.get(slot.get('id'))
            if old and 'price' in slot and old.get('price') != slot['price']:
                if old['km'] != slot['km']:
                    raise ValueError(f'{race}: distance and price changed together; editorial review required')
                changes.append((race, slot['id'], slot['km'], slot['price']))
    return changes


def validate(report, changes, baselines):
    observed = price_observations(report, baselines)
    failures = []
    for change in changes:
        if len(change) == 4:
            race, sid, km, expected = change
        else:
            race, km, expected = change
            failures.append(f'{race}: нет постоянного ID дистанции')
            continue
        bound = [s for s in baselines[race]['slots'] if type(sid) is int and s['id'] == sid and s['km'] == km]
        label = f'{race} · #{sid} · {km:g} км · {expected} ₽'
        if len(bound) != 1:
            failures.append(label)
            continue
        sid = bound[0]['id']
        from pilot.autopilot_validation import conflict_reason, selected
        choice=selected(report,baselines,race,'price_rub',sid=sid)
        if choice is not None:
            conflict = conflict_reason(choice)
            if conflict or choice['new']!=expected:
                failures.append(f'{label}: {conflict}' if conflict else label)
            continue
        fields = [field for _, field in observed.get((race, sid), [])
                  if type(field.get('slot_id')) is int and field['slot_id'] == sid]
        if (len(fields) != 1 or fields[0]['decision'] not in ('candidate', 'unchanged', 'observed_only')
                or fields[0]['observed'] != expected
                or not tariff_allows_price(report, race, sid, expected, baselines)):
            failures.append(label)
    return failures


def validate_tariffs(report, changes, baselines):
    from pilot.autopilot_validation import conflict_reason, selected
    failures = []
    for name, sid, periods in changes:
        choice = selected(report, baselines, name, 'tariff_schedule', sid=sid)
        conflict = conflict_reason(choice)
        if conflict or choice is None or choice['new'] != periods:
            failures.append(f'{name}/{sid}: ' + (conflict or 'тарифы не подтверждены'))
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', default='FETCH_HEAD')
    args = parser.parse_args()
    head = subprocess.check_output(['git', 'rev-parse', '--verify', f'{args.head}^{{commit}}'], text=True).strip()
    from pilot.rollback import verify_head
    if verify_head(head):
        print('Подтверждён точный откат владельца');return
    base = subprocess.check_output(['git', 'merge-base', 'origin/main', head], text=True).strip()
    def details(ref):
        return json.loads(subprocess.check_output(['git', 'show', f'{ref}:work/race_details.json']))
    from pilot.catalog_names import align_renamed, read_races
    # Переименованный старт сравниваем с его прежней записью по постоянному ID.
    before, after = align_renamed(details(base), read_races(base), read_races(head)), details(head)
    from pilot.race_additions import reviewed_update_names
    abroad = reviewed_update_names(base, head)  # цены зарубежных подтверждает проверка дат по страницам профиля
    before = {name: detail for name, detail in before.items() if name not in abroad}
    after = {name: detail for name, detail in after.items() if name not in abroad}
    changes = changed_prices(before, after)
    schedules=[(name,s['id'],s.get('tariffs',[])) for name,d in after.items() for s in d.get('slots',[]) if s.get('tariffs',[])!=next((x.get('tariffs',[]) for x in before.get(name,{}).get('slots',[]) if x['id']==s['id']),[])]
    dates = changed_price_dates(before, after)
    if not changes and not dates and not schedules:
        print('No existing course prices or price dates were changed.')
        return
    baselines = load_baselines()
    names = {race for race, _, _, _ in changes}
    names.update(name for name,_,_ in schedules)
    names.update(race for race, _, _, _, until in dates if supports_price_dates(race, baselines)
                 and until >= datetime.now(MOSCOW).date().isoformat())
    selected = [source for source in configured_sources(baselines)
                if source.race in names and ('price_rub' in source.checks or 'tariff_rub' in source.checks)]
    def collect():
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda source: check_source(source, baselines[source.race], None), selected))
        return {'day': datetime.now(MOSCOW).date().isoformat(), 'sources': results}
    report = collect_with_retry(collect)
    from pilot.autopilot_validation import shared_choices
    with shared_choices(report, baselines):
        failures = validate(report, changes, baselines) + validate_price_dates(report, dates, baselines)
        failures += validate_tariffs(report, schedules, baselines)
    if failures:
        raise ValueError('Цены не подтверждены свежими данными: ' + '; '.join(failures) + '. ' + RECHECK)
    print(f'Confirmed current prices for {len(changes)} courses.')
    manual = sum(not supports_price_dates(race, baselines) for race, *_ in dates)
    if manual:
        print(f'{manual} price dates require the owner\'s source review; no automatic tariff reader is configured.')


if __name__ == '__main__':
    main()
