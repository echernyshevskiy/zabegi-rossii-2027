from unittest import TestCase
from pilot.myrace_calendar import collect
from bs4 import BeautifulSoup
from pilot.check_sources import myrace_header_dates,parse_myrace_index,SourceError


def tile(code,when,name='Новый трейл',kind='Трейл'):
    return (f'<a class="event-tile" href="/events/{code}"><div class="event-tile-info">'
            f'<div class="event-tile-meta">{when} · Миасс</div>'
            f'<div class="event-tile-name">{name}</div>'
            f'<div class="event-tile-meta">Регистрация · {kind} · 100+</div></div></a>')


def page(body,next_url=None):
    return ('<div class="events-grid">'+body+'</div>'+(
        f'<li class="page-item next"><a href="{next_url}">→</a></li>' if next_url else '')).encode()


class MyraceCalendarTests(TestCase):
    def test_event_header_supplies_only_the_confirmed_season_when_year_is_omitted(self):
        def header(path, dates):
            return BeautifulSoup(f'<header><a class="text-large" href="{path}">{dates}</a></header>',
                                 'html.parser').header
        dates, evidence = myrace_header_dates(header('/take/2027', '30 April - 2 May'))
        self.assertEqual(dates, ['2027-04-30', '2027-05-02'])
        self.assertIn('2027', evidence)
        self.assertEqual(myrace_header_dates(header('/take/2026', '30 апреля 2027'))[0],
                         ['2027-04-30', '2027-04-30'])
        for path, dates in (('/take/2027', '30 апреля 2026'),
                            ('/take/2026', '30 апреля'),
                            ('https://other.example/take/2027', '30 апреля'),
                            ('/events', '30 апреля')):
            with self.subTest(path=path, dates=dates), self.assertRaises(SourceError):
                myrace_header_dates(header(path, dates))

    def test_general_calendar_uses_verified_season_membership_by_event_id(self):
        first = page(tile(201, '10 января') + tile(202, '11 января', name='Трейл 2027')
                     + tile(203, '12 января 2026') + tile(204, '13 января 2027'))
        season = ('<div id="items">'+tile(201, '10 января')+tile(203, '12 января')+'</div>').encode()
        calls = []
        def load(url):
            calls.append(url)
            return season
        rows = parse_myrace_index(collect(first, load), {})
        self.assertEqual(calls, ['https://myrace.info/take/2027'])
        self.assertEqual([(row['observed']['link'], row['observed']['date']) for row in rows],
                         [('https://myrace.info/events/201', '2027-01-10'),
                          ('https://myrace.info/events/204', '2027-01-13')])

    def test_new_tiles_require_explicit_2027_date_and_running_category(self):
        data=page(tile(900001,'10 января 2027')+tile(900001,'10 января 2027')+
                  tile(900002,'10 января','Забег 2027')+tile(900003,'10 января 2026')+
                  tile(900004,'11 января 2027',kind='Велоспорт')+
                  tile(900005,'11 January 2027',name='New trail',kind='Trail running'))
        rows=parse_myrace_index(data,{})
        self.assertEqual([r['observed']['link'] for r in rows],
                         ['https://myrace.info/events/900001','https://myrace.info/events/900005'])
        self.assertTrue(all(r['observed']['date'].startswith('2027-') for r in rows))

    def test_all_explicit_pages_are_collected_and_duplicates_are_not_new_leads(self):
        first=page(tile(900001,'10 января 2027'),'/events?page=2')
        second=page(tile(900001,'10 января 2027')+tile(900002,'15 марта 2027'))
        calls=[]
        def load(url):calls.append(url);return second
        result=collect(first,load)
        self.assertEqual(calls,['https://myrace.info/events?page=2'])
        self.assertEqual(len(parse_myrace_index(result,{})),2)

    def test_failed_second_page_never_returns_a_successful_partial_calendar(self):
        def unavailable(url):raise TimeoutError('second page unavailable')
        with self.assertRaises(TimeoutError):
            collect(page(tile(1,'10 января 2027'),'/events?page=2'),unavailable)

    def test_next_link_must_stay_on_reviewed_route_and_advance_once(self):
        for target in ('https://other.example/events?page=2','/events?page=1',
                       '/events?page=3','/events?page=2&extra=1','http://myrace.info/events?page=2'):
            calls=[]
            with self.assertRaises(ValueError):
                collect(page(tile(1,'10 января 2027'),target),lambda url:calls.append(url))
            self.assertFalse(calls)

    def test_missing_grid_or_exceeded_limits_remains_failure(self):
        for data in (b'<html>maintenance</html>',page('')):
            with self.assertRaises(ValueError):collect(data,lambda url:b'')
        data=page(tile(1,'10 января 2027'),'/events?page=2')
        with self.assertRaises(ValueError):collect(data,lambda url:b'',max_pages=1)
        with self.assertRaises(ValueError):collect(data,lambda url:b'',max_bytes=1)
        with self.assertRaises(SourceError):
            parse_myrace_index(page(tile(1,'10 января','Трейл 2027')), {})
