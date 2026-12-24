"""Synthetic closed-schema and opt-in controls. No provider, archive, labels, or actual case."""
import copy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import typed_source_public as p
import branch_process_supervisor as sup
import branch_top1_typed as score

def fixture(role):
    arms=['native_cdea'] if role else ['native_cdea','native_baseline'];case='boutique/synthetic/98900001';rev='a'*40
    study=dict(plan_id='b'*64,code_revision=rev,model='qwen3.8-flash',arms=arms,arm_flags={a:dict(cdea=(a=='native_cdea'),asrs=False) for a in arms},assignments=[dict(case=case,arms=arms)],stateful_cdea=True,query_identity_version=p.IDENTITY,automatic_retries=0)
    if role!=1:study['typed_source_version']=p.INQUIRY
    w=dict(kind='native',plan_id='c'*64,study=study,registration_provenance=dict(prospective_observer=p.TAG,typed_source_observer_selection='d'*64,typed_source_observer_campaign='e'*64,typed_source_observer_role=role))
    record=dict(selection='d'*64,campaign='e'*64,role=role,batch='c'*64,study='b'*64,source=rev,case=case,arms=arms)
    return w,rev,record

class TypedObserverContract(unittest.TestCase):
    def test_registry_exact_match_empty_by_default(self):
        self.assertEqual(len(p.REGISTERED),8)
        self.assertEqual(p.digest(p.REGISTERED),"0bfa40b87988ea3e3f88c176009781aaf92188d84fd5937311135a2ef538db6a")
        self.assertEqual(sorted(row["role"] for row in p.REGISTERED.values()),[0,0,0,0,1,1,2,2])
        for role in (0,1,2):
            w,rev,row=fixture(role);self.assertIsNone(p.registration(w,rev))
            # Retain the inactive-registry and unknown-request deny boundary.
            with patch.object(p,'REGISTERED',{}):
                self.assertIsNone(p.registration(w,rev));self.assertFalse(sup.eligible(w))
            with patch.object(p,'REGISTERED',{p.digest(w):row}):
                self.assertEqual(p.registration(w,rev),role);self.assertTrue(sup.eligible(w));self.assertIsNone(p.registration(w,'f'*40))
                for alter in (lambda q:q['study'].update(automatic_retries=1),lambda q:q['study'].update(typed_source_version='bad'),lambda q:q['study']['assignments'][0].update(case='boutique/synthetic/98900002'),lambda q:q['registration_provenance'].update(typed_source_observer_role=True),lambda q:q.update(plan_id='f'*64),lambda q:q['study']['arm_flags']['native_cdea'].update(asrs=True)):
                    q=copy.deepcopy(w);alter(q);self.assertIsNone(p.registration(q,rev));self.assertFalse(sup.eligible(q))
                self.assertEqual(sup.after(None,w,'unopened')['typed_source']['planned_arms'],2 if role==0 else 1)
    def test_no_old_or_unregistered_input_open(self):
        w,rev,row=fixture(2)
        with tempfile.TemporaryDirectory() as td:
            h=Path(td)/'new';h.mkdir(mode=0o700);fd=sup.fresh(h);self.assertIsNotNone(fd)
            with patch.object(sup,'_after',side_effect=AssertionError('must not open')) as z:self.assertEqual(sup.after(fd,w,h),{'status':'audit-unavailable'});z.assert_not_called()
    def test_new_top1_single_and_unknown(self):
        arm='native_cdea';case='boutique/synthetic/98900001';pub=dict(planned_diagnoses=1,planned_pairs=0,arms={arm:dict(planned=1,official_scored=1,official_correct=0)})
        actual=score.from_result(dict(assignments=[dict(case=case,arms=[arm])]),dict(per_case_metrics=[dict(case=case,arm=arm,metrics=dict(CA=1.,FA=0.,JRA=0.))]),pub)
        self.assertEqual(actual,{arm:dict(CA=1,FA=0,JRA=0)});self.assertEqual(score.validated({arm:dict(CA=1,FA=1,JRA=0)},pub),{arm:dict(CA=None,FA=None,JRA=0)})
    def test_numeric_projection_max_and_coercions(self):
        val=p.blank(0,[1,1]);expected=[]
        for i in range(2):
            rows=[];menus=[];autos=[]
            for j in range(1,201):
                display=1 if i and j<=8 else 0 if i else None
                rows.append([1,6,j,1,3 if i else 1,0 if i else None,display,*([0]*4 if i else [None]*4),64,8,3,12])
                if i:autos.append([j,14,j,1,j])
                if i and j<=8:menus.append([j,j,1,0,1,3,None,0,*([None]*7),None,*([None]*3)])
            u,c=p.totals(rows);expected.append((rows,autos));val['arms'][i]=dict(rows=rows,autos=autos,menus=menus,encoding='rows',usage=u,coverage=c,auto_tools=len(autos),native_tools=200,source_spontaneous=0,source_summary=[0]*10+[None,None,0,0,None],frame_coverage=[200 if i else 0,200],visibility_parse_coverage=[200,200],menu_coverage=[200 if i else 0,200])
        x=p.fit(copy.deepcopy(val));self.assertLessEqual(len(p.dump({'typed_source':x})),16384)
        for i,z in enumerate(x['arms']):
            self.assertEqual(p.unpack(p.ROUND,z['rows'],200),expected[i][0]);self.assertEqual(p.unpack(p.AUTO,z['autos'],200),expected[i][1])
        for alter in (lambda q:q.update(private='CANARY'),lambda q:q['arms'][0]['usage'].__setitem__(0,True),lambda q:q['arms'][0]['coverage'].__setitem__(0,None),lambda q:q['arms'][1].update(rows='CANARY'),lambda q:q['arms'][1]['source_summary'].__setitem__(0,'CANARY')):
            bad=copy.deepcopy(x);alter(bad)
            with self.assertRaises((TypeError,ValueError,KeyError)):p.validate(bad)
    def test_crossed_choice_submit_and_unconfirmed_visibility(self):
        rows=[[1,15,1,1,3,0,1,0,0,0,0,64,8,None,None],[5,2,None,0,3,0,0,0,0,0,0,64,8,None,None]]
        menus=[[1,1,1,0,1,1,1,0,0,1,1,0,0,None,None,1,1,1,None]];u,c=p.totals(rows)
        value=p.blank(2,[1]);value['arms'][0]=dict(rows=rows,autos=[[2,14,2,1,None]],menus=menus,encoding='rows',usage=u,coverage=c,auto_tools=1,native_tools=1,source_spontaneous=0,source_summary=[1,0,1,0,0,1,1,0,0,0,None,None,1,1,None],frame_coverage=[1,2],visibility_parse_coverage=[1,2],menu_coverage=[2,2])
        self.assertTrue(p.validate(value))
        for change in (lambda z:z['arms'][0]['rows'][0].__setitem__(1,p.TOOLS.index('GetAlerts')),lambda z:z['arms'][0]['rows'][1].__setitem__(1,p.TOOLS.index('ListCodeFiles')),lambda z:z['arms'][0]['menus'][0].__setitem__(17,0),lambda z:z['arms'][0]['source_summary'].__setitem__(13,0),lambda z:z['arms'][0]['menus'][0].__setitem__(5,7),lambda z:z['arms'][0]['menus'][0].__setitem__(5,8)):
            z=copy.deepcopy(value);change(z)
            with self.assertRaises(ValueError):p.validate(z)
if __name__=='__main__':unittest.main()
