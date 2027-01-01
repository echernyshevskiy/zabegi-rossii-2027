"""Обновление уже добавленной зарубежной карточки: только точь-в-точь по профилю из main."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

from pilot.race_additions import confirm, profiles, reviewed_update_names, reviewed_updates
from pilot.validate_draft_courses import catalogue

ROOT = Path(__file__).resolve().parents[2]
RID = '230'  # Хоббитский полумарафон: синтетическая вторая дистанция, не данные организатора


def text(path):
    return (ROOT / path).read_text(encoding='utf-8-sig')


class AbroadUpdateTests(unittest.TestCase):
    def setUp(self):
        self.known = deepcopy(profiles())
        self.profile = self.known[RID]
        self.files = {'base': {p: text(p) for p in ('work/races.txt', 'work/race_details.json', 'work/distance_ids.json')}}
        # Профиль в тесте начинается с карточки из каталога (сам профиль в main мог уже уйти вперёд).
        self.profile['row'] = next(line for line in self.files['base']['work/races.txt'].splitlines() if line.split('|')[0] == RID)
        self.name = self.profile['row'].split('|')[8]
        self.profile['detail'] = deepcopy(json.loads(self.files['base']['work/race_details.json'])[self.name])
        self.profile['distance_ids'] = list(json.loads(self.files['base']['work/distance_ids.json'])['races'][RID])
        # Обновлённый профиль: синтетическая дистанция с датой, временем и ценой.
        sid = max(self.profile['distance_ids']) + 1
        self.profile['detail']['slots'].append({'km': 7.7, 'date': '2027-03-20', 'time': '13:00', 'price': 150,
                                                'id': sid, 'legacyKeys': [[7.7, '']]})
        self.profile['distance_ids'] = sorted({*self.profile['distance_ids'], sid})
        self.files['head'] = self.head(self.profile)

    def head(self, profile):
        details = json.loads(self.files['base']['work/race_details.json'])
        details[self.name] = deepcopy(profile['detail'])
        registry = json.loads(self.files['base']['work/distance_ids.json'])
        registry['races'][RID] = list(profile['distance_ids'])
        rows = [profile['row'] if line.split('|')[0] == RID else line for line in self.files['base']['work/races.txt'].splitlines()]
        return {'work/races.txt': '\n'.join(rows) + '\n', 'work/race_details.json': json.dumps(details, ensure_ascii=False),
                'work/distance_ids.json': json.dumps(registry)}

    def run_updates(self, head=None):
        files = dict(self.files, head=head or self.files['head'])
        cat = lambda ref: catalogue(files[ref]['work/races.txt'], json.loads(files[ref]['work/race_details.json']))
        with patch('pilot.race_additions.read', side_effect=lambda ref, path: files[ref][path]), \
                patch('pilot.race_additions.profiles', return_value=self.known):
            return reviewed_updates('base', 'head', cat('base'), cat('head'))

    def test_exact_card_from_the_profile_is_accepted(self):
        updates = self.run_updates()
        self.assertEqual([(u['race_id'], u['field']) for u in updates], [(int(RID), 'race_update')])
        files = self.files
        with patch('pilot.race_additions.read', side_effect=lambda ref, path: files[ref][path]), \
                patch('pilot.race_additions.profiles', return_value=self.known):
            self.assertEqual(reviewed_update_names('base', 'head'), {self.name})
        pages = {p['url']: ('<p>' + '</p><p>'.join(p['fragments']) + '</p>').encode() for p in self.profile['pages']}
        proof = confirm(updates[0], lambda url: pages[url])
        self.assertEqual((proof['race_id'], proof['field']), (int(RID), 'race_update'))

    def test_card_that_differs_from_the_profile_fails(self):
        for change in (lambda d, r: d[self.name]['slots'][-1].update(price=151),
                       lambda d, r: d[self.name].update(state='open'),
                       lambda d, r: r['races'][RID].append(3)):
            head = deepcopy(self.files['head'])
            details, registry = json.loads(head['work/race_details.json']), json.loads(head['work/distance_ids.json'])
            change(details, registry)
            head.update({'work/race_details.json': json.dumps(details, ensure_ascii=False), 'work/distance_ids.json': json.dumps(registry)})
            with self.assertRaisesRegex(ValueError, 'не совпадает со сверенным профилем'):
                self.run_updates(head)

    def test_change_without_a_profile_in_main_fails(self):
        del self.known[RID]
        with self.assertRaisesRegex(ValueError, 'только по сверенному профилю'):
            self.run_updates()

    def test_permanent_distance_ids_and_keys_never_change(self):
        for change in (lambda p: p['detail']['slots'].pop(0),
                       lambda p: p['detail']['slots'][0].update(legacyKeys=[[21.1, 'другая']]),
                       lambda p: p['detail']['slots'][0].update(name='Новое имя')):
            self.setUp()
            change(self.profile)
            self.profile['distance_ids'] = sorted({s['id'] for s in self.profile['detail']['slots']})
            with self.assertRaises(ValueError):
                self.run_updates(self.head(self.profile))

    def test_registry_number_is_never_removed_and_start_is_never_renamed(self):
        # Номер дистанции убран из реестра (и из профиля), хотя дистанция осталась.
        self.profile['distance_ids'] = [i for i in self.profile['distance_ids'] if i != 1]
        with self.assertRaisesRegex(ValueError, 'не удаляются'):
            self.run_updates(self.head(self.profile))
        # Переименование: другое название в строке и в карточке, профиль совпадает.
        self.setUp()
        old = self.name
        self.profile['row'] = self.profile['row'].replace(old, old + ' (новое)')
        head = self.head(self.profile)
        details = json.loads(head['work/race_details.json'])
        details[old + ' (новое)'] = details.pop(old)
        head['work/race_details.json'] = json.dumps(details, ensure_ascii=False)
        with self.assertRaisesRegex(ValueError, 'не совпадает со сверенным профилем'):
            self.run_updates(head)

    def validators(self, pages):
        """Три проверки PR целиком (как в CI), git и интернет подменены. Возвращает вывод и прочитанные страницы."""
        files = {'base': dict(self.files['base']), 'head': dict(self.files['head'])}
        for ref in files:
            files[ref]['work/map_locations.json'] = text('work/map_locations.json')

        def git(args, **kwargs):
            if args[1] == 'rev-parse':
                out = 'head\n'
            elif args[1] == 'merge-base':
                out = 'base\n'
            else:
                ref, path = args[2].split(':', 1)
                out = files[ref][path]
            return out if kwargs.get('text') else out.encode()

        def nothing_else(*args, **kwargs):
            raise AssertionError('Зарубежный старт не сверяют по российским источникам')
        fetched = []

        def fetch(url, **kwargs):
            fetched.append(url)
            return pages[url]
        out = io.StringIO()
        import pilot.validate_draft_courses as courses
        import pilot.validate_draft_prices as prices
        import pilot.validate_draft_registration as registration
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(out), \
                patch('subprocess.check_output', side_effect=git), \
                patch('pilot.rollback.verify_head', return_value=False), \
                patch('pilot.race_additions.profiles', return_value=self.known), \
                patch('pilot.abroad_additions.request', side_effect=fetch), \
                patch.object(prices, 'check_source', side_effect=nothing_else), \
                patch.object(registration, 'check_source', side_effect=nothing_else), \
                patch.object(courses, 'collect', side_effect=nothing_else):
            for module in (prices, registration):
                with patch.object(sys, 'argv', ['x', '--head', 'head']):
                    module.main()
            with patch.object(sys, 'argv', ['x', '--head', 'head', '--output', folder + '/proof.json']):
                courses.main()
        return out.getvalue(), fetched

    def test_pr_checks_confirm_the_update_by_reading_every_official_page(self):
        # Кроме новой дистанции меняются цена существующей и статус регистрации:
        # их тоже подтверждает профиль, российские проверки цен и регистрации их не ищут.
        self.profile['detail']['slots'][0]['price'] = self.profile['detail']['slots'][0].get('price', 0) + 10
        self.profile['detail']['state'] = 'closed' if self.profile['detail'].get('state') != 'closed' else 'open'
        # При смене цены и статуса редактор обновляет также правила и строки источника.
        from pilot.abroad_additions import check_profile
        with self.assertRaisesRegex(ValueError, 'статус не совпадает|нужна цена профиля'):
            check_profile(self.profile)
        first = self.profile['pages'][0]
        slot = self.profile['detail']['slots'][0]
        state = self.profile['detail']['state']
        for rule in self.profile['commerce']:
            if rule['field'] == 'registration':
                rule.update(state=state)
                fragment = f'2027 registration is {state}'
            elif rule.get('slot_id') == slot['id']:
                rule.update(price=slot['price'])
                fragment = f"2027 race {slot['km']} km {rule['currency']} {slot['price']}"
            else:
                continue
            first['fragments'].remove(rule['fragment'])
            for item in rule.pop('requires', []):
                first['fragments'].remove(item['fragment'])
            first['fragments'].append(fragment)
            rule.update(fragment=fragment)
        self.files['head'] = self.head(self.profile)
        pages = {p['url']: ('<p>' + '</p><p>'.join(p['fragments']) + '</p>').encode() for p in self.profile['pages']}
        output, fetched = self.validators(pages)
        self.assertIn('No existing course prices or price dates were changed.', output)
        self.assertIn('No registration states changed.', output)
        self.assertIn('Confirmed 1 schedule/course changes', output)
        self.assertEqual(sorted(fetched), sorted(pages))
        # Фрагмента нет на официальной странице — проверка красная.
        first = self.profile['pages'][0]
        broken = dict(pages, **{first['url']: ('<p>' + '</p><p>'.join(first['fragments'][1:]) + '</p>').encode()})
        with self.assertRaisesRegex(ValueError, 'не подтверждены'):
            self.validators(broken)

    def test_russian_starts_keep_their_usual_checks(self):
        base = self.files['base']
        rows = base['work/races.txt'].splitlines()
        russian = next(line for line in rows if line[:1].isdigit() and not line.split('|')[3].startswith('W-'))
        fields = russian.split('|')
        fields[12] = fields[12] + ' Изменено.'
        head = dict(base, **{'work/races.txt': '\n'.join('|'.join(fields) if line == russian else line for line in rows) + '\n'})
        self.assertEqual(self.run_updates(head), [])


if __name__ == '__main__':
    unittest.main()
