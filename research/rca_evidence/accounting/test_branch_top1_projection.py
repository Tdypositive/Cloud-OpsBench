"""No model, secret, benchmark label, case trace or existing accounting file."""
import json,sys,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import branch_top1_projection as t
import branch_official_summary as s

P={"plan_id":"a"*64,"assignments":[{"case":"fictional/fiction/0","arms":list(t.ARMS)}]}
def fixture(bits,extended=None):
    rows=[];stats=[];states={}
    for a,b in zip(t.ARMS,bits):
        states[P["assignments"][0]["case"],a]="completed"
        k={"arm":a,"case":P["assignments"][0]["case"]};stats.append({**k,"status":"accept"})
        if b is not None:rows.append({**k,"metrics":dict(zip(t.NAMES,b))})
    native={"diagnostics":{"runs":stats},"per_case_metrics":rows}
    old=s.aggregate(P,native,states);return native,old
class Top1(unittest.TestCase):
    def test_top_one_four_states_and_missing(self):
        for a in ((0,0,0),(1,0,0),(0,1,0),(1,1,1),None):
            for b in ((0,0,0),(1,0,0),(0,1,0),(1,1,1),None):
                n,p=fixture((a,b));out=t.validated(t.from_result(P,n,p),p)
                self.assertEqual([tuple(out[k][x] for x in t.NAMES) for k in t.ARMS],
                                 [x or (None,None,None) for x in (a,b)])
    def test_optional_corruption_never_changes_existing_JRA(self):
        for fields in ((True,0,0),(.5,1,0),(-1,0,0),(1,1,0),(2,1,0),("forbidden",1,0)):
            n,p=fixture(((1,0,0),(1,1,1)));old=json.dumps(p);n["per_case_metrics"][0]["metrics"].update(zip(t.NAMES,fields))
            a=t.from_result(P,n,p);self.assertEqual(json.dumps(p),old);self.assertEqual(a[t.ARMS[0]],dict(CA=None,FA=None,JRA=0))
            self.assertEqual(a[t.ARMS[1]],dict(CA=1,FA=1,JRA=1))
    def test_wrong_case_duplicate_unbound_and_malformed_output(self):
        for change in ("case","duplicate"):
            n,p=fixture(((1,0,0),(1,1,1)))
            if change=="case":n["per_case_metrics"][0]["case"]="fictional/outside"
            else:n["per_case_metrics"].append(n["per_case_metrics"][0])
            self.assertEqual(t.from_result(P,n,p),t.missing(p))
        for val in (None,{},[],{"raw":"never-public"}):
            self.assertEqual(t.validated(val,p),t.missing(p))
    def test_non_numeric_parent_rejects_coercions(self):
        _,p=fixture(((1,0,0),(1,1,1)))
        for fake in (True,1.0,"1"):
            m={a:{"CA":fake,"FA":1,"JRA":1} for a in t.ARMS}
            self.assertEqual(t.validated(m,p),t.missing(p))
    def test_missing_before_score_no_effect_old_branch(self):
        with TemporaryDirectory() as z:
            ordinary=s.after_workers(Path(z),Path(z),P);opt=s.after_workers(Path(z),Path(z),P,components=True)
        self.assertEqual(opt.pop("official_top1"),{a:dict(CA=None,FA=None,JRA=None) for a in t.ARMS});self.assertEqual(opt,ordinary)
