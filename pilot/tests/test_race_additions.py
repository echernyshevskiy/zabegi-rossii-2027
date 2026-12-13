from copy import deepcopy
from unittest.mock import patch
import hashlib,json,unittest
from pilot.race_additions import extract,confirm,profiles,verify_structure,parse_announcement
from pilot.validate_draft_courses import catalogue

class RaceAdditionsTests(unittest.TestCase):
    def setUp(self):
        profile = profiles()['150']
        self.enterContext(patch('pilot.race_additions.profiles', return_value={'150': profile}))
        self.profile=deepcopy(profile)
        # Synthetic text, not a reproduction of the complete organizer post.
        self.text='ROSA RUN '+' '.join(self.profile['required_fragments'])
        self.profile['text_sha256']=hashlib.sha256(self.text.encode()).hexdigest()
        self.html='<div data-post="ironstar_official/10741"><div class="tgme_widget_message_text">'+self.text+'</div></div>'
    def test_post_scope_signature_and_missing_facts(self):
        self.assertIn('8–10 октября',extract(self.html,self.profile))
        for html in [self.html.replace('10741','10740'),self.html.replace('2027','2026'),self.html.replace('8–10','9–10'),'login page']:
            with self.assertRaises(ValueError):extract(html,self.profile)
        for missing in self.profile['required_fragments']:
            text=self.text.replace(missing,'');p=dict(self.profile,text_sha256=hashlib.sha256(text.encode()).hexdigest())
            with self.assertRaises(ValueError):extract(self.html.replace(self.text,text),p)
    def test_live_confirmation_never_falls_back_to_catalogue(self):
        addition=dict(race_id=150,profile=self.profile)
        proof=confirm(addition,lambda url:self.html)
        self.assertEqual(proof['race_id'],150);self.assertEqual(proof['text_sha256'],self.profile['text_sha256'])
        def fail(url):raise TimeoutError()
        with self.assertRaises(TimeoutError):confirm(addition,fail)
    def inputs(self):
        p=profiles()['150']
        # Reproduce the historical 149 -> 150 addition, including after the live
        # catalogue has gained 151+. Published data is not a test's old snapshot.
        old='149|10-01||MOS|||A|R|Существующий старт|Москва|Организатор|||https://example.org/149/'
        rows=old+'\n'+p['row']+'\n'
        details={'Существующий старт':{'slots':[]},'ROSA RUN':deepcopy(p['detail'])}
        before_details=deepcopy(details);before_details.pop('ROSA RUN')
        before_text='\n'.join(s for s in rows.splitlines() if not s.startswith('150|'))+'\n'
        registry={'version':1,'races':{'149':[],'150':[]}}
        data={('base','work/race_details.json'):json.dumps(before_details),('head','work/race_details.json'):json.dumps(details),
              ('head','work/races.txt'):rows,('head','work/distance_ids.json'):json.dumps(registry),('head','work/map_locations.json'):'{}'}
        return catalogue(before_text,before_details),catalogue(rows,details),data
    def test_exact_editorial_card_and_permanent_registry(self):
        before,after,data=self.inputs()
        with patch('pilot.race_additions.read',side_effect=lambda ref,path:data[ref,path]):
            self.assertEqual(verify_structure('base','head',before,after)[0]['race_id'],150)
            data['head','work/races.txt']=data['head','work/races.txt'].replace('150|10-08','150|10-09')
            with self.assertRaises(ValueError):verify_structure('base','head',before,after)
    def test_unreviewed_course_price_registry_and_map_point_are_rejected(self):
        for path,alter in [('work/race_details.json',lambda d:d['ROSA RUN'].update(regUrl='https://example.org')),
                           ('work/distance_ids.json',lambda d:d['races'].update({'150':[1]})),
                           ('work/map_locations.json',lambda d:d.update({'150':dict(lat=1,lon=1)}))]:
            before,after,data=self.inputs();value=json.loads(data['head',path]);alter(value);data['head',path]=json.dumps(value)
            with patch('pilot.race_additions.read',side_effect=lambda ref,path:data[ref,path]):
                with self.assertRaises(ValueError):verify_structure('base','head',before,after)
    def test_deletion_remains_forbidden(self):
        with self.assertRaises(ValueError):verify_structure('base','head',{1:{}},{})
    def test_static_announcement_does_not_refresh_registration(self):
        fields=parse_announcement(self.html,dict(dates=['2027-10-08','2027-10-10'],state='planned'),profile=self.profile)
        self.assertEqual([f['field'] for f in fields],['date_range'])

if __name__=='__main__':unittest.main()
