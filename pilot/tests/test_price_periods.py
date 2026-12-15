from copy import deepcopy
from datetime import date
from pathlib import Path
import json
from unittest import TestCase

from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines, make_field, parse_tariff_schedule
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.catalog_patch import apply_field, propose_approved
from pilot.prepare_draft import draft_id, price_observations, propose_prices
from pilot.review_commands import apply_comment
from pilot.review_queue import review_bucket, update_queue
from pilot.validate_draft_prices import changed_price_dates, validate_price_dates, validate
from pilot.scope_policy import legacy_scope


class PricePeriods(TestCase):
    def setUp(self):
        self.baselines = deepcopy(load_baselines())
        self.name = 'Altai Ultra-Trail'
        self.race = self.baselines[self.name]
        # These scenarios use the tariff fixture's historical snapshot. A valid
        # catalogue update must not turn the old-price test into a new-price test.
        prices = {1: 5000, 2: 7000, 3: 9500, 4: 12000, 5: 14000, 6: 16500,
                  7: 1650, 8: 1650, 9: 1650}
        for slot in self.race['slots']:
            slot.update(price=prices[slot['id']], priceUntil='2026-12-06')
        self.event = SOURCE_REGISTRY['myrace_events']['35']
        self.html = (Path(__file__).parent/'fixtures/aut-tariff-table.html').read_text(encoding='utf-8')
        self.source = next(s for s in configured_sources(self.baselines) if s.key == 'tariffs-35')

    def report(self, day, baselines=None):
        fields = parse_tariff_schedule(self.html, (baselines or self.baselines)[self.name],
            event=self.event, today=date.fromisoformat(day))
        return dict(day=day, sources=[dict(source=self.source.key, race=self.name, url=self.source.url,
            checked_at=day+'T10:00:00Z', fields=fields)])

    def test_announced_tariff_enters_the_queue_on_its_first_day(self):
        slot = self.race['slots'][0]
        tariff = dict(make_field('price_rub', 5500, slot['price'], 'Новый тариф'),
                      slot_id=slot['id'], slot_km=slot['km'], valid_from='2026-12-13',
                      tariff_verified=True)
        current = dict(tariff, observed=slot['price'], decision='unchanged',
                       valid_from=None, valid_through='2026-12-12')
        result = dict(source=self.source.key, race=self.name, url=self.source.url,
                      checked_at='2026-12-12T20:59:00Z', fields=[current, tariff])
        report = dict(sources=[result])
        before, _ = update_queue(report, self.baselines, {}, {})
        self.assertEqual(before['entries'], {})

        result['checked_at'] = '2026-12-12T21:00:00Z'
        after, _ = update_queue(report, self.baselines, before, {})
        item = after['entries'][f"35:price_rub:course-{slot['id']}"]
        self.assertEqual(item['proposed'], 5500)
        self.assertEqual([e['value'] for e in item['observations']], [5500])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_same_length_legacy_question_waits_for_both_permanent_tickets(self):
        source = next(s for s in configured_sources(self.baselines) if s.key == 'russiarunning-commerce-8')
        slots = [slot for slot in self.baselines[source.race]['slots'] if slot['km'] == 1]
        self.assertEqual(len(slots), 2)
        fields = []
        for slot, price in zip(slots, (1850, 2100)):
            fields.extend([
                dict(make_field('price_rub', slot['price'], slot['price'], 'Действующая цена'),
                     slot_id=slot['id'], slot_km=1),
                dict(make_field('price_rub', price, slot['price'], 'Будущий тариф'),
                     slot_id=slot['id'], slot_km=1, valid_from='2027-01-07',
                     valid_through='2027-02-21', tariff_verified=True),
            ])
        result = dict(source=source.key, race=source.race, url=source.url,
                      checked_at='2026-12-12T10:00:00Z', fields=fields)
        key = '8:price_rub:1'
        observations = [dict(source=source.key, url=source.url, value=f['observed'], rank=2,
                             decision=f['decision'], slot_id=f['slot_id'], slot_km=1,
                             valid_from=f.get('valid_from'), valid_through=f.get('valid_through'),
                             checked_at='2026-12-11T10:00:00Z') for f in fields]
        old = dict(id=key, category='change', field='price_rub', status='pending', current=1650,
                   observations=observations,
                   race_id=8, revision='preserved', last_seen='2026-12-11T10:00:00Z')
        previous = dict(version=1, entries={key: old})
        partial, _ = update_queue(dict(sources=[dict(result, fields=fields[:2])]),
                                  self.baselines, previous, {})
        self.assertEqual(partial['entries'][key], old)

        later, _ = update_queue(dict(sources=[result]), self.baselines, previous, {})
        item = later['entries'][key]
        self.assertEqual(item['status'], 'resolved')
        self.assertEqual(item['revision'], old['revision'])
        self.assertEqual(item['observations'], observations)
        self.assertEqual(item['superseded_by'], sorted(f"8:price_rub:course-{s['id']}" for s in slots))
        self.assertEqual(set(later['entries']), {key})

    def test_current_tariff_does_not_extend_the_different_expired_child_price(self):
        report = self.report('2026-12-08')
        ends = [f for f in report['sources'][0]['fields'] if f['field'] == 'price_until']
        self.assertEqual({f['slot_id'] for f in ends}, {1,2,3,4,5,6})
        self.assertTrue(all(f['observed'] == '2026-12-31' for f in ends))
        kids = [f for f in report['sources'][0]['fields'] if f['field'] == 'price_rub' and f['slot_id'] in (7,8,9)]
        self.assertEqual([f['observed'] for f in kids], [1750]*3)
        self.assertTrue(all(s['priceUntil'] == '2026-12-06' for s in self.race['slots'] if s.get('audience') == 'kids'))

    def test_tariff_transition_requires_owner_and_updates_price_and_end_together(self):
        baseline = deepcopy(self.baselines)
        for slot in baseline[self.name]['slots']:
            if slot['id'] == 1:
                slot.update(price=4500, priceUntil='2026-12-06')
        report = self.report('2026-12-07', baseline)
        queue, _ = update_queue(report, baseline, {}, {})
        key = '35:price_rub:course-1'
        self.assertEqual(review_bucket(queue['entries'][key]), 'ready')
        detail = {self.name:dict(slots=deepcopy(baseline[self.name]['slots']))}
        self.assertEqual(propose_prices(report, deepcopy(detail), queue=queue, baselines=baseline), [])
        decisions, _ = apply_comment(queue, {}, 'принять '+key, 'https://github.com/owner/repo/issues/1')
        approved, _ = update_queue(report, baseline, queue, decisions)
        changes = propose_prices(report, detail, queue=approved, baselines=baseline)
        self.assertEqual(len(changes), 1)
        slot = next(s for s in detail[self.name]['slots'] if s['id'] == 1)
        self.assertEqual((slot['price'], slot['priceUntil']), (5000, '2026-12-31'))
        self.assertEqual(validate(report, [(self.name, 1, 10, 5000)], baseline), [])
        self.assertEqual(validate_price_dates(report, [(self.name,1,10,5000,'2026-12-31')], baseline), [])
        changed = deepcopy(changes);changed[0]['price_until'] = '2027-01-31'
        self.assertNotEqual(draft_id(changes), draft_id(changed))
        later = deepcopy(report)
        for f in later['sources'][0]['fields']:
            if f.get('slot_id') == 1:
                f['valid_through'] = '2027-01-31'
        again, _ = update_queue(later, baseline, approved, decisions)
        self.assertEqual(again['entries'][key]['status'], 'pending')

    def test_end_date_patch_requires_the_same_permanent_id_and_price(self):
        slot = deepcopy(self.race['slots'][0]);slot['priceUntil'] = '2026-12-06'
        item = dict(field='price_until',current='2026-12-06',proposed='2026-12-31',
            proposal_evidence=dict(slot_id=1,slot_km=10,price_rub=5000,tariff_verified=True,
                                   valid_through='2026-12-31',url=self.source.url))
        for change in (dict(price=4500), dict(id=99), dict(km=11)):
            altered = dict(slot, **change)
            self.assertFalse(apply_field(item, [], dict(slots=[altered]), self.race))
        self.assertTrue(apply_field(item, [], dict(slots=[slot]), self.race))
        self.assertEqual(slot['priceUntil'], '2026-12-31')

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_an_approved_end_only_updates_its_course_and_keeps_the_amount(self):
        baseline = deepcopy(self.baselines)
        baseline[self.name]['slots'][0]['priceUntil'] = '2026-12-06'
        report = self.report('2026-12-08', baseline)
        queue, _ = update_queue(report, baseline, {}, {})
        key = '35:price_until:course-1'
        self.assertEqual(review_bucket(queue['entries'][key]), 'ready')
        decisions, _ = apply_comment(queue, {}, 'принять '+key, 'https://github.com/owner/repo/issues/1')
        queue, fresh = update_queue(report, baseline, queue, decisions)
        details = {self.name:dict(slots=deepcopy(baseline[self.name]['slots']))}
        rows = Path('work/races.txt').read_text(encoding='utf-8-sig')
        _, changes, blocked = propose_approved(queue, fresh, baseline, rows, details)
        self.assertEqual(len(changes), 1);self.assertEqual(blocked, [])
        self.assertEqual(details[self.name]['slots'][0]['price'], 5000)
        self.assertEqual(details[self.name]['slots'][0]['priceUntil'], '2026-12-31')

    def test_future_or_missing_tariff_cannot_confirm_an_end_date(self):
        report = self.report('2026-12-08')
        change = [(self.name,1,10,5000,'2027-01-31')]
        self.assertTrue(validate_price_dates(report, change, self.baselines))
        self.assertTrue(validate_price_dates(dict(day='2026-12-08',sources=[]), change, self.baselines))
        report['sources'][0]['error'] = 'timeout'
        self.assertEqual(price_observations(report, self.baselines), {})
        self.assertTrue(validate_price_dates(report, change, self.baselines))

    def test_price_end_changes_are_detected_by_id(self):
        before = {'Race':dict(slots=[dict(id=1,km=10,price=1000,priceUntil='2027-01-01')])}
        after = deepcopy(before);after['Race']['slots'][0]['priceUntil'] = '2027-01-31'
        self.assertEqual(changed_price_dates(before, after), [('Race',1,10,1000,'2027-01-31')])
