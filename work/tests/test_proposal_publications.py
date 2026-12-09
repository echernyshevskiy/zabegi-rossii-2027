import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from work.proposal_publications import mapping,build_feed,introduced

def resolution():
    return dict(issue=75,request_id='813ec4fd-415a-4a25-b631-a8ac72e376c5',proposal_digest='a'*64,race_id=150,pr=76,commit='b'*40)

class PublicationReceipts(unittest.TestCase):
    def test_mapping_is_explicit_and_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'work').mkdir();p=root/'work/proposal_resolutions.json'
            p.write_text(json.dumps(dict(version=1,resolutions=[resolution()])),encoding='utf-8')
            self.assertEqual(mapping(root)[0]['race_id'],150)
            p.write_text(json.dumps(dict(version=1,resolutions=[resolution(),resolution()])),encoding='utf-8')
            with self.assertRaises(ValueError):mapping(root)
    def test_receipt_requires_the_card_in_the_actual_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'work').mkdir();(root/'work/races.txt').write_text('150|race\n',encoding='utf-8')
            with patch('work.proposal_publications.mapping',return_value=[resolution()]),patch('work.proposal_publications.introduced',return_value=dict(race_name='ROSA RUN',introduced_race_hash='c'*64)):
                self.assertEqual(len(build_feed(root,{150})['publications']),1)
                self.assertEqual(build_feed(root,set())['publications'],[])
                (root/'work/races.txt').write_text('',encoding='utf-8')
                self.assertEqual(build_feed(root,{150})['publications'],[])
    def test_missing_or_wrong_history_never_attests_publication(self):
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=1)):
            self.assertIsNone(introduced('.',resolution()))
        with patch('subprocess.run',side_effect=FileNotFoundError()):
            self.assertIsNone(introduced('.',resolution()))
    def test_commit_must_introduce_race_not_just_touch_an_existing_one(self):
        row='150|10-08|10-10|KDA|||T|R|ROSA RUN|||||https://example.org'
        output=[b'',row.encode(),b'{"ROSA RUN":{"slots":[]}}',b'{"races":{"150":[]}}']
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=0)),patch('subprocess.check_output',side_effect=output):
            result=introduced('.',resolution());self.assertEqual(result['race_name'],'ROSA RUN');self.assertEqual(len(result['introduced_race_hash']),64)
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=0)),patch('subprocess.check_output',return_value=row.encode()):
            self.assertIsNone(introduced('.',resolution()))
    def test_future_resolution_can_find_introduction_after_its_pr_merges(self):
        r=resolution();r.pop('commit');row='150|10-08|10-10|KDA|||T|R|ROSA RUN|||||https://example.org'
        outputs=[b'b'*40,b'',row.encode(),b'',row.encode(),b'{"ROSA RUN":{}}',b'{"races":{"150":[]}}']
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=0)),patch('subprocess.check_output',side_effect=outputs) as run:
            self.assertEqual(introduced('.',r)['commit'],'b'*40)
            self.assertIn('--first-parent',run.call_args_list[0].args[0])

if __name__=='__main__':unittest.main()
