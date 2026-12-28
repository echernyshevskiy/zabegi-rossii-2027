"""Цены по расписанию и слежение за всей зарубежной карточкой. Примеры искусственные."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pilot import abroad_card, price_steps
from pilot.abroad_additions import check_profile
from pilot.check_sources import Source, check_source
from pilot.daily_digest import prepare as prepare_digest
from pilot.proposal_validation import failures
from pilot.race_additions import confirm, definitions, parse_announcement, price_step_fields, profiles, reviewed_updates

NAME = 'Пробный марафон'
URL = 'https://example.org/race'
FEES = 'https://example.org/fees'
NOW_PRICE = 'Until 31 December 2026 US$85'
NEXT_PRICE = '1 January to 31 August 2027 US$105'
LAST_PRICE = 'From 1 September 2027 US$120'


def profile(offset='-05:00'):
    step = dict(slot_id=1, url=FEES)
    return dict(
        provider='reviewed_abroad', reviewed_on='2026-12-28', url=URL, date_fragment='5 December 2027',
        row=f'900|12-05||W-CYM|19.3|-81.4|A|C|{NAME}|Город|Клуб||Описание.|{URL}|',
        detail=dict(state='open', utcOffset=offset, currency='USD', slots=[
            dict(id=1, km=42.195, price=85, priceUntil='2026-12-31', legacyKeys=[[42.195, '']])]),
        distance_ids=[1],
        pages=[dict(url=URL, fragments=['SUNDAY, 5 December 2027', 'Registration is open', 'Time limit: 6 hours']),
               dict(url=FEES, fragments=[NOW_PRICE])],
        price_steps=[dict(step, price=105, **{'from': '2027-01-01 00:00'}, until='2027-08-31 23:59',
                          fragment=NEXT_PRICE, replaces=[NOW_PRICE]),
                     dict(step, price=120, **{'from': '2027-09-01 00:00'}, fragment=LAST_PRICE)])


def moment(value):
    return datetime.fromisoformat(value)


def html(*lines):
    return ('<p>' + '</p><p>'.join(lines) + '</p>').encode()


def baseline(p):
    return dict(id=900, slots=deepcopy(p['detail']['slots']), dates=['2027-12-05', '2027-12-05'])


class StepTests(unittest.TestCase):
    def test_profile_is_valid_and_mistakes_are_rejected(self):
        check_profile(profile())
        for change in (lambda s: s[0].update(price=106), lambda s: s[0].update(slot_id=7),
                       lambda s: s[1].update({'from': '2027-08-31 23:00'}), lambda s: s[0].update({'from': '2026-12-01 00:00'}),
                       lambda s: s[0].update(until='2027-12-31 00:00'), lambda s: s[0].update(extra=1),
                       lambda s: s[0].update(url='http://example.org/fees'), lambda s: s[0].update({'from': '2026-12-30 00:00'})):
            broken = profile()
            change(broken['price_steps'])
            with self.assertRaises(ValueError):
                check_profile(broken)

    def test_real_profiles_pass_the_daily_check_after_every_step_starts(self):
        for rid, p in profiles().items():
            for step in price_steps.steps(p):
                now = moment(step['from'].replace(' ', 'T') + ':00+00:00') + timedelta(days=1)
                page = html(*(f for page in p['pages'] for f in page['fragments']), *price_steps.variants(step))
                with self.subTest(race=rid, start=step['from']):
                    parse_announcement(page, dict(dates=['2027-01-01'] * 2), profile=p, now=now)

    def test_boundary_follows_the_clock_of_the_start(self):
        for offset, before, after in [('-05:00', '2027-01-01T04:59:00+00:00', '2027-01-01T05:00:00+00:00'),
                                      ('+05:00', '2026-12-31T18:59:00+00:00', '2026-12-31T19:00:00+00:00')]:
            self.assertEqual(price_steps.active(profile(offset), moment(before)), {})
            self.assertEqual(price_steps.active(profile(offset), moment(after))[1]['price'], 105)

    def test_boundary_by_hours_and_last_step(self):
        p = profile('+00:00')
        p['price_steps'][0]['until'] = '2027-08-31 17:00'
        self.assertEqual(price_steps.active(p, moment('2027-08-31T17:00:59+00:00'))[1]['price'], 105)
        self.assertEqual(price_steps.active(p, moment('2027-08-31T17:01:00+00:00')), {})
        last = price_steps.active(p, moment('2027-12-05T10:00:00+00:00'))[1]
        self.assertEqual(price_steps.slot_values(last), dict(price=120))  # без срока — без priceUntil

    def test_price_is_proposed_only_with_the_fragment_on_the_page(self):
        p, now = profile(), moment('2027-01-02T00:00:00+00:00')
        read = lambda data, at=now, url=FEES: price_step_fields(data, baseline(p), profile=p, url=url, now=at)
        [field] = read(html(NEXT_PRICE))
        self.assertEqual((field['observed'], field['slot_id'], field['price_until']), (105, 1, '2027-08-31'))
        self.assertEqual(read(html('1 January to 31 August 2027 US$115')), [])
        self.assertEqual(read(html(NEXT_PRICE), moment('2026-12-31T00:00:00+00:00')), [])
        self.assertEqual(read(html(NEXT_PRICE), url=URL), [])

    def test_any_listed_variant_of_the_fragment_counts(self):
        p = profile()
        p['price_steps'][0]['fragment'] = [NEXT_PRICE, 'Marathon US$105']
        [field] = price_step_fields(html('Marathon US$105'), baseline(p), profile=p, url=FEES,
                                    now=moment('2027-01-02T00:00:00+00:00'))
        self.assertEqual(field['observed'], 105)

    def test_redirect_is_refused_for_an_abroad_profile(self):
        class Moved:
            def __enter__(self):return self
            def __exit__(self, *args):return False
            def geturl(self):return 'https://example.org/new'
            def read(self, limit):return html('SUNDAY, 5 December 2027', 'Registration is open', 'Time limit: 6 hours', NOW_PRICE)
        with patch('pilot.abroad_additions.urlopen', return_value=Moved()):
            with self.assertRaisesRegex(ValueError, 'перенаправляет на https://example.org/new'):
                confirm(dict(race_id=900, profile=profile()))
            domestic = dict(profile(), provider='reviewed_pages', row=profile()['row'].replace('|W-CYM|', '|MOW|'))
            del domestic['price_steps']
            confirm(dict(race_id=900, profile=domestic))

    def test_future_prices_stay_in_the_profile(self):
        root = Path(__file__).resolve().parents[2]
        build = (root / 'work/build_report.py').read_text(encoding='utf-8') + (root / 'work/web_assets.py').read_text(encoding='utf-8')
        self.assertNotIn('race_additions', build)
        self.assertNotIn('price_steps', (root / 'work/race_details.json').read_text(encoding='utf-8-sig'))


class PullRequestTests(unittest.TestCase):
    def files(self, p, **changes):
        detail = deepcopy(p['detail'])
        detail['slots'][0].update(changes)
        return {'work/races.txt': p['row'] + '\n',
                'work/race_details.json': json.dumps({NAME: detail}, ensure_ascii=False),
                'work/distance_ids.json': json.dumps(dict(races={'900': [1]}))}

    def updates(self, head, known=None, now='2027-01-02T00:00:00+00:00'):
        p = profile()
        data = {'base': self.files(p), 'head': head}
        card = {900: dict(id=900, name=NAME)}
        with patch('pilot.race_additions.read', side_effect=lambda ref, path: data[ref][path]), \
                patch('pilot.race_additions.profiles', return_value={'900': p} if known is None else known):
            return reviewed_updates('base', 'head', card, card, now=moment(now))

    def step(self, **extra):
        return self.files(profile(), price=105, priceUntil='2027-08-31', priceSource=FEES, **extra)

    def test_active_step_passes_and_needs_the_live_page(self):
        [update] = self.updates(self.step())
        self.assertEqual(update['field'], 'price_step')
        pages = {URL: html('5 December 2027'), FEES: html(NEXT_PRICE)}
        self.assertEqual(len(confirm(update, lambda url: pages[url])['pages']), 2)
        pages[FEES] = html(NOW_PRICE)
        with self.assertRaises(ValueError):
            confirm(update, lambda url: pages[url])

    def test_anything_else_stays_red(self):
        for head, extra in [(self.step(), dict(now='2026-12-31T00:00:00+00:00')),
                            (self.step(), dict(now='2027-09-02T00:00:00+00:00')),
                            (self.files(profile(), price=110, priceUntil='2027-08-31', priceSource=FEES), {}),
                            (self.files(profile(), price=105), {}),
                            (self.step(limit=300), {})]:
            with self.assertRaisesRegex(ValueError, 'не совпадает со сверенным профилем'):
                self.updates(head, **extra)
        with self.assertRaisesRegex(ValueError, 'только по сверенному профилю'):
            self.updates(self.step(), known={})

    def test_derived_notes_are_left_out_of_the_automatic_package(self):
        with patch('pilot.race_additions.profiles', return_value={'900': profile()}):
            self.assertTrue(failures({}, dict(field='source_notes', race=NAME, race_id=900), {}))
            self.assertEqual(failures({}, dict(field='source_notes', race='Другой', race_id=901), {}), [])


class CardTests(unittest.TestCase):
    names = {NAME: dict(id=900)}

    def scan(self, state, pages, trigger='scheduled', day='2027-01-02', p=None):
        """Один прогон: pages[url] — байты страницы или None, если она не прочиталась."""
        p = p or profile()
        sources = []
        for index, (url, data) in enumerate(pages.items(), 1):
            row = dict(source=f'card-900-{index}', race=NAME, url=url, checked_at=day + 'T06:00:00+00:00')
            check = abroad_card.checker(p, url, moment(row['checked_at']))
            sources.append(dict(row, error='HTTP Error 500') if data is None else dict(row, card=check(data)))
        report = dict(input='live', trigger=trigger, sources=sources)
        with patch('pilot.price_steps.local_stamp', return_value=day + ' 01:00'):
            return abroad_card.update(report, self.names, {'900': p}, state)

    full = {URL: html('SUNDAY, 5 December 2027', 'Registration is open', 'Time limit: 6 hours'), FEES: html(NEXT_PRICE, LAST_PRICE)}
    lost = {URL: html('SUNDAY, 5 December 2027', 'Registration is open')}

    def test_one_lost_phrase_needs_two_scheduled_runs_and_closes_itself(self):
        first = self.scan({}, self.lost)
        self.assertEqual(abroad_card.findings(first), {})
        self.assertEqual(abroad_card.findings(self.scan(first, self.lost, trigger='manual')), {})
        second = self.scan(first, self.lost, day='2027-01-03')
        finding = abroad_card.findings(second)['900']
        self.assertEqual(finding['pages'][0]['kinds'], ['лимит времени'])
        self.assertEqual(finding['since'], '2027-01-03')
        third = self.scan(second, self.lost, day='2027-01-04')
        self.assertEqual(abroad_card.findings(third)['900'], finding)
        self.assertEqual(self.scan(third, self.full), {})

    def test_one_off_foreign_page_raises_nothing(self):
        first = self.scan({}, {URL: html('Please wait')})
        self.assertTrue(first['900']['pages'][URL]['foreign'])
        self.assertEqual(abroad_card.findings(first), {})
        self.assertEqual(self.scan(first, self.full), {})
        self.assertIn('открывается другая', abroad_card.render(
            abroad_card.findings(self.scan(first, {URL: html('Please wait')})))[-2])

    def test_unavailable_page_is_left_to_the_outage_signal(self):
        first = self.scan({}, self.lost)
        self.assertEqual(self.scan(first, {URL: None}), {})
        confirmed = self.scan(first, self.lost)
        self.assertEqual(self.scan(confirmed, {URL: None}), confirmed)

    def test_old_price_leaves_the_page_without_alarm_and_unconfirmed_step_is_found(self):
        pages = {FEES: html('Fees', LAST_PRICE)}
        state = self.scan(self.scan({}, pages), pages)
        [page] = abroad_card.findings(state)['900']['pages']
        self.assertEqual((page['fragments'], page['kinds']), ([NEXT_PRICE], ['цена по расписанию']))
        self.assertEqual(self.scan({}, {FEES: self.full[FEES]}), {})

    def test_updated_profile_closes_the_finding(self):
        state = self.scan(self.scan({}, self.lost), self.lost)
        updated = profile()
        updated['pages'][0]['fragments'].remove('Time limit: 6 hours')
        self.assertEqual(self.scan(state, {}, p=updated), {})

    def test_page_is_read_again_before_the_loss_counts(self):
        p = profile()
        source = Source('card-900-2', NAME, URL, 'text/html', lambda data, base: [], (),
                        card=abroad_card.checker(p, URL, moment('2027-01-02T00:00:00+00:00')))
        answers = [html('Please wait'), self.full[URL]]
        with patch('pilot.check_sources.fetch', side_effect=lambda *a: answers.pop(0)), \
                patch('pilot.check_sources.time.sleep'):
            result = check_source(source, baseline(p), None)
        self.assertEqual(result['card'], dict(missing=[], foreign=False))

    def test_sources_cover_every_page_of_the_profile(self):
        with patch('pilot.race_additions.profiles', return_value={'900': profile()}):
            sources = definitions(self.names, now=moment('2027-01-02T00:00:00+00:00'))
        self.assertEqual([(s.key, s.url, bool(s.card)) for s in sources],
                         [('announcement-900', URL, True), ('card-900-2', FEES, True)])

    def test_digest_shows_a_finding_once(self):
        queue = dict(entries={}, abroad_card_alerts=self.scan(self.scan({}, self.lost), self.lost))
        state, first = prepare_digest(queue, None, '2027-01-03')
        self.assertIn(NAME, first['body'])
        state, second = prepare_digest(queue, state, '2027-01-04')
        self.assertEqual(second['body'], '')


if __name__ == '__main__':
    unittest.main()
