"""Offline synthetic tests. No production grant or external endpoint."""
import contextlib
import copy
from dataclasses import replace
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
from ..kc_v4_bridge import bridge as b
from ..kc_v4_bridge.test_bridge import GET,INVENTORY,TABLE,desc,getkey
from . import handoff as h2

def simulate(n,base,trial,enabled):
    from branch_guard import Guard
    from branch_ledger import digest,batch_id,RESERVE,REPO,TARGET
    from test_branch_ledger import Mem,fakecut,H
    key,root,answers,capture,tool_cap,category=trial
    label={None:"frozen-r1",False:"explicit-off",True:"explicit-on"}[enabled]
    out=base/label;out.mkdir();(out/"receipts").mkdir()
    scope=p.Scope(f.CASE,capture,f.NSNAME)
    doc=dict(role="KC-parent",policy=p.POLICY,bundle=p.bundle_digest(),knowledge=hashlib.sha256(p.K_TEXT.encode()).hexdigest(),
             case=scope.incident,capture=capture,namespace=scope.namespace,source=f.STUDY_SOURCE,phase="native_diagnostic",
             limits=dict(tools=tool_cap,models=4),model_settings=dict(model=f.MODEL,temperature=0.0,max_tokens=4096,timeout=180,retries=0))
    doc["inventory_ablation"]=dict(version=b.VERSION,bundle=b.bundle(),enabled=True)
    if enabled is not None:doc["deferred_handoff"]=dict(version=h2.VERSION,bundle=h2.bundle(),enabled=enabled)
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
        if key=="no_successful_delivery" and i==1:
            raise httpx.ReadTimeout("synthetic response lost after the projected D reached transport",request=req)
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
        if key=="repeat" and enabled is not None:
            variants=[{k:v for k,v in doc.items() if k!="deferred_handoff"}]
            for change in ({"enabled":int(enabled)},{"enabled":not enabled},{"bundle":"f"*64},{"version":"unreviewed"},{"bad":1}):
                variants.append(doc|{"deferred_handoff":doc["deferred_handoff"]|change})
            for bad in variants:
                try:h2.assemble(n,**(opts|{"document":bad}))
                except ValueError:pass
                else:raise AssertionError("cross-wired handoff approval or unsupported mode accepted")
        h,d=(b.assemble if enabled is None else h2.assemble)(n,**opts)
        state=n.init_case_state(case_id="90123456",system_name=f.SYS,question="Invented diagnostic.",case_path=str(root),max_steps=4,
            metadata=dict(namespace=f.NSNAME,query="Invented diagnostic.",fault_category=category,model_name=f.MODEL))
        with patch.object(n.ToolExecutor,"execute",trace),contextlib.redirect_stdout(io.StringIO()):
            fin=h.run_case(state)
    finally:sdk.close();runner.client.close()
    failed=key=="no_successful_delivery"
    assert fin.stop_reason==("max_steps" if failed else "submit") and len(packets)==(2 if failed else len(answers))
    if key=="legal_internal_then_repeat":assert fin.history[1].action_type=="internal" and not fin.history[1].error
    if key=="invalid_then_repeat":assert fin.history[1].action_type=="invalid"
    events=[e["kind"] for e in store.docs[TARGET,store.head[TARGET]]["events"]]
    assert events==(["claim","reserve","settle","reserve"] if failed else ["claim"]+["reserve","settle"]*len(packets))
    assert d.charged==len(physical)
    returns=[x for x in d.history if x["event"]=="sdk_return"]
    if failed:
        assert len(returns)==1 and returns[0]["automatic_refs"]==() and guard.poisoned
        assert len(d.receipts)==2 and d.receipts[-1].origin=="automatic"
        # Its outgoing second request contained D; it cannot certify a successful
        # return or a subsequent real model choice. Preserve the unknown reserve.
        assert json.loads(packets[-1])["messages"][-1]["content"].endswith(d.last_projection[2])
    for e,wire in zip(returns,packets[:-1] if failed else packets,strict=True):
        packet=json.loads(wire);assert packet["messages"][0]=={"role":"system","content":p.K_TEXT}
        assert e["packet_sha256"]==p.pack_digest(packet) and e["automatic_refs"] is not None
        auto=[r for r in d.receipts if r.ref in e["automatic_refs"]]
        if auto:
            assert all((r.tool,json.loads(r.args_json),r.raw,r.error) in physical for r in auto)
            tail=[dict(ref=r.ref,tool=r.tool,arguments=json.loads(r.args_json),status=r.status,observation=r.raw,error=r.error) for r in auto]
            assert packet["messages"][1]["content"].endswith(p.AUTO+p.compact(tail))
    return d,packets,physical,returns


def conditions():
    native=desc(f.D);readq=desc(f.Q)
    return [
        ("repeat",[INVENTORY,native,f.SUBMIT],8,"failure",1),
        ("physical_alias",[INVENTORY,desc(f.D|{"resource_type":"Deploy"}),f.SUBMIT],8,"failure",1),
        ("physical_filtered_arguments",[INVENTORY,desc(f.D|{"extra_native_display":False}),f.SUBMIT],8,"failure",1),
        ("old_physical_rs_success",[desc(f.R|{"show_labels":False}),INVENTORY,native,f.SUBMIT],8,"failure",0),
        ("old_physical_rs_failed",[desc(f.R|{"resource_type":"RS","show_labels":False}),INVENTORY,native,f.SUBMIT],8,"rs_unavailable",0),
        ("duplicate_twice",[INVENTORY,native,native,f.SUBMIT],8,"failure",1),
        ("no_extra_budget",[INVENTORY,native,f.SUBMIT],3,"failure",0),
        ("limit_before_native_repeat",[INVENTORY,native,f.SUBMIT],2,"failure",0),
        ("no_successful_delivery",[INVENTORY,native,f.SUBMIT],8,"failure",0),
        ("direct_submit",[INVENTORY,f.SUBMIT],8,"failure",0),
        ("ordinary_progress",[INVENTORY,readq,f.SUBMIT],8,"failure",0),
        ("unrelated_native_then_repeat",[INVENTORY,f.act("GetResources",GET|{"resource_type":"services"}),native,f.SUBMIT],8,"failure",0),
        ("legal_internal_then_repeat",[INVENTORY,f.act("SelectSymptom",{"symptom_id":"pending_or_unschedulable_pod"}),native,f.SUBMIT],8,"failure",0),
        ("invalid_then_repeat",[INVENTORY,"no parseable model action",native,f.SUBMIT],8,"failure",0),
        ("invalid_submit_then_repeat",[INVENTORY,f.act("Submit",{"wrong":"format"}),native,f.SUBMIT],8,"failure",0),
        ("foreign_natively_identical_text",[INVENTORY,desc(f.D|{"namespace":"another"}),f.SUBMIT],8,"failure",0),
        ("other_name",[INVENTORY,desc(f.D|{"name":"palm"}),f.SUBMIT],8,"failure",0),
        ("legal_unparsed_r1",[INVENTORY,native,f.SUBMIT],8,"unparsed",0),
        ("legal_healthy_r1",[INVENTORY,native,f.SUBMIT],8,"rollout",0),
        ("failed_lookup",[INVENTORY,native,f.SUBMIT],8,"unavailable",0),
        ("ordinary_parent_no_bridge",[native,f.SUBMIT],8,"failure",0),
        ("rs_returns_wrong_owner",[INVENTORY,native,f.SUBMIT],8,"wrong_owner",1),
        ("rs_unavailable",[INVENTORY,native,f.SUBMIT],8,"rs_unavailable",1),
    ]


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for target in ("socket.socket.connect","socket.socket.connect_ex","socket.getaddrinfo"):
            block=patch(target,side_effect=PermissionError("offline"));block.start();cls.addClassCleanup(block.stop)
        old={k:os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")};cls.addClassCleanup(os.environ.update,old)
        cls.n=f.load_native()

    def test_grounded_second_turn(self):
        for key,answers,cap,kind,expect in conditions():
            with self.subTest(key=key),tempfile.TemporaryDirectory(prefix="kc-v4-created-") as td:
                t=Path(td);root=t/"invented"/f.CASE;root.mkdir(parents=True);(root/"raw_data").mkdir()
                (root/"raw_data/logs.json").write_text("[]");(root/"metadata.json").write_text(p.compact(dict(namespace=f.NSNAME,query="Invented diagnostic.")))
                val=dep(failure=False) if kind=="rollout" else "unparsed display" if kind=="unparsed" else dep()
                cache={getkey(GET):TABLE,f.k("DescribeResource",f.Q):quota(),f.k("DescribeResource",f.D|{"namespace":"another"}):val,
                       f.k("DescribeResource",f.D|{"name":"palm"}):val}
                if kind!="unavailable":cache[f.k("DescribeResource",f.D)]=val
                if kind!="rs_unavailable":cache[f.k("DescribeResource",f.R)]=rs(owner="someone-else") if kind=="wrong_owner" else rs()
                (root/"tool_cache.json").write_text(p.compact(cache));capture=hashlib.sha256((root/"tool_cache.json").read_bytes()).hexdigest()
                trial=(key,root,answers,capture,cap,"synthetic")
                orig,off,on=(simulate(self.n,t,trial,v) for v in (None,False,True))
                self.assertEqual(orig[1:],off[1:]);self.assertEqual(orig[0].history,off[0].history);self.assertEqual(orig[0].snapshot,off[0].snapshot)
                d,w,phys,ret=on;ev=lambda s:[x for x in d.history if x["event"]==s]
                self.assertEqual(len(ev("handoff_intent")),expect+int(key=="no_extra_budget"))
                self.assertEqual(len(ev("handoff_post_return")),expect)
                if not expect:
                    self.assertEqual(w,off[1]);self.assertEqual(phys,off[2]);self.assertEqual(d.snapshot,off[0].snapshot)
                    if key.startswith("old_physical_rs_"):
                        self.assertEqual(phys[0][0],"DescribeResource")
                        self.assertEqual([x["event"] for x in d.history].count("bridge_post_return"),1)
                        self.assertIsNone(d.receipts[0].query)  # actually executed; hidden from parent's narrower grammar
                        self.assertFalse(any(r.origin=="automatic" and r.query and r.query.kind=="replicasets" for r in d.receipts))
                    if key=="no_extra_budget":self.assertEqual(len(ev("handoff_dispatch_limit")),1)
                    continue
                self.assertEqual(w[:2],off[1][:2]);self.assertEqual(len(phys),len(off[2])+1)
                add=ev("handoff_intent")[0];self.assertEqual(add["after_native"],3);self.assertEqual(add["seen_bridge_ref"],2);self.assertEqual(add["query"],b.Query("replicasets",f.NSNAME,"amber-rs"))
                self.assertEqual([(r.origin, r.tool) for r in d.receipts[:4]],[("native","GetResources"),("automatic","DescribeResource"),("native","DescribeResource"),("automatic","DescribeResource")])
                self.assertEqual([x["automatic_refs"] for x in ret[:3]],[(),(2,),(2,4)])
                # Delete the new row from the canonical SDK evidence tail, not the user's text or K.
                k=json.loads(w[2]);txt=k["messages"][1]["content"];body,sep,tail=txt.rpartition(p.AUTO);self.assertTrue(sep)
                rows=json.loads(tail);self.assertEqual([r["ref"] for r in rows],[2,4]);k["messages"][1]["content"]=body+sep+p.compact(rows[:-1]);self.assertEqual(p.compact(k).encode(),off[1][2])
                if kind=="failure":
                    self.assertTrue(any(v["M"][0]=="supported" for v in d.snapshot.candidates.values()))
                    self.assertTrue(all(v["M"][0]=="unknown" for v in off[0].snapshot.candidates.values()))
                else:self.assertFalse(any(v["M"][0]=="supported" for v in d.snapshot.candidates.values()))
                self.assertFalse(any(v[a][0]!="unknown" for a in "LX" for v in d.snapshot.candidates.values()))
                if key=="repeat":self.exercise_invalid_boundary(d)

    def exercise_invalid_boundary(self,d):
        # Unit faults on a clone of an observed *synthetic* prefix. These are not
        # claimed to be naturally reachable in the immutable captured-file backend.
        j=next(i for i,x in enumerate(d.history) if x["event"]=="handoff_intent")
        at=copy.copy(d);at.history=list(d.history[:j]);at.receipts=list(d.receipts[:3])
        self.assertEqual(h2.source(at,set()),(2,3,b.Query("replicasets",f.NSNAME,"amber-rs")))
        self.assertIsNone(h2.source(at,{2}))
        # Controlled *boundary* faults on the real prefix: no hidden action if the
        # live parent changes its mind, a conflict exists, or an SDK slot is unavailable.
        # The genuine end-to-end trials above are separate from these injected denials.
        expected=b.Query("replicasets",f.NSNAME,"amber-rs")
        for mode in ("other_parent_first","other_query","tie","conflict","no_delivery"):
            x=copy.copy(at);x.history=list(at.history);x.receipts=list(at.receipts)
            x.snapshot=x._build();x.native_ticket=0;x.used_ticket=0
            if mode=="other_parent_first":x.intervene=lambda:p.Decision("selected",expected)
            if mode=="other_query":x.plan=lambda:p.Decision("selected",b.Query("replicasets",f.NSNAME,"some-other-rs"))
            if mode=="tie":x.plan=lambda:p.Decision("yield_symmetric",tied=(expected,b.Query("replicasets",f.NSNAME,"other")))
            if mode=="conflict":x.snapshot.conflicts[("conflict",)]=frozenset({2,3})
            if mode=="no_delivery":x.can_deliver=lambda:False
            x._send=lambda *a: self.fail("unexpected dispatch:"+mode)
            hook=h2._Next(None,True,x.registry);hook.driver=x;hook.step();hook.step()
            self.assertEqual(hook.spent,{2})
            self.assertEqual(sum(z["event"]=="handoff_intent" for z in x.history),int(mode=="no_delivery"))
            self.assertEqual(sum(z["event"]=="handoff_dispatch_limit" for z in x.history),int(mode=="no_delivery"))
        for mutate in [
            lambda q:q.history.__setitem__(-2,q.history[-2]|{"automatic_refs":()}),
            lambda q:q.history.__setitem__(-2,q.history[-2]|{"automatic_refs":None}),
            lambda q:q.history.__setitem__(-2,q.history[-2]|{"automatic_refs":(8,)}),
            lambda q:q.history.insert(-1,dict(q.history[-2])),
            lambda q:q.history.__setitem__(-3,q.history[-3]|{"reason":"yield_symmetric"}),
            lambda q:q.history.__setitem__(-3,q.history[-3]|{"next":b.Query("replicasets","other","amber-rs")}),
            lambda q:q.receipts.__setitem__(-1,replace(q.receipts[-1],raw=q.receipts[-1].raw+"\n")),
            lambda q:q.receipts.__setitem__(-1,replace(q.receipts[-1],raw=dep(failure=False))),
            lambda q:q.receipts.__setitem__(-1,replace(q.receipts[-1],error="not captured")),
            lambda q:q.receipts.__setitem__(-1,replace(q.receipts[-1],origin="automatic")),
            lambda q:q.receipts.__setitem__(-1,replace(q.receipts[-1],args_json=p.compact(f.D|{"name":"wrong"}))),
        ]:
            x=copy.copy(at);x.history=list(at.history);x.receipts=list(at.receipts);mutate(x)
            self.assertIsNone(h2.source(x,set()))
