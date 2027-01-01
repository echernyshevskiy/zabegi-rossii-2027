"""Находки, которые уже есть в календаре (29.12.2026): явные повторы закрываются, спорные помечаются."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from pilot import calendar_duplicates as c, new_races as n


def line(rid, first, through, region, name, place):
    return f'{rid}|{first}|{through}|{region}|||T|C|{name}|{place}|Клуб|||https://example.test/{rid}|https://example.test/{rid}\n'


CALENDAR = ''.join([
    line(3, '01-07', '', 'OMS', 'Рождественский полумарафон', 'Омск, Соборная площадь'),
    line(5, '01-17', '', 'LEN', 'HARD TRAIL SNOW', 'Токсово, Зубровник'),
    line(11, '04-09', '04-11', 'DA', 'Dagestan Wild Trail', 'Гуниб'),
    line(12, '04-11', '', 'SPE', 'Петербургский полумарафон «Арена»', 'Санкт-Петербург, Крестовский остров'),
    line(80, '04-25', '', 'MOS', 'City Trail 1 Izmailovo', 'Москва, Измайловский парк'),
    line(104, '07-17', '', 'CHE', 'Марафон.Карабаш · шоссе', 'Карабаш, центральная площадь'),
    line(105, '07-17', '', 'CHE', 'Марафон.Карабаш · трейл', 'Карабаш и окрестности'),
    line(111, '01-05', '01-06', 'CR', 'Крымский зимний ультратрейл', 'Бахчисарайский район, село Ходжа-Сала'),
    line(172, '01-07', '', 'ROS', 'Рождественский забег', 'Ростов-на-Дону, парк имени Октября'),
    line(179, '03-27', '03-28', 'STA', 'Трейлфест «Южный слон»', 'Железноводск'),
    line(266, '04-17', '', 'MOS', 'Open Band Трейлы «Мгла»', 'Москва, СК «Альфа-Битца»'),
    line(289, '01-07', '', 'KYA', 'Рождественский полумарафон в Красноярске', 'Красноярск, остров Отдыха'),
])
BOOK = c.catalogue(n.rows(CALENDAR))
NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def found(name, day, place, *urls):
    match = c.find(name, '2027-' + day, place, BOOK, urls=urls)
    return (match.level, match.races) if match else None


class MatchTests(unittest.TestCase):
    def test_certain_repeats(self):
        for args, number in [
                (('Dagestan Wild Trail', '04-09', 'Республика Дагестан, Махачкала'), 11),
                (('Dagestan Wild Trail', '04-10', 'Махачкала'), 11),
                (('Крымский Зимний Ультра Трейл', '01-05', 'Бахчисарай · Крым'), 111),
                (('Арена Полумарафон', '04-11', 'Санкт-Петербург'), 12),
                (('Забег «City Trail — 1»', '04-25', 'Москва'), 80),
                (('Трейлфест «Южный слон»', '03-28', 'Железноводск · Ставропольский край'), 179),
                (('Забег &laquo;Open Band Trails — МГЛА&raquo; 2027', '04-17', 'Барвиха · Московская'), 266),
                (('HARD TRAIL | Snow', '01-17', 'Лемболово',
                  'https://get.run/races/europe/russia/leningradskaya/lembolovo/hard-trail-snow/'), 5)]:
            with self.subTest(args[:3]):
                self.assertEqual(found(*args), ('certain', [number]))

    def test_doubtful_repeats_stay_visible(self):
        for args, numbers in [
                (('Марафон Карабаш', '07-17', 'Карабаш · Челябинская'), [104, 105]),
                (('HARD TRAIL | Snow', '01-17', 'Неизвестная деревня'), [5]),
                (('Dagestan Wild Trail', '04-12', 'Махачкала'), [11])]:
            with self.subTest(args):
                level, ids = found(*args)
                self.assertEqual((level, sorted(ids)), ('similar', numbers))

    def test_only_such_start_of_the_day_in_town_is_certain(self):
        book = c.catalogue(n.rows(''.join([
            line(1, '01-07', '', 'ROS', 'Рождественский забег', 'Ростов-на-Дону, парк имени Октября'),
            line(2, '05-22', '', 'NIZ', 'Благотворительный марафон «Беги, герой!»', 'Нижний Новгород'),
            line(3, '07-11', '', 'MOW', 'City Trail 3 Bitsa', 'Москва, Битцевский лес'),
            line(4, '04-03', '', 'MOW', '125 районов-марафонов — Крюково', 'Зеленоград'),
            line(5, '04-03', '', 'MOW', '125 районов-марафонов — Старое Крюково', 'Зеленоград'),
            line(6, '06-05', '', 'VOR', 'IRONLADY Воронеж', 'Воронеж'),
            line(7, '06-05', '', 'VOR', 'MANSTAR Воронеж', 'Воронеж'),
            line(8, '01-07', '', 'MOW', 'Рождественский забег', 'Москва, Сокольники')])))

        def match(name, day, place):
            result = c.find(name, '2027-' + day, place, book)
            return (result.level, result.races) if result else None

        for args, expected in [
                (('Пробег «Рождественский забег-2027»', '01-07', 'Ростов-на-Дону'), ('certain', [1])),
                (('Благотворительный забег «Беги, герой!»', '05-22', 'Нижний Новгород'), ('certain', [2])),
                (('City Trail Bitsa', '07-11', 'Москва'), ('certain', [3])),
                (('Крюково Марафон (Зеленоград)', '04-03', 'Зеленоград'), ('certain', [4])),
                (('Забег «Ironlady и Manstar»', '06-05', 'Воронеж'), ('certain', [6])),
                # В Москве одинаково названных забегов в один день бывает несколько.
                (('Рождественский пробег', '01-07', 'Москва'), ('similar', [8]))]:
            with self.subTest(args):
                self.assertEqual(match(*args), expected)

    def test_same_words_in_another_region_are_not_a_hint(self):
        book = c.catalogue(n.rows(line(2, '01-01', '', 'KGD', 'Забег исполнения желаний', 'Калининград')))
        self.assertIsNone(c.find('«Забег желаний»', '2027-01-01', 'Нягань', book))

    def test_other_races_are_not_touched(self):
        for args in [
                ('Рождественский забег', '01-07', 'Нижний Новгород · Нижегородская'),
                ('Забег «City Trail — 2»', '04-25', 'Москва'),
                ('Dagestan Wild Trail', '05-09', 'Махачкала'),
                ('Рождественский забег', '01-07', 'Казань'),
                ('Полумарафон', '04-11', 'Санкт-Петербург')]:
            with self.subTest(args):
                self.assertIsNone(found(*args))

    def test_another_stage_distance_or_name_is_never_certain(self):
        for args in [
                ('Трейл «Dagestan Wild Trail Night»', '04-10', 'Махачкала'),
                ('Арена Марафон', '04-11', 'Санкт-Петербург'),
                ('Забег «City Trail»', '04-25', 'Москва'),
                ('Крымский Зимний Ультра Трейл', '01-07', 'Бахчисарай · Крым'),
                ('HARD TRAIL | Ice', '01-17', 'Токсово')]:
            with self.subTest(args):
                match = found(*args)
                self.assertTrue(match is None or match[0] == 'similar', match)

    def test_another_format_stage_or_venue_is_not_closed(self):
        book = c.catalogue(n.rows(''.join([
            line(17, '05-01', '', 'TA', 'СберПрайм Казанский марафон', 'Казань'),
            line(20, '05-02', '', 'TA', 'Чемпионат зимнего кросса — Пляж у Кремля', 'Казань'),
            line(21, '05-03', '', 'TA', 'Белая Невеста Геленджик · White Bride Ultra', 'Казань'),
            line(22, '05-04', '', 'MOW', 'Забег Горка', 'Красногорск'),
            line(23, '05-05', '', 'TA', 'Алые паруса. Этап I', 'Казань'),
            line(24, '05-06', '', 'TA', 'Пробег 9 Мая', 'Казань')])))
        for name, day, place in [
                ('СберПрайм Казанский марафон — эстафета', '05-01', 'Казань'),
                ('Казанский марафон — детский забег', '05-01', 'Казань'),
                ('Казанский марафон / Скандинавская ходьба', '05-01', 'Казань'),
                ('Чемпионат зимнего кросса — Кремлёвский парк', '05-02', 'Казань'),
                ('Белая Невеста Анапа · White Bride Ultra', '05-03', 'Казань'),
                ('Забег Красная горка', '05-04', 'Красногорск'),
                ('Алые паруса. Этап II', '05-05', 'Казань'),
                ('Пробег 9 Мая ночной', '05-06', 'Казань')]:
            with self.subTest(name):
                match = c.find(name, '2027-' + day, place, book)
                self.assertTrue(match is None or match.level == 'similar', match)


def finding(key, name, day, place, source='probeg-index'):
    return dict(id=key, revision='r', category='new', field='date_range', status='pending', race=name, start='2027-' + day,
                discovery_members=[dict(source=source, url=f'https://{source}.test/{key}', name=name, place=place,
                                        date='2027-' + day, primary_urls=[])])


def no_requests(*_):
    raise AssertionError('Без ссылки на площадку внешних запросов нет')


def run(leads, previous=None, calendar=CALENDAR):
    queue = dict(entries={x['id']: dict(x) for x in leads})
    with patch('pilot.race_additions.profiles', return_value={}):
        state, changes = n.update(queue, previous, calendar, {}, fetch=no_requests, now=NOW)
    return state, changes


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.leads = [finding('a', 'Dagestan Wild Trail', '04-10', 'Махачкала'),
                      finding('b', 'Марафон Карабаш', '07-17', 'Карабаш · Челябинская'),
                      finding('n', 'Новый степной пробег', '06-06', 'Элиста')]

    def test_closed_marked_and_kept(self):
        state, changes = run(self.leads)
        self.assertEqual(changes, [])
        self.assertEqual(state['entries']['a']['reason'], 'Старт уже есть в календаре: №11')
        self.assertEqual(state['counts'], dict(closed=1, weekly=2))
        text = n.render(state)
        self.assertIn('# Найдено, не добавлено: 2', text)
        self.assertIn('Похоже на №104 «Марафон.Карабаш · шоссе» (17 июля, Карабаш)', text)
        self.assertNotIn('Dagestan', text)
        self.assertLess(text.index('## Возможные повторы: 1'), text.index('## Ждут ссылку на регистрацию: 1'))

    def test_repeated_run_is_stable_and_find_returns_with_its_number(self):
        first, _ = run(self.leads)
        second, _ = run(self.leads, first)
        self.assertEqual(n.render(first), n.render(second))
        for calendar in (CALENDAR.replace(line(11, '04-09', '04-11', 'DA', 'Dagestan Wild Trail', 'Гуниб'), ''),
                         CALENDAR.replace('11|04-09|04-11', '11|09-09|09-11')):
            returned, _ = run(self.leads, second, calendar)
            entry = returned['entries']['a']
            self.assertEqual((entry['disposition'], entry['number'], entry['reason']), ('weekly', 1, n.NO_PLATFORM))
        again, _ = run(self.leads, returned)
        self.assertEqual(again['entries']['a']['disposition'], 'closed')

    def test_one_new_start_from_several_sources_is_one_row(self):
        leads = [finding('x', 'Забег «Акварель»', '03-28', 'Волгоград · Волгоградская'),
                 finding('y', 'Акварель', '03-28', 'Волгоград', 'getrun-index'),
                 finding('z', 'Акварель', '03-28', 'Казань', 'marathonec'),
                 finding('p', 'Забег', '03-28', 'Казань'), finding('q', 'Забег', '03-28', 'Казань', 'getrun-index')]
        text = n.render(run(leads)[0])
        self.assertIn('# Найдено, не добавлено: 5', text)
        self.assertEqual([row.split(' | ')[0] for row in text.splitlines() if row.startswith('| ') and '2027' in row],
                         ['| 1, 2', '| 3', '| 4', '| 5'])


class AutomaticTests(unittest.TestCase):
    """Старт, который добавился бы сам, не закрывается из-за одного похожего названия."""

    def test_similar_name_does_not_stop_automatic_addition(self):
        from pilot.tests.test_new_races import RACES, ROUTE, card, candidate, raw
        calendar = RACES + line(900, card()['dates'][0][5:], '', 'RU', card()['name'], 'Неизвестная деревня')
        lead = candidate()
        with patch('pilot.race_additions.profiles', return_value={}), patch.object(n, 'target', return_value=ROUTE):
            state, changes = n.update(dict(entries=dict(one=lead)), None, calendar, {}, fetch=lambda _: raw(), now=NOW)
        entry = state['entries']['one']
        self.assertEqual((entry['disposition'], len(changes)), ('automatic', 1))
        self.assertIn('№900', entry['similar'])


if __name__ == '__main__':
    unittest.main()
