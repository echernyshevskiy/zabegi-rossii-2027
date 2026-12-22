"""Conflicts found during collection and during independent PR verification."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from pilot import autopilot, validate_draft_courses, validate_draft_prices, validate_draft_registration
from pilot.auto_apply_live import load_state, prepare
from pilot.autopilot_validation import confirms
from pilot.check_sources import SOURCE_REGISTRY, load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.proposal_validation import write_executor
from pilot.scope_policy import legacy_scope


DAY = '2026-12-14'
ROOT = Path(__file__).resolve().parents[2]
CASES = {
    # С 22.12.2026 расхождение до 30 минут не конфликт (pilot/start_tolerance.py). Реальные 5–10 минут №8
    # (10:55/10:50, 12:20/12:10) разобраны в test_start_tolerance; здесь расхождения больше 30 минут,
    # чтобы по-прежнему проверять блокировку равноранговых конфликтов.
    8: ('HARD TRAIL STORM', 'https://hardadventure.ru/storm2027', 'storm2027',
        {2: ('10:55', '10:15'), 5: ('12:20', '11:40'), 6: ('12:20', '11:40')}),
    79: ('Осенний Павловский забег', 'https://pushkin-run.ru/pavlovskautumn2027', 'OsenniyPavlovskiyzabeg2027',
         {1: ('10:40', '09:00'), 3: ('10:40', '09:00')}),
}


def source(name, key, url, fields, hour):
    return dict(race=name, source=key, url=url, checked_at=f'{DAY}T{hour}:00:00+03:00', fields=fields)


def two_sources(name, inputs, *, misordered=False, agreement=False):
    fields = [[dict(field=f['field'], observed=f['new'] if api or agreement else f['other'],
                    baseline=f['old'], slot_id=f.get('slot_id'), slot_km=f.get('slot_km'),
                    decision='candidate' if api or agreement else 'unchanged', explicit=True,
                    **f.get('extra', {})) for f in inputs] for api in (True, False)]
    first, second = ('13', '12') if misordered else ('12', '13')
    results = [
        source(name, 'official-commerce-fixture', 'https://registration.example/event', fields[0], first),
        source(name, 'programme-fixture', 'https://organizer.example/event', fields[1], second),
    ]
    return list(reversed(results)) if misordered else results


class EqualRankConflictTests(unittest.TestCase):
    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_pr256_saved_observations_and_reversed_response_order(self):
        details = json.loads((ROOT / 'work/race_details.json').read_bytes())
        races = (ROOT / 'work/races.txt').read_text(encoding='utf-8-sig')
        baselines = {n: b for n, b in load_baselines().items() if b['id'] in CASES}
        fixture = []
        proposals = []
        for rid, (name, org_url, event_code, times) in CASES.items():
            day, _ = baselines[name]['dates']
            slots = {s['id']: s for s in baselines[name]['slots']}
            api_fields, org_fields = [], []
            for sid, (old, new) in times.items():
                old, new = f'{day} {old}', f'{day} {new}'
                field = dict(field='slot_start', slot_id=sid, slot_km=slots[sid]['km'], baseline=old)
                api_fields.append(dict(field, observed=new, decision='candidate'))
                org_fields.append(dict(field, observed=old, decision='unchanged'))
                proposals.append(dict(race_id=rid, slot_id=sid, field='slot_start', old=old, new=new))
            api_url = f'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode={event_code}'
            fixture.extend([source(name, f'russiarunning-commerce-{rid}', api_url, api_fields, '12'),
                            source(name, f'programme-{rid}', org_url, org_fields, '13')])

        def replay(sources):
            report = dict(day=DAY, status='complete', input='live', sources=sources, document_facts=[])
            _, preview, plan, files = prepare(report, {}, baselines, SOURCE_REGISTRY, details, races,
                                              load_state(), 'a' * 40, DAY, 'on')
            blocked = {(c['race_id'], c['slot_id']) for c in preview['executor'] if c.get('conflict')}
            self.assertEqual(blocked, {(r['race_id'], r['slot_id']) for r in proposals})
            self.assertFalse(any(c['field'] == 'slot_start' for c in preview['automatic']))
            if plan:
                actual = json.loads(files['work/race_details.json'])
                for name in baselines:
                    self.assertEqual(actual[name]['slots'], details[name]['slots'])
            failures, evidence = validate_draft_courses.validate(report, proposals, baselines)
            self.assertEqual(len(failures), 5)
            self.assertFalse(evidence)
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)
                write_executor(folder, preview['executor'])
                work = (folder / 'preflight-rejections.md').read_text(encoding='utf-8')
                queue = json.loads((folder / 'preflight-rejections.json').read_bytes())
            self.assertEqual(len(queue), 5)
            for failure in failures:
                self.assertTrue(failure['reason'].startswith('Источники одного ранга расходятся'))
                self.assertIn(failure['old'], failure['reason'])
                self.assertIn(failure['new'], failure['reason'])
            for _, url, event_code, _ in CASES.values():
                self.assertIn(url, work)
                self.assertIn(f'EventCode={event_code}', work)
            return {c['reason'] for c in failures}

        before = replay(fixture)
        reversed_times = [dict(r, checked_at=f'{DAY}T{("13" if i % 2 == 0 else "12")}:00:00+03:00')
                          for i, r in enumerate(fixture)]
        self.assertEqual(replay(list(reversed(reversed_times))), before)

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_price_expiry_registration_and_limit_conflicts_block_each_proposal(self):
        name = 'Контрольный старт'
        day = '2027-05-01'
        baselines = {name: dict(id=1, dates=[day, day], state='open', links=[],
                               slots=[dict(id=1, km=10, name='10 км', price=1000, limit=90,
                                           priceUntil='2027-01-10')])}
        inputs = [
            dict(field='price_rub', slot_id=1, slot_km=10, old=1000, new=1200, other=1000),
            dict(field='price_until', slot_id=1, slot_km=10, old='2027-01-10', new='2027-01-20', other='2027-01-10'),
            dict(field='registration', old='open', new='closed', other='open'),
            dict(field='time_limit_min', slot_id=1, slot_km=10, old=90, new=120, other=90),
        ]
        for misordered in (False, True):
            report = dict(day=DAY, sources=two_sources(name, inputs, misordered=misordered))
            changes, _ = autopilot.normalize(report, baselines, SOURCE_REGISTRY)
            preview = autopilot.classify(changes, day=DAY, auto_apply='on')
            self.assertFalse(preview['automatic'])
            self.assertEqual({c['field'] for c in preview['executor']}, {r['field'] for r in inputs})
            self.assertFalse(confirms(report, baselines, name, 'registration', 'open'))
            for failures in (
                validate_draft_prices.validate(report, [(name, 1, 10, 1200)], baselines),
                validate_draft_prices.validate_price_dates(report, [(name, 1, 10, 1200, '2027-01-20')], baselines),
                validate_draft_registration.validate(report, [(name, 'closed')], baselines),
                [c['reason'] for c in validate_draft_courses.validate(report, [
                    dict(race_id=1, slot_id=1, field='time_limit_min', old=90, new=120)
                ], baselines)[0]],
            ):
                self.assertEqual(len(failures), 1)
                self.assertIn('Источники одного ранга расходятся', failures[0])

        winners = []
        for misordered in (False, True):
            report = dict(day=DAY, sources=two_sources(name, inputs, misordered=misordered, agreement=True))
            changes, _ = autopilot.normalize(report, baselines, SOURCE_REGISTRY)
            preview = autopilot.classify(changes, day=DAY, auto_apply='on')
            self.assertFalse(preview['executor'])
            self.assertEqual({c['field']: c['new'] for c in preview['automatic']},
                             {r['field']: r['new'] for r in inputs})
            winners.append({c['field']: c['selected']['url'] for c in preview['automatic']})
            self.assertEqual(validate_draft_prices.validate(report, [(name, 1, 10, 1200)], baselines), [])
            self.assertEqual(validate_draft_prices.validate_price_dates(report, [(name, 1, 10, 1200, '2027-01-20')], baselines), [])
            self.assertEqual(validate_draft_registration.validate(report, [(name, 'closed')], baselines), [])
        self.assertEqual(winners[0], winners[1])

    def test_pr_rejects_disagreement_once_the_missing_peer_answers(self):
        name = 'Контрольный старт'
        day = '2027-05-01'
        baselines = {name: dict(id=1, dates=[day, day], links=[], slots=[dict(id=1, km=10, name='10 км', time='09:00')])}
        inputs = [dict(field='slot_start', slot_id=1, slot_km=10, old=f'{day} 09:00',
                       new=f'{day} 10:00', other=f'{day} 09:00')]
        api, organizer = two_sources(name, inputs)
        morning = dict(day=DAY, sources=[api, dict(organizer, fields=[], error='HTTP 403')])
        changes, _ = autopilot.normalize(morning, baselines, SOURCE_REGISTRY)
        self.assertEqual(len(autopilot.classify(changes, day=DAY, auto_apply='on')['automatic']), 1)
        live = dict(morning, sources=[api, organizer])
        failures, _ = validate_draft_courses.validate(
            live, [dict(race_id=1, slot_id=1, **{k: inputs[0][k] for k in ('field', 'old', 'new')})], baselines
        )
        self.assertEqual(len(failures), 1)
        self.assertIn('Источники одного ранга расходятся', failures[0]['reason'])

    def test_different_tariff_links_alone_are_not_a_conflict(self):
        proof = dict(rank=2, source='a', url='https://a.example/tariff', checked_at=f'{DAY}T12:00:00+03:00')
        a = dict(proof, value=[dict(price=1000, through='2027-01-05', url=proof['url'])])
        b = deepcopy(a)
        b.update(source='b', url='https://b.example/tariff')
        b['value'][0]['url'] = b['url']
        self.assertEqual(autopilot.choose([a, b], field='tariff_schedule'), (b, False))
        b['value'][0]['price'] = 1100
        self.assertEqual(autopilot.choose([a, b], field='tariff_schedule'), (None, True))
