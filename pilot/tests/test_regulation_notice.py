"""Справка в сводке о замене положения у ближайшего старта — на синтетике."""
from copy import deepcopy
from hashlib import sha256
from urllib.parse import quote
from unittest import TestCase
from unittest.mock import patch

from pilot import regulation_notice
from pilot.check_sources import Source, make_field
from pilot.daily_digest import prepare
from pilot.document_monitor import document_key, update
from pilot.review_queue import update_queue

DAY = '2026-12-25'
TEXT = 'Положение. Snow Valley 2027. Дата проведения мероприятия: 7 января 2027 года. ' + 'Правила соревнования. ' * 20


def rr(number, name='Положение.pdf'):
    return f'https://reg.russiarunning.com/file/{number}{number}{number}{number}{number}{number}{number}{number}-0000-0000-0000-000000000000/{quote(name)}/download'


OLD, NEW, NEXT = rr(1), rr(2), rr(3)
PLATFORM = 'russiarunning-900'


class Notice(TestCase):
    def setUp(self):
        self.race(OLD)
        self.sources = [Source(PLATFORM, 'Snow Valley', 'https://reg.russiarunning.com/api/event', 'application/json', None, ('date_range',))]
        self.files = {OLD: TEXT + 'старое', NEW: TEXT + 'новое', NEXT: TEXT + 'ещё новее'}
        self.calls = []

    def race(self, url, start='2027-01-07'):
        self.base = {'Snow Valley': dict(id=900, name='Snow Valley', links=[], regulation_url=url, slots=[], dates=[start] * 2)}

    def loader(self, url, hosts):
        self.calls.append(url)
        if url not in self.files:
            raise ValueError('нет файла')
        return self.files[url].encode(), 'text/plain'

    def report(self, links, day=DAY):
        rows = []
        for source in self.sources:
            shown = links[source.key] if isinstance(links, dict) else links
            rows.append(dict(source=source.key, race=source.race, url=source.url, checked_at=day + 'T09:00:00Z', fields=[
                make_field('regulation_links', [dict(url=u, label='Положение') for u in shown], None, 'links')]))
        return dict(sources=rows, day=day, snapshot='test', status='complete', trigger='manual', input='live')

    def monitor(self, report, previous=None, reviewed=None):
        with patch('pilot.document_monitor.configured_sources', return_value=self.sources), \
                patch('pilot.document_monitor.reviewed_regulations', return_value=reviewed or {}):
            return update(report, self.base, previous or {}, {}, loader=self.loader)

    def urls(self, state):
        return [row['url'] for row in state['notices']]

    def test_replacement_before_a_near_start_is_reported_and_stays_until_reviewed(self):
        state = self.monitor(self.report([NEW]))
        self.assertEqual(self.urls(state), [NEW])
        state = self.monitor(self.report([NEW]), state)
        self.assertEqual(self.urls(state), [NEW])
        # Ссылку в календаре или сверенную запись обновили — строки больше нет.
        self.assertEqual(self.monitor(self.report([NEW]), state, {'900': dict(url=NEW, sha256='0')})['notices'], [])
        self.race(NEW)
        self.assertEqual(self.monitor(self.report([NEW]), state)['notices'], [])

    def test_the_same_file_at_another_address_is_silent(self):
        self.files[NEW] = self.files[OLD]
        self.assertEqual(self.monitor(self.report([NEW]))['notices'], [])
        pinned = {'900': dict(url=OLD, sha256=sha256(self.files[NEXT].encode()).hexdigest())}
        self.assertEqual(self.monitor(self.report([NEXT]), reviewed=pinned)['notices'], [])
        # Другое имя того же файла площадки — не новый файл вовсе.
        self.assertEqual(self.monitor(self.report([rr(1, 'renamed.pdf')]))['notices'], [])

    def test_reviewed_record_alone_is_enough_and_survives_a_second_document(self):
        # Своя запись есть только в реестре; в наборе есть и старт, который сверяется после него.
        self.race(None)
        self.base['Later'] = dict(id=901, name='Later', links=[], regulation_url=rr(6), slots=[], dates=['2027-05-01'] * 2)
        self.sources.append(Source('official-901', 'Later', 'https://example.org/later', 'text/html', None, ('date_range',)))
        self.files[rr(6)] = TEXT
        state = self.monitor(self.report({PLATFORM: [NEW], 'official-901': [rr(6)]}), reviewed={'900': dict(url=OLD, sha256='0')})
        self.assertEqual(self.urls(state), [NEW])

    def test_window_is_thirty_days_and_past_starts_are_silent(self):
        for start, expected in (('2027-01-24', 1), ('2027-01-25', 0), ('2026-12-25', 1), ('2026-12-24', 0)):
            with self.subTest(start=start):
                self.race(OLD, start)
                self.assertEqual(len(self.monitor(self.report([NEW]))['notices']), expected)

    def test_aggregator_is_not_an_official_source(self):
        self.sources = [Source('toplist-900', 'Snow Valley', 'https://toplist.run/race/snow', 'text/html', None, ('date_range',))]
        self.assertEqual(self.monitor(self.report([NEW]))['notices'], [])
        self.sources = [Source('announcement-900', 'Snow Valley', 'https://probeg.org/event/1', 'text/html', None, ('date_range',))]
        self.assertEqual(self.monitor(self.report([NEW]))['notices'], [])

    def test_another_document_is_not_a_regulation(self):
        consent = rr(4, 'Согласие на обработку.pdf')
        self.files[consent] = 'Согласие участника. ' + 'Текст согласия. ' * 30
        self.assertEqual(self.monitor(self.report([consent]))['notices'], [])
        plain = rr(5, 'file.pdf')
        self.files[plain] = 'Правила акции абонементов без нужного заголовка ' * 5
        self.files[plain] = 'Положение о членстве в клубе. Snow Valley 2027. ' + 'Текст. ' * 40
        self.assertEqual(self.monitor(self.report([plain]))['notices'], [])

    def test_document_lying_beside_on_another_site_is_not_a_replacement(self):
        organizer = 'https://docs.google.com/document/d/abc/edit'
        site = 'https://example.org/polozhenie.pdf'
        self.files.update({organizer: TEXT, site: TEXT + 'сайт'})
        self.sources.append(Source('official-900', 'Snow Valley', 'https://example.org/event', 'text/html', None, ('date_range',)))
        state = self.monitor(self.report({PLATFORM: [OLD], 'official-900': [organizer, site]}))
        self.assertEqual(state['notices'], [])
        # Наш файл — страница организатора, площадка прикладывает свой: тоже не замена.
        self.race('https://example.org/info')
        self.files['https://example.org/info'] = TEXT
        self.assertEqual(self.monitor(self.report({PLATFORM: [NEW], 'official-900': []}))['notices'], [])

    def test_move_to_another_site_is_noticed_on_the_page_that_had_our_file(self):
        first, second = 'https://docs.google.com/document/d/one/edit', 'https://docs.google.com/document/d/two/edit'
        self.race(first)
        self.files.update({first: TEXT, second: TEXT + 'другое'})
        self.sources = [Source('official-900', 'Snow Valley', 'https://example.org/event', 'text/html', None, ('date_range',))]
        # Чужой файл в том же облаке, пока страница наш файл не показывала, ничего не говорит.
        self.assertEqual(self.monitor(self.report([second]))['notices'], [])
        state = self.monitor(self.report([first]))
        self.assertEqual(state['notices'], [])
        state = self.monitor(self.report([second]), state)
        self.assertEqual(self.urls(state), [second])
        # Память переживает следующие прогоны, когда старых ссылок в состоянии уже нет.
        self.assertEqual(self.urls(self.monitor(self.report([second]), state)), [second])

    def test_replaced_file_of_a_near_start_is_read_first_within_the_same_limit(self):
        other = 'https://example.org/other.pdf'
        self.base['Early'] = dict(id=1, name='Early', links=[], regulation_url=other, slots=[], dates=['2027-01-01'] * 2)
        self.sources.append(Source('official-1', 'Early', 'https://example.org/early', 'text/html', None, ('date_range',)))
        self.files[other] = TEXT
        with patch('pilot.document_monitor.MAX_DOCUMENTS', 1):
            state = self.monitor(self.report({PLATFORM: [NEW], 'official-1': [other]}))
        self.assertEqual(self.calls, [NEW])
        self.assertEqual(self.urls(state), [NEW])

    def test_unread_replacement_still_gets_the_line(self):
        with patch('pilot.document_monitor.MAX_DOCUMENTS', 0):
            state = self.monitor(self.report([NEW]))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.urls(state), [NEW])
        self.assertIn('файл заменён, содержимое не сверено', '\n'.join(regulation_notice.render(state['notices'])))

    def test_queue_and_its_counters_do_not_change(self):
        with_notice, without = self.report([NEW]), self.report([NEW])
        state = self.monitor(with_notice)
        with patch('pilot.regulation_notice.find', return_value=[]):
            silent = self.monitor(without)
        self.assertEqual(with_notice, without)
        self.assertEqual(state['summary'], silent['summary'])
        queue = update_queue(with_notice, self.base, {}, {})[0]
        self.assertEqual(queue['entries'], {})
        self.assertEqual(queue, update_queue(without, self.base, {}, {})[0])
        numbers, snapshot = prepare(queue, None, DAY, notices=state['notices'])
        self.assertEqual((snapshot['items'], snapshot['question_count'], numbers['next_number']), ({}, 0, 1))

    def test_digest_shows_the_line_three_times_then_drops_it(self):
        rows = self.monitor(self.report([NEW]))['notices']
        queue = dict(version=1, entries={})
        state, shown = None, []
        for day in ('2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28'):
            state, snapshot = prepare(queue, state, day, notices=regulation_notice.due(rows, shown, day))
            if day != '2026-12-28':
                self.assertIn(f'- Snow Valley, 07.01.2027: файл заменён, содержимое не сверено. [Новый файл]({NEW})',
                              snapshot['body'])
                self.assertNotIn('**Вопросы**', snapshot['body'])
                shown.append(deepcopy(snapshot))
            else:
                self.assertEqual(snapshot['body'], '')
        # Следующая замена того же старта — новая строка.
        later = [dict(rows[0], key=document_key(NEXT), url=NEXT)]
        self.assertEqual(regulation_notice.due(later, shown, '2026-12-28'), later)
        self.assertEqual(regulation_notice.due(later, [], '2027-01-08'), [])

    def test_no_replacement_no_section(self):
        state = self.monitor(self.report([OLD]))
        self.assertEqual(state['notices'], [])
        _, snapshot = prepare(dict(version=1, entries={}), None, DAY, notices=state['notices'])
        self.assertEqual(snapshot['body'], '')
        self.assertNotIn('regulation_notices', snapshot)
