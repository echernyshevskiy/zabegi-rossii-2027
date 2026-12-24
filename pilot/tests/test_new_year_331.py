"""№331 «Новогодний забег»: положение без букв в тексте, дистанция 2,027 км и ходьба (24.12.2026)."""
from copy import deepcopy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from pilot import course_additions, document_monitor
from pilot.check_sources import COURSE_REVIEWS, SOURCE_REGISTRY
from pilot.course_matching import apply_reviews, catalogue_gaps

NAME, DAY = 'Новогодний забег', '2027-01-01'
CARD = 'https://reg.russiarunning.com/api/events/detailedEvent?Language=ru&EventCode=NewYear2027'
RAW = b'%PDF reviewed edition of 24.11.2026'


def race():
    slot = dict(id=1, km=10, name='10 км', date=DAY, legacyKeys=[[10, '10 км']],
                sourceBinding=dict(source='new-race-331', url=CARD, code='10km'))
    return dict(id=331, name=NAME, dates=[DAY, DAY], slots=[slot])


def row(code, name, km, catalog_id=None):
    return dict(code=code, name=name, km=km, raw_km=km, date=DAY, relay=False, audience='unknown',
                catalog_id=catalog_id, mapping_changed=False, variants=[dict(code=code, name=name)])


class NewYearTests(TestCase):
    def inspect(self, text, raw=RAW, include_text=False):
        rule = next(r for r in SOURCE_REGISTRY['document_visual_reviews']
                    if r['url'] == SOURCE_REGISTRY['regulations']['331']['url'])
        rules = [dict(rule, sha256=sha256(RAW).hexdigest())]
        read = lambda data, mime, include_pages=False: (text, dict(format='pdf', pages=6, extracted_pages=6))
        with patch.dict(SOURCE_REGISTRY, document_visual_reviews=rules), patch.object(document_monitor, 'extract', read):
            return document_monitor.inspect(rule['url'], (), ['новогоднийзабег'],
                                            lambda url, hosts: (raw, 'application/pdf'), include_text=include_text)

    def test_reviewed_file_with_broken_font_is_read(self):
        info = self.inspect('27 • 10 - 10 • 2 ; 11:00 2 2 ; 11:30 10 13:30 . 01.01.2027 ' * 3, include_text=True)
        self.assertEqual((info['validation'], info['season']), ('valid', 2027))
        self.assertNotIn('_text', info)

    def test_other_edition_and_readable_text_keep_the_old_verdict(self):
        broken = '27 • 10 - 10 • 2 ; 11:00 2 2 ; 11:30 10 13:30 . 01.01.2027 ' * 3
        self.assertEqual(self.inspect(broken, raw=b'other')['validation'], 'regulation_unconfirmed')
        readable = 'Программа праздничного дня в городском парке без заголовка документа. ' * 3
        self.assertEqual(self.inspect(readable)['validation'], 'regulation_unconfirmed')

    def test_two_km_is_the_next_reviewed_course(self):
        proposals = list(course_additions.reviewed_sequence(race(), '2026-12-24'))
        self.assertEqual([(s['id'], s['km'], s['time'], old) for s, _, _, old in proposals], [(2, 2, '11:00', None)])

    def test_walking_stays_out_and_leaves_no_question(self):
        records = apply_reviews([row('10km', '10 км', 10, 1), row('2km-', '2,027 км', 2, 2),
                                 row('skandy-', '2,027 - Северная ходьба', 2)], COURSE_REVIEWS['331'])
        catalogue = race()
        catalogue['slots'].append(deepcopy(SOURCE_REGISTRY['regulations']['331']['additions'][0]['slot']))
        self.assertEqual(catalogue_gaps(records, catalogue, 'running_courses', [1, 2]), {})
        changed = apply_reviews([row('skandy-', 'Забег 2 км', 2)], COURSE_REVIEWS['331'])
        self.assertTrue(changed[0]['mapping_changed'])

    def test_platform_hours_are_service_values(self):
        self.assertEqual(SOURCE_REGISTRY['service_times']['331']['values'],
                         [f'{DAY} {clock}' for clock in ('01:00', '02:00', '09:00')])
