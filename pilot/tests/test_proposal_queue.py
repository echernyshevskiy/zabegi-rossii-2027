"""Заявки участников: знакомые площадки — в автодобавление, остальные — «ждёт разбора» (16.12.2026)."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from pilot import new_races as n
from pilot import proposal_queue as q
from pilot.autopilot_data import patch as apply
from pilot.tests.test_new_races import NOW, RACES, raw
from work.proposal_publications import build_feed

RR = 'https://reg.russiarunning.com/event/Test2027'


def proposal(issue=324, source=RR, created='2026-12-16T07:43:07Z', name='Снежный полумарафон', place='Москва'):
    return dict(issue=issue, created_at=created, request_id='01a27dcc-4d31-731f-8d29-2fea360d240a',
                proposal_digest='a' * 64, name=name, place=place, date='20 января 2027', source=source)


class Rows(unittest.TestCase):
    def test_only_known_platforms_become_candidates(self):
        rows = n.proposal_rows([proposal(), proposal(issue=325, source='https://petra-desert-marathon.com/')])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['start'], '2027-01-20')
        self.assertEqual(rows[0]['proposal']['issue'], 324)
        self.assertEqual(rows[0]['discovery_members'][0]['url'], RR)

    def test_pending_marks_stale_and_kind(self):
        now = datetime(2026, 12, 24, tzinfo=timezone.utc)
        rows = q.pending([proposal(), proposal(issue=325, source='https://petra-desert-marathon.com/',
                                               created='2026-12-20T00:00:00Z')], now)
        self.assertEqual([(r['automatic'], r['stale'], r['days']) for r in rows], [(True, True, 7), (False, False, 4)])
        text = '\n'.join(q.render(rows, 'owner/repo'))
        self.assertIn('⚠ [#324]', text)
        self.assertIn('ждёт ручного разбора, дней: 4', text)


class Addition(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('pilot.race_additions.profiles', return_value={}))

    def test_platform_proposal_is_added_and_linked_to_issue(self):
        state, changes = n.update(dict(entries={}), {}, RACES, {}, fetch=lambda _: raw(), now=NOW, proposals=[proposal()])
        self.assertEqual(len(changes), 1)
        meta = changes[0]['new']['detail']['newRaceSource']
        self.assertEqual(meta['route']['proposal'], dict(issue=324, request_id=proposal()['request_id'],
                                                         proposal_digest='a' * 64))
        # Карточка воспроизводится при повторной проверке — связь с заявкой этому не мешает.
        n.verify_card(changes[0]['new'], changes[0]['race_id'], changes[0]['source_card'])
        self.assertEqual(state['entries']['proposal:' + proposal()['request_id']]['disposition'], 'automatic')

    def test_wrong_city_goes_to_manual_review(self):
        state, changes = n.update(dict(entries={}), {}, RACES, {}, fetch=lambda _: raw(), now=NOW,
                                  proposals=[proposal(place='Казань')])
        self.assertFalse(changes)
        self.assertEqual(state['entries']['proposal:' + proposal()['request_id']]['disposition'], 'weekly')

    def test_proposal_for_existing_race_is_not_added_and_digest_says_so(self):
        _, first = n.update(dict(entries={}), {}, RACES, {}, fetch=lambda _: raw(), now=NOW, proposals=[proposal()])
        out = apply(first, {}, RACES, dict(version=1, races={'1': []}))
        details = json.loads(out['work/race_details.json'])
        # Та же ссылка в новой заявке — старт уже в календаре.
        again = proposal(issue=400)
        again['request_id'] = '11111111-2222-3333-4444-555555555555'
        state, changes = n.update(dict(entries={}), {}, out['work/races.txt'], details,
                                  fetch=lambda _: raw(), now=NOW, proposals=[again])
        self.assertFalse(changes)
        rows = q.pending([again], NOW, state)
        self.assertEqual(rows[0]['disposition'], 'closed')
        self.assertIn('уже есть в календаре: №2 — заявку можно закрыть', '\n'.join(q.render(rows, 'owner/repo')))

    def test_closed_proposal_leaves_weekly_list(self):
        state, _ = n.update(dict(entries={}), {}, RACES, {}, fetch=lambda _: raw(), now=NOW,
                            proposals=[proposal(place='Казань')])
        after, _ = n.update(dict(entries={}), state, RACES, {}, fetch=lambda _: raw(), now=NOW, proposals=[])
        self.assertEqual(after['entries'], {})

    def test_publication_receipt_uses_squash_pr_number(self):
        _, changes = n.update(dict(entries={}), {}, RACES, {}, fetch=lambda _: raw(), now=NOW, proposals=[proposal()])
        with tempfile.TemporaryDirectory() as root:
            def git(*args):
                subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
            (Path(root) / 'work').mkdir()
            write = lambda name, text: (Path(root) / 'work' / name).write_text(text, encoding='utf-8')
            write('races.txt', RACES)
            write('race_details.json', '{}\n')
            write('distance_ids.json', json.dumps(dict(version=1, races={'1': []})))
            git('init', '-q')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', 'add', '.')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base')
            for name, text in apply(changes, {}, RACES, dict(version=1, races={'1': []})).items():
                write(Path(name).name, text)
            git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qam', 'Автообновление календаря (#310)')
            feed = build_feed(root)['publications']
        self.assertEqual(len(feed), 1)
        self.assertEqual((feed[0]['issue'], feed[0]['pr'], feed[0]['race_id']), (324, 310, changes[0]['race_id']))


class Inbox(unittest.TestCase):
    def test_comment_names_next_step(self):
        from pilot.proposal_inbox import comment_body
        base = dict(checked_at='2026-12-16T07:43:20+00:00', matches=[], source=dict(status='reachable', reason='ок'))
        self.assertIn('добавится автоматически', comment_body(dict(base, automatic=True)))
        self.assertIn('ручной разбор', comment_body(dict(base, automatic=False)))


if __name__ == '__main__':
    unittest.main()
