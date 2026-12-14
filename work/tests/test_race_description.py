import json
import unittest
from pathlib import Path

from work.race_description import check_description, problems

WORK = Path(__file__).resolve().parents[1]

GOOD = ('Зимний забег по льду озера у старой железной дороги. Фестиваль длится три дня, '
        'массовые старты — во второй. В участие входят проживание, питание и баня.')


class RaceDescription(unittest.TestCase):
    def test_good_text_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_length_and_sentences(self):
        self.assertTrue(any('длина' in p for p in problems('Короткий забег. Совсем.')))
        self.assertTrue(any('предл' in p for p in problems('Один длинный абзац без точек ' * 6 + 'конец.')))
        self.assertTrue(any('точки' in p for p in problems(GOOD[:-1])))

    def test_advertising_and_service_words_are_rejected(self):
        for bad, reason in [('невероятный', 'рекламное'), ('Приглашаем', 'призыв'), ('Ждём вас', 'обращение'),
                            ('Взнос 1500 руб', 'цена'), ('Трасса уточняется', 'служебная'),
                            ('Сезон 2027 года', 'год сезона'), ('Сайт www.example.ru', 'ссылка')]:
            with self.subTest(bad=bad):
                self.assertTrue(any(reason in p for p in problems(bad + '. ' + GOOD)), problems(bad + '. ' + GOOD))
        # «Нашествие» и годы истории — не обращение и не год сезона.
        self.assertEqual(problems('Проводится с 1985 года во время фестиваля «Нашествие». ' + GOOD), [])

    def test_source_is_required(self):
        with self.assertRaises(AssertionError):
            check_description('Старт', {'description': GOOD})
        check_description('Старт', {'description': GOOD, 'descriptionSource': 'https://example.org/'})

    def test_catalogue_descriptions_follow_the_rule(self):
        details = json.loads((WORK / 'race_details.json').read_text(encoding='utf-8-sig'))
        for name, detail in details.items():
            if 'description' in detail:
                with self.subTest(name=name):
                    check_description(name, detail)


if __name__ == '__main__':
    unittest.main()
