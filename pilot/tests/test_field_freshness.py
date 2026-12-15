import unittest
from datetime import date

from pilot.check_sources import configured_sources, load_baselines, make_field
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.field_freshness import confirmations, race_cells, render_freshness, update_freshness


class FieldFreshnessChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()
        cls.sources = {source.key: source for source in configured_sources(cls.baselines)}

    def result(self, source, day, *fields, **metadata):
        return dict(source=source, race=self.sources[source].race, url=self.sources[source].url,
                    checked_at=f'2026-12-{day:02d}T03:23:00Z', fields=fields, **metadata)

    def update(self, *results, previous=None):
        return update_freshness({'sources': results}, self.baselines, previous or {}, {})

    def entries(self, state, source):
        return [row for row in state['fields'].values() if row['source'] == source]

    def test_failed_and_replayed_results_cannot_renew_a_field(self):
        source = 'grut'
        race = self.baselines[self.sources[source].race]
        dates = make_field('date_range', race['dates'], race['dates'], 'programme')
        registration = make_field('registration', race['state'], race['state'], 'registration')
        morning = self.result(source, 4, dates, registration)
        original = self.update(morning)
        replay = self.update(dict(morning, reused=True), previous=original)
        self.assertEqual(replay, original)
        failed = self.update(self.result(source, 5, error='timeout'), previous=replay)
        self.assertEqual(failed, original)
        updated = self.update(self.result(source, 6, dates,
                             make_field('registration_signal', 'available_slots', None, 'availability')),
                             previous=failed)
        by_field = {row['field']: row for row in self.entries(updated, source)}
        self.assertIn('12-06', by_field['date_range']['last_confirmed']['at'])
        self.assertIn('12-04', by_field['registration']['last_confirmed']['at'])
        self.assertEqual(updated['history'], [])
        self.assertIn('04.12.2026 · давно', render_freshness(updated, self.baselines, date(2026, 12, 15)))

    def test_price_change_is_journaled_without_confirming_the_old_public_price(self):
        source = 'russiarunning'
        race = self.baselines[self.sources[source].race]
        km, original_price = next(iter(race['prices'].items()))
        def price(value):
            return dict(make_field('price_rub', value, original_price, 'fee', subject=f'{km} км'), slot_km=km,slot_id=next(s['id'] for s in race['slots'] if s['km']==km))

        original = self.update(self.result(source, 4, price(original_price)))
        newer = self.update(self.result(source, 5, price(original_price + 100)), previous=original)
        record = self.entries(newer, source)[0]
        self.assertEqual(record['last_observed']['value'], original_price + 100)
        self.assertEqual(record['last_confirmed']['value'], original_price)
        self.assertIn('12-04', record['last_confirmed']['at'])
        self.assertEqual([(item['before'], item['after']) for item in newer['history']],
                         [(original_price, original_price + 100)])
        latest = self.update(self.result(source, 6, price(original_price + 100)), previous=newer)
        self.assertEqual(latest['history'], newer['history'])
        self.assertIn('расхождение', race_cells(race, [record], date(2026, 12, 6))[3])
        changed_catalog = dict(race, slots=[dict(slot, price=original_price + 100)
                                          if slot['km'] == km else slot for slot in race['slots']])
        self.assertEqual(race_cells(changed_catalog, [record], date(2026, 12, 6))[3], '—')

    def test_normalization_and_authoritative_sources(self):
        source = 'wildtrail'
        race = self.baselines[self.sources[source].race]
        lengths = race['distances']
        original = self.update(self.result(source, 4, make_field('distances_km', lengths, lengths, 'courses')))
        reordered = self.update(self.result(source, 5,
                                make_field('distances_km', list(map(float, reversed(lengths))), lengths, 'courses')),
                                previous=original)
        record = self.entries(reordered, source)[0]
        self.assertIn('12-05', record['last_confirmed']['at'])
        self.assertEqual(reordered['history'], [])
        conflicting = dict(record, rank=3, last_confirmed=None,
                           last_observed={'value': [99], 'at': record['last_observed']['at']})
        self.assertEqual(confirmations([record, conflicting], lengths), (date(2026,12,5), True))

    def test_ambiguous_slot_list_and_midnight_do_not_confirm_times(self):
        source = 'russiarunning-novgorod'
        bad = make_field('slot_start', 'Данные не подтверждены', None, 'incomplete lineup', review=True)
        value = '2027-02-13 00:00'
        midnight = dict(make_field('slot_start', value, value, 'time'), slot_km=10)
        good = dict(make_field('slot_start', '2027-02-13 11:00', '2027-02-13 11:00', 'time'), slot_km=10)
        self.assertEqual(self.entries(self.update(self.result(source, 4, good, bad)), source), [])
        self.assertEqual(self.entries(self.update(self.result(source, 5, midnight)), source), [])

    def test_relay_cannot_confirm_an_individual_start_at_the_same_time(self):
        from pilot.tests.course_baseline import before_measurement_proposals
        self.baselines=before_measurement_proposals(self.baselines)
        source = 'russiarunning-113'
        race = self.baselines[self.sources[source].race]
        race = dict(race, slots=[slot for slot in race['slots'] if slot['km'] == 12])
        value = '2027-01-07 09:00'
        legacy = dict(make_field('slot_start', value, value, 'timing', '12 км'), slot_km=12)
        relay = dict(make_field('slot_start', value, value, 'timing', 'Эстафета'),
                     slot_km=12,slot_id=2, slot_relay=True)
        state = self.update(self.result(source, 4, legacy, relay))
        facts = self.entries(state, source)
        self.assertEqual(race_cells(race, facts, date(2026, 12, 5))[1], '04.12.2026 · 1 из 2')
        individual = dict(legacy,slot_id=1, slot_relay=False)
        latest = self.update(self.result(source, 5, individual), previous=state)
        self.assertEqual(race_cells(race, self.entries(latest, source), date(2026, 12, 5))[1], '04.12.2026')

    def test_identical_lengths_keep_adult_and_child_confirmations_separate(self):
        source = 'regulation-107'
        race = self.baselines[self.sources[source].race]
        race = dict(race, slots=[slot for slot in race['slots'] if slot['km'] == 1])

        def timing(time, code, audience=None):
            value = f'2027-08-22 {time}'
            return dict(make_field('slot_start', value, value, 'PDF'), slot_km=1, slot_code=code,
                        slot_audience=audience,slot_id=(1 if audience=='adult' else 6 if audience=='kids' else None))

        adult = timing('12:30', '1km', 'adult')
        child = timing('13:00', 'kids', 'kids')
        unknown = timing('13:00', 'unreviewed')
        partial = self.update(self.result(source, 4, adult, unknown))
        self.assertEqual(race_cells(race, self.entries(partial, source), date(2026, 12, 5))[1],
                         '04.12.2026 · 1 из 2')
        full = self.update(self.result(source, 5, adult, child), previous=partial)
        self.assertEqual(race_cells(race, self.entries(full, source), date(2026, 12, 5))[1], '05.12.2026')

    def test_document_read_and_reviewed_revision_have_separate_history(self):
        source='regulation-116'
        digest='a'*64
        first=self.result(source,4,make_field('regulation_revision',digest,digest,'SHA-256'),sha256=digest)
        original=self.update(first)
        records={f['field']:f for f in self.entries(original,source)}
        self.assertIn('12-04',records['document_read']['last_observed']['at'])
        self.assertIsNone(records['document_read']['last_confirmed'])
        self.assertEqual(records['regulation_revision']['last_confirmed']['value'],digest)
        failed=self.update(self.result(source,5,error='timeout'),previous=original)
        self.assertEqual(failed,original)
        changed=self.update(self.result(source,6,make_field('regulation_revision','b'*64,digest,'SHA-256'),
                                        sha256='b'*64),previous=failed)
        records={f['field']:f for f in self.entries(changed,source)}
        self.assertIn('12-06',records['document_read']['last_observed']['at'])
        self.assertIn('12-04',records['regulation_revision']['last_confirmed']['at'])
        invalid=self.update(self.result(source,7,sha256='b'*64,regulation_current=False),previous=changed)
        self.assertEqual(invalid,changed)

    def test_lineup_confirmation_is_bound_to_recorded_lengths_not_a_constant_label(self):
        field=make_field('lineup','Слоты календаря найдены на площадке','Слоты календаря найдены на площадке','lineup')
        self.assertEqual(self.entries(self.update(self.result('russiarunning-3',4,field)), 'russiarunning-3'), [])
        field['matched_distances']=[3,21.1]
        state=self.update(self.result('russiarunning-3',5,field))
        fact=self.entries(state,'russiarunning-3')[0]
        self.assertEqual(fact['last_confirmed']['value'],[3,21.1])
