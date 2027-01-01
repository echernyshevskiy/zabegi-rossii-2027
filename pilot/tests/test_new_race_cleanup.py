import csv
import unittest
from pathlib import Path

from pilot.new_race_cleanup import addition_summary, place_name, place_problems as new_race_cleanup_place_problems, course_fields, course_label, organizer_name, race_name, region_code, split_age

ROOT = Path(__file__).resolve().parents[2]


def catalog():
    text = (ROOT / 'work' / 'races.txt').read_text(encoding='utf-8-sig')
    return [r for r in csv.reader(text.splitlines(), delimiter='|', quoting=csv.QUOTE_NONE) if r and not r[0].startswith('#')]


class RegionTest(unittest.TestCase):
    def test_dictionary_agrees_with_every_known_region(self):
        # Словарь не должен противоречить ни одному старту, у которого регион уже проверен вручную.
        wrong = [(r[0], r[3], region_code(r[9]), r[9]) for r in catalog() if r[3] != 'RU' and region_code(r[9]) not in (r[3], 'RU')]
        self.assertEqual(wrong, [])

    def test_explicit_names_only(self):
        self.assertEqual(region_code('Москва, Перовский сквер'), 'MOS')
        self.assertEqual(region_code('Республика Башкортостан, г. Нефтекамск'), 'BA')
        self.assertEqual(region_code('Ставропольский край, г. Железноводск'), 'STA')
        self.assertEqual(region_code('Сириус (Сочи)'), 'SIR')
        self.assertEqual(region_code('город Глазов'), 'UD')
        self.assertEqual(region_code('Томск'), 'TOM')
        self.assertEqual(region_code('Кировск, Хибины'), 'MUR')
        self.assertEqual(region_code('Лесной кордон'), 'RU')
        self.assertEqual(region_code(''), 'RU')

    def test_two_named_regions_stay_unknown(self):
        self.assertEqual(region_code('Тверская область — Московская область'), 'RU')


class NameTest(unittest.TestCase):
    def test_names(self):
        cases = {
            ('ЯРОСЛАВСКИЙ МАРАФОН', 'Москва, Малыгинский сквер'): 'Ярославский марафон',
            ('IRONLADY НИЖНИЙ НОВГОРОД 2027', 'Нижний Новгород'): 'IRONLADY Нижний Новгород',
            ('Рождественский забег-2027', 'Ростов-на-Дону'): 'Рождественский забег',
            ('СИЛИНО МАРАФОН (ЗЕЛЕНОГРАД)', 'Москва, Зеленоград'): 'Силино марафон (Зеленоград)',
            (' АРКТИЧЕСКИЙ МАРАФОН', 'г. Архангельск'): 'Арктический марафон',
            ('Новогодний многодневный забег «Пельменный Кубок» - 1 этап город Глазов', 'город Глазов'):
                'Новогодний многодневный забег «Пельменный Кубок» - 1 этап',
            ('Благотворительный марафон БЕГИ, ГЕРОЙ! 2027', 'г. Нижний Новгород'): 'Благотворительный марафон БЕГИ, ГЕРОЙ!',
            ('Белый трейл', 'Барангол'): 'Белый трейл',
            ('2027', ''): '2027',
            # Находки get.run → площадки регистрации (01.01.2027): значки, дата в конце, русская Х.
            ('Серия забегов 🐇🐅 весна', 'Казань'): 'Серия забегов весна',
            ('Полумарафон г. Самара 2027 12.06.2027', 'Самара'): 'Полумарафон',
            ('Трейл Камни (LUKA ULTRA TRAIL) 17.07 - 18.07.2027', 'Пермь'): 'Трейл Камни (LUKA ULTRA TRAIL)',
            ('ХXVIII Тюменский марафон', 'Тюмень'): 'XXVIII Тюменский марафон',
        }
        for (name, place), expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(race_name(name, place), expected)
                self.assertEqual(race_name(expected, place), expected, 'повторная очистка ничего не меняет')

    def test_hyphenated_places_keep_both_capitals(self):
        self.assertEqual(race_name('ФИЛИ-ДАВЫДКОВО МАРАФОН 2027', 'Москва'), 'Фили-Давыдково марафон')
        self.assertEqual(race_name('ХОРОШЁВО-МНЁВНИКИ МАРАФОН', 'Москва'), 'Хорошёво-Мнёвники марафон')
        self.assertEqual(race_name('МАРАФОН РОСТОВ-НА-ДОНУ', ''), 'Марафон Ростов-на-Дону')
        # RussiaRunning: подчёркивание вместо тире и строчной хвост «7 день» (18.12.2026).
        self.assertEqual(race_name('ФЕСТИВАЛЬ БЕГА _ ВЕРНЁМСЯ В НУЛЕВЫЕ _ 7 день', 'Москва, Косинский парк'),
                         'Фестиваль бега — вернёмся в нулевые — 7 день')
        self.assertEqual(race_name('Кубок ФСО «ДИНАМО» по бегу', ''), 'Кубок ФСО «ДИНАМО» по бегу')

    def test_moscow_districts_of_several_words(self):
        for source, name in (('ЧЕРТАНОВО ЮЖНОЕ МАРАФОН', 'Чертаново Южное марафон'),
                             ('ЮЖНОЕ МЕДВЕДКОВО МАРАФОН', 'Южное Медведково марафон'),
                             ('ТЕПЛЫЙ СТАН МАРАФОН', 'Тёплый Стан марафон'),
                             ('ОРЕХОВО-БОРИСОВО СЕВЕРНОЕ МАРАФОН', 'Орехово-Борисово Северное марафон')):
            self.assertEqual(race_name(source, 'Москва'), name)

    def test_straight_quotes_become_guillemets(self):
        # Кавычка " в начале поля таблицы стартов читается как разметка CSV и теряется.
        self.assertEqual(organizer_name('"Экстрим трейл групп"'), 'Экстрим трейл групп')
        self.assertEqual(organizer_name('ВРОО "Клуб интересных людей "Инсайт"'), 'ВРОО «Клуб интересных людей «Инсайт»')
        self.assertEqual(race_name('X юбилейный полумарафон "Бегущая Вологда"', 'Вологда'), 'X юбилейный полумарафон «Бегущая Вологда»')
        self.assertEqual(race_name('Полумарафон «Моя столица»', 'Москва'), 'Полумарафон «Моя столица»')

    def test_catalog_names_are_stable(self):
        # Уже проверенные вручную названия очистка не трогает, кроме года сезона.
        changed = [(r[8], race_name(r[8], r[9])) for r in catalog() if r[3] != 'RU'
                   and race_name(r[8], r[9]) != r[8] and '2027' not in r[8]]
        self.assertEqual(changed, [])

    def test_organizers(self):
        self.assertEqual(organizer_name('ОПЕРАТОР СПОРТИВНЫХ СТАРТОВ УДМУРТИИ АНО'), 'Оператор спортивных стартов Удмуртии')
        self.assertEqual(organizer_name('ИП ЗУБКОВА ОЛЬГА АНДРЕЕВНА'), 'Зубкова Ольга Андреевна')
        self.assertEqual(organizer_name('РЕЙТИНГ СПОРТ АНО'), 'Рейтинг спорт')
        self.assertEqual(organizer_name('ФСО СК'), 'ФСО СК')
        self.assertEqual(organizer_name('ООО «Камнеград Нижний Новгород»'), 'Камнеград Нижний Новгород')
        self.assertEqual(organizer_name('Running Heroes Russia'), 'Running Heroes Russia')


class CourseLabelTest(unittest.TestCase):
    def test_noise_is_removed(self):
        cases = [
            ('10км. Нажмите «Пробежать трассу» — крест покажет', 10, False, '10 км'),
            ('Детский забег 1км. Кросс «Еловка» — бег по живописным маршрутам', 1, True, '1 км'),
            ('12км', 12, False, '12 км'),
            ('Забег 15 км (18+)', 15, False, '15 км (18+)'),
            ('Детский забег 800 метров (13-15 лет)', 0.8, True, '800 м (13–15 лет)'),
            ('500 метров, мальчики', 0.5, True, '500 м, мальчики'),
            ('21 километр', 21, False, '21 км'),
            ('СТАЯ 42.2 км (жен.+жен.+муж.+муж.)', 42, False, 'Стая 42,2 км (жен.+жен.+муж.+муж.)'),
            ('Эстафета одного участника OMR + ФУТБОЛКА', 15, False, 'Эстафета одного участника OMR + футболка · 15 км'),
        ]
        for name, km, kids, label in cases:
            self.assertEqual(course_label(name, km, kids), label, name)

    def test_name_without_distance_gets_length(self):
        self.assertEqual(course_label('ЛЬДИНА', 10), 'Льдина · 10 км')
        self.assertEqual(course_label('M', 10), 'M · 10 км')
        self.assertEqual(course_label('Детский трейл', 0.5, True), 'Детский трейл · 500 м')

    def test_clean_names_stay(self):
        for name in ('5 км', '10 км (с 16 лет)', 'Полумарафон (с 18 лет)', 'Индивидуальная гонка 7 км + футболка'):
            self.assertEqual(course_label(name, 5), name)
            self.assertEqual(course_label(course_label(name, 5), 5), course_label(name, 5))


class CourseAgeTest(unittest.TestCase):
    def test_age_moves_out_of_name(self):
        cases = [
            ('10 км (с 16 лет)', 10, False, {'label': '10 км', 'minAge': 16}),
            ('Полумарафон (с 18 лет)', 21.1, False, {'label': 'Полумарафон · 21,1 км', 'minAge': 18}),
            ('Забег 15 км (18+)', 15, False, {'label': '15 км', 'minAge': 18}),
            ('Детский забег 800 метров (13-15 лет)', 0.8, True, {'label': '800 м', 'minAge': 13, 'maxAge': 15}),
            ('Детский забег 400 метров (0-9; 10-12 лет)', 0.4, True, {'label': '400 м', 'minAge': 0, 'maxAge': 12}),
            ('Детский забег · до 5 лет', 0.3, True, {'label': '300 м', 'maxAge': 5}),
            ('Детская миля · 7–10 лет', 0.8, True, {'label': 'Детская миля · 800 м', 'minAge': 7, 'maxAge': 10}),
            ('Пижамный забег · от 5 лет', 1, False, {'label': 'Пижамный забег · 1 км', 'minAge': 5}),
            ('1 км · 18+', 1, False, {'label': '1 км', 'minAge': 18}),
            ('ПСБ 5 км (16+ лет)', 5, False, {'label': 'ПСБ 5 км', 'minAge': 16}),
        ]
        for name, km, kids, fields in cases:
            self.assertEqual(course_fields(name, km, kids), fields, name)

    def test_age_inside_brackets_leaves_no_broken_text(self):
        kids = 'ДЕТСКИЙ ЗАБЕГ, 1000 м (дети до 12 лет)'
        self.assertEqual(course_fields(kids, 1, True), {'label': 'Детский забег, 1000 м', 'maxAge': 12})
        for name, expected in (('10 км (с 16 лет, мужчины)', ('10 км (мужчины)', 16, None)),
                               ('5 км (мальчики до 12 лет)', ('5 км (мальчики)', None, 12)),
                               ('Забег (500 м) до 7 лет', ('Забег (500 м)', None, 7)),
                               ('5 км (с 16 лет)', ('5 км', 16, None))):
            with self.subTest(name=name):
                self.assertEqual(split_age(name), expected)

    def test_no_age_no_fields(self):
        for name in ('5 км', 'Летняя эстафета · 34,2 км на команду', 'Индивидуальная гонка 7 км + футболка'):
            self.assertEqual(course_fields(name, 5), {})


class PlaceAndCheckTest(unittest.TestCase):
    def test_place_is_short(self):
        cases = {
            'город Глазов': 'Глазов',
            'Республика Башкортостан, г. Нефтекамск': 'Нефтекамск',
            'г. Москва, Ленинградское шоссе дом 25 а стр 24': 'Москва',
            'Ставропольский край, г. Железноводск': 'Железноводск',
            'Алтайский край Курьинском районе поселок 8 Марта, Приозёрная улица, 26А (Дали-Видали)': 'Курьинском районе поселок 8 Марта, «Дали-Видали»',
            'Москва, Чапаевский парк _ аллея Авиаторов': 'Москва, Чапаевский парк, аллея Авиаторов',
            'Ростов-на-Дону · Ростовская': 'Ростов-на-Дону',
            'Москва, парк 70-летия Победы': 'Москва, парк 70-летия Победы',
            'Сириус (Сочи)': 'Сириус (Сочи)',
            'Улица Гагарина, 4  \u200bс. Красный Партизан, Чарышский район, Алтайский край':
                'село Красный Партизан, Чарышский район',
            'ул. Ленина, 12, с. Заречное': 'село Заречное',
            'Бахчисарайский район, село Ходжа-Сала': 'Бахчисарайский район, село Ходжа-Сала',
            'Посёлок 8 Марта, Курьинский район': 'Посёлок 8 Марта, Курьинский район',
            'Алтайский край Солонешенский районе с. Солонешное, Цветочная улица, 1': 'Солонешенский район, село Солонешное',
            'Алтайский край Солонешенский район д. Дальняя': 'Солонешенский район, д. Дальняя',
            'г. Пермь., поселок Гамово': 'Пермь, поселок Гамово',
        }
        for raw, short in cases.items():
            self.assertEqual(place_name(raw), short, raw)
            self.assertEqual(place_name(short), short, short)

    def test_incomplete_card_is_not_added(self):
        from pilot.new_races import card_problems
        card = dict(dates=['2027-05-01', '2027-05-01'], place='Оренбург', source_url='https://racetime.online/x',
                    slots=[dict(km=10, audience='adult')])
        self.assertEqual(card_problems(card), [])
        self.assertEqual(card_problems(dict(card, place='Локация уточняется')), ['регион не определён по месту'])
        self.assertEqual(card_problems(dict(card, slots=[dict(km=1, audience='kids')])), ['нет взрослой дистанции'])
        self.assertEqual(card_problems(dict(card, source_url='')), ['нет ссылки на источник'])

    def test_odd_place_goes_to_weekly_review_instead_of_the_site(self):
        from unittest.mock import patch
        from pilot import new_race_cleanup
        from pilot.new_races import card_problems
        card = dict(dates=['2027-05-29', '2027-05-29'], place='с. Красный Партизан, Алтайский край',
                    source_url='https://reg.russiarunning.com/x', slots=[dict(km=10, audience='adult')])
        self.assertEqual(card_problems(card), [])
        # Сбой очистки, который уже был: номер дома и невидимый символ перед селом.
        with patch.object(new_race_cleanup, 'place_name', return_value='4 \u200bс. Красный Партизан'):
            self.assertEqual(card_problems(card),
                             ['место надо проверить: невидимые символы, начинается с цифры'])
        with patch.object(new_race_cleanup, 'place_name', return_value='Барнаул, ул. Ленина'):
            self.assertEqual(card_problems(card), ['место надо проверить: остался адрес'])
        self.assertEqual(new_race_cleanup_place_problems('Г. СУРГУТ, ЮГОРСКИЙ ТРАКТ'), ['заглавными буквами'])

    def test_every_catalogue_place_passes_the_odd_place_check(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        for row in (root / 'work/races.txt').read_text(encoding='utf-8-sig').splitlines():
            columns = row.split('|')
            if len(columns) > 9 and columns[9] and not row.startswith('#'):
                with self.subTest(place=columns[9]):
                    self.assertEqual(new_race_cleanup_place_problems(columns[9]), [])

    def test_summary_names_region_and_hides_person(self):
        self.assertEqual(addition_summary('1|05-01||NIZ|||U|C|Старт|Нижний Новгород|Рейтинг спорт||||'),
                         'Нижегородская область · организатор: Рейтинг спорт')
        self.assertEqual(addition_summary('1|05-01||ALT|||U|C|Старт|Барнаул|Логинов Артем Максимович||||'),
                         'Алтайский край · организатор: частное лицо, на сайте не показывается')


if __name__ == '__main__':
    unittest.main()
