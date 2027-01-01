"""Ссылка на регистрацию из карточки агрегатора (01.01.2027)."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from pilot import aggregator_links as a, new_races as n
from pilot.discovery_primary import target

PAGE = 'https://get.run/races/europe/russia/rostovskaya/rostov-na-donu/stepnoy-probeg/'
REGISTRATION = 'https://reg.russiarunning.com/event/Stepnoy2027'
HTML = (f'<a class="btn event_register_link" href="{REGISTRATION}?utm_source=getrun">Регистрация</a>'
        '<a class="site_link" href="http://insecure.test/">сайт</a>'
        '<a class="other" href="https://vk.test/club">vk</a>').encode()
NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def row(key='s', start='2027-06-06', url=PAGE):
    return dict(id=key, revision='r', category='new', field='date_range', status='pending', race='Степной пробег',
                start=start, discovery_members=[dict(source='getrun-index', url=url, name='Степной пробег',
                                                     place='Элиста', date=start, primary_urls=[])])


class LinkTests(unittest.TestCase):
    def test_only_registration_and_site_links_over_https(self):
        self.assertEqual(a.parse(HTML), [REGISTRATION])

    def test_found_link_gives_the_platform_route_and_is_not_reread(self):
        entries, asked = {'s': dict(row=row(), start='2027-06-06', disposition='weekly')}, []

        def fetch(url):
            asked.append(url)
            return HTML

        a.collect(entries, [row()], fetch, '2026-12-29')
        a.collect(entries, [row()], fetch, '2026-12-30')
        self.assertEqual(asked, [PAGE])
        self.assertIsNone(target(row()))
        self.assertEqual(target(a.with_links(row(), entries['s']))['provider'], 'russiarunning')

    def test_past_or_foreign_pages_are_not_read(self):
        entries = {'old': dict(row=row('old', '2026-12-01'), start='2026-12-01', disposition='weekly'),
                   'x': dict(row=row('x', url='https://probeg.org/event/1/'), start='2027-06-06', disposition='weekly')}
        a.collect(entries, [], lambda url: self.fail(url), '2026-12-29')


class QueueTests(unittest.TestCase):
    def run_update(self, lead, calendar):
        with patch('pilot.race_additions.profiles', return_value={}):
            return n.update(dict(entries={lead['id']: lead}), None, calendar, {}, fetch=lambda url: self.fail(url),
                            now=NOW, pages=lambda url: HTML)

    def test_event_already_in_calendar_is_closed_without_reading_the_card(self):
        # Название другое, но ведёт на то же событие площадки в тот же день.
        calendar = f'7|06-06||RU|||T|C|Калмыцкая верста|Элиста|Клуб|||{REGISTRATION}|{REGISTRATION}\n'
        state, changes = self.run_update(row(), calendar)
        self.assertEqual((changes, state['entries']['s']['reason']), ([], 'Старт уже есть в календаре: №7'))

    def test_passed_start_leaves_the_list(self):
        state, _ = self.run_update(row(start='2026-12-01'), '')
        entry = state['entries']['s']
        self.assertEqual((entry['disposition'], entry['reason']), ('closed', 'Дата старта уже прошла'))


if __name__ == '__main__':
    unittest.main()
