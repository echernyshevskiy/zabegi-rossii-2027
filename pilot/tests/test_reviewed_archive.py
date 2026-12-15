from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from pilot.check_sources import SOURCE_REGISTRY, load_baselines
from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
from pilot.document_monitor import inspect, inspect_content, compact
from pilot.document_schedule import extract_schedule, profiles
from pilot.review_queue import fingerprint, update_queue
from pilot.catalog_patch import apply_field
from pilot.tests.course_baseline import before_measurement_proposals


TEXT=(Path(__file__).parent/'fixtures/norilsk-regulation-2027.txt').read_text(encoding='utf-8')
URL='https://disk.360.yandex.ru/d/CRSSNGkrMIqn2w'


def archive(files, year=2026):
    stream=BytesIO()
    with ZipFile(stream,'w') as output:
        for name,body in files.items():
            output.writestr(ZipInfo(name,date_time=(year,1,1,0,0,0)),body)
    return stream.getvalue()


def selection(files):
    return dict(url=URL,member='rules.txt',member_sha256=sha256(files['rules.txt']).hexdigest(),
                manifest_sha256=fingerprint(sorted((name,sha256(body).hexdigest()) for name,body in files.items())))


class ReviewedArchiveTests(TestCase):
    def setUp(self):
        self.files={'rules.txt':TEXT.encode(),'programme.txt':TEXT.encode()+b' Programme.'}
        self.rule=selection(self.files)
        self.aliases=[compact('Норильск. Горный старт')]

    def read(self,files=None,rule=None,url=URL,year=2026,aliases=None):
        data=archive(files if files is not None else self.files,year)
        with patch.dict(SOURCE_REGISTRY,document_archives=[rule or self.rule]):
            return inspect(url,set(),aliases or self.aliases,lambda *a:(data,'application/zip'),include_text=True)

    def test_exact_selection_resolves_multiple_valid_documents_and_keeps_text(self):
        self.assertEqual(inspect_content(archive(self.files),'application/zip',self.aliases)['validation'],'archive_unconfirmed')
        value=self.read()
        self.assertEqual(value['validation'],'valid')
        self.assertEqual(value['member'],'rules.txt')
        self.assertEqual(value['_text'],TEXT)
        self.assertEqual(value['member_sha256'],self.rule['member_sha256'])

    def test_yandex_zip_metadata_does_not_change_document_edition(self):
        first=self.read();repacked=self.read(year=2027)
        self.assertNotEqual(first['sha256'],repacked['sha256'])
        self.assertEqual(first['edition'],repacked['edition'])

    def test_changed_selected_or_other_document_missing_or_added_member_reopens_review(self):
        for files in [dict(self.files,**{'rules.txt':self.files['rules.txt']+b' Changed.'}),
                      dict(self.files,**{'programme.txt':b'Changed.'}),
                      {'programme.txt':self.files['programme.txt']},
                      dict(self.files,**{'new.txt':b'New rules'})]:
            with self.subTest(files=list(files)):
                self.assertEqual(self.read(files)['validation'],'archive_unconfirmed')
        rule=dict(self.rule,member_sha256='0'*64)
        self.assertEqual(self.read(rule=rule)['validation'],'archive_unconfirmed')

    def test_other_url_identity_season_and_archive_limits_cannot_use_selection(self):
        self.assertEqual(self.read(url=URL+'other')['validation'],'archive_unconfirmed')
        self.assertEqual(self.read(aliases=[compact('Another race')])['validation'],'archive_unconfirmed')
        old={name:body.replace(b'2027',b'2026') for name,body in self.files.items()}
        self.assertEqual(self.read(old,selection(old))['validation'],'archive_unconfirmed')
        too_many={**self.files,**{f'{i}.txt':b'Extra' for i in range(7)}}
        self.assertEqual(self.read(too_many,selection(too_many))['validation'],'archive_unconfirmed')

    def test_duplicate_selected_path_is_not_accepted(self):
        import warnings
        stream=BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',UserWarning)
            with ZipFile(stream,'w') as output:
                for _ in range(2):output.writestr('rules.txt',TEXT)
        value=inspect_content(stream.getvalue(),'application/zip',self.aliases,archive_selection=self.rule)
        self.assertEqual(value['validation'],'archive_unconfirmed')

    def test_archive_preserves_pdf_page_offsets_for_evidence(self):
        files={'rules.pdf':b'%PDF-test'}
        rule=dict(self.rule,member='rules.pdf',member_sha256=sha256(files['rules.pdf']).hexdigest(),
                  manifest_sha256=fingerprint([('rules.pdf',sha256(files['rules.pdf']).hexdigest())]))
        with patch('pilot.document_monitor.extract',return_value=(TEXT,dict(format='pdf',_page_starts=[0,100]))):
            value=self.read(files,rule)
        self.assertEqual(value['_page_starts'],[0,100])

    def test_norilsk_limit_is_an_owner_proposal_and_changes_only_stable_id_three(self):
        baselines=before_measurement_proposals(load_baselines())
        race=next(dict(r,name=n) for n,r in baselines.items() if r['id']==51)
        profile=profiles()['51']
        parsed=extract_schedule(TEXT,race,profile)
        self.assertEqual(parsed['issues'],[])
        field=next(f for f in parsed['fields'] if f['field']=='time_limit_min')
        self.assertEqual((field['baseline'],field['observed'],field['slot_id']),(480,540,3))
        report=dict(day='2026-12-09',sources=[],document_schedules=[dict(source='regulation-schedule-51',
                    race=race['name'],url=URL,checked_at='2026-12-09T10:00:00Z',fields=parsed['fields'])])
        queue,_=update_queue(report,baselines,{}, {})
        item=next(v for v in queue['entries'].values() if v['field']=='time_limit_min')
        self.assertEqual(item['status'],'pending')
        detail=dict(slots=deepcopy(race['slots']))
        expected=deepcopy(detail);expected['slots'][2]['limit']=540
        self.assertTrue(apply_field(item,[],detail,race))
        self.assertEqual(detail,expected)
        changed=extract_schedule(TEXT.replace('КВ - 9 часов','КВ - 10 часов'),race,profile)
        self.assertEqual(next(f['observed'] for f in changed['fields'] if f['field']=='time_limit_min'),600)
        missing=extract_schedule(TEXT.replace('КВ - 9 часов','КВ - 150 участников'),race,profile)
        self.assertFalse(any(f['field']=='time_limit_min' for f in missing['fields']))
        renamed=deepcopy(race);renamed['slots'][2]['name']='Other course'
        self.assertFalse(any(f['field']=='time_limit_min' for f in extract_schedule(TEXT,renamed,profile)['fields']))
