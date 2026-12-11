from copy import deepcopy
import unittest

from work.organizer_data import OrganizerRegistry, is_person, statistics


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

    def test_statistics_match_unique_race_memberships_shares_and_missing_data(self):
        registry=OrganizerRegistry(dict(version=1,organizers=[
            dict(id='one',name='One Team',aliases=['Brand','Legal Name']),
            dict(id='partner',name='Partner',aliases=[]),
        ]))
        records=[dict(id=10,name='First',org='Brand / Legal Name'),
                 dict(id=20,name='Joint',org='One Team / Partner'),
                 dict(id=30,name='Unknown',org='Unknown Team'),
                 dict(id=40,name='Missing',org=''),
                 dict(id=50,name='Also missing')]
        for record in records:registry.apply(record)
        result=statistics(records);teams={r['name']:r for r in result['organizers']}
        self.assertEqual(result['total_races'],5)
        self.assertEqual(result['total_organizers'],3)
        self.assertEqual(teams['One Team']['race_ids'],[10,20])
        self.assertEqual(teams['One Team']['count'],2)
        self.assertEqual(teams['One Team']['share_percent'],40)
        self.assertEqual(teams['Partner']['race_ids'],[20])
        self.assertEqual(teams['Partner']['count'],1)
        self.assertEqual(teams['Partner']['share_percent'],20)
        self.assertEqual(teams['Unknown Team']['race_ids'],[30])
        self.assertEqual(result['missing_organizer'],[
            dict(id=40,name='Missing'),dict(id=50,name='Also missing')])
        self.assertTrue(all(len(r['race_ids'])==r['count'] for r in result['organizers']))

        # Adding a valid race must update both the count and its denominator.
        added=dict(id=60,name='New race',org='Legal Name')
        registry.apply(added)
        grown=statistics(records+[added])
        teams={r['name']:r for r in grown['organizers']}
        self.assertEqual(grown['total_races'],6)
        self.assertEqual(teams['One Team']['race_ids'],[10,20,60])
        self.assertEqual(teams['One Team']['count'],3)
        self.assertEqual(teams['One Team']['share_percent'],50)
        self.assertEqual(teams['Partner']['share_percent'],16.667)
        self.assertEqual(grown['missing_organizer'],result['missing_organizer'])

    def test_statistics_reject_duplicate_races(self):
        with self.assertRaises(ValueError):statistics([dict(id=1,name='One'),dict(id=1,name='One')])


class PrivatePersonTests(unittest.TestCase):
    """Имена частных лиц с площадок регистрации на сайт не попадают."""

    def test_person_detection(self):
        for name in ('ИП Логинов Артем Максимович', 'Родниковский Дмитрий Андреевич', 'ИП ЗУБКОВА ОЛЬГА АНДРЕЕВНА', 'ИП Хаид Джафаров'):
            self.assertTrue(is_person(name), name)
        for name in ('CITY RUN', 'Бюро событий', 'Оператор спортивных стартов Удмуртии', 'Клуб Ивана Петровича', 'ФСО СК'):
            self.assertFalse(is_person(name), name)

    def test_person_is_hidden_but_brand_alias_still_matches(self):
        registry = OrganizerRegistry(dict(version=1, private_people=['Григорий Красавин'], organizers=[
            dict(id='city-run', name='CITY RUN', aliases=['Родниковский Дмитрий Андреевич'])]))
        brand = {'org': 'Родниковский Дмитрий Андреевич'}
        registry.apply(brand)
        self.assertEqual(brand['org'], 'CITY RUN')
        self.assertNotIn('Родниковский', repr(brand))
        for org in ('Логинов Артем Максимович', 'Григорий Красавин'):
            record = {'org': org}
            registry.apply(record)
            self.assertEqual((record['org'], record['organizers'], record['orgPrivate']), ('', [], True))
            self.assertNotIn(org.split()[0], repr(record))
        joint = {'org': 'Беговой клуб DAGRUN / ИП Хаид Джафаров'}
        registry.apply(joint)
        self.assertNotIn('Джафаров', repr(joint))
        self.assertNotIn('orgPrivate', joint)

    def test_built_page_has_no_private_names(self):
        import csv, json, re
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        registry = OrganizerRegistry.load(root / 'work/organizers.json')
        rows = [r for r in csv.reader((root / 'work/races.txt').read_text(encoding='utf-8-sig').splitlines(),
                                      delimiter='|', quoting=csv.QUOTE_NONE) if r and not r[0].startswith('#')]
        for row in rows:
            record = {'org': row[10]}
            registry.apply(record)
            for part in re.split(r'\s+/\s+', row[10]):
                if part and registry.private(part):
                    self.assertNotIn(part, json.dumps(record, ensure_ascii=False), row[0])

