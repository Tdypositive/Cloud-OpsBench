"""Only invented snapshots + the immutable native harness, real Guard and SDK into MockTransport."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import httpx
import openai
from ..kc_v4_dev import native as p
from ..kc_v4_dev import test_native as f
from ..kc_v4_dev.test_policy import dep,rs,quota
from . import bridge as b

HEAD="NAME READY UP-TO-DATE AVAILABLE AGE"
ZERO="cedar 0/3 0 0 4h"
OK="lilac 2/2 2 2 2d3h"
TABLE=HEAD+"\n"+ZERO+"\n"+OK
GET={"resource_type":"deployments","namespace":f.NSNAME}
INVENTORY=f.act("GetResources",GET)
def table(*rows):return "\n".join([HEAD,*rows])
def getkey(args):
    args=dict(args)
    if isinstance(args.get("label_selector"),str):args["label_selector"]=args["label_selector"].strip()
    return f.k("GetResources",dict(resource_type="deployments",name=args.get("name",""),namespace=args["namespace"])|
               {k:v for k,v in args.items() if k in ("output_wide","show_labels","output_yaml","label_selector") and v})
def desc(q):return f.act("DescribeResource",q)
def scenarios():
    # (name, full text, description, observations before/after the listing, cap, number of bridge reads)
    cases=[]
    def add(name,full=TABLE,detail=None,before=(),after=(),cap=8,extra=(),want=0,kind="synthetic",listing=GET):
        cases.append((name,full,dep() if detail is None else detail,before,after,cap,extra,want,kind,listing))
    add("qualified_failure",want=1);add("normal_rollout",detail=dep(failure=False),want=1)
    add("unsupported_description",detail="Transaction failed; field unknown.",want=1)
    add("native_tool_unavailable",detail=False,want=1)
    add("subsequent_relevant",after=(desc(f.Q),),want=1)
    add("subsequent_irrelevant",after=(f.act("GetResources",{**GET,"resource_type":"services"}),),want=1)
    add("native_would_read_same",after=(desc(f.D),),want=1)
    add("repeated_full",after=(INVENTORY,),want=1)
    add("external_limit_after_selection",cap=1)
    add("no_rows",full=HEAD);add("no_deficit",full=table(OK));add("zero_desired",full=table("cedar 0/0 0 0 0s",OK))
    add("partial",full=table("cedar 1/3 2 1 4h",OK));add("two_deficits",full=table(ZERO,"lilac 1/2 1 1 3h"))
    add("duplicate_row",full=table(ZERO,ZERO));add("truncated",full="NAME READY\ncedar 0/3")
    add("invalid_relations",full=table("cedar 0/3 0 1 4h",OK))
    add("foreign_scope",listing={**GET,"namespace":"elsewhere"})
    add("unregistered_kind",listing={**GET,"resource_type":"deply"})
    add("wide_view",listing={**GET,"output_wide":True})
    add("yaml_view_native_v2",listing={**GET,"output_yaml":True},kind="codedefect")
    add("standard_native_v2",kind="codedefect",want=1)
    add("narrow_not_positive",listing={**GET,"name":"cedar"},full=table(ZERO))
    for mode,args in [("named",{"name":"cedar"}),("selector",{"label_selector":"app=cedar"})]:
        q=GET|args
        add(mode+"_target_contradiction",before=(f.act("GetResources",q),),extra=((q,table("cedar 3/3 3 3 4h")),))
    for nm,row in [("lilac","lilac 0/2 0 0 2d3h"),("new","new 1/2 1 1 3h")]:
        q=GET|{"name":nm};add("other_deficit_"+nm,before=(f.act("GetResources",q),),extra=((q,table(row)),))
    for label,q,row in [
        ("narrow_omits_target",GET|{"label_selector":"app=lilac"},table(OK)),
        ("wrong_namespace",GET|{"name":"cedar","namespace":"elsewhere"},table("cedar 3/3 3 3 4h")),
        ("mismatched_named",GET|{"name":"lilac"},table("cedar 3/3 3 3 4h")),
        ("bad_filtered",GET|{"name":"cedar"},"NAME READY\ncedar 3/3"),
        ("illegal_selector",GET|{"label_selector":"a=b=c"},table("cedar 3/3 3 3 4h"))]:
        add(label,before=(f.act("GetResources",q),),extra=((q,row),),want=1)
    for alias in ("Deployment","DEPLOYMENTS","Deploy"):
        add("previous_failed_"+alias,before=(desc(f.D|{"resource_type":alias}),),detail=False)
    add("extra_input_ignored_success",before=(desc(f.D|{"show_labels":False}),),detail=dep(failure=False))
    add("extra_input_ignored_failure",before=(desc(f.D|{"resource_type":"Deploy","numeric":12}),),detail=False)
    q=GET|{"name":"cedar","show_uid":False}
    add("ignored_narrow_arg_veto",before=(f.act("GetResources",q),),extra=((q,table("cedar 3/3 3 3 4h")),))
    for tag,flag in [("whitespace_selector",{"label_selector":" "}),("null_flag",{"show_labels":None}),("numeric_flag",{"output_wide":0})]:
        q=GET|{"name":"cedar"}|flag
        add(tag+"_prior_veto",before=(f.act("GetResources",q),),extra=((q,table("cedar 3/3 3 3 4h")),))
        add(tag+"_not_new_positive",listing=GET|flag)
    add("ignored_arg_not_new_positive",listing=GET|{"unknown":None})
    add("already_parent_evidence",before=(desc(f.D),))
    add("parent_conflict",before=(desc(f.D),),extra=(("rs",rs(owner="other")),))
    add("parent_tie",before=(desc(f.D),),extra=(("rs",rs(event=f.quota_event("first","")+"\n"+f.quota_event("second",""))),))
    # Different workload Y already has parent interest; do not diagnose X from the table.
    other=f.D|{"name":"ash"};add("other_parent_hypotheses",before=(desc(other),),extra=((("desc",other),dep(n="ash",rs="ash-rs")),))
    return cases


def simulate(n,base,trial,enabled):
    from branch_guard import Guard
    from branch_ledger import digest,batch_id,RESERVE,REPO,TARGET
    from test_branch_ledger import Mem,fakecut,H
    key,root,answers,capture,tool_cap,category=trial
    label={None:"frozen-parent",False:"explicit-off",True:"explicit-on"}[enabled]
    out=base/label;out.mkdir();(out/"receipts").mkdir()
    scope=p.Scope(f.CASE,capture,f.NSNAME)
    doc=dict(role="KC-parent",policy=p.POLICY,bundle=p.bundle_digest(),knowledge=hashlib.sha256(p.K_TEXT.encode()).hexdigest(),
             case=scope.incident,capture=capture,namespace=scope.namespace,source=f.STUDY_SOURCE,phase="native_diagnostic",
             limits=dict(tools=tool_cap,models=4),model_settings=dict(model=f.MODEL,temperature=0.0,max_tokens=4096,timeout=180,retries=0))
    if enabled is not None:doc["inventory_ablation"]=dict(version=b.VERSION,bundle=b.bundle(),enabled=enabled)
    sid=digest(doc);slot=digest([sid,scope.incident,doc["role"]]);auth=digest(["fictitious-bridge",sid]);bid=batch_id(TARGET,auth,sid)
    grant=dict(repo=REPO,owner=TARGET,plan=bid,study_id=sid,auth_id=auth,source_commit=f.STUDY_SOURCE,model=f.MODEL,timeout=180,
               calls=4,slots=[slot]*4,kind="native",reserve=RESERVE,batch_cap=4000000,arm_token_cap=4000000,plan_document_sha256=sid)
    store=Mem(fakecut());store.approve(TARGET,grant);run="770002"
    budget=NS(MODEL=f.MODEL,ENDPOINT=f.ENDPOINT,REQUEST_RESERVATION=RESERVE,billed_tokens=lambda u:u.total_tokens if u else None)
    env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID=run)
    guard=Guard(store,env=env,head=H,plan=bid,approved_digest=digest(grant),checked_out_source=f.STUDY_SOURCE,budget=budget,receipt_dir=out/"receipts",slot_for_index=lambda i:(i,slot))
    packets=[];physical=[];real=n.ToolExecutor.execute
    def trace(ex,t,a):
        z=real(ex,t,a);physical.append((t,dict(a),z.get("observation"),z.get("error")));return z
    def respond(req):
        i=len(packets);payload=json.loads(req.content);packets.append(bytes(req.content))
        e=store.docs[TARGET,store.head[TARGET]]["events"][-1]
        assert e["kind"]=="reserve" and e["request"]==digest([TARGET,run,bid,slot,i,payload])
        assert req.url.host=="kc-parent-test.invalid" and req.headers.get("x-stainless-retry-count","0")=="0"
        return httpx.Response(200,json=dict(id="synthetic-"+str(i),object="chat.completion",created=1,model=f.MODEL,
            choices=[dict(index=0,message=dict(role="assistant",content=answers[i]),finish_reason="stop")],
            usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12)))
    sdk=openai.OpenAI(api_key="fixture",base_url=f.ENDPOINT,max_retries=0,timeout=180,
        http_client=httpx.Client(transport=httpx.MockTransport(respond),trust_env=False,follow_redirects=False))
    reg=n.build_tool_registry(n.create_k8s_tools(str(root),system=n.TOOL_SYSTEM[f.SYS],fault_category=category))
    skills=n.SymptomDagRegistry.load(n.PROJECT_ROOT/"harness/skills"/f.SYS,expected_system=f.SYS)
    ctx=n.ContextBuilder.from_system_prompt(tools_description=n.render_tools_description(reg),symptom_registry=skills,expected_output=n.build_expected_output(n.TOOL_SYSTEM[f.SYS]))
    runner=n.build_model_runner(dict(model=f.MODEL,provider="openai_compatible",api_base=f.ENDPOINT,api_key="fixture",temperature=0.,max_tokens=4096,timeout=180))
    opts=dict(scope=scope,registry=reg,context=ctx,runner=runner,skills=skills,logger=n.TraceLogger(out),document=doc,guard=guard,sdk_method=sdk.chat.completions.create,
              endpoint=f.ENDPOINT,approved_digest=digest(grant),checked_source=f.STUDY_SOURCE,tool_limit=tool_cap)
    try:
        if key=="qualified_failure" and enabled is not None:
            variants=[{k:v for k,v in doc.items() if k!="inventory_ablation"}]
            for change in ({"enabled":int(enabled)},{"enabled":not enabled},{"bundle":"f"*64},{"version":"unreviewed"},{"bad":1}):
                variants.append(doc|{"inventory_ablation":doc["inventory_ablation"]|change})
            for bad in variants:
                try:b.assemble(n,**(opts|{"document":bad}))
                except ValueError:pass
                else:raise AssertionError("cross-wired approval or unsupported mode accepted")
        h,d=(p.assemble if enabled is None else b.assemble)(n,**opts)
        state=n.init_case_state(case_id="90123456",system_name=f.SYS,question="Invented diagnostic.",case_path=str(root),max_steps=4,
            metadata=dict(namespace=f.NSNAME,query="Invented diagnostic.",fault_category=category,model_name=f.MODEL))
        with patch.object(n.ToolExecutor,"execute",trace),contextlib.redirect_stdout(io.StringIO()):
            fin=h.run_case(state)
    finally:sdk.close();runner.client.close()
    assert fin.stop_reason=="submit" and len(packets)==len(answers),(fin.stop_reason,len(packets),len(answers),d.history)
    assert [e["kind"] for e in store.docs[TARGET,store.head[TARGET]]["events"]]==["claim"]+["reserve","settle"]*len(packets)
    assert d.charged==len(physical)
    returns=[x for x in d.history if x["event"]=="sdk_return"]
    for e,wire in zip(returns,packets,strict=True):
        packet=json.loads(wire);assert packet["messages"][0]=={"role":"system","content":p.K_TEXT}
        assert e["packet_sha256"]==p.pack_digest(packet) and e["automatic_refs"] is not None
        auto=[r for r in d.receipts if r.ref in e["automatic_refs"]]
        if auto:
            assert all((r.tool,json.loads(r.args_json),r.raw,r.error) in physical for r in auto)
            tail=[dict(ref=r.ref,tool=r.tool,arguments=json.loads(r.args_json),status=r.status,observation=r.raw,error=r.error) for r in auto]
            assert packet["messages"][1]["content"].endswith(p.AUTO+p.compact(tail))
    return d,packets,physical,returns


class NativeBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for target in ("socket.socket.connect","socket.socket.connect_ex","socket.getaddrinfo"):
            guard=patch(target,side_effect=PermissionError("offline synthetic suite"));guard.start();cls.addClassCleanup(guard.stop)
        old={k:os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")};cls.addClassCleanup(os.environ.update,old)
        cls.n=f.load_native()

    def test_registered_three_way(self):
        for key,full,detail,before,after,cap,extra,want,kind,listing in scenarios():
            with self.subTest(key=key),tempfile.TemporaryDirectory(prefix="kc-v4-created-") as td:
                t=Path(td);root=t/"invented"/f.CASE;root.mkdir(parents=True)
                (root/"raw_data").mkdir();(root/"raw_data/logs.json").write_text("[]")
                (root/"metadata.json").write_text(p.compact(dict(namespace=f.NSNAME,query="Invented diagnostic.")))
                cache={getkey(listing):full,f.k("DescribeResource",f.R):rs(),f.k("DescribeResource",f.Q):quota()}
                if detail is not False:cache[f.k("DescribeResource",f.D)]=detail
                for q,val in extra:
                    if q=="rs":cache[f.k("DescribeResource",f.R)]=val
                    elif isinstance(q,tuple):cache[f.k("DescribeResource",q[1])]=val
                    else:cache[getkey(q)]=val
                (root/"tool_cache.json").write_text(p.compact(cache))
                capture=hashlib.sha256((root/"tool_cache.json").read_bytes()).hexdigest()
                answers=[*before,f.act("GetResources",listing),*after,f.SUBMIT]
                trial=(key,root,answers,capture,cap,kind)
                ref,off,on=[simulate(self.n,t,trial,v) for v in (None,False,True)]
                self.assertEqual(ref[1:],off[1:]);self.assertEqual(ref[0].history,off[0].history)
                self.assertEqual(ref[0].snapshot,off[0].snapshot)
                d,w,phys,returns=on;self.assertEqual(w[0],off[1][0])
                intents=[h for h in d.history if h["event"]=="bridge_intent"]
                posts=[h for h in d.history if h["event"]=="bridge_post_return"]
                self.assertEqual(len(intents),want+int(key=="external_limit_after_selection"))
                self.assertEqual(len(posts),want)
                if not want:
                    self.assertEqual(w,off[1]);self.assertEqual(phys,off[2]);self.assertEqual(d.snapshot,off[0].snapshot)
                    if intents:self.assertTrue(any(h["event"]=="bridge_dispatch_limit" for h in d.history))
                    continue
                ix=len(before)+1;self.assertEqual(w[:ix],off[1][:ix]);self.assertEqual(len(returns[ix]["automatic_refs"]),1)
                rec=next(r for r in d.receipts if r.ref==returns[ix]["automatic_refs"][0]);self.assertEqual(rec.query,b.Query("deployments","fiction","cedar"))
                self.assertEqual(rec.origin,"automatic");self.assertEqual(rec.ref,intents[0]["after_native"]+1)
                # The actual wire packet at divergence differs solely by the true projected receipt.
                k=json.loads(w[ix]);u=k["messages"][1]["content"];self.assertIn(p.AUTO,u);k["messages"][1]["content"]=u.rsplit(p.AUTO,1)[0]
                self.assertEqual(p.compact(k).encode(),off[1][ix])
                if key in ("normal_rollout","unsupported_description","native_tool_unavailable"):
                    self.assertIsNone(posts[0]["next"]);self.assertFalse(d.snapshot.candidates)
                elif key=="subsequent_relevant":
                    self.assertEqual(posts[0]["next"],b.Query("replicasets","fiction","amber-rs"))
                    self.assertEqual([r.query.kind for r in d.receipts if r.origin=="automatic"],["deployments","replicasets"])
                    self.assertEqual([len(x["automatic_refs"]) for x in returns],[0,1,2])
                    self.assertTrue(any(h["M"][0]=="supported" for h in d.snapshot.candidates.values()))
                    self.assertFalse(any(h[a][0]!="unknown" for h in d.snapshot.candidates.values() for a in "LX"))
                else:
                    self.assertEqual(posts[0]["next"],b.Query("replicasets","fiction","amber-rs"))
                    self.assertEqual(len([x for x in d.receipts if x.origin=="automatic"]),1)
                    self.assertFalse(any(h["M"][0]=="supported" for h in d.snapshot.candidates.values()))
                if key=="native_would_read_same":
                    # Harmful displacement: the parent's duplicate rule and external tool count
                    # are unchanged, but the second informative edge is now lost before Submit.
                    self.assertEqual(len(phys),3);self.assertEqual(len(off[2]),3)
                    self.assertEqual([(r.origin,r.query.kind if r.query else r.tool) for r in off[0].receipts],
                                     [("native","GetResources"),("native","deployments"),("automatic","replicasets")])
                    self.assertEqual([(r.origin,r.query.kind if r.query else r.tool) for r in d.receipts],
                                     [("native","GetResources"),("automatic","deployments"),("native","deployments")])
                    self.assertTrue(any(h["M"][0]=="supported" for h in off[0].snapshot.candidates.values()))
                    self.assertTrue(all(h["M"][0]=="unknown" for h in d.snapshot.candidates.values()))
                    self.assertEqual([len(z["automatic_refs"]) for z in off[3]],[0,0,1])
                    self.assertEqual([len(z["automatic_refs"]) for z in returns],[0,1,1])

    def test_projection_matrix(self):
        base=b.inventory(TABLE);self.assertEqual(b.unique_target([base,dict(reversed(list(base.items())))],[]),"cedar")
        for raw in ("",HEAD+"\na 01/2 0 0 3h",HEAD+"\na 0/2 0 0 fast",HEAD+"\na 0/2 3 0 3m",HEAD+"\na 0/2 0 1 3h",HEAD+"\na 0/2 0 0 3h extra",TABLE+"\n"+ZERO,TABLE.replace("UP-TO-DATE","UPDATED")):
            self.assertIsNone(b.inventory(raw))
        for r in ("0/2 0 0","1/2 2 1","2/2 1 2"):
            for other in ("lilac","unseen"):
                narrow=b.inventory(table(other+" "+r+" 1h"))
                for name in (None,other):
                    self.assertIsNone(b.unique_target([base],[(name,narrow)]))
        for old in (None,{},b.inventory(table(ZERO)),b.inventory(table(OK))):
            for history in ([base,old],[old,base]):self.assertIsNone(b.unique_target(history,[]))
        self.assertEqual(b.unique_target([base],[(None,{}),("absent",b.inventory(table(OK)))]),"cedar")
