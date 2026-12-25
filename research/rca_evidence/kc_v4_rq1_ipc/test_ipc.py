"""Entirely synthetic and offline. The original agent, planner, SDK and Guard implementations are not patched."""
import contextlib,copy,hashlib,httpx,io,json,os,shutil,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import openai
from contract import *
from supervisor import Supervisor
from episode import native_at

def mount_sources(target):
    # All reads are from an explicit, hash-pinned allowlist. Never scan dataset/labels/historical outputs.
    p=ROOT/"source-closure.json";pins=unpack(p.read_bytes())
    repo=Path(os.environ.get("KC_V4_SOURCE_REPO",ROOT.parents[2]))
    ns=Path(os.environ.get("KC_V4_NATIVE_ROOT",repo))
    ct=Path(os.environ.get("KC_V4_CONTROL_REPO",repo))
    parent=Path(os.environ.get("KC_V4_PARENT_REPO",repo))
    for k,(git,n,sh) in pins.items():
        origin=(ns if k.startswith("agents/") else ct if "/accounting/" in k else parent)/k
        b=origin.read_bytes();need(sha(b)==sh and len(b)==n,"source differs")
        f=target/k;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
    checked_closure(target);sys.path[:0]=[str(target),str(target/"research/rca_evidence/accounting")]
    return native_at(target)
def act(t,a):return "Thought: Fixed invented action.\nAction: "+t+"\nAction Input: "+json.dumps(a,separators=(",",":"))
def args(kind,n,ns):return {"resource_type":kind,"name":n,"namespace":ns}
def answer(ns):return act("Submit",{"key_evidence_summary":"Invented only.","top_3_predictions":[dict(rank=i,fault_object="namespace/"+ns,root_cause="synthetic-"+str(i)) for i in (1,2,3)]})
def fixture(home,ns,query):
    case=home/"invented"/CASE;case.mkdir(parents=True);(case/"raw_data").mkdir()
    (case/"metadata.json").write_text(json.dumps(dict(namespace=ns,query=query)));(case/"raw_data/logs.json").write_text("[]")
    d=args("deployments","cedar",ns);r=args("replicasets","amber-rs",ns)
    de=f"Name: cedar\nNamespace: {ns}\nReplicas: 3 desired | 0 updated | 0 total | 0 available | 3 unavailable\nPod Template:\n  Service Account: synth-sa\nConditions:\n  Type Status Reason\n  ReplicaFailure True FailedCreate\nNewReplicaSet: amber-rs (0/3 replicas created)\n"
    rs=f"Name: amber-rs\nNamespace: {ns}\nControlled By: Deployment/cedar\nReplicas: 0 current / 3 desired\nPod Template:\n  Service Account: synth-sa\nEvents:\n  Type Reason Age From Message\n  Warning FailedCreate 12s replicaset-controller error creating: pods is forbidden: exceeded quota: budget, requested: pods=1, used: pods=2, limited: pods=2\n"
    cache={"DescribeResource:"+raw_bytes(q).decode():x for q,x in [(d,de),(r,rs)]};(case/"tool_cache.json").write_text(json.dumps(cache))
    return case,d
def private_truth(std,ns):
    # This fixture salt is illustrative, not a deployed capability. Nothing in study or pipe contains it.
    return {"case":CASE,"capture":std["capture"],"nonce":"synthetic-parent-only-salt","truth":{"fault_object":"namespace/"+ns,"root_cause":"synthetic-1"}}
def configure(src,home,ns="fiction",query="Invented issue.",mode="normal",fault=None):
    from branch_ledger import RESERVE,TARGET,REPO,batch_id,digest,transition,paths
    from branch_guard import Guard
    from test_branch_ledger import Mem,fakecut,H,approve,P,SRC
    case,d=fixture(home,ns,query);std=study_doc(src,case);sid=dig(std);aid=dig(["invented",sid]);pid=batch_id(TARGET,aid,sid)
    outer={"private_evaluation_commitment":dig(private_truth(std,ns)),"domain":"rq1-offline-authority-v1","kind":"native","study":std,"plan_id":pid,"arm_token_cap":4000000,"on_clean_arm_cap":"seal-arm-continue-frozen-order"}
    slots=[bind(std,r) for r in ROLES for _ in range(4)]
    a=dict(repo=REPO,owner=TARGET,plan=pid,study_id=sid,auth_id=aid,source_commit=BASE,model=MODEL,timeout=180,calls=12,slots=slots,kind="native",reserve=RESERVE,batch_cap=12000000,arm_token_cap=4000000,on_clean_arm_cap="seal-arm-continue-frozen-order",plan_document_sha256=dig(outer))
    mem=Mem(fakecut());mem.approve(TARGET,a)
    mem.config[TARGET,paths(TARGET)+"activation.json"]["authorized_plans"]={pid:{"authority":"synthetic-fixture-only","approval_sha256":dig(a),"study":sid,"plan_document_sha256":dig(outer),"source_commit":BASE}}
    env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="770102")
    budget=NS(MODEL=MODEL,ENDPOINT=ENDPOINT,REQUEST_RESERVATION=RESERVE,billed_tokens=lambda u:u.total_tokens if u else None)
    (home/"receipts").mkdir();anchor=H;record=[];owner={}
    if mode in ("hold_cap","kc_hold_cap"):
        old=approve(TARGET);mem.approve(TARGET,old)
        before=Guard(mem,env=env|{"GITHUB_RUN_ID":"770101"},head=H,plan=P,approved_digest=dig(old),checked_out_source=SRC,budget=budget,receipt_dir=home/"receipts",slot_for_index=lambda i:(i,old["slots"][i]))
        anchor=transition(mem,TARGET,before.head,dict(kind="reserve",plan=P,run="770101",index=0,slot=old["slots"][0],request=old["slots"][0]),mem.cut,mem.op)
    def tx(req):
        obj=owner["s"];r=obj.active;ix=obj.call_no;idx,slot=obj.slot_for_index(None)
        pay=json.loads(req.content);need(bytes(req.content)==raw_bytes({k:obj.proposals[-1][1][k] for k in ("messages","model","max_tokens","temperature")}),"SDK HTTP bytes differ from verified final packet")
        e=mem.docs[TARGET,mem.current_head(TARGET)]["events"][-1]
        need(e["kind"]=="reserve" and e["slot"]==slot and e["index"]==idx and e["request"]==digest([TARGET,"770102",pid,slot,idx,pay]),"missing precise reserve")
        record.append((r,bytes(req.content)))
        if mode=="timeout" and ix==0:raise httpx.ReadTimeout("invented",request=req)
        cap=mode in ("cap","hold_cap") and r=="A0" or mode in ("kc_cap","kc_hold_cap") and r=="KC-parent"
        script=[act("DescribeResource",d),act("DescribeResource",d),answer(ns)] if cap else [act("DescribeResource",d),answer(ns)]
        if mode in ("kc_cap","kc_hold_cap") and r=="KC-parent":
            script=[act("GetResources",{"resource_type":"deployments","namespace":ns}),act("DescribeResource",d),answer(ns)]
        amount=1320000 if cap else 12
        return httpx.Response(200,json=dict(id="invented-"+str(len(record)),object="chat.completion",created=1,model=MODEL,choices=[dict(index=0,message=dict(role="assistant",content=script[ix]),finish_reason="stop")],usage=None if mode=="missing_usage" else dict(prompt_tokens=amount-2,completion_tokens=2,total_tokens=amount)))
    sdk=openai.OpenAI(api_key="invented-no-live-key",base_url=ENDPOINT,max_retries=0,timeout=180,http_client=httpx.Client(transport=httpx.MockTransport(tx),trust_env=False,follow_redirects=False))
    s=Supervisor(src,case,home,std,outer,a,mem,env,budget,sdk,anchor=anchor);owner["s"]=s
    return s,sdk,record,mem,case
def golden(n,src,case,home,ns,role="A0"):
    # Official run_case, unchanged context/ToolExecutor/parser/logging, without our driver or IPC.
    # Same synthetic interactive model replies; no network credentials or external call.
    seen=[];chosen=args("deployments","cedar",ns)
    def tx(req):
        i=len(seen);seen.append(bytes(req.content))
        return httpx.Response(200,json=dict(id="gold-"+str(i),object="chat.completion",created=1,model=MODEL,choices=[dict(index=0,message=dict(role="assistant",content=[act("DescribeResource",chosen),answer(ns)][i]),finish_reason="stop")],usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12)))
    mdl=dict(model=MODEL,provider="openai_compatible",api_base=ENDPOINT,api_key="invented",temperature=0.0,max_tokens=4096,timeout=180)
    runner=n.build_model_runner(mdl);old=runner.client
    sdk=openai.OpenAI(api_key="invented",base_url=ENDPOINT,max_retries=0,timeout=180,http_client=httpx.Client(transport=httpx.MockTransport(tx),trust_env=False,follow_redirects=False))
    runner.client=sdk;skills=n.SymptomDagRegistry.load(n.PROJECT_ROOT/"harness/skills/boutique",expected_system="boutique")
    out=home/"official-golden";cfg=dict(model=mdl,diagnosis=dict(system="boutique",fault_category="synthetic",case_name=case.name,dataset_root=str(case.parents[3]),save_root=str(out),max_iterations=4))
    try:
        with contextlib.redirect_stdout(io.StringIO()):n.run_case(cfg,case,runner,skills)
    finally:sdk.close();old.close()
    z=unpack((out/"boutique"/MODEL/"synthetic"/case.name/(case.name+".json")).read_bytes());return seen,z

class IPC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old={k:os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")};cls.addClassCleanup(os.environ.update,old)
        from worker import lock_science
        need(lock_science(network_only=True)=={"socket":True},"kernel network cutoff absent")
        cls.tmp=tempfile.TemporaryDirectory(prefix="rq1-ipc-source-");cls.addClassCleanup(cls.tmp.cleanup)
        cls.src=Path(cls.tmp.name);cls.n=mount_sources(cls.src)
        for key in ("socket.socket.connect","socket.socket.connect_ex","socket.getaddrinfo"):
            blocker=patch(key,side_effect=PermissionError("no external provider"));blocker.start();cls.addClassCleanup(blocker.stop)
        os.environ["RQ1_SYNTHETIC_SECRET_CANARY"]="synthetic must never reach child";cls.addClassCleanup(os.environ.pop,"RQ1_SYNTHETIC_SECRET_CANARY")
    def test_three_arms_actual_process_and_golden(self):
        for ns,query in (("fiction","Invented issue."),("fable","Invented alternate symptom.")):
            with tempfile.TemporaryDirectory(prefix="rq1-ipc-fake-") as td:
                s,sdk,http,mem,case=configure(self.src,Path(td),ns,query);self.addCleanup(sdk.close)
                s.run();self.assertEqual([x["status"] for x in s.rows.values()],["complete"]*3,(s.events,s.rows))
                self.assertEqual(len(set(s.reaped.values())),3);self.assertTrue(s.barrier())
                load=[]
                def truth(c):
                    self.assertTrue(s.barrier());load.append(c);return private_truth(s.study,ns)
                report=s.score(truth);self.assertEqual(report["scored"],3);self.assertEqual(len(load),1)
                self.assertTrue(all(report["roles"][r]["top1"]["JRA"]==1 for r in ROLES))
                self.assertEqual(s.score(lambda _:{})["scored"],0)
                self.assertEqual(s.score(lambda _:private_truth(s.study,ns)|{"case":"other"})["scored"],0)
                self.assertEqual(s.score(lambda _:private_truth(s.study,ns)|{"truth":{}})["scored"],0)
                wires={r:[v for k,v in http if k==r] for r in ROLES};gold,trace=golden(self.n,self.src,case,Path(td),ns)
                self.assertEqual(gold,wires["A0"]);self.assertIn(query,json.loads(gold[0])["messages"][0]["content"])
                self.assertEqual(trace["stop_reason"],s.rows["A0"]["done"]["reason"]);self.assertEqual(trace["final_answer"],s.rows["A0"]["done"]["answer"])
                for a,k in zip(wires["A0"],wires["K0"],strict=True):
                    z=json.loads(k);self.assertEqual(z["messages"].pop(0)["role"],"system");self.assertEqual(raw_bytes(z),a)
                self.assertEqual(wires["KC-parent"][0],wires["K0"][0]);self.assertNotEqual(wires["KC-parent"][1],wires["K0"][1])
                self.assertEqual([e[2] for e in s.events if e[:2]==("KC-parent","settled_provider_frame")],[(),(2,)])
                self.assertEqual(sum(e[1]=="physical_tool" for e in s.events),4)
    def test_censor_and_unknown(self):
        from branch_ledger import fold,TARGET,RESERVE
        for mode,expected,physical,open_ in [
            ("cap",["capped_before_send","complete","complete"],6,0),
            ("hold_cap",["interrupted","unstarted","unstarted"],2,RESERVE),
            ("timeout",["interrupted","unstarted","unstarted"],1,RESERVE),
            ("missing_usage",["interrupted","unstarted","unstarted"],1,RESERVE)]:
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(prefix="rq1-ipc-fake-") as td:
                s,sdk,http,mem,_=configure(self.src,Path(td),mode=mode);self.addCleanup(sdk.close)
                s.run();self.assertEqual([x["status"] for x in s.rows.values()],expected,s.events)
                self.assertEqual(len(http),physical);self.assertTrue(s.barrier());self.assertEqual(fold(mem.docs[TARGET,mem.current_head(TARGET)],mem.cut,TARGET,mem.op)["open_new"],open_)
                self.assertEqual(sum(z[1]=="sealed_no_send" for z in s.events),int(mode=="cap"))
                self.assertEqual(sum(z[1]=="worker_ack" for z in s.events),physical-int(mode in ("timeout","missing_usage")))
                if mode=="cap":self.assertEqual([x["index"] for x in mem.docs[TARGET,mem.current_head(TARGET)]["events"] if x["kind"]=="reserve"],[0,1,4,5,8,9])
    def test_input_authority_and_loss(self):
        for fail in ("replay","session","packet","changed_spend","loss_after_settle","bad_ready_type","bad_ack_type"):
            with self.subTest(fail=fail),tempfile.TemporaryDirectory(prefix="rq1-ipc-fake-") as td:
                s,sdk,http,mem,_=configure(self.src,Path(td));self.addCleanup(sdk.close)
                def fault(stage,owner,r,msg):
                    if stage=="ready" and fail=="bad_ready_type":return msg|{"kernel_denials":{"open":1,"socket":1}}
                    if stage=="before_ack" and fail=="bad_ack_type":return msg|{"seq":False}
                    if stage=="after_settled" and fail=="loss_after_settle":
                        owner.procs[-1].kill();raise BrokenPipeError("synthetic post-settlement loss")
                    if stage!="before_check":return
                    if fail=="replay":return msg|{"seq":True}
                    if fail=="session":return msg|{"session":"foreign"}
                    if fail=="packet":q=copy.deepcopy(msg);q["frame"]["raw"]["temperature"]=False;return q
                    if fail=="changed_spend":owner.guard.a["batch_cap"]+=1
                s.run(fault=fault);self.assertEqual([x["status"] for x in s.rows.values()],["interrupted","unstarted","unstarted"])
                self.assertEqual(len(http),int(fail in ("loss_after_settle","bad_ack_type")));self.assertEqual(sum(z[1]=="worker_ack" for z in s.events),0)
                self.assertEqual(sum(z[1]=="settled_provider_frame" for z in s.events),int(fail in ("loss_after_settle","bad_ack_type")))
                self.assertTrue(s.barrier())

    def test_actual_automatic_source_not_unconditionally_delivered(self):
        from branch_ledger import fold,TARGET,RESERVE
        for mode in ("kc_cap","kc_hold_cap","kc_lost_after_settle"):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(prefix="rq1-ipc-fake-") as td:
                s,sdk,http,mem,_=configure(self.src,Path(td),mode=mode);self.addCleanup(sdk.close)
                def fault(stage,s,r,m):
                    if mode=="kc_lost_after_settle" and stage=="after_settled" and r=="KC-parent" and m["frame"].get("refs"):
                        s.procs[-1].kill();raise BrokenPipeError("synthetic loss after provider settlement")
                s.run(fault=fault);self.assertEqual([r["status"] for r in s.rows.values()],["complete","complete","capped_before_send" if mode=="kc_cap" else "interrupted"])
                proposed=[x[2] for x in s.proposals if x[0]=="KC-parent"]
                confirmed=[x[2] for x in s.events if x[:2]==("KC-parent","settled_provider_frame")]
                ack=[x[2] for x in s.events if x[:2]==("KC-parent","worker_ack")]
                if mode=="kc_lost_after_settle":
                    self.assertEqual(confirmed,[(),(2,)]);self.assertEqual(ack,[()]);self.assertEqual(proposed,[[],[2]])
                else:
                    self.assertEqual(proposed,[[],[],[3]]);self.assertEqual(confirmed,[(),()]);self.assertEqual(ack,[(),()])
                self.assertTrue(s.barrier());self.assertEqual(fold(mem.docs[TARGET,mem.current_head(TARGET)],mem.cut,TARGET,mem.op)["open_new"],RESERVE*int(mode=="kc_hold_cap"))
                self.assertEqual(s.score(lambda _:private_truth(s.study,"fiction"))["scored"],2)
    def test_scope_drift_and_score_boundaries(self):
        from score_after import score_after
        with tempfile.TemporaryDirectory(prefix="rq1-ipc-fake-") as td:
            s,sdk,http,mem,case=configure(self.src,Path(td));self.addCleanup(sdk.close)
            with self.assertRaises(ValueError):s.score(lambda _:self.fail("truth loaded before reap"))
            original=(case/"metadata.json").read_bytes()
            def drift(stage,obj,role,msg):
                if stage=="before_check" and role=="A0" and msg["frame"]["kind"]=="done":
                    (case/"metadata.json").write_bytes(original+b" ")
            s.run(fault=drift);self.assertTrue(s.barrier());self.assertEqual(len(s.procs),1)
            self.assertEqual([r["status"] for r in s.rows.values()],["complete","unstarted","unstarted"])
            with self.assertRaises(ValueError):s.score(lambda _:self.fail("truth loaded despite drift"))
            (case/"metadata.json").write_bytes(original)
            self.assertEqual(s.score(lambda _:private_truth(s.study,"fiction"))["scored"],1)
            # Unregistered source even if never imported: no approved closure, no labels.
            extra=s.source/"unregistered-fixture.tmp";extra.write_text("synthetic")
            try:
                with self.assertRaises(ValueError):s.score(lambda _:self.fail("unlisted closure"))
            finally:extra.unlink()
            bad=copy.deepcopy(s.rows);bad["A0"]["done"]["answer"]='{"top_3_predictions":[{}]}';bad["A0"]["trace_sha"]=dig(bad["A0"]["done"])
            z=score_after(s.study,bad,barrier=s.barrier,truth_loader=lambda _:self.fail("invalid prediction requested truth"),source=s.source,commitment=s.outer["private_evaluation_commitment"])
            self.assertEqual(z["roles"]["A0"],{"status":"completed_unscored","top1":None});self.assertEqual(z["planned"],3)
            s.rows["A0"]["done"]["answer"]="not the accepted endpoint"
            with self.assertRaises(ValueError):s.score(lambda _:self.fail("mutable outcome"))

    def test_canonical_control_frames_and_terminal_eof(self):
        from supervisor import Framed
        for a,b in (({"seq":False},{"seq":0}),({"kernel_denials":{"open":1}},{"kernel_denials":{"open":True}})):
            self.assertEqual(a,b);self.assertNotEqual(canonical(a),canonical(b))
        for extra in (b"",b"x",canonical({"tag":"late"})):
            rd,wr=os.pipe()
            with os.fdopen(rd,"rb",buffering=0) as r,os.fdopen(wr,"wb",buffering=0) as w:
                w.write(canonical({"tag":"done"})+extra);w.close();reader=Framed(r);self.assertEqual(reader.read(),{"tag":"done"});self.assertEqual(reader.ended(),not extra)
