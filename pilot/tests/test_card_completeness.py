import unittest

from pilot.card_completeness import build, render
from pilot.check_sources import Source
from pilot.weekly_digest import catalogue


class CardCompletenessTests(unittest.TestCase):
    def test_counts_and_missing_course_ids(self):
        races = catalogue('\n'.join([
            '1|01-01||MOS|||R|R|Первый|Москва|Клуб||Текст|https://example.org/rules|https://example.org/race',
            '2|01-01||MOS|||R|R|Второй|Москва|Клуб|||https://example.org/rules',
            '3|01-01||W-FRA|||R|R|Foreign|Paris|Club|||https://example.org/',
        ]), {'Первый': {'state': 'open', 'slots': [dict(id=1, km=5, price=0, time='00:00'),
                                                   dict(id=2, km=10), dict(id=3, km=1, audience='kids')]},
             'Второй': {'state': 'unknown', 'slots': [dict(id=1, km=1, audience='kids')]}})
        source = Source('example', 'Первый', 'https://example.org/race', 'text/html', None, ('price_rub',))
        report = build(races, [source], {}, day='2026-12-14')
        counts, rows = report
        self.assertEqual([counts[k] for k in ('total', 'prices_some', 'no_distances', 'times_any',
                                             'times_all', 'times_none', 'registration', 'notes')],
                         [2, 1, 1, 1, 0, 1, 1, 1])
        self.assertEqual(len(rows), 2)
        text = render(report)
        self.assertIn('Цена (№ 2) — Чтение настроено', text)
        self.assertIn('Регистрация — Чтение поля не настроено', text)
        self.assertIn('страница старта', text)
        self.assertNotIn('№ 3', text)

    def test_description_gap_requires_current_review_and_disappears_after_edit(self):
        row = '1|01-01||MOS|||R|R|Забег|Москва|Клуб|||https://example.org/'
        details = {'Забег': {'state': 'open', 'slots': [dict(id=1, km=5, price=0, time='12:00')]}}
        reviewed = {'description_reviews': {'as_of': '2026-12-15', 'through': '2026-12-29',
                                            'no_text': {'1': 'https://example.org/'}}}
        current = build(catalogue(row, details), [], {}, day='2026-12-15', reviewed=reviewed)
        self.assertEqual(current[0]['descriptions_missing'], 1)
        self.assertEqual(current[0]['required_missing'], 0)
        self.assertIn('Нет описания: у организатора нет текста о забеге', render(current))
        stale = build(catalogue(row, details), [], {}, day='2026-12-30', reviewed=reviewed)
        self.assertEqual(stale[1], [])
        details['Забег']['description'] = 'Опубликованное описание.'
        updated = build(catalogue(row, details), [], {}, day='2026-12-15', reviewed=reviewed)
        self.assertEqual(updated[0]['descriptions'], 1)
        self.assertEqual(updated[1], [])

    def test_description_gap_can_report_conflicting_dates(self):
        row = '1|01-01||MOS|||R|R|Забег|Москва|Клуб|||https://example.org/'
        detail = {'state': 'open', 'slots': [dict(id=1, km=5, price=0, time='12:00')]}
        reviewed = {'description_reviews': {'as_of': '2026-12-15', 'through': '2026-12-29',
                                            'no_text': {}, 'date_conflicts': {'1': 'https://example.org/'}}}
        current = render(build(catalogue(row, {'Забег': detail}), [], {},
                               day='2026-12-15', reviewed=reviewed))
        self.assertIn('в тексте организатора и в карточке площадки указаны разные даты старта', current)
        self.assertIn('https://example.org/', current)
        self.assertNotIn('у организатора нет текста', current)
        stale = build(catalogue(row, {'Забег': detail}), [], {}, day='2026-12-30', reviewed=reviewed)
        self.assertEqual(stale[1], [])
        detail['description'] = 'Опубликованное описание.'
        filled = build(catalogue(row, {'Забег': detail}), [], {}, day='2026-12-15', reviewed=reviewed)
        self.assertEqual(filled[1], [])

    def test_dated_reasons_expire_and_fresh_observation_takes_priority(self):
        races = catalogue('1|01-01||MOS|||R|R|Забег|Москва|Клуб|||https://example.org/',
                          {'Забег': {'slots': [dict(id=1, km=5)]}})
        source = Source('source', 'Забег', 'https://example.org/', 'text/html', None, ('price_rub',))
        reviewed = {'as_of': '2026-12-14', 'through': '2026-12-28',
                    'races': {'1': {'prices': 'Цена ещё не опубликована'}}}
        queue = {'entries': {'entry': {'status': 'pending', 'race_id': 1, 'field': 'price_rub',
                 'observations': [dict(source=source.key, url=source.url, checked_at='2026-12-15T00:00:00Z',
                                       value=0, decision='candidate', slot_id=1)]}}}
        report = lambda day: render(build(races, [source], {}, day=day, reviewed=reviewed, queue=queue))
        self.assertIn('Цена ещё не опубликована', report('2026-12-14'))
        self.assertIn('Есть предложение в очереди', report('2026-12-15'))
        self.assertIn('Цена (№ 1) — Чтение настроено', report('2026-12-29'))
