"""MyRace: прямое объявление о закрытии в описании важнее метки «открыта» и кнопки записи (22.12.2026, №140)."""
from datetime import date
from pathlib import Path
import unittest

from bs4 import BeautifulSoup

from pilot import autopilot as p
from pilot.check_sources import parse_myrace, load_baselines, configured_sources
from pilot.registration_status import announced_closed, description_text, myrace_state, text_status
from pilot.validate_draft_registration import validate, changed_states

FIXTURE = Path(__file__).with_name('fixtures') / 'myrace-announced-closed-140.html'
EVENT = {'id': 2267, 'title': 'ЗАБЕГ ПЕРЕМЕН 2027'}
TODAY = date(2026, 12, 22)
ABOUT_START = '<p>Слоты закончились. Регистрация закрыта.</p>'


def page(about_start=ABOUT_START, badge='Registration is open', about_extra=''):
    html = FIXTURE.read_text(encoding='utf-8')
    html = html.replace(ABOUT_START, about_start).replace('Registration is open', badge)
    return html.replace('</div>\n</body>', about_extra + '</div>\n</body>')


def registration(html, state='open'):
    baseline = {'dates': ['2027-01-01'] * 2, 'slots': [], 'state': state}
    fields = parse_myrace(html, baseline, event=EVENT, today=TODAY)
    found = [f for f in fields if f['field'] == 'registration']
    return fields, (found[0] if found else None)


class AnnouncedClosed(unittest.TestCase):
    def test_closed_text_wins_over_open_badge_and_checkout_button(self):
        fields, field = registration(page())
        self.assertEqual((field['observed'], field['decision']), ('closed', 'candidate'))
        # Доказательство читается как явный статус площадки, поэтому автоматика его принимает.
        self.assertEqual(text_status(field['evidence']), 'closed')
        # Кнопка записи по-прежнему видна как отдельный признак.
        self.assertTrue(any(f['field'] == 'registration_signal' and f['observed'] == 'checkout_link' for f in fields))

    def test_conditional_limit_sentence_alone_does_not_close(self):
        _, field = registration(page(about_start='<p>Мы ждём вас на старте.</p>'))
        self.assertEqual((field['observed'], field['decision']), ('open', 'unchanged'))

    def test_open_badge_without_text_stays_open(self):
        _, field = registration(page(about_start=''))
        self.assertEqual(field['observed'], 'open')

    def test_text_removed_status_returns_to_open(self):
        self.assertEqual(registration(page())[1]['observed'], 'closed')
        self.assertEqual(registration(page(about_start='<p>Слоты ещё есть.</p>'))[1]['observed'], 'open')

    def test_not_a_direct_statement_about_the_whole_event(self):
        for text in ['Регистрация будет закрыта 25 декабря.', 'Регистрация закроется 25 декабря.',
                     'Регистрация закрывается при достижении лимита.', 'Регистрация закрыта 25 декабря.',
                     'Регистрация на дистанцию 10 км закрыта.', 'Регистрация на 5 км закрыта.',
                     'Онлайн-регистрация закрыта.', 'Онлайн регистрация закрыта, регистрация на месте открыта.',
                     'В прошлом году регистрация была закрыта за неделю.', 'Если регистрация закрыта, пишите нам.',
                     'Когда регистрация закрыта, слоты не выдаются.', 'Регистрация не закрыта.',
                     'Слоты закончились.', 'ОКОНЧАНИЕ РЕГИСТРАЦИИ в 11:45.']:
            with self.subTest(text=text):
                self.assertFalse(announced_closed(text))
                self.assertEqual(registration(page(about_start=f'<p>{text}</p>'))[1]['observed'], 'open')

    def test_direct_statements_are_accepted(self):
        for text in ['Регистрация закрыта', 'Регистрация закрыта!', 'Слоты закончились. Регистрация закрыта.',
                     'Регистрация на мероприятие закрыта.', 'Внимание! Регистрация завершена.',
                     'Увы, регистрация на все дистанции закрыта']:
            with self.subTest(text=text):
                self.assertTrue(announced_closed(text))

    def test_announcement_must_be_at_the_top_of_the_description(self):
        late = '<p>Один.</p><p>Два.</p><p>Три.</p><p>Регистрация закрыта.</p>'
        self.assertEqual(registration(page(about_start=late))[1]['observed'], 'open')

    def test_hidden_announcement_is_ignored(self):
        hidden = '<p hidden>Регистрация закрыта.</p><p>Добро пожаловать.</p>'
        self.assertEqual(registration(page(about_start=hidden))[1]['observed'], 'open')

    def test_one_closed_sentence_in_a_paragraph_without_a_full_stop(self):
        self.assertEqual(registration(page(about_start='<h3>Регистрация закрыта</h3><p>Резерв по телефону.</p>'))[1]['observed'], 'closed')

    def test_other_badges_are_not_overridden(self):
        for badge, expected in [('Sold out', 'soldout'), ('Registration has not started', 'planned')]:
            with self.subTest(badge=badge):
                self.assertEqual(registration(page(badge=badge))[1]['observed'], expected)
        both = page(about_extra='<span class="push-right">Registration is closed</span>')
        self.assertEqual(registration(both)[1]['decision'], 'review')

    def test_closed_badge_with_closed_text_is_closed(self):
        self.assertEqual(registration(page(badge='Registration is closed'))[1]['observed'], 'closed')

    def test_helper_keeps_old_behaviour_without_announcement(self):
        self.assertEqual(myrace_state({'open'}, ''), ('open', None))
        self.assertEqual(myrace_state(set(), ''), (None, None))
        self.assertEqual(myrace_state({'open', 'closed'}, 'Регистрация закрыта'), (None, None))
        self.assertEqual(myrace_state({'soldout'}, 'Регистрация закрыта'), ('soldout', None))

    def test_description_text_keeps_paragraphs(self):
        soup = BeautifulSoup('<div><p>Раз</p><p hidden>Скрыто</p><p>Два <b>три</b></p></div>', 'html.parser')
        self.assertEqual(description_text(soup.div), 'Раз\nДва\nтри')


class OtherMyRaceReaders(unittest.TestCase):
    """Чтение цен и карточка нового старта используют то же правило."""

    def test_price_reader_reads_closed_text(self):
        from pilot.commercial import parse_myrace as parse_prices
        activities = '<div class="event-details__title">Activities</div><div></div>'
        baseline = {'dates': ['2027-01-01'] * 2, 'slots': [], 'state': 'open'}
        for about, expected in [(ABOUT_START, 'closed'), ('', 'open')]:
            with self.subTest(expected=expected):
                html = page(about_start=about).replace('<div class="event-about">', activities + '<div class="event-about">')
                fields = parse_prices(html, baseline, event=EVENT, today=TODAY)
                self.assertEqual(next(f['observed'] for f in fields if f['field'] == 'registration'), expected)


class AutomationAcceptsTheChange(unittest.TestCase):
    """№140 open → closed: автоматика принимает, проверка PR по коду main подтверждает."""
    day = '2026-12-22'

    def setUp(self):
        self.baselines = load_baselines()
        self.name = next(k for k, v in self.baselines.items() if v.get('id') == 140)
        self.source = next(s for s in configured_sources(self.baselines) if s.race == self.name and 'registration' in s.checks)
        fields = parse_myrace(page(), self.baselines[self.name], event=EVENT, today=TODAY)
        self.result = dict(source=self.source.key, race=self.name, url=self.source.url, fields=fields,
                           checked_at=self.day + 'T10:00:00+03:00')

    def test_autopilot_applies_open_to_closed_without_owner(self):
        race = dict(id=140, dates=['2027-01-01'] * 2, state='open', slots=[])
        changes, _ = p.normalize(dict(day=self.day, sources=[self.result]), {self.name: race}, {})
        registration_changes = [c for c in changes if c['field'] == 'registration']
        self.assertEqual([(c['old'], c['new']) for c in registration_changes], [('open', 'closed')])
        verdict = p.classify(registration_changes, day=self.day, auto_apply='on')
        self.assertEqual(len(verdict['automatic']), 1)
        self.assertEqual(verdict['owner'], [])

    def test_pr_check_confirms_the_change_by_fresh_reading(self):
        before = {self.name: {'state': 'open'}}
        after = {self.name: {'state': 'closed'}}
        changes = changed_states(before, after)
        self.assertEqual(changes, [(self.name, 'closed')])
        self.assertEqual(validate({'sources': [self.result]}, changes, self.baselines), [])

    def test_pr_check_rejects_closed_when_page_has_no_announcement(self):
        fields = parse_myrace(page(about_start=''), self.baselines[self.name], event=EVENT, today=TODAY)
        report = {'sources': [dict(self.result, fields=fields)]}
        self.assertEqual(len(validate(report, [(self.name, 'closed')], self.baselines)), 1)


if __name__ == '__main__':
    unittest.main()
