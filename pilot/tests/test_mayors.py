"""Мэрство: список из таблицы, недельная проверка картинок и PR со списком. Данные вымышленные."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pilot import mayors_pr, mayors_sync

NOW = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
COUNTRIES = {'Россия', 'Турция'}
NAMES = ['Альфа', 'Бета', 'Гамма', 'Дельта', 'Эпсилон', 'Дзета', 'Эта', 'Тета', 'Йота', 'Каппа']


def entry(place, km=10, country='Россия'):
    return {'place': place, 'country': country, **({} if km is None else {'km': km})}


CURRENT = [entry(name) for name in NAMES]


def row(number, city, km=10, country='Россия'):
    return {'row': number, 'city': city, 'country': country, **({} if km is None else {'km': km})}


def feed(rows=None, errors=(), **extra):
    rows = [row(i + 2, name) for i, name in enumerate(NAMES)] if rows is None else rows
    return {'protocol': 'team-marks-v1', 'ok': True, 'feed': 'mayors-v1', 'mayors': rows,
            'errors': list(errors), **extra}


def apply(reply, current=CURRENT):
    return mayors_sync.apply_feed(reply, current, COUNTRIES)


class ListTests(unittest.TestCase):
    def test_change_add_hide_and_order(self):
        rows = [row(i + 2, name) for i, name in enumerate(NAMES) if name != 'Бета']
        rows[0]['km'] = 12.5
        rows.insert(0, row(20, 'Новый Город', None))
        result = apply(feed(rows))
        self.assertEqual(result['status'], 'applied')
        self.assertEqual([e['place'] for e in result['places']], [n for n in NAMES if n != 'Бета'] + ['Новый Город'])
        self.assertEqual(result['places'][0], entry('Альфа', 12.5))
        self.assertEqual((result['added'], result['removed']), (['Новый Город'], ['Бета']))
        self.assertEqual(result['changed'], [('Альфа', 10, 12.5)])
        self.assertIn('Новые города без координат', mayors_sync.report(result))
        self.assertEqual(apply(feed(list(reversed([row(i + 2, n, 10.0) for i, n in enumerate(NAMES)]))))['status'],
                         'unchanged', 'перестановка строк файл не меняет')

    def test_bad_rows_keep_previous_value_and_others_apply(self):
        rows = [row(i + 2, name, 11) for i, name in enumerate(NAMES)]
        rows[0]['km'] = 5000
        rows[1]['country'] = 'Нигдения'
        rows += [row(12, 'Гамма', 99), row(13, 'Ошибка', 0)]
        rows.pop(3)
        result = apply(feed(rows, errors=[{'row': 5, 'problem': 'km', 'city': 'Дельта'}]))
        self.assertEqual(result['status'], 'applied')
        by_name = {e['place']: e.get('km') for e in result['places']}
        self.assertEqual((by_name['Альфа'], by_name['Бета'], by_name['Дельта'], by_name['Гамма']), (10, 10, 10, 11))
        self.assertNotIn('Ошибка', by_name)
        self.assertEqual([(e['row'], e['problem']) for e in result['errors']],
                         [(2, 'km'), (3, 'country'), (5, 'km'), (12, 'duplicate'), (13, 'km')])

    def test_unknown_text_in_city_column_is_not_repeated(self):
        result = apply(feed(errors=[{'row': 30, 'problem': 'country', 'city': 'Тайный Бегун'},
                                    {'row': 31, 'problem': 'km', 'city': 'latin_nick'}],
                            rows=[row(i + 2, n) for i, n in enumerate(NAMES)]
                            + [row(32, 'Другой Бегун', country='Нигдения')]))
        text = json.dumps(result['errors'], ensure_ascii=False) + mayors_sync.report(result)
        self.assertNotRegex(text, 'Бегун|latin_nick')

    def test_previous_list_stays(self):
        cases = [(None, 'unavailable'), ([], 'unavailable'), ({'ok': False, 'error': 'busy'}, 'unavailable'),
                 ({'ok': True, 'races': {}}, 'old_script'), (feed(problem='no_sheet'), 'no_sheet'),
                 (feed(problem='bad_headers'), 'bad_headers'), (feed([]), 'empty'),
                 (feed([row(i + 2, n) for i, n in enumerate(NAMES[:7])]), 'shrunk'),
                 ({**feed(), 'mayors': ['мусор']}, 'unavailable')]
        for reply, status in cases:
            result = apply(reply)
            self.assertEqual((result['status'], result['places']), (status, CURRENT), status)
        self.assertEqual(apply(feed([row(i + 2, n) for i, n in enumerate(NAMES[:8])]))['status'], 'applied',
                         'ровно 20% — ещё можно')

    def test_signals_are_not_repeated(self):
        state = {}
        bad = apply(feed(errors=[{'row': 15, 'problem': 'km', 'city': 'Посад'}]))
        first = mayors_sync.sheet_signals(bad, state)
        self.assertEqual(len(first), 1)
        self.assertIn('строка 15, Посад', first[0]['body'])
        moved = apply(feed(errors=[{'row': 40, 'problem': 'km', 'city': 'Посад'}]))
        self.assertEqual(mayors_sync.sheet_signals(moved, state), [], 'сортировка листа не повод повторять')
        for status in (apply(None), apply({'ok': True})):
            self.assertEqual(mayors_sync.sheet_signals(status, state), [])
        self.assertEqual(mayors_sync.sheet_signals(moved, state), [], 'перерыв связи не сбрасывает память')
        self.assertEqual(mayors_sync.sheet_signals(apply(feed()), state), [])
        self.assertEqual(len(mayors_sync.sheet_signals(moved, state)), 1, 'после исправления ошибка новая')
        empty = apply(feed([], errors=[{'row': 3, 'problem': 'city'}]))
        self.assertEqual(len(mayors_sync.sheet_signals(empty, state)), 1)
        self.assertEqual(mayors_sync.sheet_signals(empty, state), [])
        shrunk = apply(feed([row(2, 'Альфа')]))
        self.assertEqual(len(mayors_sync.sheet_signals(shrunk, state)), 1)
        self.assertEqual(mayors_sync.sheet_signals(shrunk, state), [])
        headers = apply(feed(problem='bad_headers'))
        self.assertEqual(len(mayors_sync.sheet_signals(headers, state)), 1)
        self.assertEqual(mayors_sync.sheet_signals(headers, state), [])


def page(*names, heading='Карта мэров'):
    images = ''.join(f'<img src="https://powerofterritory.ru/images_diary/{n}/mayor.png" class="post_img">'
                     for n in names)
    return (f'<img src="/images_diary/1/cover.png"><h3>{heading}</h3><img src="/images_diary/2/map.png">{images}'
            '<img src="/images/diary/124/other.jpg">')


class Site:
    def __init__(self, names=('a', 'b'), content=b'1', broken=False):
        self.names, self.content, self.broken, self.calls = names, content, broken, []

    def __call__(self, url, limit, attempts=1):
        self.calls.append(url)
        if self.broken:
            raise OSError('нет сети')
        return page(*self.names).encode() if url == mayors_sync.PAGE else self.content + url.encode()


def check(state, days, site):
    with redirect_stdout(io.StringIO()):
        return mayors_sync.check_page(state, NOW + timedelta(days=days), site)


class PictureTests(unittest.TestCase):
    def test_first_run_remembers_then_reports_each_change_once(self):
        state = {}
        self.assertEqual(check(state, 0, Site()), [])
        self.assertEqual([i['url'].split('/')[-2] for i in state['page']['images']], ['a', 'b'],
                         'обложка, карта и чужие картинки не считаются')
        quiet = Site(content=b'2')
        self.assertEqual(check(state, 3, quiet), [])
        self.assertEqual(quiet.calls, [], 'раньше недели страница не открывается')
        signals = check(state, 7, quiet)
        self.assertEqual([s['title'] for s in signals],
                         ['Список мэров на сайте Силы обновился, нужно прочитать картинки'])
        self.assertIn(mayors_sync.PAGE, signals[0]['body'])
        self.assertEqual(check(state, 14, quiet), [])
        self.assertEqual(len(check(state, 21, Site(('a', 'c'), b'2'))), 1, 'сменился адрес')

    def test_unreachable_page_is_reported_after_three_weeks_once(self):
        state = {}
        check(state, 0, Site())
        down = Site(broken=True)
        for days in (7, 8, 14, 28):
            self.assertEqual(check(state, days, down), [], days)
        self.assertEqual(len(check(state, 29, down)), 1)
        self.assertEqual(check(state, 36, down), [])
        self.assertEqual(check(state, 37, Site()), [], 'картинки прежние')
        self.assertNotIn('failing_since', state['page'])

    def test_changed_layout_counts_as_unreadable(self):
        state = {}
        with redirect_stdout(io.StringIO()):
            mayors_sync.check_page(state, NOW, lambda url, *a: page('a', heading='Другое').encode())
        self.assertIn('failing_since', state['page'])
        with self.assertRaises(ValueError):
            mayors_sync.page_images(lambda url, *a: page().encode())


class RunTests(unittest.TestCase):
    """Целый запуск на копии списка и состояния с подменённой таблицей."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.list = Path(directory.name) / 'mayors.json'
        self.list.write_text(mayors_sync.list_text(CURRENT), encoding='utf-8')
        cities = Path(directory.name) / 'mayor_cities.json'
        cities.write_text(json.dumps({'cities': [dict(place='Бета', country='Россия', lat=1, lon=2)]}),
                          encoding='utf-8')
        for name, value in (('LIST', self.list), ('CITIES', cities)):
            patcher = patch.object(mayors_sync, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_once(self, reply, state=None, fail=False, days=0):
        site, posted = Site(), []

        def fetch(url, limit, attempts=1):
            if url.endswith('?read=mayors'):
                if isinstance(reply, Exception):
                    raise reply
                return json.dumps(reply).encode()
            return site(url, limit)

        def publish(item):
            if fail:
                raise subprocess.CalledProcessError(1, 'gh')
            posted.append(item)

        out = io.StringIO()
        with redirect_stdout(out):
            state, result = mayors_sync.run(state, NOW + timedelta(days=days), publish, fetch)
        return state, result, posted, out.getvalue()

    def places(self):
        return json.loads(self.list.read_text(encoding='utf-8'))['places']

    def test_list_is_rewritten_without_coordinates_and_table_outage_is_silent(self):
        rows = [row(i + 2, name, 15 if name == 'Бета' else 10) for i, name in enumerate(NAMES)]
        state, result, posted, _ = self.run_once(feed(rows))
        self.assertEqual((result['status'], posted), ('applied', []))
        self.assertEqual(self.places()[1], entry('Бета', 15))
        before = self.list.read_bytes()
        for reply in (OSError('нет'), ValueError('не JSON'), {'ok': True, 'races': {}}):
            _, result, posted, _ = self.run_once(reply, state)
            self.assertEqual(posted, [])
            self.assertEqual(self.list.read_bytes(), before)

    def test_failed_signal_is_repeated_next_time(self):
        reply = feed(errors=[{'row': 9, 'problem': 'show', 'city': 'Посад'}])
        state, _, _, out = self.run_once(reply, fail=True)
        self.assertNotIn('rows', state)
        self.assertIn('::warning::', out)
        self.assertIn('page', state, 'вторая часть не пострадала')
        state, _, posted, _ = self.run_once(reply, state)
        self.assertEqual(len(posted), 1)
        self.assertEqual(self.run_once(reply, state)[2], [])

    def test_broken_part_does_not_stop_the_other(self):
        self.list.write_text('{', encoding='utf-8')
        state, result, _, _ = self.run_once(feed())
        self.assertIsNone(result)
        self.assertIn('images', state['page'])

    def test_one_open_issue_per_event(self):
        item = mayors_sync.signal('page', 'Заголовок', 'x', ['текст'])
        issues = [[{'user': {'login': 'somebody'}, 'body': item['marker']}]]
        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, json.dumps(issues))

        mayors_sync.post('owner/repo', item, runner)
        self.assertIn('POST', calls[-1], 'чужая задача с тем же признаком не считается')
        issues[0][0]['user']['login'] = mayors_sync.BOT
        calls.clear()
        mayors_sync.post('owner/repo', item, runner)
        self.assertEqual(len(calls), 1)


HEAD, MAIN = 'a' * 40, 'b' * 40


def pull(**changes):
    return {**dict(number=7, url='https://example.invalid/pull/7', state='OPEN', isDraft=False,
                   isCrossRepository=False, baseRefName='main', author={'is_bot': True, 'login': 'app/cal'},
                   headRefName='pilot/mayors-' + 'c' * 64, headRefOid=HEAD, mergeStateStatus='CLEAN',
                   statusCheckRollup=[{'name': name, 'conclusion': 'SUCCESS'} for name in (
                       'build-and-test', 'Current catalogue prices', 'Current registration status',
                       'Current schedule and course facts')]), **changes}


class MergeTests(unittest.TestCase):
    def finish(self, pr=None, files=mayors_pr.FILE, after=None, main_list=None, waiting=False, state=None):
        pr = pr or pull()
        after = {'places': CURRENT[:-1]} if after is None else after
        merged = []

        def command(*args):
            if args[:3] == ('gh', 'pr', 'list'):
                if '--head' in args:
                    return json.dumps([{'number': 3}] if waiting else [])
                return json.dumps([pr])
            merged.append(args)
            return ''

        def git(*args):
            if args[0] == 'ls-remote':
                return MAIN + '\trefs/heads/main'
            if args[0] == 'merge-base':
                return 'fork'
            if args[0] == 'diff':
                return files
            if args[0] == 'show':
                ref = args[1].split(':')[0]
                value = after if ref == HEAD else (main_list if ref == MAIN and main_list else {'places': CURRENT})
                return json.dumps(value, ensure_ascii=False)
            return ''

        views = iter([pr, pr, {**pr, 'state': 'MERGED'}])
        with patch.object(mayors_pr, 'command', command), patch.object(mayors_pr, 'git', git), \
                patch.object(mayors_pr, 'view', lambda *a: next(views)), redirect_stdout(io.StringIO()):
            mayors_pr.finish('owner/repo', 'cal', 'on', state, COUNTRIES)
        return [args for args in merged if args[:3] == ('gh', 'pr', 'merge')]

    def test_only_the_checked_list_is_merged(self):
        merged = self.finish()
        self.assertEqual(len(merged), 1)
        self.assertIn(HEAD, merged[0])
        refused = [
            dict(files=mayors_pr.FILE + '\nwork/races.txt'),
            dict(pr=pull(author={'is_bot': False, 'login': 'somebody'})),
            dict(pr=pull(headRefName='pilot/auto-' + 'c' * 64)),
            dict(pr=pull(statusCheckRollup=[{'name': 'build-and-test', 'conclusion': 'SUCCESS'}])),
            dict(after={'places': []}),
            dict(after={'places': CURRENT[:7]}),
            dict(after={'places': CURRENT + [{**entry('Посад'), 'nick': 'x'}]}),
            dict(after={'places': CURRENT + [entry('@handle')]}),
            dict(after={'places': CURRENT + [entry('Альфа')]}),
            dict(after={'places': CURRENT, 'extra': 1}),
            dict(main_list={'places': CURRENT[:5]}),
        ]
        for case in refused:
            self.assertEqual(self.finish(**case), [], case)

    def test_waits_for_the_catalog_update_from_the_same_main(self):
        state = {'current': 'k', 'proposals': {'k': {'base_sha': MAIN}}}
        self.assertEqual(self.finish(state=state, waiting=True), [])
        self.assertEqual(len(self.finish(state=state)), 1)
        state['proposals']['k']['base_sha'] = HEAD
        self.assertEqual(len(self.finish(state=state, waiting=True)), 1)

    def publish(self, *, changed=True, status='applied', pending=(), same=False):
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / 'mayors-result.json').write_text(json.dumps(
                {'status': status, 'changes': ['- Убраны: Каппа']}, ensure_ascii=False), encoding='utf-8')
            listing = Path('work/mayors.json').read_text(encoding='utf-8')

            def command(*args):
                calls.append(args)
                if args[:3] == ('gh', 'pr', 'list'):
                    return '[]' if '--head' in args else json.dumps(list(pending))
                return 'https://example.invalid/pull/9'

            def git(*args):
                if args[0] == 'status':
                    return ' M work/mayors.json' if changed else ''
                if args[0] == 'ls-remote':
                    return '' if args[-1].startswith('refs/heads/pilot/') else MAIN + '\tmain'
                if args[0] == 'rev-parse':
                    return MAIN
                return listing if args[0] == 'show' and same else '{"places": []}'

            with patch.object(mayors_pr, 'command', command), patch.object(mayors_pr, 'git', git), \
                    patch('subprocess.run', lambda args, **k: calls.append(tuple(args))), \
                    redirect_stdout(io.StringIO()):
                mayors_pr.publish('owner/repo', 'cal', directory)
        return [' '.join(c[:3]) for c in calls]

    def test_publish_adds_only_the_list_and_replaces_older_proposals(self):
        calls = self.publish(pending=[pull()])
        self.assertEqual([c for c in calls if c.startswith('git')],
                         ['git add --', 'git commit -m', 'git push origin'])
        self.assertLess(calls.index('gh pr create'), calls.index('gh pr close'))
        self.assertNotIn('gh pr create', self.publish(pending=[pull()], same=True))
        self.assertIn('gh pr close', self.publish(changed=False, status='unchanged', pending=[pull()]))
        for status in ('unavailable', 'shrunk', None):
            self.assertEqual(self.publish(changed=False, status=status, pending=[pull()]), [])


if __name__ == '__main__':
    unittest.main()
