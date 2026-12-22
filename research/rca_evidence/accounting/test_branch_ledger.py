"""Synthetic fixtures only. Run: python -m unittest discover -s research/rca_evidence/accounting."""
import base64, copy, hashlib, json, os, subprocess, sys, tempfile, unittest
from types import SimpleNamespace as NS
from pathlib import Path
from branch_ledger import *
from branch_opening import project
from branch_guard import Guard
from github_branch_store import GitHubStore

P="a"*64;Q="b"*64;OLD="f"*64; H="1"*40; SRC="2"*40; C="3"*40
payload={"model":"qwen3.8-flash","messages":[{"role":"user","content":"synthetic fixture"}]}; K=digest(payload)
def fakecut():
    doc={"limit":30_000_000,"batches":[{"identity":{"run":str(20+i),"plan":hex(250+i)[2:].zfill(64),"attempt":1},"rows":[{"charge":i+10,"settled":True},{"charge":RESERVE,"settled":False}]} for i in range(3)]}
    raw=canonical(doc);oid_=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    proofs=[{"owner":b,"repo":REPO,"ref":"refs/heads/"+b,"run":str(20+i),"plan":doc["batches"][i]["identity"]["plan"],"attempt":1,"head_sha":C,"event":"push","workflow_commit":SRC,"workflow_path":".github/workflows/fixture.yml","source_blob":H} for i,b in enumerate([TARGET,SELECT])]
    result=project(raw,C,oid_,proofs)
    return result

def approve(b,p=P,slots=(K,),cap=RESERVE,kind="fixed"):
    return dict(repo=REPO,owner=b,plan=p,study_id=digest([kind,slots]),auth_id=digest([b,p,"synthetic"]),source_commit=SRC,calls=len(slots),batch_cap=cap,reserve=RESERVE,slots=list(slots),kind=kind,model="qwen3.8-flash",timeout=180)

class Mem:
    def __init__(self,cut):
        self.cut=cut;self.op=digest(cut);self.head={b:H for b in OWN};self.docs={};self.config={};self.n=0
        for b in OWN:
            self.docs[b,H]=empty(b,cut,self.op);self.config[b,paths(b)+"activation.json"]={"branch":b,"mode":"active","opening_sha256":self.op,"limits":{"cumulative":CAP[b]}};self.config[b,paths(b)+"opening.json"]=cut
        totals,_=legacy(cut);self.config[TARGET,paths(TARGET)+"activation.json"]["validation_cap_qualification"]={"cutoff_blob":cut["blob"],"opening_sha256":digest(cut),"review_record":"8"*64,"upper":totals[TARGET]["debit"]+totals["unknown"]["debit"]}
    def approve(self,b,a):self.config[b,paths(b)+"approvals/"+a["plan"]+".json"]=a
    def read_config_at(self,b,h,path):return copy.deepcopy(self.config[b,path])
    def read_at(self,b,h,path):assert path==paths(b)+"journal.json";return copy.deepcopy(self.docs[b,h])
    def commit(self,b,h,path,doc):
        if self.head[b]!=h:raise Denied("stale HEAD")
        self.n+=1; nh=("%040x"%self.n);self.docs[b,nh]=copy.deepcopy(doc);self.head[b]=nh;return nh
    def current_head(self,b):return self.head[b]
    def move_other_file(self,b):return self.commit(b,self.head[b],paths(b)+"journal.json",self.docs[b,self.head[b]])
class Endpoint:
    def __init__(self):
        self._client=NS(max_retries=0,_client=NS(follow_redirects=False));self.calls=0;self.pre_return=lambda:None
    def create(self,**_):
        self.calls+=1;self.pre_return();return NS(id="synthetic-"+str(self.calls),model=payload["model"],usage={"charge":17})
budget=NS(MODEL=payload["model"],ENDPOINT="synthetic",REQUEST_RESERVATION=RESERVE,billed_tokens=lambda u:u["charge"])
class T(unittest.TestCase):
    def setUp(self):
        self.cut=fakecut();self.s=Mem(self.cut);self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.hw=Endpoint()
    def attach(self,b,a=None,r="51",h=None):
        a=a or approve(b);self.s.approve(b,a)
        env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+b,GITHUB_RUN_ATTEMPT="1",GITHUB_RUN_ID=r,GITHUB_ACTOR_ID="150166460")
        return Guard(self.s,env=env,head=h or self.s.head[b],plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,budget=budget,receipt_dir=self.temp.name,slot_for_index=lambda i:a["slots"][i])
    def send(self,g,**p):return g(self.hw.create,endpoint="synthetic",timeout=180,payload=p or payload)
    def test_historical_balances(self):
        self.assertEqual(fold(self.s.docs[TARGET,H],self.cut,TARGET,self.s.op)["conservative_cap_occupancy"],2*RESERVE+22)
        self.assertEqual(fold(self.s.docs[SELECT,H],self.cut,SELECT,self.s.op)["conservative_cap_occupancy"],RESERVE+11)
    def test_cross_branch_progress(self):
        a=self.attach(TARGET);b=self.attach(SELECT,r="52",a=approve(SELECT,Q));self.send(b);self.send(a);self.assertEqual(self.hw.calls,2)
        self.assertNotEqual(paths(TARGET),paths(SELECT))
    def test_same_ref_conflict(self):
        g=self.attach(TARGET);self.s.move_other_file(TARGET)
        with self.assertRaises(Denied):self.send(g)
        self.assertEqual(self.hw.calls,0)
    def test_failed_settle_preserves_hold_no_resend(self):
        g=self.attach(TARGET);self.hw.pre_return=lambda:self.s.move_other_file(TARGET)
        self.s.current_head=lambda b: (_ for _ in ()).throw(Denied("remote tail unavailable"))
        with self.assertRaises(Denied):self.send(g)
        with self.assertRaises(Denied):self.send(g)
        self.assertEqual(self.hw.calls,1)
        saved=json.loads(next(Path(self.temp.name).glob("*.json")).read_text()); self.assertEqual(saved["confirmed"]["debit"],17)
        self.assertEqual(fold(self.s.docs[TARGET,self.s.head[TARGET]],self.cut,TARGET,self.s.op)["open_new"],RESERVE)
    def test_reconcile_only_no_second_send(self):
        g=self.attach(TARGET);self.hw.pre_return=lambda:self.s.move_other_file(TARGET)
        self.s.current_head=lambda b: (_ for _ in ()).throw(Denied("remote tail unavailable"))
        with self.assertRaises(Denied):self.send(g)
        rec=json.loads(next(Path(self.temp.name).glob("*.json")).read_text())
        args=lambda:dict(branch=TARGET,expected=self.s.head[TARGET],record=rec,cutover=self.cut,opening=self.s.op)
        with self.assertRaises(Denied):settle_only(self.s,**args(),verify_record=lambda _: False)
        h=settle_only(self.s,**args(),verify_record=lambda r:r==rec)
        self.assertEqual(settle_only(self.s,**args(),verify_record=lambda r:r==rec),h)
        self.assertEqual(self.hw.calls,1);self.assertEqual(fold(self.s.docs[TARGET,h],self.cut,TARGET,self.s.op)["open_new"],0)
    def test_live_guard_reconciles_a_normal_business_commit(self):
        g=self.attach(TARGET);self.hw.pre_return=lambda:self.s.move_other_file(TARGET);self.send(g)
        self.assertEqual(self.hw.calls,1)
        self.assertEqual([e["kind"] for e in self.s.docs[TARGET,g.head]["events"]],["claim","reserve","settle"])
    def test_live_guard_uncertain_already_settled(self):
        g=self.attach(TARGET);original=self.s.commit;written=[]
        def uncertain(b,h,path,doc):
            nh=original(b,h,path,doc);written.append(doc["events"][-1]["kind"])
            if written[-1]=="settle":raise TimeoutError("response lost after acceptance")
            return nh
        self.s.commit=uncertain;self.send(g)
        self.assertEqual(written,["reserve","settle"]);self.assertEqual(self.hw.calls,1)
    def test_native_plan_slots(self):
        a=approve(TARGET,slots=(digest(["frozen arm"]),),kind="native");g=self.attach(TARGET,a)
        self.send(g);self.assertEqual(self.hw.calls,1)
    def test_provider_timeout(self):
        def fail():raise TimeoutError()
        self.hw.pre_return=fail;g=self.attach(SELECT)
        with self.assertRaises(TimeoutError):self.send(g)
        self.assertEqual(fold(self.s.docs[SELECT,self.s.head[SELECT]],self.cut,SELECT,self.s.op)["open_new"],RESERVE)
    def test_no_redirect_or_sdk_retries(self):
        g=self.attach(SELECT);self.hw._client.max_retries=1
        with self.assertRaises(Denied):self.send(g)
        self.assertEqual(self.hw.calls,0)
    def test_no_proven_legacy_upper_blocks_only_validation(self):
        self.s.config[TARGET,paths(TARGET)+"activation.json"].pop("validation_cap_qualification")
        with self.assertRaises(Denied):self.attach(TARGET)
        self.assertEqual(self.s.docs[TARGET,H]["events"],[])
        g=self.attach(SELECT);self.send(g);self.assertEqual(self.hw.calls,1)
    def test_wrong_payload(self):
        g=self.attach(SELECT)
        with self.assertRaises(Denied):self.send(g,model="qwen3.8-flash",messages=[])
        self.assertEqual(self.hw.calls,0)
    def test_repeat_vs_new_authorized_experiment(self):
        g=self.attach(TARGET);self.send(g)
        with self.assertRaises(Denied):self.attach(TARGET,r="52")
        g2=self.attach(TARGET,approve(TARGET,Q),r="52");self.send(g2);self.assertEqual(self.hw.calls,2)
    def test_legacy_replay(self):
        with self.assertRaises(Denied):self.attach(SELECT,approve(SELECT,self.cut["batches"][0]["plan"]))
    def test_caps(self):
        for b in OWN:
            g=self.attach(b,approve(b,cap=RESERVE-1))
            with self.assertRaises(Denied):self.send(g)
        self.assertEqual(self.hw.calls,0)
    def test_unlimited_selective_not_validation(self):
        c=copy.deepcopy(self.cut);c["batches"][0].update(rows=22,settled_debit=29_000_000);c["row_count"]+=20;c["conservative_total"]+=28_999_990
        self.cut=c;self.s=Mem(c);v=self.attach(TARGET);s=self.attach(SELECT,approve(SELECT,Q))
        with self.assertRaises(Denied):self.send(v)
        self.send(s);self.assertEqual(self.hw.calls,1)
    def test_config_owner_and_tampered_opening(self):
        with self.assertRaises(Denied):self.attach(TARGET,approve(SELECT))
        with self.assertRaises(Denied):empty(TARGET,self.cut,"0"*64)
    def test_graphql_ref_cas(self):
        calls=[]
        def tx(method,url,data):
            calls.append((method,url,data))
            return {"data":{"createCommitOnBranch":{"commit":{"oid":C,"parents":{"nodes":[{"oid":H}]}}}}}
        q=GitHubStore(SELECT,"mock",tx);q.commit(SELECT,H,paths(SELECT)+"journal.json",{})
        b=calls[0][2]["variables"]["input"];self.assertEqual(b["expectedHeadOid"],H);self.assertEqual(b["branch"]["branchName"],SELECT);self.assertEqual(len(b["fileChanges"]["additions"]),1)
        with self.assertRaises(Denied):q.commit(TARGET,H,paths(TARGET)+"journal.json",{})
    def test_no_plan_readback_and_negative_markers(self):
        from unittest.mock import patch
        import branch_preflight as pf
        for b in OWN:
            h="2"*40; base="1"*40; ref="refs/heads/"+b; ev=dict(ref=ref,before=base,after=h,forced=False,deleted=False)
            safe=dict(schema=2,mode="accounting-readback",owner=b,parent=base)
            home=paths(b); act=dict(schema=2,mode="active",branch=b,limits={"cumulative":CAP[b]},peer_genesis_commit="3"*40,opening_sha256=self.s.op,legacy_writer_retired=True,authorized_plans={})
            for name,req,ok in [("preflight-request.json",safe,True),("live-request.json",safe,False),("preflight-request.json",{**safe,"plan":P},False),("preflight-request.json",{**safe,"batch_cap":1},False),("preflight-request.json",{**safe,"approval_sha256":P},False),("preflight-request.json",{**safe,"parent":h},False),("preflight-request.json",{**safe,"owner":"other"},False)]:
                permitted={(h,home+name):req,(base,home+"activation.json"):act,(base,home+"opening.json"):self.cut,(base,home+"journal.json"):self.s.docs[b,H]}
                with self.subTest(b=b,name=name,keys=sorted(req)),patch.object(pf,"pinned",side_effect=lambda c,path:permitted[(c,path)]),patch.object(pf,"git",side_effect=lambda command,*args: ((base if command=="rev-parse" else home+name)+"\n").encode()):
                    if ok:
                        r=pf.preflight(REPO,ref,1,150166460,h,ev);self.assertEqual(r["status"],"accounting-readback-only");self.assertEqual((r["writes"],r["provider_calls"],r["registered_plans"],r["journal_events"]),(0,0,0,0))
                    else:
                        with self.assertRaises(Denied):pf.preflight(REPO,ref,1,150166460,h,ev)
    def test_actual_marker_entry(self):
        # Invoke the very script referenced by CI against a genuine two-commit synthetic Git repository.
        entry=str(Path(__file__).with_name("branch_preflight.py")); b=TARGET;d=Path(self.temp.name)
        def git(*args):return subprocess.check_output(["git","-C",str(d),*args],stderr=subprocess.DEVNULL).decode().strip()
        git("init","-q");git("config","user.email","fixture@example.invalid");git("config","user.name","fixture")
        home=d/paths(b);home.mkdir(parents=True);(home/"approvals").mkdir()
        a=approve(b);self.s.approve(b,a)
        for path,obj in self.s.config.items():
            if path[0]==b:(d/path[1]).write_bytes(canonical(obj))
        (home/"journal.json").write_bytes(canonical(self.s.docs[b,H]))
        git("add",".");git("commit","-qm","synthetic opening");parent=git("rev-parse","HEAD")
        (home/"preflight-request.json").write_bytes(canonical(dict(schema=2,mode="offline",owner=b,parent=parent,plan=P,approval_sha256=digest(a))))
        git("add",".");git("commit","-qm","synthetic marker");h=git("rev-parse","HEAD")
        ev=d/"event.json";ev.write_bytes(canonical(dict(ref="refs/heads/"+b,before=parent,after=h,forced=False,deleted=False)))
        env=dict(os.environ,GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+b,GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID="150166460",GITHUB_SHA=h,GITHUB_EVENT_PATH=str(ev),PYTHONDONTWRITEBYTECODE="1")
        out=json.loads(subprocess.check_output([sys.executable,"-B",entry],cwd=d,env=env));self.assertEqual((out["provider_calls"],out["writes"]),(0,0))
        env["GITHUB_REF"]="refs/heads/"+SELECT
        self.assertNotEqual(subprocess.run([sys.executable,"-B",entry],cwd=d,env=env,capture_output=True).returncode,0)
