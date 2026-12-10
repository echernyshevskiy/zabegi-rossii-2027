from copy import deepcopy
import json
from pathlib import Path
import unittest

from work.organizer_data import OrganizerRegistry, statistics


class OrganizerTests(unittest.TestCase):
    def test_brand_series_and_legal_aliases_resolve_to_one_team_once_per_race(self):
        registry=OrganizerRegistry.load()
        for raw,expected in [('AUT / Taiga Trail Series','Altai Ultra-Trail'),
                             ('AUT / команда Altai Ultra-Trail','Altai Ultra-Trail'),
                             ('  команда ALTAI ULTRA-TRAIL ','Altai Ultra-Trail'),
                             ('Беговой проект CITY RUN / «А побегать?»','CITY RUN'),
                             ('IRONSTAR / ООО «Архитектура спорта»','IRONSTAR'),
                             ('PŌMA / ООО «Помаделла»','PŌMA'),
                             ('Беговой клуб DAGRUN / ИП Хаид Джафаров','DAGRUN'),
                             ('Pnzrun / Сурские спортивные истории','Pnzrun'),
                             ('TrailSamara / АНО «Джи-Трасса»','TrailSamara')]:
            with self.subTest(raw=raw):self.assertEqual([e['name'] for e in registry.resolve(raw)],[expected])

    def test_real_coorganizers_unknown_teams_and_missing_organizer_stay_distinct(self):
        registry=OrganizerRegistry.load()
        self.assertEqual([e['name'] for e in registry.resolve('Лига Героев / Красмарафон')],['Лига Героев','Красмарафон'])
        self.assertEqual(len(registry.resolve('RunArmavir / Новые люди')),2)
        self.assertEqual(len(registry.resolve('УФКиС Чебаркуля / VR74 TEAM')),2)
        self.assertEqual(registry.resolve(''),[])
        self.assertNotEqual(registry.resolve('Altai3Race')[0]['id'],registry.resolve('Altai Ultra-Trail')[0]['id'])
        self.assertNotEqual(registry.resolve('Новая команда')[0]['id'],registry.resolve('Новая команда 2')[0]['id'])

    def test_conflicting_alias_or_duplicate_id_stops_build(self):
        sample=dict(version=1,organizers=[dict(id='one',name='One',aliases=['Team']),dict(id='two',name='Two',aliases=[' TEAM '])])
        with self.assertRaisesRegex(ValueError,'two different teams'):OrganizerRegistry(sample)
        sample['organizers'][1].update(id='one',aliases=['Other'])
        with self.assertRaisesRegex(ValueError,'repeated organizer ID'):OrganizerRegistry(sample)

    def test_case_unicode_and_legal_punctuation_do_not_create_new_entities(self):
        registry=OrganizerRegistry.load()
        self.assertEqual(registry.resolve('ООО “Архитектура спорта”')[0]['id'],registry.resolve('ironstar')[0]['id'])
        self.assertEqual(registry.resolve('Команда «Марий Форест»')[0]['id'],registry.resolve('Команда МАРИЙ ФОРЕСТ RUN')[0]['id'])
        self.assertEqual(registry.resolve('Проект Ёлка')[0]['id'],registry.resolve('ПРОЕКТ ЕЛКА')[0]['id'])

    def test_projection_preserves_source_registration_courses_and_stable_ids(self):
        registry=OrganizerRegistry.load()
        record=dict(id=35,name='AUT',org='AUT / команда Altai Ultra-Trail',detail=dict(state='open',slots=[dict(id=1,km=5)]))
        original=deepcopy(record)
        registry.apply(record)
        self.assertEqual(record['orgOriginal'],original['org'])
        self.assertEqual(record['org'],'Altai Ultra-Trail')
        self.assertEqual(record['detail'],original['detail'])
        self.assertIn('AUT',record['orgAliases'])

    def test_catalogue_statistics_match_unique_race_memberships_and_missing_data(self):
        registry=OrganizerRegistry.load();root=Path(__file__).resolve().parents[1]
        details=json.loads((root/'race_details.json').read_text(encoding='utf-8-sig'));records=[]
        for line in (root/'races.txt').read_text(encoding='utf-8-sig').splitlines():
            if not line or line.startswith('#'):continue
            row=line.split('|');r=dict(id=int(row[0]),name=row[8],org=details.get(row[8],{}).get('organizer',row[10]));registry.apply(r);records.append(r)
        result=statistics(records);teams={r['name']:r for r in result['organizers']}
        self.assertEqual(result['total_races'],len(records))
        self.assertEqual(teams['Altai Ultra-Trail']['race_ids'],[15,35,65,66,71,78])
        self.assertEqual(teams['CITY RUN']['count'],3)
        self.assertEqual(teams['IRONSTAR']['count'],4)
        self.assertEqual(teams['Марий Форест RUN']['count'],2)
        self.assertEqual(teams['Wild Trail']['share_percent'],7.5)
        self.assertEqual(len(result['missing_organizer']),3)
        self.assertEqual(teams['Красмарафон']['count'],6)
        self.assertEqual(teams['Лига Героев']['count'],4)
        self.assertTrue(all(len(r['race_ids'])==r['count'] for r in result['organizers']))

    def test_statistics_reject_duplicate_races(self):
        with self.assertRaises(ValueError):statistics([dict(id=1,name='One'),dict(id=1,name='One')])
