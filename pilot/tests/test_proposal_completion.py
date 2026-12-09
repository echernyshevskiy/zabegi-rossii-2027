import json,unittest
from unittest.mock import patch
from pilot.proposal_completion import prepare,publish,completion_comment,completed_comment
from pilot.tests.test_proposal_inbox import issue
from pilot.proposal_inbox import parse_proposal

def receipt():
    p=parse_proposal(issue(),'owner')
    return dict(issue=72,request_id=p['request_id'],proposal_digest=p['digest'],race_id=150,pr=76,commit='a'*40,race_name='ROSA RUN',introduced_race_hash='b'*64)

def merged():return dict(merged_at='2026-12-09',merge_commit_sha='a'*40,base=dict(ref='main',repo=dict(full_name='owner/repo')))

class CompletionTests(unittest.TestCase):
    def patches(self):
        return patch('pilot.proposal_completion.build_feed',return_value=dict(version=1,publications=[receipt()]))
    def test_not_deployed_or_unknown_receipt_does_not_close(self):
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[]),patch('pilot.proposal_completion.api') as api:
            self.assertEqual(prepare('owner/repo'),[]);api.assert_not_called()
        with self.patches(),patch('pilot.proposal_completion.public_feed',side_effect=TimeoutError()),patch('pilot.proposal_completion.api') as api:
            self.assertEqual(prepare('owner/repo'),[]);api.assert_not_called()
    def test_matching_receipt_issue_and_merged_pr_are_all_required(self):
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',side_effect=[[issue()],[merged()],[[]]]):
            self.assertEqual(prepare('owner/repo'),[receipt()])
        pr=merged();pr['merged_at']=None
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',side_effect=[[issue()],[pr]]):
            self.assertEqual(prepare('owner/repo'),[])
    def test_edited_issue_is_not_resolved(self):
        changed=issue();changed['body']=changed['body'].replace('Эстосадок','Москва')
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',return_value=[changed]):
            self.assertEqual(prepare('owner/repo'),[])
    def test_wrong_merge_commit_does_not_resolve(self):
        pr=merged();pr['merge_commit_sha']='c'*40
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',side_effect=[[issue()],[pr]]):
            self.assertEqual(prepare('owner/repo'),[])
    def test_publish_rechecks_and_posts_before_closing(self):
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',side_effect=[[issue()],[merged()],[[]]]),patch('pilot.proposal_completion.write') as write:
            publish('owner/repo',[receipt()])
            self.assertEqual([v.args[1] for v in write.call_args_list],['POST','PATCH'])
            self.assertEqual(write.call_args_list[-1].args[3],dict(state='closed',state_reason='completed'))
    def test_retries_do_not_duplicate_comments_or_close_again(self):
        i=issue();i['state']='closed';comments=[dict(user=dict(login='github-actions[bot]'),body=completion_comment(receipt(),'owner/repo'))]
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[receipt()]),patch('pilot.proposal_completion.api',side_effect=[[i],[merged()],comments]),patch('pilot.proposal_completion.write') as write:
            publish('owner/repo',[receipt()]);write.assert_not_called()
        self.assertFalse(completed_comment([dict(user=dict(login='stranger'),body=comments[0]['body'])],receipt()))
    def test_publication_removed_between_jobs_does_not_close(self):
        with self.patches(),patch('pilot.proposal_completion.public_feed',return_value=[]),patch('pilot.proposal_completion.write') as write,patch('pilot.proposal_completion.api') as api:
            publish('owner/repo',[receipt()]);write.assert_not_called();api.assert_not_called()

if __name__=='__main__':unittest.main()
