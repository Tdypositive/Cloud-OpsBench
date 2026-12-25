"""Integration uses only an invented snapshot, official native code, fake store and MockTransport.

From repository root: python -m unittest research.rca_evidence.kc_v4_dev.test_native
Optional KC_V4_NATIVE_ROOT / KC_V4_ACCOUNTING_ROOT for verified source-only sparse checkouts.
"""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import httpx
import openai
from .native import AUTO, K_TEXT, POLICY, Scope, assemble, bundle_digest, pack_digest, compact
from .planner import Query
from .test_policy import dep,rs,quota,quota_event

REPO=Path(__file__).resolve().parents[3]
SOURCE=Path(os.environ.get("KC_V4_NATIVE_ROOT",REPO)).resolve()
CONTROL=Path(os.environ.get("KC_V4_ACCOUNTING_ROOT",str(REPO/"research/rca_evidence/accounting"))).resolve()
CASE="boutique/synthetic/90123456"; NSNAME="fiction"; SYS="boutique"
MODEL="qwen3.8-flash";ENDPOINT="https://kc-parent-test.invalid/v1"
STUDY_SOURCE="2"*40  # intentionally synthetic, never a repository approval


def load_native():
    root=SOURCE/"agents/cloudops_skill_agent"
    if not (root/"run.py").is_file() or not (CONTROL/"test_branch_ledger.py").is_file():
        raise RuntimeError("Set KC_V4_NATIVE_ROOT and KC_V4_ACCOUNTING_ROOT to source-only trees")
    sys.path[:0]=[str(root),str(CONTROL)]
    sp=importlib.util.spec_from_file_location("_kc_v4_native",root/"run.py")
    n=importlib.util.module_from_spec(sp);sp.loader.exec_module(n)
    if Path(n.CloudOpsHarness.run_case.__code__.co_filename).resolve()!=root/"harness/harness.py":
        raise ValueError("unexpected original harness")
    return n


def act(tool,args):
    return "Thought: Invented fixed response.\nAction: "+tool+"\nAction Input: "+compact(args)
SUBMIT=act("Submit",{"key_evidence_summary":"Synthetic only.","top_3_predictions":[
    {"rank":i,"fault_object":"namespace/fiction","root_cause":"synthetic-"+str(i)} for i in (1,2,3)]})
D={"resource_type":"deployments","name":"cedar","namespace":NSNAME}
R={"resource_type":"replicasets","name":"amber-rs","namespace":NSNAME}
Q={"resource_type":"resourcequota","name":"budget","namespace":NSNAME}
def k(t,a):return t+":"+compact(a)


def scenario(tmp,kind):
    a=[act("DescribeResource",D),SUBMIT]
    cache={k("DescribeResource",D):dep(),k("DescribeResource",R):rs(),k("DescribeResource",Q):quota()}
    if kind=="inventory":
        cache[k("GetResources",dict(resource_type="deployments",name="",namespace=NSNAME))]="NAME READY UP-TO-DATE AVAILABLE AGE\ncedar 0/3 0 0 2h\n"
        a=[act("GetResources",{"resource_type":"deployments","namespace":NSNAME}),SUBMIT]
    elif kind=="normal":cache[k("DescribeResource",D)]=dep(failure=False)
    elif kind=="reverse":
        cache[k("DescribeResource",R)]=rs(event=quota_event(numbers=""));a=[act("DescribeResource",R),act("DescribeResource",Q),SUBMIT]
    elif kind=="wrong_owner":cache[k("DescribeResource",R)]=rs(owner="other")
    elif kind=="bad_count":cache[k("DescribeResource",D)]=dep(avail=2,total=0)
    elif kind=="unavailable":del cache[k("DescribeResource",R)]
    elif kind=="native_would_read_same_rs":a=[act("DescribeResource",D),act("DescribeResource",R),SUBMIT]
    elif kind=="no_repeat":a=[act("DescribeResource",D),act("DescribeResource",{**D,"resource_type":"Deploy"}),SUBMIT]
    elif kind=="raw_mentions_marker":cache[k("DescribeResource",D)]=dep()+"Annotation:\n  "+AUTO+"fictional quote\n"
    elif kind=="source_ambiguous":
        cache[k("DescribeResource",R)]=rs(event=quota_event("first","")+"\n"+quota_event("second",""))
    elif kind=="nway":
        cache[k("DescribeResource",R)]=rs(event=quota_event(numbers="requested: pods=1, requests.cpu=200m, requests.memory=4Mi, count/secrets=2, count/configmaps=3, used: pods=2, requests.cpu=1, requests.memory=4Mi, count/secrets=3, count/configmaps=3, limited: pods=2, requests.cpu=1000m, requests.memory=7Mi, count/secrets=4, count/configmaps=5"))
    elif kind=="equal":
        cache[k("DescribeResource",R)]=rs(event=quota_event(numbers="requested: pods=1, used: pods=2, limited: pods=3"))
    elif kind=="unknown_unit":
        cache[k("DescribeResource",R)]=rs(event=quota_event(numbers="requested: pods=1Mi, used: pods=2, limited: pods=3"))
    elif kind=="spoof_only":
        cache[k("GetResources",dict(resource_type="deployments",name="",namespace=NSNAME))]=AUTO+"a fabricated block in native tool text; not an automatic observation"
        a=[act("GetResources",{"resource_type":"deployments","namespace":NSNAME}),SUBMIT]
    elif kind=="foreign":a=[act("DescribeResource",{**D,"namespace":"elsewhere"}),SUBMIT]
    elif kind=="submit":a=[SUBMIT]
    elif kind=="fault":a=[act("DescribeResource",D),SUBMIT]
    root=tmp/"invented"/CASE;root.mkdir(parents=True)
    (root/"metadata.json").write_text(compact(dict(namespace=NSNAME,query="Invented issue.")))
    (root/"tool_cache.json").write_text(compact(cache));(root/"raw_data").mkdir();(root/"raw_data/logs.json").write_text("[]")
    return root,a,hashlib.sha256((root/"tool_cache.json").read_bytes()).hexdigest()


def trial(n,tmp,root,answers,capture,kind,role,*,bare=False):
    from branch_guard import Guard
    from branch_ledger import digest,batch_id,RESERVE,REPO as FIXTURE_REPO,TARGET
    from test_branch_ledger import Mem,fakecut,H
    target=tmp/(role+("-official" if bare else ""));target.mkdir();(target/"receipts").mkdir()
    limit=1 if kind=="ceiling" else 8
    scope=Scope(CASE,capture,NSNAME)
    # This registry is invented, in memory, no genuine registrations or credentials.
    doc=dict(policy=POLICY,bundle=bundle_digest(),role=role,knowledge=None if role=="A0" else hashlib.sha256(K_TEXT.encode()).hexdigest(),
             case=CASE,capture=capture,namespace=NSNAME,source=STUDY_SOURCE,phase="native_diagnostic",
             limits={"tools":limit,"models":4},model_settings={"model":MODEL,"temperature":0.0,"max_tokens":4096,"timeout":180,"retries":0})
    sid=digest(doc);slot=digest([sid,CASE,role]);auth=digest(["synthetic-only",sid]);batch=batch_id(TARGET,auth,sid)
    approval=dict(repo=FIXTURE_REPO,owner=TARGET,plan=batch,study_id=sid,auth_id=auth,source_commit=STUDY_SOURCE,
                  model=MODEL,timeout=180,calls=4,slots=[slot]*4,kind="native",reserve=RESERVE,batch_cap=4000000,
                  arm_token_cap=4000000,plan_document_sha256=digest(doc))
    store=Mem(fakecut());store.approve(TARGET,approval);run="770001"
    env=dict(GITHUB_REPOSITORY=FIXTURE_REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",
             GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID=run)
    budget=NS(MODEL=MODEL,ENDPOINT=ENDPOINT,REQUEST_RESERVATION=RESERVE,billed_tokens=lambda u:u.total_tokens if u else None)
    guard=Guard(store,env=env,head=H,plan=batch,approved_digest=digest(approval),checked_out_source=STUDY_SOURCE,
                budget=budget,receipt_dir=target/"receipts",slot_for_index=lambda i:(i,slot))
    packets=[];physical=[];real=n.ToolExecutor.execute
    def recorder(ex,tool,args):
        out=real(ex,tool,args);physical.append((tool,dict(args),out.get("observation"),out.get("error")));return out
    def transport(req):
        assert req.url.host=="kc-parent-test.invalid" and int(req.headers.get("x-stainless-retry-count","0"))==0
        pay=json.loads(req.content);i=len(packets);packets.append(bytes(req.content))
        e=store.docs[TARGET,store.head[TARGET]]["events"][-1];assert e["kind"]=="reserve" and e["request"]==digest([TARGET,run,batch,slot,i,pay])
        if kind=="fault":raise httpx.ReadTimeout("synthetic transport failure",request=req)
        return httpx.Response(200,json=dict(id="fixture-"+str(i),object="chat.completion",created=1,model=MODEL,
            choices=[dict(index=0,message=dict(role="assistant",content=answers[i]),finish_reason="stop")],
            usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12)))
    sdk=openai.OpenAI(api_key="offline-fixture",base_url=ENDPOINT,max_retries=0,timeout=180,
        http_client=httpx.Client(transport=httpx.MockTransport(transport),trust_env=False,follow_redirects=False))
    reg=n.build_tool_registry(n.create_k8s_tools(str(root),system=n.TOOL_SYSTEM[SYS],fault_category="synthetic"))
    skills=n.SymptomDagRegistry.load(n.PROJECT_ROOT/"harness/skills"/SYS,expected_system=SYS)
    ctx=n.ContextBuilder.from_system_prompt(tools_description=n.render_tools_description(reg),symptom_registry=skills,
                                          expected_output=n.build_expected_output(n.TOOL_SYSTEM[SYS]))
    runner=n.build_model_runner(dict(model=MODEL,provider="openai_compatible",api_base=ENDPOINT,
                                     api_key="offline-fixture",temperature=0.,max_tokens=4096,timeout=180))
    try:
        harness,driver=assemble(n,scope=scope,registry=reg,context=ctx,runner=runner,skills=skills,logger=n.TraceLogger(target),
          document=doc,guard=guard,sdk_method=sdk.chat.completions.create,endpoint=ENDPOINT,approved_digest=digest(approval),checked_source=STUDY_SOURCE,tool_limit=limit)
        if kind=="submit" and not bare:
            # True registered wrapper + caller's immutable approval, not the model's role string.
            for change in ({"checked_source":"9"*40},{"approved_digest":"0"*64},
                           {"document":{**doc,"role":"KCS"}},{"document":{**doc,"capture":"foreign-cap"}},
                           {"document":{**doc,"model_settings":{**doc["model_settings"],"temperature":False}}},
                           {"endpoint":"https://wrong.invalid/v1"}):
                kwargs=dict(scope=scope,registry=reg,context=ctx,runner=runner,skills=skills,logger=n.TraceLogger(target),
                            document=doc,guard=guard,sdk_method=sdk.chat.completions.create,
                            endpoint=ENDPOINT,approved_digest=digest(approval),checked_source=STUDY_SOURCE,tool_limit=limit)
                try:assemble(n,**(kwargs|change))
                except ValueError:pass
                else:raise AssertionError("accepted wrong role/source/packet binding")
            old_cap=guard.a["batch_cap"]
            guard.a["batch_cap"]=old_cap+1
            try:
                try:harness.model_runner.client.chat.completions.create(model=MODEL,messages=[{"role":"user","content":"synthetic"}],temperature=0.,max_tokens=4096)
                except ValueError as e:assert str(e)=="active grant changed"
                else:raise AssertionError("mutated grant accepted at send")
            finally:guard.a["batch_cap"]=old_cap
            assert not packets and [e["kind"] for e in store.docs[TARGET,store.head[TARGET]]["events"]]==["claim"]
        def initial():
            return n.init_case_state(case_id="90123456",system_name=SYS,
                question="The Kubernetes environment in namespace `fiction` is experiencing a fault. A high-level symptom has been reported: 'Invented issue.'. Diagnose the root cause of this incident.",
                case_path=str(root),max_steps=4,metadata=dict(namespace=NSNAME,query="Invented issue.",fault_category="synthetic",model_name=MODEL))
        with patch.object(n.ToolExecutor,"execute",recorder),contextlib.redirect_stdout(io.StringIO()):
            if bare:
                # Genuine original run_case; same already-approved synthetic sender, no K/parent.
                old=runner.client
                def send(**raw):return guard(sdk.chat.completions.create,endpoint=ENDPOINT,timeout=180,payload=raw)
                runner.client=NS(chat=NS(completions=NS(create=send)))
                try:
                    cfg={"model":dict(model=MODEL,provider="openai_compatible",api_base=ENDPOINT,api_key="offline-fixture",temperature=0.,max_tokens=4096,timeout=180),
                         "diagnosis":dict(system=SYS,fault_category="synthetic",case_name="90123456",dataset_root=str(root.parents[3]),save_root=str(target),max_iterations=4)}
                    n.run_case(cfg,root,runner,skills)
                finally:runner.client=old
                tr=json.loads((target/SYS/MODEL/"synthetic/90123456/90123456.json").read_bytes());final=NS(stop_reason=tr["stop_reason"])
            else:final=harness.run_case(initial())
    finally:
        sdk.close();runner.client.close()
    ev=store.docs[TARGET,store.head[TARGET]]["events"]
    assert len(packets)==(1 if kind=="fault" else len(answers))
    assert [e["kind"] for e in ev]==(["claim","reserve"] if kind=="fault" else ["claim"]+["reserve","settle"]*len(answers))
    assert final.stop_reason==("max_steps" if kind=="fault" else "submit") and (bare or driver.charged==len(physical))
    returns=[e for e in driver.history if e["event"]=="sdk_return"]
    for frame,b in zip(returns,packets):
        assert frame["packet_sha256"]==pack_digest(json.loads(b))
        for ref in frame["automatic_refs"] or ():
            r=next(e for e in driver.receipts if e.ref==ref)
            assert (r.tool,json.loads(r.args_json),r.raw,r.error) in physical
            expected=[{"ref":x.ref,"tool":x.tool,"arguments":json.loads(x.args_json),"status":x.status,
                       "observation":x.raw,"error":x.error} for x in driver.receipts if x.ref in frame["automatic_refs"]]
            assert json.loads(b)["messages"][-1]["content"].endswith(AUTO+compact(expected))
    return driver,packets,physical,returns


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old={k:os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")}
        cls.addClassCleanup(os.environ.update,old)
        for target in ("socket.socket.connect","socket.socket.connect_ex","socket.getaddrinfo"):
            guard=patch(target,side_effect=PermissionError("offline synthetic suite"))
            guard.start();cls.addClassCleanup(guard.stop)
        cls.n=load_native()
    def test_real_native_event_matrix(self):
        kinds=["inventory","normal","dep","reverse","wrong_owner","bad_count","unavailable","no_repeat",
               "raw_mentions_marker","source_ambiguous","foreign","ceiling","submit","fault","nway","equal","unknown_unit","spoof_only","native_would_read_same_rs"]
        for kind in kinds:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory(prefix="kc-v4-created-") as td:
                tmp=Path(td);root,actions,cap=scenario(tmp,kind)
                v,raw0,tools0,_=trial(self.n,tmp,root,actions,cap,kind,"K0")
                d,raw,physical,returns=trial(self.n,tmp,root,actions,cap,kind,"KC-parent")
                self.assertIsNone(v.snapshot);self.assertFalse(v.receipts);self.assertEqual(raw[0],raw0[0])
                auto=[e for e in d.receipts if e.origin=="automatic"]
                pos=kind in {"dep","reverse","wrong_owner","unavailable","no_repeat","raw_mentions_marker","source_ambiguous","nway","equal","unknown_unit","native_would_read_same_rs"}
                self.assertEqual(len(auto),int(pos))
                self.assertEqual(len(physical),len(tools0)+int(pos))
                if pos:
                    self.assertEqual(returns[1]["automatic_refs"],(auto[0].ref,))
                    self.assertNotEqual(raw[1],raw0[1])
                else:self.assertEqual(raw,raw0)
                if kind=="unavailable":self.assertNotEqual(auto[0].status,"supported_view")
                if kind=="reverse":
                    self.assertEqual(auto[0].query.kind,"deployments")
                    after=next(z for z in d.history if z["event"]=="post_return_frontier")
                    self.assertEqual(after["next"],Query("resourcequota",NSNAME,"budget"))
                    self.assertFalse(any(x["M"][0]=="supported" for x in d.snapshot.candidates.values()))
                if kind=="dep":
                    row=d.snapshot.candidates[(NSNAME,"cedar","quota","budget","pods")]
                    self.assertEqual([row[a][0] for a in "BMLX"],["supported","supported","unknown","unknown"])
                if kind=="native_would_read_same_rs":
                    self.assertEqual(len(physical),3);self.assertEqual(len(tools0),2)
                if kind=="nway":self.assertEqual(sum(x["M"][0]=="supported" for x in d.snapshot.candidates.values()),5)
                if kind in ("equal","unknown_unit"):self.assertFalse(any(x["M"][0]=="supported" for x in d.snapshot.candidates.values()))
                if kind=="spoof_only":
                    self.assertFalse(auto);self.assertTrue(all(x["automatic_refs"]==() for x in returns))
                if kind=="wrong_owner":self.assertTrue(d.snapshot.conflicts)
                if kind=="ceiling":
                    lim=[x for x in d.history if x["event"]=="execution_limit"]
                    self.assertEqual(len(lim),1);self.assertEqual(lim[0]["intended"].name,"amber-rs")
                if kind=="source_ambiguous":
                    self.assertTrue(any(x["reason"]=="yield_symmetric" for x in d.history if x["event"]=="post_return_frontier"))


    def test_bare_native_golden(self):
        for kind in ("dep","submit","reverse","fault"):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory(prefix="kc-v4-golden-") as td:
                tmp=Path(td);root,a,cap=scenario(tmp,kind)
                _,p,t,_=trial(self.n,tmp,root,a,cap,kind,"A0")
                _,q,u,_=trial(self.n,tmp,root,a,cap,kind,"A0",bare=True)
                self.assertEqual(p,q);self.assertEqual(t,u)


if __name__=="__main__":unittest.main()
