from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import json
import unittest

from pilot.abroad_additions import check_lottery_watch, check_profile, parse_lottery_watch
from pilot.abroad_date_alerts import update as date_alerts
from pilot.race_additions import confirm, definitions, parse_announcement, prepare, profiles, verify_structure
from pilot.validate_draft_courses import catalogue

ROOT = Path(__file__).resolve().parents[2]


def page(*fragments):
    # Синтетическая страница: только сверенные фрагменты, не копия сайта организатора.
    return ('<html><script>var x="September 26, 2027"</script><body><h1>Race</h1><p>'
            + '</p><p>'.join(fragments) + '</p></body></html>').encode()


class AbroadAdditionTests(unittest.TestCase):
    def setUp(self):
        self.abroad = {rid: p for rid, p in profiles().items() if p.get('provider') == 'reviewed_abroad'}

    def test_reviewed_profiles_are_foreign_and_cite_official_pages(self):
        self.assertTrue(self.abroad)
        for rid, profile in self.abroad.items():
            with self.subTest(rid=rid):
                check_profile(profile)
                self.assertEqual(profile['row'].split('|')[0], rid)
                self.assertTrue(profile['detail']['utcOffset'])
        broken = deepcopy(next(iter(self.abroad.values())))
        for change in (lambda p: p.update(row=p['row'].replace('|W-', '|', 1)), lambda p: p.update(pages=[]),
                       lambda p: p['pages'][0].update(url='http://example.org/'),
                       lambda p: p['pages'][0].update(fragments=['215']),
                       lambda p: p.pop('date_fragment'), lambda p: p.update(date_fragment='2027'),
                       lambda p: p.update(date_fragment='Не со страницы 2027')):
            profile = deepcopy(broken)
            change(profile)
            with self.assertRaises(ValueError):
                check_profile(profile)

    def test_every_page_is_read_again_and_missing_fragment_fails(self):
        for rid, profile in self.abroad.items():
            pages = {p['url']: page(*p['fragments']) for p in profile['pages']}
            proof = confirm(dict(race_id=int(rid), profile=profile), lambda url: pages[url])
            self.assertEqual([p['url'] for p in proof['pages']], [p['url'] for p in profile['pages']])
            first = profile['pages'][0]
            broken = dict(pages, **{first['url']: page(*first['fragments'][1:])})
            with self.assertRaises(ValueError):
                confirm(dict(race_id=int(rid), profile=profile), lambda url: broken[url])

            def fail(url):
                raise TimeoutError()
            with self.assertRaises(TimeoutError):
                confirm(dict(race_id=int(rid), profile=profile), fail)

    def test_daily_check_confirms_the_date_from_the_first_page(self):
        for profile in self.abroad.values():
            row = profile['row'].split('|')
            dates = ['2027-' + row[1], '2027-' + (row[2] or row[1])]
            fields = parse_announcement(page(*profile['pages'][0]['fragments']), dict(dates=dates), profile=profile)
            self.assertEqual([(f['field'], f['decision'], f['observed']) for f in fields], [('date_range', 'unchanged', dates)])
            # Цена, статус регистрации и прочий текст могут смениться — дата остаётся.
            fields = parse_announcement(page(profile['date_fragment']), dict(dates=dates), profile=profile)
            self.assertEqual([(f['field'], f['decision']) for f in fields], [('date_range', 'unchanged')])
            other = [f for f in profile['pages'][0]['fragments'] if profile['date_fragment'] not in f]
            with self.assertRaises(Exception):
                parse_announcement(page(*other, 'Race Date TBA'), dict(dates=dates), profile=profile)

    def batches(self):
        """Партии зарубежных профилей подряд идущими номерами (221–241, 244–248, …)."""
        ids, result = sorted(map(int, self.abroad)), []
        for rid in ids:
            if result and rid == result[-1][-1] + 1:
                result[-1].append(rid)
            else:
                result.append([rid])
        self.assertGreaterEqual(len(result), 2)
        return result

    def inputs(self, ids):
        """PR с данными партии: каталог до первого номера партии + карточки точь-в-точь по профилям.

        Не зависит от того, что уже добавлено в каталог и что автопилот добавил после:
        тест не может молча пропуститься.
        """
        def text(path):
            return (ROOT / path).read_text(encoding='utf-8-sig')
        lines = [line for line in text('work/races.txt').splitlines() if line[:1].isdigit()]
        rows = '\n'.join(line for line in lines if int(line.split('|')[0]) < ids[0]) + '\n'
        kept = {line.split('|')[8] for line in rows.splitlines()}
        details = {name: value for name, value in json.loads(text('work/race_details.json')).items() if name in kept}
        registry = json.loads(text('work/distance_ids.json'))
        registry['races'] = {rid: v for rid, v in registry['races'].items() if int(rid) < ids[0]}
        abroad = {str(rid): self.abroad[str(rid)] for rid in ids}
        head_rows, head_details, head_registry = rows, deepcopy(details), deepcopy(registry)
        for rid in map(str, ids):
            profile = self.abroad[rid]
            head_rows += profile['row'] + '\n'
            head_details[profile['row'].split('|')[8]] = deepcopy(profile['detail'])
            head_registry['races'][rid] = profile['distance_ids']
        data = {('base', 'work/race_details.json'): json.dumps(details), ('head', 'work/race_details.json'): json.dumps(head_details),
                ('head', 'work/races.txt'): head_rows, ('head', 'work/distance_ids.json'): json.dumps(head_registry),
                ('head', 'work/map_locations.json'): text('work/map_locations.json')}
        self.batch = abroad
        return catalogue(rows, details), catalogue(head_rows, head_details), data

    def test_exact_cards_pass_and_any_unreviewed_change_fails(self):
        for ids in self.batches():
            with self.subTest(batch=f'{ids[0]}–{ids[-1]}'):
                self.check_batch(ids)

    def check_batch(self, ids):
        before, after, data = self.inputs(ids)
        with patch('pilot.race_additions.read', side_effect=lambda ref, path: data[ref, path]):
            self.assertEqual([a['race_id'] for a in verify_structure('base', 'head', before, after)], ids)
        names = {p['row'].split('|')[8] for p in self.batch.values()}
        for path, alter in [('work/race_details.json', lambda d: next(v for k, v in d.items() if k in names)['slots'][0].update(price=1)),
                            ('work/distance_ids.json', lambda d: d['races'][str(ids[0])].append(99))]:
            before, after, data = self.inputs(ids)
            value = json.loads(data['head', path])
            alter(value)
            data['head', path] = json.dumps(value)
            with patch('pilot.race_additions.read', side_effect=lambda ref, path: data[ref, path]):
                with self.assertRaises(ValueError):
                    verify_structure('base', 'head', before, after)

    def test_autopilot_never_adds_foreign_starts_itself(self):
        for ids in self.batches():
            _, _, data = self.inputs(ids)
            result = prepare({}, data['head', 'work/races.txt'].replace(''.join(p['row'] + '\n' for p in self.batch.values()), ''),
                             json.loads(data['base', 'work/race_details.json']), {'version': 1, 'races': {}})
            # Подготовка прошла все профили до конца (не остановилась раньше) и ничего не добавила.
            self.assertEqual((result['additions'], result['blocked']), ([], []))

    def test_reserved_number_is_not_taken_by_another_start(self):
        # Номер профиля держится до PR с данными. Занял его другой старт (автопилот берёт
        # следующий номер каталога) — тест краснеет: профиль надо перенести на свободный номер.
        rows = (ROOT/'work/races.txt').read_text(encoding='utf-8-sig').splitlines()
        catalog = {line.split('|')[0]: line.split('|')[8] for line in rows if line[:1].isdigit()}
        for rid, profile in self.abroad.items():
            with self.subTest(rid=rid):
                self.assertIn(catalog.get(rid, profile['row'].split('|')[8]), (profile['row'].split('|')[8],))

    def test_every_profile_of_a_catalogue_start_is_checked_daily(self):
        # Переименовали старт в каталоге — профиль надо поправить, иначе сверка тихо выпадет.
        rows = (ROOT/'work/races.txt').read_text(encoding='utf-8-sig').splitlines()
        baselines = {line.split('|')[8]: {'id': int(line.split('|')[0])} for line in rows if line[:1].isdigit()}
        ids = {r['id'] for r in baselines.values()}
        expected = {'announcement-' + rid for rid in profiles() if int(rid) in ids}
        self.assertGreater(len(expected), len(self.abroad))
        self.assertEqual({s.key for s in definitions(baselines) if s.key.startswith('announcement-')}, expected)

    def test_profile_never_checks_a_start_with_the_same_number_and_another_name(self):
        rid, profile = next(iter(self.abroad.items()))
        name = profile['row'].split('|')[8]
        own = {name: {'id': int(rid)}}
        other = {'Чужой забег': {'id': int(rid)}}
        self.assertIn('announcement-' + rid, [s.key for s in definitions(own)])
        self.assertNotIn('announcement-' + rid, [s.key for s in definitions(other)])
        previous = {rid: dict(url=profile['url'], fragment=profile['date_fragment'], checked_at='2026-12-13T00:00:00+00:00',
                              since='2026-12-13', race=name)}
        self.assertIn(rid, date_alerts({'input': 'saved'}, own, self.abroad, previous))
        self.assertEqual(date_alerts({'input': 'saved'}, other, self.abroad, previous), {})


class LotteryWatchTests(unittest.TestCase):
    """Лотерея следующего сезона: находка, когда блок о лотерее изменился или пропал."""

    def setUp(self):
        self.watched = {rid: p for rid, p in profiles().items()
                        if p.get('provider') == 'reviewed_abroad' and 'lottery_watch' in p}

    def test_watched_profiles_and_broken_settings(self):
        self.assertGreaterEqual(len(self.watched), 5)
        for profile in self.watched.values():
            check_lottery_watch(profile['lottery_watch'])
        watch = next(iter(self.watched.values()))['lottery_watch']
        for change in (lambda w: w.update(current='Совсем другой текст'), lambda w: w.update(season=2027),
                       lambda w: w.update(url='http://example.org/'), lambda w: w.update(extra=1),
                       lambda w: w.pop('current')):
            broken = deepcopy(watch)
            change(broken)
            with self.assertRaises(ValueError):
                check_lottery_watch(broken)

    def observe(self, watch, *texts):
        field, = parse_lottery_watch(page(*texts), None, race='Старт', watch=watch)
        self.assertEqual(field['field'], 'season_announcement')
        return field['observed']

    def test_same_block_is_quiet_changed_or_missing_block_is_a_finding(self):
        for rid, profile in self.watched.items():
            with self.subTest(rid=rid):
                watch = profile['lottery_watch']
                quiet = self.observe(watch, 'Шапка сайта', watch['current'], 'Подвал')
                self.assertFalse(quiet['announced'])
                self.assertIn('без изменений', quiet['note'])
                # Тот же блок, но с новым годом (так выглядит объявление лотереи следующего сезона).
                changed = watch['current'].replace('2027', '2028').replace('2026', '2027')
                self.assertNotEqual(changed, watch['current'])
                found = self.observe(watch, changed)
                self.assertTrue(found['announced'])
                self.assertIn('изменился', found['note'])
                self.assertEqual((found['season'], found['url']), (2028, watch['url']))
                missing = self.observe(watch, 'Страницу переписали')
                self.assertTrue(missing['announced'])
                self.assertIn('пропал', missing['note'])

    def test_usual_lottery_period_names_a_page_of_the_profile(self):
        usual = {rid: p for rid, p in profiles().items() if 'usual' in p.get('detail', {}).get('lottery', {})}
        self.assertLessEqual({'221', '222', '223', '224', '225', '226', '227', '232'}, set(usual))
        for rid, profile in usual.items():
            with self.subTest(rid=rid):
                self.assertIn(profile['detail']['lottery']['url'], [p['url'] for p in profile['pages']])

    def test_qualifying_watch_speaks_of_selection_not_lottery(self):
        watch = self.watched['223']['lottery_watch']
        self.assertIn('Отбор 2028: блок об отборе без изменений', self.observe(watch, watch['current'])['note'])
        announced = self.observe(watch, watch['current'].replace('2027', '2028'))
        self.assertTrue(announced['announced'])
        with self.assertRaises(ValueError):
            check_lottery_watch({**watch, 'kind': 'ballot'})

    def test_russiarunning_api_page_is_read_as_data(self):
        # №300: адрес отдаёт JSON, а сборщик ждал HTML и каждый раз отклонял ответ.
        rid = '300'
        profile = profiles()[rid]
        name = profile['row'].split('|')[8]
        sources = {s.key: s for s in definitions({name: {'id': int(rid)}})}
        source = sources['announcement-' + rid]
        self.assertEqual(source.media_type, 'application/json')
        dates = ['2027-09-25', '2027-09-26']
        data = b'{"beginDate":"2027-09-25T00:00:00","endDate":"2027-09-26T00:00:00","description":"<p>x</p>"}'
        fields = parse_announcement(data, dict(dates=dates), profile=profile)
        self.assertEqual(fields[0]['field'], 'date_range')
        with self.assertRaises(Exception):
            parse_announcement(data.replace(b'09-25', b'09-24'), dict(dates=dates), profile=profile)
        for key, other in profiles().items():
            if other.get('provider') in ('reviewed_abroad', 'reviewed_pages') and '/api/' not in other['url']:
                row = other['row'].split('|')[8]
                found = [s for s in definitions({row: {'id': int(key)}}) if s.key == 'announcement-' + key]
                self.assertTrue(all(s.media_type == 'text/html' for s in found), key)

    def test_lottery_sources_go_to_announcements_queue(self):
        from pilot.review_queue import raw_discoveries
        rid, profile = next(iter(self.watched.items()))
        name = profile['row'].split('|')[8]
        sources = {s.key: s for s in definitions({name: {'id': int(rid)}})}
        self.assertIn('lottery-' + rid, sources)
        self.assertNotIn('lottery-' + rid, [s.key for s in definitions({'Чужой забег': {'id': int(rid)}})])
        source = sources['lottery-' + rid]
        watch = profile['lottery_watch']
        result = dict(source=source.key, url=source.url, checked_at='2027-10-01T06:00:00+00:00',
                      fields=source.parse(page(watch['current'].replace('2026', '2027').replace('2027 ', '2028 ')), None))
        items = list(raw_discoveries(dict(sources=[result]), {}))
        self.assertEqual(len(items), 1)
        key, item = items[0]
        self.assertEqual((key, item['category'], item['race']), (f'announcement:lottery-{rid}:2028', 'announcement', name))
        self.assertIn('Лотерея 2028', item['observations'][0]['value'])
        quiet = dict(result, fields=source.parse(page(watch['current']), None))
        self.assertEqual(list(raw_discoveries(dict(sources=[quiet]), {})), [])


if __name__ == '__main__':
    unittest.main()
