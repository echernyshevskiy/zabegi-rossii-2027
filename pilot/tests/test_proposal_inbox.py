import hashlib,json,socket,unittest
from unittest.mock import patch
from pilot.proposal_inbox import parse_proposal,evaluate,check_source,public_target,canonical_url,comment_body,saved_result,prepare,publish,catalogue_digest

def issue(data=None):
    data=data or dict(name='Rosa Run',place='Эстосадок',date='8–10 октября 2027',source='https://rosarun.ru/',type='Трейл',details='')
    digest=hashlib.sha256(('github-proposal-v1:'+json.dumps(data,ensure_ascii=False,separators=(',',':'))).encode()).hexdigest()
    return dict(number=72,state='open',user={'login':'owner'},body='<!-- race-proposal:v1 12345678-abcd-abcd-abcd-123456789abc '+digest+' -->\n\n```json\n'+json.dumps(data,ensure_ascii=False)+'\n```')

class ProposalInboxTests(unittest.TestCase):
    def test_proposal_contract_and_forgery(self):
        self.assertEqual(parse_proposal(issue(),'owner')['data']['name'],'Rosa Run')
        self.assertIsNone(parse_proposal(issue(),'someone'))
        altered=issue();altered['body']=altered['body'].replace('Эстосадок','Москва')
        with self.assertRaises(ValueError):parse_proposal(altered,'owner')
        altered=issue();altered['pull_request']={};self.assertIsNone(parse_proposal(altered,'owner'))
    def test_possible_duplicate_not_automatic_rejection_or_addition(self):
        proposal=parse_proposal(issue(),'owner')
        result=evaluate(proposal,[dict(id=1,name='ROSA RUN',urls=[])],lambda u:dict(status='reachable',reason='OK'))
        self.assertEqual(result['disposition'],'possible_duplicate');self.assertEqual(result['matches'][0]['id'],1)
        self.assertIn('Данные сайта не изменены',comment_body(result))
    def test_canonical_source_matching(self):
        self.assertEqual(canonical_url('https://www.instagram.com/p/ABC/?utm_source=x&fqnt=1#hi'),canonical_url('https://instagram.com/p/ABC/'))
        self.assertNotEqual(canonical_url('https://myrace.info/events/1'),canonical_url('https://myrace.info/events/2'))
    def test_empty_and_login_response_do_not_confirm_announcement(self):
        self.assertEqual(check_source('https://example.org',lambda u:(200,{},b''))['status'],'unavailable')
        login=check_source('https://example.org',lambda u:(200,{'Content-Type':'text/html'},b'Log in to Instagram'))
        self.assertEqual(login['status'],'needs_review')
        ok=check_source('https://example.org',lambda u:(200,{'Content-Type':'text/html'},b'2027 race'))
        self.assertEqual(ok['status'],'reachable');self.assertTrue(ok['season_mentioned'])
        self.assertNotIn('date',ok)
    def test_timeout_http_error_pdf_and_redirect_loop(self):
        def fail(u):raise TimeoutError()
        self.assertEqual(check_source('https://example.org',fail)['status'],'unavailable')
        self.assertEqual(check_source('https://example.org',lambda u:(503,{},b'error'))['http_status'],503)
        self.assertEqual(check_source('https://example.org',lambda u:(200,{'content-type':'application/pdf'},b'%PDF'))['status'],'needs_review')
        self.assertEqual(check_source('https://example.org',lambda u:(302,{'Location':'/loop'},b''))['status'],'unavailable')
    def test_nonpublic_and_nonhttps_targets_rejected(self):
        for url in ['http://example.org','https://user:pass@example.org','https://example.org:123','https://example.org/\nfoo']:
            with self.assertRaises(ValueError):public_target(url)
        for ip in ['127.0.0.1','10.0.0.1','169.254.169.254','::1']:
            with patch('socket.getaddrinfo',return_value=[(None,None,None,None,(ip,443))]):
                with self.assertRaises(ValueError):public_target('https://example.org')
    def test_saved_result_only_from_actions_bot(self):
        body='<!-- proposal-result:{"checked_at":"today"} -->'
        self.assertEqual(saved_result([dict(id=1,body=body,user={'login':'stranger'})]),(None,None))
        self.assertEqual(saved_result([dict(id=2,body=body,user={'login':'github-actions[bot]'})])[1],2)
    def test_prepare_skips_recent_result_and_does_not_write(self):
        item=issue();proposal=parse_proposal(item,'owner')
        result=evaluate(proposal,[],lambda u:dict(status='reachable',reason='OK'))
        result['catalogue_digest']=catalogue_digest([])
        comments=[dict(id=100,user={'login':'github-actions[bot]'},body=comment_body(result))]
        with patch('pilot.proposal_inbox.api',side_effect=[[[item]],[comments]]),patch('pilot.proposal_inbox.catalogue',return_value=[]),patch('pilot.proposal_inbox.check_source') as fetch:
            self.assertEqual(prepare('owner/repo'),[]);fetch.assert_not_called()
    def test_publish_rechecks_closed_or_changed_issue_before_comment(self):
        item=issue();result=evaluate(parse_proposal(item,'owner'),[],lambda u:dict(status='reachable',reason='OK'))
        item['state']='closed'
        with patch('pilot.proposal_inbox.api',return_value=[item]),patch('subprocess.run') as run:
            publish('owner/repo',[dict(issue=72,result=result,body=comment_body(result))]);run.assert_not_called()

if __name__=='__main__':unittest.main()
