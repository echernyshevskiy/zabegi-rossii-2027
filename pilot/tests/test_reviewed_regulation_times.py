"""Время из положения, сверенного человеком, и служебные часы площадки."""
from copy import deepcopy
from unittest import TestCase

from pilot.autopilot import normalize
from pilot.check_sources import SOURCE_REGISTRY, configured_sources, load_baselines, make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.validate_draft_courses import changed_fields, service_hour, validate

DAY = '2026-12-12'
CHECKED = DAY + 'T12:00:00+03:00'
TIMES = {1: '2027-04-04 11:00', 2: '2027-04-04 10:00', 3: '2027-04-03 10:00', 4: '2027-04-03 09:00'}


class ReviewedRegulationTimes(TestCase):
    def setUp(self):
        self.b = load_baselines()
        self.name = next(n for n, r in self.b.items() if r['id'] == 10)
        race = self.b[self.name]
        for slot in race['slots']:
            if slot['id'] in TIMES:
                slot['time'] = '08:30'
        document = SOURCE_REGISTRY['regulations']['10']
        platform = next(s for s in configured_sources(self.b) if s.key == 'russiarunning-10')
        dates = dict(make_field('date_range', race['dates'], race['dates'], 'dates'))
        self.document = dict(source='regulation-10', race=self.name, url=document['url'], checked_at=CHECKED,
                             sha256=document['sha256'], document_edition=document['sha256'],
                             fields=[dates, *(dict(make_field('slot_start', v, None, 'программа'), decision='candidate',
                                                   slot_id=sid, slot_km=next(s['km'] for s in race['slots'] if s['id'] == sid))
                                              for sid, v in TIMES.items())])
        self.platform = dict(source=platform.key, race=self.name, url=platform.url, checked_at=CHECKED,
                             fields=[dates, dict(field='regulation_links', subject='event', decision='observed_only',
                                                 observed=[dict(url=document['url'], label='Положение')], baseline=None, evidence='links'),
                                     *(dict(make_field('slot_start', v[:10]+' 08:30', None, 'площадка'), slot_id=sid,
                                            slot_km=next(s['km'] for s in race['slots'] if s['id'] == sid))
                                       for sid, v in TIMES.items())])

    def starts(self):
        report = dict(day=DAY, input='live', status='complete', sources=[self.document, self.platform], document_facts=[])
        changes = normalize(report, self.b, SOURCE_REGISTRY, include_confirmed=True)[0]
        return report, {c['slot_id']: c['new'] for c in changes if c['field'] == 'slot_start' and c['slot_id'] in TIMES}

    def test_unchanged_reviewed_regulation_replaces_the_common_platform_hour(self):
        report, starts = self.starts()
        self.assertEqual(starts, TIMES)
        rows = [dict(race_id=10, slot_id=sid, field='slot_start', old=v[:10]+' 08:30', new=v) for sid, v in TIMES.items()]
        self.assertEqual(validate(report, rows, self.b)[0], [])
        rows[0]['new'] = '2027-04-04 12:00'
        self.assertEqual(len(validate(report, rows, self.b)[0]), 1)

    def test_anything_but_the_exact_reviewed_document_confirms_nothing(self):
        original = deepcopy(self.document), deepcopy(self.platform)
        def new_edition(): self.document.update(document_edition='0'*64, sha256='0'*64)
        def other_link(): self.document['url'] = 'https://example.org/other.pdf'
        def reused(): self.document['reused'] = True
        def failed(): self.document['error'] = 'timeout'
        def outdated(): self.document['regulation_current'] = False
        def platform_unlinked(): self.platform['fields'][1]['observed'] = []
        def platform_moved(): self.platform['fields'][0] = dict(self.platform['fields'][0], observed=['2027-04-10', '2027-04-11'])
        for spoil in (new_edition, other_link, reused, failed, outdated, platform_unlinked, platform_moved):
            with self.subTest(spoil.__name__):
                self.document, self.platform = deepcopy(original[0]), deepcopy(original[1])
                spoil()
                self.assertEqual(self.starts()[1], {})

    def make_kids(self, sid):
        next(s for s in self.b[self.name]['slots'] if s['id'] == sid)['audience'] = 'kids'

    def test_reviewed_regulation_confirms_a_children_start(self):
        self.make_kids(3)
        report, starts = self.starts()
        self.assertEqual(starts, TIMES)
        row = dict(race_id=10, slot_id=3, field='slot_start', old='2027-04-03 08:30', new=TIMES[3])
        self.assertEqual(validate(report, [row], self.b)[0], [])
        self.assertEqual(len(validate(report, [dict(row, new='2027-04-03 11:00')], self.b)[0]), 1)

    def test_platform_never_supplies_a_children_start(self):
        self.make_kids(3)
        # Отдельное время билета взрослую дистанцию меняет, детскую — нет.
        for field in self.platform['fields'][2:]:
            field['observed'] = field['observed'][:10] + ' 11:30'
        starts = self.starts()[1]
        self.assertEqual(starts[3], TIMES[3])
        self.assertEqual(starts[4], '2027-04-03 11:30')
        for spoil in (dict(document_edition='0'*64, sha256='0'*64), dict(regulation_current=False), dict(error='timeout')):
            with self.subTest(spoil=spoil):
                original = deepcopy(self.document)
                self.document.update(spoil)
                self.assertNotIn(3, self.starts()[1])
                self.document = original

    def test_new_separate_platform_time_still_wins(self):
        self.platform['fields'][2]['observed'] = '2027-04-04 11:30'
        self.assertEqual(self.starts()[1][1], '2027-04-04 11:30')

    def test_only_a_registered_service_hour_may_be_removed(self):
        def catalogue(rid, time):
            race = next(dict(r, name=n) for n, r in self.b.items() if r['id'] == rid)
            slots = deepcopy(race['slots'])
            for slot in slots:
                slot.pop('time', None)
                if time:
                    slot['time'] = time
            return {rid: dict(race, slots=slots)}
        changes = changed_fields(catalogue(18, '07:00'), catalogue(18, None))
        self.assertEqual({c['new'] for c in changes}, {None})
        baselines = {r['name']: r for r in catalogue(18, '07:00').values()}
        self.assertEqual(validate(dict(sources=[], document_facts=[]), changes, baselines)[0], [])
        with self.assertRaises(ValueError):
            changed_fields(catalogue(18, '09:00'), catalogue(18, None))
        # 08:30 у Царскосельского — верный старт 42 км: регламент его подтверждает, убирать нельзя.
        self.assertFalse(service_hour(23, 4, '2027-05-10 08:30'))
        self.assertTrue(service_hour(23, 2, '2027-05-10 08:30'))

    def test_pelmen_cup_shared_platform_hour_is_not_a_start_of_each_distance(self):
        for rid, day in ((168, '2027-01-03'), (171, '2027-01-05'), (173, '2027-01-07')):
            race = next(r for r in self.b.values() if r['id'] == rid)
            for slot in race['slots']:
                with self.subTest(race=rid, slot=slot['id']):
                    self.assertTrue(service_hour(rid, slot['id'], day + ' 14:00'))
                    # Другое время дистанции, если оно появится на площадке, служебным не считается.
                    self.assertFalse(service_hour(rid, slot['id'], day + ' 15:00'))
