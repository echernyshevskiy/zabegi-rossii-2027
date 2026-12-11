import csv
import unittest
from pathlib import Path

from pilot.new_race_cleanup import course_label, organizer_name, race_name, region_code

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
        }
        for (name, place), expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(race_name(name, place), expected)
                self.assertEqual(race_name(expected, place), expected, 'повторная очистка ничего не меняет')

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


if __name__ == '__main__':
    unittest.main()
