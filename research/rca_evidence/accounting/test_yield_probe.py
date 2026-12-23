"""Dependency-light local checks for the prospective observer; no model, network, file or truth inputs."""
from unittest import TestCase
from copy import deepcopy
from yield_public import blank,validate
from yield_probe import totals,parsed,STATE,END
from branch_process_child import project
import json
class AnonymousProbe(TestCase):
 def test_inputs_outputs_independent_missing_optional(self):
    q=lambda p,c,r,k:dict(round=1,usage=dict(prompt_tokens=p,completion_tokens=c,total_tokens=p+c,completion_tokens_details=dict(reasoning_tokens=r),prompt_tokens_details=dict(cached_tokens=k)))
    vv=[q(10,4,0,0),q(12,8,1,3)]
    def calc(vv,trace=None):
        z=totals((trace or [{} for _ in vv],[project('requests',x,False,True) for x in vv],{}))
        pub=blank();pub["sdk_usage"]["native_baseline"]=z;self.assertTrue(validate(pub));return z
    self.assertEqual(calc(vv),dict(calls=2,coverage=[2,2,2],P=22,C=12,T=34,R=1,K=3))
    for raw,want in [({"usage":{}},[1,1,1]),({"usage":None},[1,1,1]),(q(4,1,None,1),[2,1,2]),(q(4,1,2,5),[2,1,1]),(q(4,1,False,0),[2,1,2]),(q(3,1,0,0),[2,2,2])]:
       v=calc([vv[0],raw]);self.assertEqual(v['coverage'],want);self.assertEqual(v['R'] is None,want[1]!=2);self.assertEqual(v['K'] is None,want[2]!=2)
    v=deepcopy(vv);v[0]['usage']['total_tokens']=9999
    self.assertEqual(calc(v),dict(calls=2,coverage=[1,1,1],P=None,C=None,T=None,R=None,K=None))
    self.assertEqual(calc(vv,[dict(input_tokens=99),{}])['coverage'],[1,1,1])
    v=deepcopy(vv);v[0]['usage'].update(private='do not publish');self.assertNotIn('publish',str(project('requests',v[0],False,True)))
 def test_invalid_public_shapes(self):
    good=blank();self.assertTrue(validate(good))
    for bad in [dict(good,raw='foo'),dict(good,choice='raw'),dict(good,display='not actually public'),dict(good,verdict_axes=[True]*4)]:
        with self.assertRaises(ValueError):validate(bad)
    for key,value in [('calls',False),('coverage',[0,1,0]),('P',True),('T',0)]:
        z=deepcopy(good);z['sdk_usage']['native_cdea'][key]=value
        with self.assertRaises(ValueError):validate(z)
 def test_prompt_marker_not_a_delivered_option(self):
    block=STATE+json.dumps(dict(mode='monitor',optional_prerequisite={'tool':'invented'}),separators=(',',':'))
    fr=dict(prefix=2,projection=block,mode='monitor',synthesis_handoff=False)
    self.assertIn('optional_prerequisite',parsed(fr,{'prompt':END+block}))
    for payload in ('arbitrary text'+block,END+'tool wrote '+block,END+block+block):
        with self.assertRaises(ValueError):parsed(fr,{'prompt':payload})

