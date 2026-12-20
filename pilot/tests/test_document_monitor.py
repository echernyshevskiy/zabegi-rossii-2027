from copy import deepcopy
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import gzip
from pathlib import Path
from urllib.error import HTTPError

from pilot.check_sources import Source,make_field
from pilot.document_links import clean_url,page_links,rr_link,parse_document_page
from pilot.document_monitor import update,validate,compact,extract,document_key,allowed_url,inspect_content,cityrun_identity
from pilot.review_queue import classify_field,fingerprint,field_observations,update_queue
from pilot.scope_policy import legacy_scope


VALID='Snow Valley 2027. Дата проведения мероприятия: 1 мая 2027 года. '+('Правила соревнования. '*20)


class DocumentControls(TestCase):
    def test_cityrun_requires_the_same_district_and_date_in_the_document(self):
        from urllib.parse import quote
        filename=quote('Положение_155 марафон в районе Крылатское_6 мая 2026 года_6 забег.doc')
        url=f'https://reg.russiarunning.com/file/12345678-1234-1234-1234-123456789abc/{filename}/download'
        race=dict(name='125 районов-марафонов — Крылатское',dates=['2027-05-06']*2)
        text=('Положение о проведении легкоатлетического мероприятия «125 районов-марафонов Москвы» '
              'в районе Крылатское, 6 мая 2027 года _ 6 забег\n'
              'Организатор пробега\nБеговой проект «CITY RUN».\n'
              'Дата, время и место проведения\nПробег проводится 6 мая 2027 года, на гребном канале.')
        self.assertEqual(cityrun_identity(text,url,race)['validation'],'valid')
        self.assertEqual(cityrun_identity(text,url,dict(race,name='Крылатское марафон'))['validation'],'valid')
        wrong_day=text.replace('проводится 6 мая','проводится 7 мая')
        wrong_season=text.replace('проводится 6 мая 2027','проводится 6 мая 2026')
        for conflicting in (wrong_day,wrong_season):
            self.assertEqual(cityrun_identity(conflicting,url,race)['validation'],'event_date_conflict')
        self.assertEqual(cityrun_identity(text.replace('в районе Крылатское','в районе Аэропорт'),url,race),{})
        self.assertEqual(cityrun_identity(text.replace('CITY RUN','Другая серия'),url,race),{})
        self.assertEqual(cityrun_identity(text.split('Дата, время')[0],url,race),{})
        self.assertEqual(cityrun_identity(text,url.replace('reg.russiarunning.com','example.org'),race),{})

    def test_real_regulation_text_corpus(self):
        from pilot.check_sources import load_baselines
        from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
        from pilot.document_monitor import aliases_for
        baselines=load_baselines()
        byid={r['id']:dict(r,name=name) for name,r in baselines.items()}
        path=Path(__file__).parent/'fixtures/regulation-texts.json.gz'
        cases=json.loads(gzip.decompress(path.read_bytes()))
        self.assertEqual(len(cases),16)
        for case in cases:
            with self.subTest(race_id=case['race_id'],url=case['url']):
                self.assertRegex(case['sha256'],r'^[a-f0-9]{64}$')
                result=validate(case['text'],aliases_for(byid[case['race_id']],baselines))
                self.assertEqual(result['validation'],case['expected'])

    def test_empty_html_is_not_misreported_as_a_pdf_scan(self):
        value=inspect_content(b'<html><title>Rules</title><script>load()</script></html>',
                              'text/html',[compact('Snow Valley')])
        self.assertEqual(value['validation'],'unreadable_html')

    def test_verified_foreign_event_paths_do_not_hide_new_document_hosts(self):
        html='<a href="/aut/rules/">Регламент</a><a href="/bkt/rules/">Регламент</a>' \
             '<a href="/waut/rules/">Регламент</a><a href="https://new.example/rules.pdf">Положение</a>'
        links=page_links(html,'https://altai-trail.ru/aut/',excluded_prefixes=[
            'https://altai-trail.ru/bkt/','https://altai-trail.ru/waut/'])
        self.assertEqual([r['url'] for r in links],[
            'https://altai-trail.ru/aut/rules/','https://new.example/rules.pdf'])
        self.assertEqual(page_links('<a href="/members">Положение о членстве</a>',
                                    'https://example.org/event'),[])
        text='Положение о членстве в организации. '+('Общие правила. '*20)
        self.assertEqual(validate(text,[compact('Snow Valley')])['validation'],'out_of_scope')

    def setUp(self):
        self.url='https://example.org/rules.pdf'
        self.base={'Snow Valley':dict(id=900,name='Snow Valley',links=['https://example.org/event'],
                       regulation_url=self.url,slots=[],dates=['2027-05-01']*2)}
        self.sources=[Source('official-900','Snow Valley','https://example.org/event','text/html',None,('date_range',)),
                      Source('regulation-900','Snow Valley',self.url,'application/pdf',None,('regulation_revision',))]
        self.responses={self.url:VALID.encode()};self.calls=[]

    def loader(self,url,hosts):
        self.calls.append(url);data=self.responses[url]
        if isinstance(data,Exception):raise data
        return data,'text/plain'

    def report(self,links=None,stamp='2026-12-07T09:00:00Z',trigger='morning'):
        rows=[]
        for source in self.sources:
            fields=([make_field('regulation_links',[dict(url=u,label='Положение') for u in (links if links is not None else [self.url])],None,'links')]
                    if source.key.startswith('official') else [make_field('slot_start','2027-05-01 09:00','2027-05-01 09:00','old facts')])
            rows.append(dict(source=source.key,race=source.race,url=source.url,fields=fields,checked_at=stamp))
        return dict(sources=rows,day='2026-12-07',snapshot='test',status='complete',trigger=trigger)

    def run_monitor(self,report,old=None,decisions=None):
        with patch('pilot.document_monitor.configured_sources',return_value=self.sources),patch('pilot.document_monitor.reviewed_regulations',return_value={}):
            return update(report,self.base,old or {},decisions or {},loader=self.loader)

    def test_only_explicit_event_regulations_are_discovered_and_deduplicated(self):
        html='<a href="/rules.pdf">Положение 2027</a><a href="/rules.pdf#page=3">Положение</a>' \
             '<a href="/insurance.pdf">Положение о страховании</a><a href="http://bad.test/x">Положение</a>' \
             '<footer><a href="/other.pdf">Положение о персональных данных</a></footer><a href="/schedule.pdf">Расписание</a>'
        self.assertEqual(page_links(html,'https://example.org/event'),[dict(url=self.url,label='Положение')])
        self.assertEqual(page_links('<footer><a href="/rules.pdf">Положение</a></footer>','https://example.org/event')[0]['url'],self.url)
        self.assertEqual(rr_link(dict(termsFileCode='bad',termsFilePath='rules.pdf')),[])
        with self.assertRaises(ValueError):clean_url('https://user:pass@example.org/rules')
        with self.assertRaises(ValueError):allowed_url('https://127.0.0.1/private',{'example.org'})
        with self.assertRaises(ValueError):allowed_url('https://new-host.test/rules',{'example.org'})

    def test_file_identity_ignores_rr_filename_and_google_download_aliases(self):
        code='12345678-1234-1234-1234-123456789abc'
        self.assertEqual(document_key(f'https://reg.russiarunning.com/file/{code}/old.pdf/download'),
                         document_key(f'https://reg.russiarunning.com/file/{code}/new.docx/download'))
        self.assertEqual(document_key('https://drive.google.com/file/d/test-id/preview'),
                         document_key('https://drive.usercontent.google.com/download?id=test-id&export=download'))

    def test_rr_root_alias_is_scoped_and_same_uuid_does_not_allow_other_hosts(self):
        code='12345678-1234-1234-1234-123456789abc'
        root=f'https://russiarunning.com/file/{code}/rules.pdf/download'
        registration=root.replace('russiarunning.com','reg.russiarunning.com')
        self.assertEqual(document_key(root),document_key(registration))
        self.assertEqual(allowed_url(root,{'reg.russiarunning.com'}),root)
        for url,hosts in [(root,{'example.org'}),
                          (root.replace('russiarunning.com','russiarunning.com.evil.test'),{'reg.russiarunning.com'}),
                          (root.replace('russiarunning.com','other.run-rus.com'),{'reg.russiarunning.com'})]:
            with self.assertRaises(ValueError):allowed_url(url,hosts)

    def test_golden_ring_current_platform_copy_only_resolves_an_identical_fresh_mirror(self):
        from pilot.check_sources import SOURCE_REGISTRY
        from pilot.document_monitor import inspect
        old='https://disk.yandex.ru/i/y14Q8NM7BaBmbA'
        current='https://reg.russiarunning.com/file/b01ec646-0ff6-4962-b1cf-9e13e0ea8115/rules.pdf/download'
        self.base['Snow Valley']['regulation_url']=old
        self.responses={old:VALID.encode(),current:VALID.encode()}
        source=Source('russiarunning-commerce-900','Snow Valley','https://reg.russiarunning.com/event/example',
                      'application/json',None,('date_range',))
        link=make_field('regulation_links',[dict(url=current,label='Положение')],None,'links')
        def scan(prior=None,day=7):
            report=self.report(stamp=f'2026-12-{day:02d}T09:00:00Z')
            report['sources']=[dict(source=source.key,race=source.race,url=source.url,
                                    checked_at=report['sources'][0]['checked_at'],fields=[link])]
            return self.run_monitor(report,prior)
        self.sources=[source]
        def pdf(*args,**kwargs):
            return dict(inspect(*args,**kwargs),format='pdf')
        with patch('pilot.document_monitor.inspect',side_effect=pdf):
            before=scan()
            self.assertIn('links_changed',before['races']['900']['changes'])
            with patch.dict(SOURCE_REGISTRY,russiarunning_document_mirrors=[900]):
                matched=scan(before,8)
                self.assertNotIn('links_changed',matched['races']['900']['changes'])
                self.assertEqual(len(matched['races']['900']['latest']),2)
                self.responses[current]=VALID.encode()+b' Revised'
                self.assertIn('links_changed',scan(matched,9)['races']['900']['changes'])

    def test_known_rr_alias_retires_only_duplicate_old_link_after_fresh_same_bytes(self):
        root='https://russiarunning.com/file/12345678-1234-1234-1234-123456789abc/rules.pdf/download'
        reg=root.replace('russiarunning.com','reg.russiarunning.com')
        self.url=reg;self.base['Snow Valley']['regulation_url']=reg
        self.sources=self.sources[:1];self.responses={reg:VALID.encode(),root:VALID.encode()}
        initial=self.run_monitor(self.report([reg]))
        before=deepcopy(initial);entry=before['races']['900']
        # State written before the root host was recognized used its whole URL
        # as an identity, separate from the known platform UUID.
        entry['origins']['official-900']={root:root}
        entry['changes']={'new_links':[dict(url=root,validation='error')],
                          'needs_review':[dict(url=root,validation='error')]}
        entry['question']=True
        self.calls=[]
        current=self.run_monitor(self.report([reg,root],stamp='2026-12-08T09:00:00Z'),before)
        self.assertEqual(self.calls,[root])
        self.assertEqual(current['races']['900']['changes'],{})
        self.assertFalse(current['races']['900']['question'])
        self.responses[root]=VALID.encode()+b' revised text'
        revised=self.run_monitor(self.report([root],stamp='2026-12-09T09:00:00Z'),before)
        self.assertTrue(revised['races']['900']['question'])
        self.assertTrue(revised['races']['900']['changes']['editions'])
        self.responses[root]=VALID.replace('2027','2026').encode()
        wrong=self.run_monitor(self.report([root],stamp='2026-12-09T09:00:00Z'),before)
        self.assertTrue(wrong['races']['900']['question'])
        self.assertTrue(wrong['races']['900']['changes']['needs_review'])
        self.responses[root]=TimeoutError('unavailable')
        unavailable=self.run_monitor(self.report([root],stamp='2026-12-09T09:00:00Z'),before)
        self.assertTrue(unavailable['races']['900']['question'])

    def test_embedded_google_document_is_discovered_without_trusting_filename_year(self):
        event=dict(url='https://example.org/rules',identity='Положение FTR2027',embedded=True)
        html='<title>Положение FTR2027</title><iframe src="https://drive.google.com/file/d/abc/preview"></iframe>'
        fields=parse_document_page(html,self.base,event=event)
        self.assertEqual(fields[0]['observed'][0]['url'],'https://drive.google.com/file/d/abc/preview')
        with self.assertRaises(ValueError):parse_document_page(html+'<iframe src="https://drive.google.com/file/d/other/preview"></iframe>',self.base,event=event)
        self.assertIn('%20',clean_url('/Положение 2027.pdf','https://example.org'))

    def test_shared_organizer_calendar_keeps_regulations_inside_selected_panel(self):
        from pilot.check_sources import parse_runningcommunity
        html='<a class="marathon-tiles-item" href="#marathonItem1"><span class="marathon-tiles-item__name">Snow Valley</span><span class="marathon-tiles-item__year">2027</span><span class="marathon-tiles-item__day">1</span><span class="marathon-tiles-item__month">мая</span></a>'
        html+='<div id="marathonItem1"><h2 class="big-slider-item__info-name">Snow Valley</h2><a href="/correct.pdf">Регламент</a></div>'
        html+='<div id="marathonItem2"><h2 class="big-slider-item__info-name">Other Race</h2><a href="/wrong.pdf">Регламент</a></div>'
        fields=parse_runningcommunity(html,self.base['Snow Valley'],titles=['Snow Valley'],distances=False)
        links=next(f['observed'] for f in fields if f['field']=='regulation_links')
        self.assertEqual([r['url'] for r in links],['https://runc.run/correct.pdf'])

    def test_season_is_not_taken_from_filename_legal_references_or_tariffs(self):
        aliases=[compact('Snow Valley')]
        self.assertEqual(validate(VALID,aliases)['validation'],'valid')
        self.assertEqual(validate(VALID.replace('Snow Valley','Another race'),aliases)['validation'],'identity_unconfirmed')
        text=VALID.replace('2027','2026')+'Приказ 2027. Стоимость с 01.01.2027.'
        self.assertEqual(validate(text,aliases)['validation'],'wrong_season')
        self.assertEqual(validate('scanned page',aliases)['validation'],'needs_ocr')
        text='Snow Valley. '+('Правила соревнования. '*20)+'Стоимость до 2027.'
        self.assertEqual(validate(text,aliases)['validation'],'season_unconfirmed')
        self.assertEqual(validate(VALID.replace('Дата проведения мероприятия: 1 мая 2027','Дата проведения мероприятия: 1 мая 2026'),aliases)['validation'],'season_unconfirmed')

    def test_year_inside_the_title_and_editorial_date_before_it(self):
        text='Редакция от 28.07.2026. FTR Alol Ultra Trail 2027 Unreal. '+('Правила соревнования. '*20)
        self.assertEqual(validate(text,[compact('Alol Ultra Trail Unreal')])['validation'],'valid')

    def test_calendar_digits_laws_and_layout_padding_are_not_spurious_seasons(self):
        text=(' '*5000)+'Положение Snow Valley. Дата проведения: 20.05.2027. Федеральный закон от 04.12.2007. '+('Правила. '*20)
        result=validate(text,[compact('Snow Valley')]);self.assertEqual(result['validation'],'valid')
        self.assertEqual(result['season'],2027)
        text='Положение 2027 — Snow Valley. Правила. Snow Valley 2027. '+('Правила. '*20)
        self.assertEqual(validate(text,[compact('Snow Valley')])['validation'],'valid')
        text='Положение Snow Valley. Мероприятие Snow Valley проводится с 2005 года. 3. Время и место проведения. 2-3 октября 2027 года. '+('Правила. '*20)
        self.assertEqual(validate(text,[compact('Snow Valley')])['validation'],'valid')
        self.assertTrue(allowed_url('https://пример.рф/rules',{'пример.рф'}).isascii())

    def test_public_archive_requires_one_valid_bounded_document(self):
        def archive(files):
            stream=BytesIO()
            with ZipFile(stream,'w') as value:
                for name,text in files.items():value.writestr(name,text)
            return stream.getvalue()
        value=inspect_content(archive({'rules.txt':VALID,'other.txt':'Other race 2026. '+('Правила. '*20)}),'application/zip',[compact('Snow Valley')])
        self.assertEqual(value['validation'],'valid');self.assertEqual(value['member'],'rules.txt')
        value=inspect_content(archive({'rules.txt':VALID,'second.txt':VALID+' Second.'}),'application/zip',[compact('Snow Valley')])
        self.assertEqual(value['validation'],'archive_unconfirmed')

    def test_new_valid_unreferenced_document_is_information_until_edition_changes(self):
        self.sources=self.sources[:1];self.base['Snow Valley']['regulation_url']=None
        report=self.report();first=self.run_monitor(report)
        self.assertTrue(first['races']['900']['informational'])
        field=next(f for f in report['sources'][0]['fields'] if f['field']=='regulation_changes')
        self.assertEqual(field['observed'],{})
        self.responses[self.url]=(VALID+'Новая редакция.').encode()
        second=self.run_monitor(self.report(stamp='2026-12-07T10:00:00Z'),first)
        self.assertTrue(second['races']['900']['question'])

    def test_open_pdf_with_owner_restrictions_is_read_but_user_password_is_not_bypassed(self):
        from pypdf import PdfWriter
        for password in ['', 'private-test-password']:
            writer=PdfWriter();writer.add_blank_page(width=100,height=100)
            writer.encrypt(password,owner_password='owner-test-password')
            stream=BytesIO();writer.write(stream)
            if password:
                with self.assertRaises(ValueError):extract(stream.getvalue(),'application/pdf')
            else:self.assertEqual(extract(stream.getvalue(),'application/pdf')[1]['format'],'pdf')

    def test_error_or_old_season_never_replaces_reference_or_last_good(self):
        first=self.run_monitor(self.report())
        self.responses[self.url]=TimeoutError('read timeout')
        report=self.report(stamp='2026-12-07T10:00:00Z');failed=self.run_monitor(report,first)
        self.assertEqual(first['races']['900']['last_good'],failed['races']['900']['last_good'])
        self.assertEqual(first['races']['900']['reference'],failed['races']['900']['reference'])
        self.assertFalse(report['sources'][1]['regulation_current'])
        self.assertFalse(any(f['field']=='slot_start' for f in report['sources'][1]['fields']))
        self.responses[self.url]=VALID.replace('2027','2026').encode()
        wrong=self.run_monitor(self.report(stamp='2026-12-07T11:00:00Z'),failed)
        self.assertEqual(wrong['races']['900']['latest'][self.url]['validation'],'wrong_season')
        self.assertEqual(first['races']['900']['last_good'],wrong['races']['900']['last_good'])

    def test_exact_reviewed_file_without_a_season_still_proves_its_additions(self):
        from hashlib import sha256
        undated=' '.join(['Положение о забеге Snow Valley.']+['Правила участия.']*20)
        for text,known,current in ((undated,True,True),(undated,False,False),
                                   (VALID.replace('2027','2026'),True,False)):
            digest=sha256(text.encode()).hexdigest()
            self.responses[self.url]=text.encode();report=self.report()
            report['sources'][1].update(source='regulation-900',sha256=digest)
            document=dict(url=self.url,sha256=digest if known else '0'*64,facts=[],additions=[{}])
            with self.subTest(text=text[:40],known=known), \
                    patch('pilot.document_monitor.configured_sources',return_value=self.sources), \
                    patch('pilot.document_monitor.reviewed_regulations',return_value={'900':document}):
                update(report,self.base,{},{},loader=self.loader)
                self.assertEqual(report['sources'][1].get('regulation_current') is not False,current)

    def test_exact_reviewed_facts_need_event_dates_and_no_other_season(self):
        from hashlib import sha256
        mixed='Положение о забеге Snow Valley. Владимир, 2026. '+' '.join(['Правила участия.']*20)+' Дата проведения: 1 мая 2027 г.'
        self.assertEqual(validate(mixed,[compact('Snow Valley')])['validation'],'season_unconfirmed')
        dates=['2027-05-01','2027-05-01'];facts=[dict(field='slot_start',value='2027-05-01 11:00')]
        for text,extra,known,current in ((mixed,dict(dates=dates),True,True),(mixed,{},True,False),
                (mixed,dict(dates=dates),False,False),(VALID.replace('2027','2026'),dict(dates=dates),True,False)):
            digest=sha256(text.encode()).hexdigest()
            self.responses[self.url]=text.encode();report=self.report()
            report['sources'][1].update(source='regulation-900',sha256=digest)
            document=dict(url=self.url,sha256=digest if known else '0'*64,facts=facts,**extra)
            with self.subTest(text=text[:60],known=known,extra=extra), \
                    patch('pilot.document_monitor.configured_sources',return_value=self.sources), \
                    patch('pilot.document_monitor.reviewed_regulations',return_value={'900':document}):
                update(report,self.base,{},{},loader=self.loader)
                self.assertEqual(report['sources'][1].get('regulation_current') is not False,current)

    def test_initial_failed_download_does_not_create_a_fake_reference(self):
        self.responses[self.url]=TimeoutError('timeout')
        first=self.run_monitor(self.report());self.assertFalse(first['races']['900']['reference'])
        self.responses[self.url]=VALID.encode()
        second=self.run_monitor(self.report(stamp='2026-12-07T10:00:00Z'),first)
        self.assertFalse(second['races']['900']['changes'])

    def test_failed_primary_pages_without_fields_do_not_abort_document_monitoring(self):
        first=self.run_monitor(self.report())
        report=self.report(stamp='2026-12-07T10:00:00Z');report['status']='partial'
        for source in report['sources']:source.pop('fields');source['error']='primary page timeout'
        self.responses[self.url]=VALID.replace('2027','2026').encode()
        second=self.run_monitor(report,first)
        self.assertEqual(first['races']['900']['last_good'],second['races']['900']['last_good'])
        self.assertTrue(second['races']['900']['question'])
        self.assertEqual([f['field'] for f in report['sources'][0]['fields']],['regulation_changes'])

    def test_new_link_stops_facts_from_old_available_pdf_even_on_first_run(self):
        new='https://example.org/new.pdf';self.responses[new]=VALID.encode()
        report=self.report([new]);state=self.run_monitor(report)
        self.assertFalse(report['sources'][1]['regulation_current'])
        fields=report['sources'][1]['fields']
        self.assertEqual(sum(f['field']=='regulation_changes' for f in fields),1)
        self.assertFalse(any(f['field']=='slot_start' for f in fields))
        self.assertIn('new_links',state['races']['900']['changes'])
        lost=self.report([],stamp='2026-12-07T11:00:00Z')
        self.run_monitor(lost,state)
        self.assertFalse(lost['sources'][1]['regulation_current'])

    def test_same_url_changed_bytes_create_one_persistent_revision_question(self):
        first=self.run_monitor(self.report());self.responses[self.url]=(VALID+'Новый маршрут.').encode()
        report=self.report(stamp='2026-12-07T10:00:00Z');second=self.run_monitor(report,first)
        self.assertIn('editions',second['races']['900']['changes'])
        third=self.run_monitor(self.report(stamp='2026-12-07T11:00:00Z'),second)
        self.assertEqual(second['races']['900']['changes'],third['races']['900']['changes'])
        self.assertEqual(len(third['history']),len(second['history']))

    def test_same_warning_with_new_document_bytes_has_new_revision(self):
        self.responses[self.url] = VALID.replace('2027', '2026').encode()
        first_report = self.report()
        first = self.run_monitor(first_report)
        first_field = next(field for result in first_report['sources']
                           for field in result['fields'] if field['field'] == 'regulation_changes')
        self.responses[self.url] += b' Additional note.'
        second_report = self.report(stamp='2026-12-07T11:00:00Z')
        second = self.run_monitor(second_report, first)
        second_field = next(field for result in second_report['sources']
                            for field in result['fields'] if field['field'] == 'regulation_changes')
        self.assertEqual(first['races']['900']['changes'], second['races']['900']['changes'])
        self.assertNotEqual(first_field['observed']['_document_signature'],
                            second_field['observed']['_document_signature'])

    def test_exact_dismissal_is_quiet_until_content_or_links_change(self):
        first=self.run_monitor(self.report());self.responses[self.url]=VALID.replace('2027','2026').encode()
        report=self.report(stamp='2026-12-07T10:00:00Z');second=self.run_monitor(report,first)
        field=next(f for r in report['sources'] for f in r['fields'] if f['field']=='regulation_changes')
        key=classify_field(field,900)[0];revision=fingerprint([{},[fingerprint(field['observed'])]])
        decisions={key:dict(outcome='dismiss',revision=revision)}
        accepted=self.run_monitor(self.report(stamp='2026-12-07T11:00:00Z'),second,decisions)
        again=self.run_monitor(self.report(stamp='2026-12-07T12:00:00Z'),accepted,decisions)
        self.assertFalse(again['races']['900']['changes'])
        self.assertEqual(again['races']['900']['last_good'],first['races']['900']['last_good'])
        self.responses[self.url]+=b' Changed.'
        newer=self.run_monitor(self.report(stamp='2026-12-07T13:00:00Z'),again,decisions)
        self.assertTrue(newer['races']['900']['changes'])

    def test_removed_foreign_link_does_not_remain_as_a_new_document(self):
        foreign='https://example.org/foreign.pdf'
        self.responses[foreign]=VALID.replace('Snow Valley','Another event').encode()
        first=self.run_monitor(self.report([self.url,foreign]))
        self.assertIn('new_links',first['races']['900']['changes'])
        second=self.run_monitor(self.report([self.url],stamp='2026-12-07T10:00:00Z'),first)
        self.assertNotIn('new_links',second['races']['900']['changes'])
        self.assertIn('links_changed',second['races']['900']['changes'])
        self.assertEqual(first['races']['900']['last_good'][self.url]['sha256'],
                         second['races']['900']['last_good'][self.url]['sha256'])

    def test_failed_discovery_page_keeps_unanswered_new_document(self):
        new='https://example.org/new.pdf'
        self.responses[new]=VALID.replace('Snow Valley','Another event').encode()
        first=self.run_monitor(self.report([self.url,new]))
        report=self.report(stamp='2026-12-07T10:00:00Z')
        report['sources'][0].pop('fields')
        report['sources'][0]['error']='HTTP 503'
        second=self.run_monitor(report,first)
        self.assertEqual(second['races']['900']['changes']['new_links'],
                         first['races']['900']['changes']['new_links'])
        self.assertTrue(second['races']['900']['question'])

    def replacement_setup(self):
        new='https://example.org/new.pdf'
        self.base['Snow Valley']['links'].append(new)
        self.responses[new]=VALID.encode()
        edition=inspect_content(VALID.encode(),'text/plain',[compact('Snow Valley')])['edition']
        rule=dict(obsolete_url=self.url,url=new,edition=edition,source='official-900')
        return new,patch.dict('pilot.document_monitor.SOURCE_REGISTRY',{'document_replacements':{'900':[rule]}})

    def test_replacement_registry_has_event_scoped_proof_sources_and_pinned_editions(self):
        from pilot.check_sources import SOURCE_REGISTRY,configured_sources,load_baselines
        from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
        baselines=load_baselines();sources={s.key:s for s in configured_sources(baselines)}
        for rid,rules in SOURCE_REGISTRY['document_replacements'].items():
            for rule in rules:
                with self.subTest(race_id=rid):
                    self.assertRegex(rule['edition'],r'^[a-f0-9]{64}$')
                    self.assertNotEqual(document_key(rule['url']),document_key(rule['obsolete_url']))
                    self.assertEqual(baselines[sources[rule['source']].race]['id'],int(rid))

    def test_confirmed_replacement_resolves_old_404_but_retains_diagnostics_and_last_good(self):
        new,policy=self.replacement_setup()
        first=self.run_monitor(self.report())
        self.responses[self.url]=HTTPError(self.url,404,'Not Found',{},None)
        unresolved=self.run_monitor(self.report([new]),first)
        self.assertTrue(unresolved['races']['900']['question'])
        with policy:
            report=self.report([new]);resolved=self.run_monitor(report,unresolved)
        row=resolved['races']['900'];info=row['latest'][self.url]
        self.assertFalse(row['question'])
        self.assertEqual(info['validation'],'error')
        self.assertEqual(info['http_status'],404)
        self.assertTrue(info['diagnostic_only'])
        self.assertEqual(info['superseded_by'],new)
        self.assertEqual(row['last_good'][self.url],first['races']['900']['last_good'][self.url])
        self.assertEqual(resolved['summary']['diagnostic_errors'],1)
        self.assertEqual(report['status'],'complete')
        self.assertFalse(report['sources'][1]['regulation_current'])
        self.assertTrue(any(f['field']=='regulation_changes' and not f['observed']
                            for r in report['sources'] for f in r.get('fields',[])))

    def test_replacement_requires_exact_http_status_edition_and_live_authority_link(self):
        for failure in ['timeout','500','untyped_404','changed_edition','wrong_season','no_link','recovered']:
            with self.subTest(failure=failure):
                self.setUp();new,policy=self.replacement_setup()
                self.responses[self.url]=HTTPError(self.url,404,'Not Found',{},None)
                links=[new]
                if failure=='timeout':self.responses[self.url]=TimeoutError('timeout')
                if failure=='500':self.responses[self.url]=HTTPError(self.url,500,'error',{},None)
                if failure=='untyped_404':self.responses[self.url]=ValueError('HTTP 404')
                if failure=='changed_edition':self.responses[new]=(VALID+' New programme.').encode()
                if failure=='wrong_season':self.responses[new]=VALID.replace('2027','2026').encode()
                if failure=='no_link':links=[self.url]
                if failure=='recovered':self.responses[self.url]=VALID.encode()
                with policy:state=self.run_monitor(self.report(links))
                row=state['races']['900']
                self.assertTrue(row['question'])
                self.assertFalse(row['latest'][self.url].get('diagnostic_only'))

    def test_replacement_is_revoked_when_proof_page_fails_even_with_cached_evening_files(self):
        new,policy=self.replacement_setup()
        self.responses[self.url]=HTTPError(self.url,404,'Not Found',{},None)
        with policy:
            first=self.run_monitor(self.report([new]))
            report=self.report([new],stamp='2026-12-07T18:00:00Z',trigger='evening')
            report['sources'][0].pop('fields');report['sources'][0]['error']='HTTP 503'
            second=self.run_monitor(report,first)
        self.assertTrue(first['races']['900']['latest'][self.url]['diagnostic_only'])
        self.assertFalse(second['races']['900']['latest'][self.url].get('diagnostic_only'))
        self.assertTrue(second['races']['900']['question'])

    def test_replacement_does_not_hide_a_third_document(self):
        new,policy=self.replacement_setup()
        self.responses[self.url]=HTTPError(self.url,404,'Not Found',{},None)
        third='https://example.org/third.pdf';self.responses[third]=(VALID+' Different.').encode()
        with policy:
            first=self.run_monitor(self.report([new]))
            second=self.run_monitor(self.report([new,third]),first)
        self.assertTrue(second['races']['900']['question'])
        self.assertIn('links_changed',second['races']['900']['changes'])

    def test_deferred_old_snapshot_cannot_confirm_a_replacement(self):
        new,policy=self.replacement_setup()
        first=self.run_monitor(self.report([new]))
        self.responses[self.url]=HTTPError(self.url,404,'Not Found',{},None)
        with policy,patch('pilot.document_monitor.MAX_DOCUMENTS',1):
            second=self.run_monitor(self.report([new],stamp='2026-12-07T10:00:00Z'),first)
        self.assertEqual(second['summary']['deferred'],1)
        self.assertFalse(second['races']['900']['latest'][self.url].get('diagnostic_only'))
        self.assertTrue(second['races']['900']['question'])

    def test_evening_retries_only_failed_documents_without_refreshing_good_timestamps(self):
        new='https://example.org/second.pdf';self.responses[new]=TimeoutError('timeout')
        first=self.run_monitor(self.report([self.url,new]));self.calls=[]
        self.responses[new]=VALID.encode()
        second=self.run_monitor(self.report([self.url,new],stamp='2026-12-07T18:00:00Z',trigger='evening'),first)
        self.assertEqual(self.calls,[new])
        self.assertEqual(second['races']['900']['latest'][self.url]['checked_at'],first['races']['900']['latest'][self.url]['checked_at'])

    def test_html_style_changes_do_not_change_semantic_edition(self):
        a='<html><style>red</style><h1>Snow Valley 2027</h1><p>'+VALID+'</p></html>'
        b=a.replace('red','blue')
        from pilot.document_monitor import inspect
        x=inspect(self.url,set(),[compact('Snow Valley')],lambda *args:(a.encode(),'text/html'))
        y=inspect(self.url,set(),[compact('Snow Valley')],lambda *args:(b.encode(),'text/html'))
        self.assertNotEqual(x['sha256'],y['sha256']);self.assertEqual(x['edition'],y['edition'])
        a=a.replace('</html>','<a href="/old-track">Трек</a></html>')
        b=a.replace('/old-track','/new-track')
        x=inspect(self.url,set(),[compact('Snow Valley')],lambda *args:(a.encode(),'text/html'))
        y=inspect(self.url,set(),[compact('Snow Valley')],lambda *args:(b.encode(),'text/html'))
        self.assertNotEqual(x['edition'],y['edition'])

    def test_word_is_read_without_macros_and_oversized_xml_is_rejected(self):
        stream=BytesIO()
        with ZipFile(stream,'w') as archive:archive.writestr('word/document.xml','<w:document xmlns:w="urn:word"><w:p><w:t>Snow Valley 2027</w:t></w:p></w:document>')
        self.assertIn('Snow Valley',extract(stream.getvalue(),'application/octet-stream')[0])
        with self.assertRaises(ValueError):extract(b'<error>502</error>','application/octet-stream')
        stream=BytesIO()
        with ZipFile(stream,'w') as archive:archive.writestr('word/document.xml','x'*2_000_001)
        with self.assertRaises(ValueError):extract(stream.getvalue(),'application/octet-stream')

    def test_html_200_server_error_is_retryable_and_does_not_replace_data(self):
        from pilot.document_monitor import TemporaryDocumentError
        with self.assertRaises(TemporaryDocumentError):extract(b'<html><h1>502 Bad Gateway</h1></html>','text/html')
        first=self.run_monitor(self.report());self.responses[self.url]=TemporaryDocumentError('Bad Gateway')
        second=self.run_monitor(self.report(stamp='2026-12-07T10:00:00Z'),first)
        self.assertTrue(second['races']['900']['latest'][self.url]['retryable'])
        self.assertEqual(first['races']['900']['last_good'],second['races']['900']['last_good'])

    @legacy_scope()  # проверка сохранённого, но выключенного правилом 14.12.2026 поведения
    def test_grouped_legacy_questions_are_not_duplicated(self):
        report=self.report();report['sources'][1]['document_monitor_grouped']=True
        report['sources'][1]['fields']=[make_field('regulation_revision','b'*64,'a'*64,'changed'),
                                         make_field('regulation_changes',{'editions':[{'url':self.url}]},{},'group')]
        rows=list(field_observations(report,self.base,{s.key:s for s in self.sources},set()))
        self.assertEqual([row[1]['field'] for row in rows],['regulation_changes'])
        initial=deepcopy(report);initial['sources'][1].pop('document_monitor_grouped')
        initial['sources'][1]['fields']=initial['sources'][1]['fields'][:1]
        with patch('pilot.review_queue.configured_sources',return_value=self.sources),patch('pilot.review_queue.reviewed_regulations',return_value={}):
            first,_=update_queue(initial,self.base,{},{});second,_=update_queue(report,self.base,first,{})
        old_key='900:regulation_revision:event'
        self.assertEqual(second['entries'][old_key]['status'],'resolved')
        self.assertEqual(second['entries'][old_key]['resolved_by'],'900:regulation_changes:event')

    def test_bounded_work_eventually_checks_deferred_documents(self):
        new='https://example.org/second.pdf';self.responses[new]=VALID.encode()
        with patch('pilot.document_monitor.MAX_DOCUMENTS',1):
            first=self.run_monitor(self.report([self.url,new]));self.calls=[]
            second=self.run_monitor(self.report([self.url,new],stamp='2026-12-07T10:00:00Z'),first)
        self.assertEqual(self.calls,[new]);self.assertIn(self.url,second['races']['900']['last_good'])

    def test_pinned_identity_without_schedule_requires_exact_document_edition_and_valid_season(self):
        from hashlib import sha256
        from pilot.check_sources import SOURCE_REGISTRY
        text='Положение. 86 забег «А ПОБЕГАТЬ?» в Перовском сквере, 7 января 2027 года. '+('Правила участия. '*10)
        raw=text.encode();self.responses[self.url]=raw
        rule=dict(url=self.url,sha256=sha256(raw).hexdigest(),alias='86 забег «А ПОБЕГАТЬ?» в Перовском сквере')
        with patch.dict(SOURCE_REGISTRY,document_identity={'900':{'documents':[rule]}}):
            first=self.run_monitor(self.report());info=first['races']['900']['latest'][self.url]
            self.assertEqual(info['validation'],'valid');self.assertTrue(info['identity_reviewed'])
            self.assertNotIn('schedule',info);self.assertNotIn('_text',info)
            self.responses[self.url]=raw+b' changed'
            changed=self.run_monitor(self.report(),first)['races']['900']['latest'][self.url]
            self.assertEqual(changed['validation'],'identity_unconfirmed')
            self.responses[self.url]=raw
            new='https://example.org/other.pdf';self.responses[new]=raw
            other=self.run_monitor(self.report([new]))['races']['900']['latest'][new]
            self.assertEqual(other['validation'],'identity_unconfirmed')
        for year in ('2026','2028'):
            raw=text.replace('2027',year).encode();self.responses[self.url]=raw
            pinned=dict(rule,sha256=sha256(raw).hexdigest())
            with patch.dict(SOURCE_REGISTRY,document_identity={'900':{'documents':[pinned]}}):
                info=self.run_monitor(self.report())['races']['900']['latest'][self.url]
                self.assertEqual(info['validation'],'wrong_season');self.assertFalse(info['identity_reviewed'])
        self.responses[self.url]=text.encode()
        for identities in ({'901':{'documents':[rule]}},{'900':{'documents':[rule,dict(rule)]}}):
            with patch.dict(SOURCE_REGISTRY,document_identity=identities):
                info=self.run_monitor(self.report())['races']['900']['latest'][self.url]
                self.assertEqual(info['validation'],'identity_unconfirmed')

    def test_pinned_excerpt_resolves_conflicting_years_only_in_the_reviewed_edition(self):
        from hashlib import sha256
        from pilot.check_sources import SOURCE_REGISTRY
        excerpt=('Общие положения. Забег «Зимний кубок» состоится 5 января 2027 года. '
                 'Правила участия в забеге и порядок допуска спортсменов к старту.')
        raw=('Положение о забеге «Зимний кубок» 2026 года. '+excerpt).encode()
        rule=dict(url=self.url,sha256=sha256(raw).hexdigest(),alias='Зимний кубок',excerpt=excerpt)
        cases=[(raw,rule,True),(raw+b' updated',rule,False),(raw,dict(rule,excerpt=excerpt+' Other'),False)]
        for content,identity,reviewed in cases:
            with self.subTest(reviewed=reviewed,identity=identity):
                self.responses[self.url]=content
                with patch.dict(SOURCE_REGISTRY,document_identity={'900':{'documents':[identity]}}):
                    info=self.run_monitor(self.report())['races']['900']['latest'][self.url]
                self.assertEqual(info.get('identity_reviewed',False),reviewed)
                self.assertEqual(info['validation']=='valid',reviewed)
                self.assertNotIn('facts',info)

    def test_reviewed_christmas_document_has_scoped_identity_not_a_series_wide_alias(self):
        from pilot.check_sources import SOURCE_REGISTRY,load_baselines
        from pilot.catalogue_snapshot import load_baselines  # снимок каталога, не живые данные
        from pilot.document_monitor import aliases_for
        spec=SOURCE_REGISTRY['document_identity']['155'];self.assertNotIn('aliases',spec)
        self.assertEqual(len(spec['documents']),1);rule=spec['documents'][0]
        self.assertIn('56a34daf-7754-4a74-9cf5-89751ead808f',rule['url'])
        self.assertEqual(rule['sha256'],'97d7432c846960a848e95e1ec366b90124cb9fd0ad916460ebcd5432d460fb64')
        self.assertIn('Перовском сквере',rule['alias'])
        b=load_baselines();race=next(dict(r,name=n) for n,r in b.items() if r['id']==155)
        self.assertNotIn(compact('А побегать?'),aliases_for(race,b))
