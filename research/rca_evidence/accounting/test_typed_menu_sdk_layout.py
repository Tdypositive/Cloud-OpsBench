"""Synthetic only. No real plans, archive files, credentials, workers or provider calls."""
import hashlib,json,unittest
from unittest.mock import patch
from typed_menu_sdk_layout import exact_sdk_view as view,REMINDER
import typed_source_public as p
I='\n\nsynthetic automatic items:';M='\n\n## synthetic automatic\n'
def req(s):return dict(prompt=s,prompt_sha256=hashlib.sha256(s.encode()).hexdigest())
def wire(o):return json.dumps(o,ensure_ascii=False,separators=(',',':'),allow_nan=False)
class TestLayout(unittest.TestCase):
    def test_terminal_known(self):
        self.assertEqual(view(req('native'+REMINDER),{},I,M),'native')
    def test_single_bound_auto(self):
        r={'ref':-1,'tool':'tool','arguments':{'z':1,'a':True},'observation':'synthetic 漢字\n'}
        a={-1:{'tool':'tool','arguments':{'a':True,'z':1},'observation':r['observation']}}
        raw='native'+I+REMINDER+M+wire([r])
        self.assertEqual(view(req(raw),a,I,M),raw.replace(REMINDER,'',1))
        for spoof in ({-1:dict(a[-1],arguments={'a':1,'z':1})},{-1:dict(a[-1],observation='changed')},{-2:a[-1]}):
            with self.subTest(spoof=spoof),self.assertRaises(ValueError):view(req(raw),spoof,I,M)
        for bad in (raw.replace(REMINDER,''),raw+REMINDER,REMINDER+raw,raw+' ',M+raw,I+raw,raw.replace(REMINDER,'')+REMINDER,
                    raw.replace('"ref":-1','"ref":-1,"ref":-1'),raw.replace('"ref":-1','"ref":true'),
                    raw.replace('"ref":-1','"ref":-1,"extra":0'),raw.replace('{"ref":-1,"tool":"tool"','{"tool":"tool","ref":-1')):
            with self.subTest(length=len(bad)),self.assertRaises(ValueError):view(req(bad),a,I,M)
    def test_absence_not_unknown(self):
        for s in ('native','native'+REMINDER+M,'native'+REMINDER+'again',REMINDER+'native',REMINDER+REMINDER,I+REMINDER,M+REMINDER):
            with self.subTest(length=len(s)),self.assertRaises(ValueError):view(req(s),{},I,M)
        with self.assertRaises(ValueError):view(dict(prompt='other'+REMINDER,prompt_sha256=req('native'+REMINDER)['prompt_sha256']),{},I,M)
    def test_versions(self):
        v=p.missing(2);self.assertTrue(p.validate(v,2))
        v2=p.version_report(v,True);self.assertTrue(p.validate(v2,2,layout_v2=True))
        with self.assertRaises(ValueError):p.validate(v2,2)
        with self.assertRaises(ValueError):p.validate(v,2,layout_v2=True)
        with self.assertRaises(ValueError):p.validate(dict(v2,raw='not-allowed'),2,layout_v2=True)
    def test_v2_packed_bound_and_no_downgrade(self):
        x=p.blank(2,[1]);rows=[[5 if j==200 else 2,2 if j==200 else 1,None,0,3,0,0,0,0,0,0,2147483000,647,3,12] for j in range(1,201)]
        u,c=p.totals(rows)
        # Use a valid paired shape to exercise the original high-volume packing path.
        x=p.blank(0,[1,1]);x['arms']=[]
        for i in range(2):
            r=[list(z) for z in rows]
            if i==0:
                for z in r:z[4]=1;z[5:11]=[None]*6
            u,c=p.totals(r);x['arms'].append(dict(rows=r,autos=[],menus=[],encoding='rows',usage=u,coverage=c,
              auto_tools=0,native_tools=0,source_spontaneous=0,menu_coverage=[200 if i else 0,200],source_summary=[0]*10+[None,None,0,0,None],
              frame_coverage=[200 if i else 0,200],visibility_parse_coverage=[200,200]))
        v=p.version_report(p.fit(x),True,[None,[None,0,1,4]*50],[None,[2,3,195]]);self.assertTrue(p.validate(v,0,layout_v2=True));self.assertLessEqual(len(p.dump({'typed_source':v})),p.MAX)
        self.assertEqual(v['arms'][0]['encoding'],'numeric_pack_v1');self.assertEqual(len(p.unpack(p.ROUND,v['arms'][1]['rows'],200)),200)
        self.assertEqual([z[0] for z in p.unpack((3,),v['legacy_sdk_menu_counts'][1],200)],[None,0,1,4]*50)
        for k,val in [('legacy_sdk_menu_counts',[None,p.pack((3,),[[5]]*200)]),('legacy_sdk_menu_counts',[None,'invalid']),
                      ('source_citation_menu_coverage',[None,[1,True,198]]),('source_citation_menu_coverage',[None,[0,0,1]])]:
            with self.assertRaises((ValueError,TypeError,KeyError)):p.validate(dict(v,**{k:val}),0,layout_v2=True)
        mutated=dict(v,arms=[v['arms'][0],dict(v['arms'][1],source_spontaneous=1)])
        with self.assertRaises(ValueError):p.validate(mutated,0,layout_v2=True)
        bad=dict(v,raw='a'*(p.MAX+1))
        with self.assertRaises(ValueError):p.validate(bad,0,layout_v2=True)
    def test_gating(self):
        # Even a syntactically valid role and feature label do not replace exact registered wrapper validation.
        w={'study':{'shared_output_protocol':True,'code_revision':'a'*40},'registration_provenance':{'typed_source_observer_layout':p.LAYOUT_V2}}
        self.assertFalse(p.layout_v2_registered(w,2))
        self.assertFalse(p.layout_v2_registered(w,True))
        with patch.object(p,'registration',return_value=2):
            self.assertTrue(p.layout_v2_registered(w,2))
            w['study']['shared_output_protocol']=False
            self.assertFalse(p.layout_v2_registered(w,2))
if __name__=='__main__':unittest.main()
