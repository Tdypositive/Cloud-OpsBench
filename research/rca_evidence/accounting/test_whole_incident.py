"""No model, old archive, benchmark, scoring labels or account access. Contract/size regressions."""
import base64, copy, json, unittest
from types import SimpleNamespace
from unittest.mock import patch
import whole_public as w
class Whole(unittest.TestCase):
    def data(self,n=200):
        a=[]
        for i in range(2):
            rows=[[1,15,2000,1999,1,1 if i==0 else 6,1,*([None]*4 if i==0 else [1000]*4),2147483000,647,647,2147482999] for _ in range(n)]
            auto=[] if i==0 else [[j+1,15,1998,1999,1,1] for j in range(n)]
            us,c=w.totals(rows)
            a.append(dict(encoding='rows',rows=rows,auto=auto,usage=us,coverage=c,chars=[[20000,18000,1000,1000,0,0,0,0,0,0,0,0,0,0]]*n))
        return dict(schema='whole_incident_v1',arms=a)
    def test_full_400_and_200_under_limit(self):
        old=self.data();z=w.fit(copy.deepcopy(old));self.assertLessEqual(len(w.dump({'whole_incident':z})),16384)
        for j,x in enumerate(z['arms']):
            self.assertEqual(x['encoding'],'numeric_pack_v1');self.assertIsNone(x['chars'])
            self.assertEqual(w.unpack(w.WIDTH,x['rows'],200),old['arms'][j]['rows'])
            self.assertEqual(w.unpack(w.AUTO,x['auto'],200),old['arms'][j]['auto'])
    def test_short_keeps_all(self):
        d=self.data(2);self.assertEqual(w.fit(d),d);self.assertEqual(d['arms'][0]['encoding'],'rows');self.assertIsNotNone(d['arms'][1]['chars'])
    def test_unknown_not_zero(self):
        d=self.data(2);rows=d['arms'][0]['rows'];rows[0][-2:]=[None,None];u,c=w.totals(rows)
        self.assertIsNone(u[3]);self.assertIsNone(u[4]);self.assertEqual(c,[2,1,1])
        d['arms'][1]=None;d['arms'][0]['usage'],d['arms'][0]['coverage']=u,c;self.assertTrue(w.validate(d))
    def test_bad_encoding_private_text_and_terminal(self):
        for fn in (lambda a:a.update(secret='DO_NOT_RELEASE'),lambda a:a['arms'][0].update(rows='raw-model-text'),
                   lambda a:a['arms'][0]['rows'][0].__setitem__(1,'DO_NOT_RELEASE'),
                   lambda a:a['arms'][1]['rows'][0].__setitem__(0,5),
                   lambda a:a['arms'][1]['rows'][0].__setitem__(3,25000),
                   lambda a:a['arms'][1].update(coverage=[1,1,1])):
            a=self.data(2);fn(a)
            with self.assertRaises((TypeError,ValueError,KeyError)):w.validate(a)
        z=w.fit(self.data());z['arms'][1]['rows']+='A'
        with self.assertRaises((TypeError,ValueError)):w.validate(z)
    def test_new_four_only(self):
        for i,c in enumerate(w.CASES):
            arr=list(w.ARMS[::1 if i%2==0 else -1])
            x=dict(kind='native',registration_provenance=dict(prospective_observer=w.TAG,whole_incident_selection=w.SEL),study=dict(model='qwen3.8-flash',arm_flags={a:{'asrs':False} for a in arr},stateful_cdea=True,assignments=[{'case':c,'arms':arr}]))
            self.assertTrue(w.enabled(x));z=copy.deepcopy(x);z['study']['assignments'][0]['arms'].reverse();self.assertFalse(w.enabled(z))
            for val in (None,'anonymous-optional-prerequisite-v1','anonymous-current-scope-contrast-v2','other'):
                z=copy.deepcopy(x);z['registration_provenance']['prospective_observer']=val;self.assertFalse(w.enabled(z))
            for val in ('bogus','',None):
                z=copy.deepcopy(x);z['registration_provenance']['whole_incident_selection']=val;self.assertFalse(w.enabled(z))
            x['study']['assignments'][0]['case']='boutique/startup/51';self.assertFalse(w.enabled(x))
if __name__=='__main__':unittest.main()
