import json
import unittest
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch

from pilot.catalog_patch import apply_field, propose_approved
from pilot.check_sources import ROOT, SOURCE_REGISTRY, configured_sources, load_baselines, make_field, parse_marathonec, parse_reviewed_regulation, reviewed_regulations
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.review_queue import update_queue


class ReviewQueueChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baselines = load_baselines()
        cls.sources = {source.key: source for source in configured_sources(cls.baselines)}

    def source(self, key, *fields, checked='2026-12-04T08:00:00Z'):
        definition = self.sources[key]
        return dict(source=key, race=definition.race, url=definition.url, checked_at=checked, fields=fields)

    def update(self, *sources, previous=None, decisions=None):
        return update_queue({'sources': sources}, self.baselines, previous or {}, decisions or {})

    def test_same_inventory_question_has_one_queue_entry_until_the_readers_disagree(self):
        changes = {'catalogue_gaps': {'unlisted_courses': [{'code': 'champ42'}]}}
        primary = self.source('russiarunning-56', make_field(
            'course_changes', changes, {}, 'Состав площадки', 'inventory:russiarunning-56:s5:revision'))
        commerce = self.source('russiarunning-commerce-56', make_field(
            'course_changes', changes, {}, 'Состав площадки', 'inventory:russiarunning-commerce-56:s5:revision'))
        state, _ = self.update(primary, commerce)
        canonical, duplicate = sorted(state['entries'], key=lambda key: ' commerce ' in key)
        self.assertEqual(state['entries'][canonical]['status'], 'pending')
        self.assertEqual(state['entries'][duplicate]['duplicate_of'], canonical)
        self.assertEqual(state['entries'][duplicate]['status'], 'resolved')

        # One successful response cannot dismiss a question from another URL
        # or suppress a different full inventory comparison.
        stale = dict(primary, checked_at='2026-12-03T08:00:00Z')
        state, _ = self.update(stale, commerce)
        self.assertTrue(all(item['status'] == 'pending' for item in state['entries'].values()))

        different = dict(commerce['fields'][0], observed={'removed': [{'code': 'other'}]})
        state, _ = self.update(primary, dict(commerce, fields=[different]))
        self.assertTrue(all(item['status'] == 'pending' for item in state['entries'].values()))

    def test_unbound_missing_start_time_does_not_abort_other_observations(self):
        # programme-8 in the first live main run after PR151: a child-course
        # clause has no clock and cannot be bound to a permanent course ID.
        source=self.sources['programme-8'];race=self.baselines[source.race]
        missing=dict(make_field('slot_start',None,None,'Время не опубликовано','Детский · 1 км'),
                     slot_code='storm2027unbound',slot_km=1,slot_relay=False,slot_audience='kids')  # код без привязки: у storm20271km она есть с 22.12.2026
        slot=race['slots'][0];old=race['dates'][0]+' '+slot.get('time','10:00')
        from datetime import datetime,timedelta  # сдвиг больше 30 минут: меньшее расхождение с 22.12.2026 не вопрос
        later=(datetime.strptime(old,'%Y-%m-%d %H:%M')+timedelta(minutes=45)).strftime('%Y-%m-%d %H:%M')
        valid=dict(make_field('slot_start',later,old,'Явное время','contract'),
                   slot_id=slot['id'],slot_km=slot['km'])
        result=self.source(source.key,missing,valid)
        from pilot.review_queue import field_observations
        observations=dict(field_observations(dict(sources=[result]),self.baselines,self.sources,set()))
        absent=next(item for key,item in observations.items() if key.endswith(':storm2027unbound'))
        self.assertIsNone(absent['observations'][0]['value'])
        self.assertEqual(absent['observations'][0]['decision'],'review')
        self.assertIsNotNone(absent['observations'][0]['identity_error'])
        good=observations[f"{race['id']}:slot_start:course-{slot['id']}"]
        self.assertEqual(good['observations'][0]['value'],valid['observed'])
        queue,_=self.update(result)
        self.assertTrue(any(item['proposed']==valid['observed'] for item in queue['entries'].values()))

    def test_repeat_keeps_one_entry_and_new_value_reopens_dismissal(self):
        name = 'Рождественский полумарафон'
        old = self.baselines[name]['dates']
        field = make_field('date_range', ['2027-01-08'] * 2, old, '8 января 2027')
        report = self.source('russiarunning-3', field)
        first, _ = self.update(report)
        key, item = next(iter(first['entries'].items()))
        decisions = {key: {'outcome': 'dismiss', 'revision': item['revision'], 'note': 'Сверено с организатором'}}
        report['checked_at'] = '2026-12-05T08:00:00Z'
        again, _ = self.update(report, previous=first, decisions=decisions)
        self.assertEqual(list(again['entries']), [key])
        self.assertEqual(again['entries'][key]['first_seen'], item['first_seen'])
        self.assertEqual(again['entries'][key]['status'], 'dismissed')
        self.assertEqual(again['entries'][key]['last_seen'], report['checked_at'])
        field['observed'] = ['2027-01-09'] * 2
        next_run, _ = self.update(report, previous=again, decisions=decisions)
        self.assertEqual(next_run['entries'][key]['status'], 'pending')

    def test_regulation_beats_registration_for_time_and_changes_are_visible(self):
        lower = dict(make_field('slot_start', '2027-07-18 10:00', '2027-07-18 11:00', 'raceDate',
                                'Пепин'), slot_code='pep', slot_km=10,slot_id=3)
        upper = dict(make_field('slot_start', '2027-07-18 11:00', '2027-07-18 11:00', 'положение',
                                '10 км'), slot_code='pep', slot_km=10,slot_id=3)
        state, _ = self.update(self.source('russiarunning-poma', lower), self.source('regulation-120', upper))
        self.assertEqual(state['entries']['120:slot_start:course-3']['status'], 'resolved')
        failed = dict(self.source('regulation-120'), error='timeout')
        held, fresh = self.update(self.source('russiarunning-poma', lower), failed, previous=state)
        self.assertEqual(held, state)
        self.assertFalse(fresh)
        upper.update(observed='2027-07-18 11:15', decision='candidate')
        state, _ = self.update(self.source('russiarunning-poma', lower), self.source('regulation-120', upper))
        self.assertEqual(state['entries']['120:slot_start:course-3']['proposed'], '2027-07-18 11:15')
        held, fresh = self.update(self.source('russiarunning-poma', lower), failed, previous=state)
        self.assertEqual(held, state)
        self.assertFalse(fresh)

    def test_editor_can_approve_during_outage_without_creating_fresh_evidence(self):
        field = dict(make_field('km', 34.3, 34.2, 'Положение', 'Летняя эстафета'))
        original, _ = self.update(self.source('rules', field))
        key = next(iter(original['entries']))
        revision = original['entries'][key]['revision']
        decisions = {key: {'revision': revision, 'outcome': 'approve', 'note': 'Проверено редактором'}}
        state, fresh = self.update(dict(self.source('rules'), error='timeout'), previous=original, decisions=decisions)
        self.assertFalse(fresh)
        self.assertEqual(state['entries'][key]['status'], 'approved')
        self.assertEqual(state['entries'][key]['last_seen'], original['entries'][key]['last_seen'])
        self.assertFalse(propose_approved(state, fresh, self.baselines, '', {})[1])

    def test_previous_pdf_revision_preserves_placeholder_rule_during_outage(self):
        digest = reviewed_regulations()['123']['sha256']
        placeholder = dict(make_field('slot_start', '2027-10-10 07:00', '2027-10-10 09:00', 'raceDate', 'Марафон'),
                           slot_code='marathon', slot_km=42.2)
        source = self.source('russiarunning-123', placeholder)
        document = self.source('regulation-123', make_field('regulation_revision', digest, digest, 'PDF'))
        provisional, _ = self.update(source)
        reconciled, _ = self.update(source, document, previous=provisional)
        self.assertEqual(reconciled['entries']['123:slot_start:marathon']['status'], 'resolved')
        confirmed, _ = self.update(source, document)
        self.assertEqual(confirmed['entries'], {})
        held, _ = self.update(source, dict(self.source('regulation-123'), error='timeout'), previous=confirmed)
        self.assertEqual(held, confirmed)
        changed = self.source('regulation-123', make_field('regulation_revision', 'a' * 64, digest, 'PDF'))
        reopened, _ = self.update(source, changed, previous=confirmed)
        self.assertEqual(reopened['entries']['123:slot_start:marathon']['status'], 'pending')

    def test_known_sirius_placeholder_but_explicit_midnight_change_is_visible(self):
        placeholder = dict(make_field('slot_start', '2027-04-04 00:00', None, 'raceDate', 'С футболкой', review=True),
                           slot_code='42_kmf', slot_km=42.2)
        midnight = dict(make_field('slot_start', '2027-07-17 00:00', '2027-07-17 21:00', 'raceDate', 'Ночной старт'),
                        slot_code='night', slot_km=10)
        state, _ = self.update(self.source('russiarunning-9', placeholder), self.source('russiarunning-poma', midnight))
        self.assertEqual(list(state['entries']), ['120:slot_start:night'])

    def test_new_pdf_revision_invalidates_reviewed_schedule_facts(self):
        content = b'Verified sample PDF'
        document = {'sha256': sha256(content).hexdigest(), 'facts': [
            {'field': 'slot_start', 'slot': '21km', 'slot_id':4, 'km': 21, 'value': '2027-02-14 10:30'},
        ]}
        baseline = self.baselines['Novgorod ICE']
        self.assertEqual([field['decision'] for field in parse_reviewed_regulation(content, baseline, document=document)],
                         ['unchanged', 'unchanged'])
        updated = parse_reviewed_regulation(content + b' changed', baseline, document=document)
        self.assertEqual([(field['field'], field['decision']) for field in updated], [('regulation_revision', 'candidate')])

    def test_chelyabinsk_regulation_distinguishes_adult_and_child_starts(self):
        content = b'Verified Chelyabinsk sample'
        document = dict(reviewed_regulations()['107'], sha256=sha256(content).hexdigest())
        baseline = self.baselines['Челябинский марафон']
        upper = parse_reviewed_regulation(content, baseline, document=document)
        lengths = next(field for field in upper if field['field'] == 'distances_km')
        self.assertEqual(lengths['decision'], 'unchanged')
        one_km = {field['slot_code']: field for field in upper if field.get('slot_km') == 1}
        self.assertEqual(one_km['1km']['baseline'], '2027-08-22 12:30')
        self.assertEqual(one_km['kids']['baseline'], '2027-08-22 13:00')
        lower = dict(make_field('slot_start', '2027-08-22 10:05', one_km['1km']['baseline'],
                                'raceDate', '1 км'), slot_code='1km', slot_km=1)
        queue, _ = self.update(self.source('regulation-107', *upper), self.source('russiarunning-107', lower))
        self.assertEqual(queue['entries']['107:slot_start:course-1']['status'], 'resolved')
        # Известное неверное время билета (service_times) вопроса не создаёт вовсе.
        ticket = dict(lower, observed='2027-08-22 10:00')
        queue, _ = self.update(self.source('regulation-107', *upper), self.source('russiarunning-107', ticket))
        self.assertNotIn('107:slot_start:course-1', queue['entries'])

    def test_marathonec_classifies_date_mismatch_and_matches_city_case(self):
        header = '<tr><th>Дата</th><th>Название забега</th><th>Дистанции</th><th>Город</th></tr>'
        def row(day, name, location):
            return (f'<tr><td>{day}</td><td>{name}</td><td>12 км</td><td>{location}</td>'
                    '<td></td><td></td><td></td><td></td><td>trejl</td></tr>')
        html = f'<table>{header}{row("17/04/2027", "Хехцир Трейл весна", "Хабаровск")}' \
               f'{row("18/04/2027", "Хехцир Трейл весна", "Хабаровск")}' \
               f'{row("30/04/2027", "Будущий трейл", "Тула")}</table>'
        fields = parse_marathonec(html, self.baselines)
        self.assertEqual([(field['observed']['category'], field['observed']['race_id']) for field in fields],
                         [('date_conflict', 96), ('new', None)])

    def test_verified_aggregator_link_resolves_old_discovery_and_preserves_date_conflicts(self):
        header = '<tr><th>Дата</th><th>Название забега</th><th>Дистанции</th><th>Город</th></tr>'
        def sample(day):
            return ('<table>' + header + '<tr><td>' + day + '/06/2027</td>'
                    '<td><a href="/altai-ultra-trail/">Altai Ultra-Trail</a></td>'
                    '<td>10 км</td><td>Акташ</td><td></td><td></td><td></td><td></td>'
                    '<td>trejl</td></tr></table>')
        aliases = dict(SOURCE_REGISTRY['discovery_aliases'])
        aliases.pop('https://marathonec.ru/altai-ultra-trail/')
        with patch.dict(SOURCE_REGISTRY, discovery_aliases=aliases):
            fields = parse_marathonec(sample('25'), self.baselines)
            previous, _ = self.update(self.source('marathonec', *fields))
        self.assertEqual(len(previous['entries']), 1)
        fields = parse_marathonec(sample('25'), self.baselines)
        self.assertEqual(fields, [])
        resolved, _ = self.update(self.source('marathonec', *fields), previous=previous)
        self.assertEqual(next(iter(resolved['entries'].values()))['status'], 'resolved')
        changed = parse_marathonec(sample('28'), self.baselines)[0]['observed']
        self.assertEqual((changed['category'], changed['race_id']), ('date_conflict', 35))

    def test_draft_updates_only_fresh_approved_field(self):
        details = json.loads((ROOT / 'work/race_details.json').read_bytes())
        baseline = self.baselines['Рождественский полумарафон']
        slot = baseline['slots'][0]
        old = f"{slot['date']} {slot['time']}"
        new = f"{slot['date']} 06:35"
        field = dict(make_field('slot_start', new, old, 'Подтверждённое расписание', 'Старт'),
                     slot_code='one', slot_km=slot['km'],slot_id=slot['id'])
        source = self.source('russiarunning-3', field)
        first, _ = self.update(source)
        key = next(iter(first['entries']))
        decision = {key: {'outcome': 'approve', 'revision': first['entries'][key]['revision']}}
        approved, fresh = self.update(source, previous=first, decisions=decision)
        races_text = (ROOT / 'work/races.txt').read_text(encoding='utf-8')
        copy = deepcopy(details)
        # Базовая линия — из снимка, карточка — живая: выравниваем слот по снимку, иначе честная
        # правка времени этого старта в данных роняет тест (PR #374, 17.12.2026).
        live = next(s for s in copy['Рождественский полумарафон']['slots'] if s['id'] == slot['id'])
        live.update(date=slot['date'], time=slot['time'])
        _, draft, blocked = propose_approved(approved, fresh, self.baselines, races_text, copy)
        self.assertFalse(blocked)
        self.assertEqual(draft[0]['new'], new)
        self.assertEqual(live['time'], '06:35')
        self.assertEqual(propose_approved(approved, set(), self.baselines, races_text, details)[1], [])

    def test_catalog_patch_can_save_date_distances_and_registration(self):
        columns = ['999', '04-10', '', '', '', '', '', '', '', '', '', '5,10']
        race = {'dates': ['2027-04-10'] * 2}
        detail = {'state': 'open', 'slots': [{'km': 1, 'audience': 'kids'}]}
        def apply(field, old, new):
            evidence = {'checked_at': '2026-12-04T08:00:00Z', 'url': 'https://example.org/race'}
            return apply_field(dict(field=field, current=old, proposed=new, proposal_evidence=evidence),
                               columns, detail, race)
        self.assertTrue(apply('date_range', race['dates'], ['2027-04-11'] * 2))
        self.assertEqual(columns[1:3], ['04-11', ''])
        self.assertFalse(apply('distances_km', [5, 10], [5, 21.1]))
        self.assertEqual(columns[11], '5,10')
        self.assertEqual(detail['slots'], [{'km': 1, 'audience': 'kids'}])
        self.assertTrue(apply('registration', 'open', 'soldout'))
        self.assertEqual(detail['registrationCheck']['state'], 'soldout')

    def test_relay_change_targets_only_relay_and_resolves_old_lineup_warning(self):
        from pilot.tests.course_baseline import before_measurement_proposals
        self.baselines=before_measurement_proposals(self.baselines)
        source = 'russiarunning-113'
        old_lineup = make_field('slot_start', 'Данные не подтверждены', None,
                                'Среди слотов отсутствуют дистанции или варианты из календаря, км: 12',
                                review=True)
        previous, _ = self.update(self.source(source, old_lineup))
        observed = 'Слоты календаря найдены на площадке'
        lineup = make_field('lineup', observed, observed, observed)
        # 40 минут: расхождение до 30 минут с 22.12.2026 не вопрос (pilot/start_tolerance.py), а тест про эстафету
        start = dict(make_field('slot_start', '2027-01-07 09:40', '2027-01-07 09:00', 'timing', 'Эстафета'),
                     slot_km=12,slot_id=2, slot_code='relay12', slot_relay=True)
        report = self.source(source, lineup, start, checked='2026-12-05T08:00:00Z')
        updated, _ = self.update(report, previous=previous)
        self.assertEqual(updated['entries']['113:lineup:event']['status'], 'resolved')
        proposed = updated['entries']['113:slot_start:course-2']
        self.assertIs(proposed['proposal_evidence']['slot_relay'], True)
        race = self.baselines['Зимний забег DAGRUN']
        detail = {'slots': deepcopy(race['slots'])}
        self.assertTrue(apply_field(proposed, [], detail, race))
        self.assertEqual([slot['time'] for slot in detail['slots'] if slot['km'] == 12], ['09:00', '09:40'])
