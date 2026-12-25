"""Invented cases, local no-remote Git and Mem/Mock only. No production approval or provider client."""
import contextlib,copy,hashlib,httpx,io,json,os,shutil,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from contract import *
from ingress import enter,event_for,git,qualify,blob
from episode import native_at
from contrasts import contrasts
from worker import lock_science
import openai

APP="frontend";FILE="src/answer.py";REL="code/"+APP+"/"+FILE
def write(path,b):
    path.parent.mkdir(exist_ok=True,parents=True);path.write_bytes(b)
def read_code_only_tree(dst):
    w=ROOT.parent.parent
    roots=[Path(os.environ.get(k,w/v)) for k,v in (
      ("KC_V4_NATIVE_ROOT","cdea-r3-f28b8be8-hash-only-frozen-8419eccca-local/science"),
      ("KC_V4_CONTROL_REPO","cdea-r6-remaining-observation-amendment-local/control"),
      ("KC_V4_PARENT_REPO","cdea-v4-independent-parent-local/candidate"))]
    for k,v in unpack((ROOT/"source-closure.json").read_bytes()).items():
        origin=roots[0] if k.startswith("agents/") else roots[1] if "/accounting/" in k else roots[2]
        data=(origin/k).read_bytes();need(sha(data)==v[2],"wrong source donor");write(dst/k,data)
    checked_closure(dst);sys.path[:0]=[str(dst),str(dst/"research/rca_evidence/accounting")];return native_at(dst)
def putjson(root,k,v):write(root/k,canonical(v))
def act(tool,args):return "Thought: invented only.\nAction: "+tool+"\nAction Input: "+raw_bytes(args).decode()
def submit(ns):return act("Submit",{"key_evidence_summary":"Synthetic only.","top_3_predictions":[{"rank":i,"fault_object":"namespace/"+ns,"root_cause":"invented-"+str(i)} for i in (1,2,3)]})
def case_fixture(home,profile,has_code,has_logs,flow):
    category=PROFILES[profile];case=home/"invented"/"boutique"/category/"90123456";ns="orchard";query="Invented native path."
    option={"label_selector":"app=birch"} if profile=="fictitious-A" else {"output_yaml":True}
    g={"resource_type":"deployments","namespace":ns}|option
    getkey={"resource_type":"deployments","name":"","namespace":ns}|option
    a={"app_name":APP};code=a|{"file_path":FILE};key=lambda name,obj:name+":"+raw_bytes(obj).decode()
    d={"resource_type":"deployments","name":"cedar","namespace":ns};rs=d|{"resource_type":"replicasets","name":"amber-rs"}
    inv="SYNTHETIC SELECTED ROW" if profile=="fictitious-A" else "kind: Deployment\n# SYNTHETIC YAML"
    existing_source="Error: not an error: invented source bytes\nreturn 7\n"
    # EOF/truncation and source/error-like text are meaningful, even when the content begins 'Error:'.
    cache={key("GetResources",getkey):inv,key("ListCodeFiles",a):{"files":[{"path":FILE,"role":"invented implementation"}]},
           key("DescribeResource",d):f"Name: cedar\nNamespace: {ns}\nReplicas: 3 desired | 0 updated | 0 total | 0 available | 3 unavailable\nPod Template:\n  Service Account: synth-sa\nConditions:\n  Type Status Reason\n  ReplicaFailure True FailedCreate\nNewReplicaSet: amber-rs (0/3 replicas created)\n",
           key("DescribeResource",rs):f"Name: amber-rs\nNamespace: {ns}\nControlled By: Deployment/cedar\nReplicas: 0 current / 3 desired\nPod Template:\n  Service Account: synth-sa\nEvents:\n  Type Reason Age From Message\n  Warning FailedCreate 12s replicaset-controller error creating: pods is forbidden: exceeded quota: budget, requested: pods=1, used: pods=2, limited: pods=2\n"}
    pack={"metadata.json":canonical({"namespace":ns,"query":query}),"tool_cache.json":canonical(cache)}
    if has_code:pack[REL]=existing_source.encode()
    if has_logs:pack["raw_data/logs.json"]=b"[]"
    for k,b in pack.items():write(case/k,b)
    manifest={"schema":1,"regular_files":{k:["100644",len(b),blob(b),sha(b)] for k,b in pack.items()},
              "absent":sorted(k for k in (REL,"raw_data/logs.json") if k not in pack)}
    write(case.parent/".synthetic-sealed-input.json",canonical(manifest))
    s=[act("GetResources",g),act("ListCodeFiles",a),act("GetSourceCode",code),submit(ns)] if flow=="source" else [act("DescribeResource",d),submit(ns)]
    return case,s,ns,inv,existing_source if has_code else f"Error: Source file '{FILE}' for '{APP}' is not found in this case."
def commit(repo,title):
    git(repo,"add","--all");git(repo,"-c","user.name=Fixture","-c","user.email=fixture@localhost","-c","commit.gpgsign=false","commit","-q","-m",title)
    return git(repo,"rev-parse","HEAD").decode().strip()
class Rig:
    def __init__(self,home,src,*,profile="fictitious-A",has_code=True,has_logs=False,flow="source",remaining=18496931,hold=True,legacy=False,bad_source=False,bad_native_record=False,order=("K0","KC-parent","A0")):
        from branch_ledger import TARGET,REPO,RESERVE,paths,transition,batch_id
        from test_branch_ledger import Mem,fakecut,H,approve,P,SRC
        from branch_guard import Guard
        self.case,self.script,self.ns,self.inv,self.code=case_fixture(home,profile,has_code,has_logs,flow)
        self.src=src;self.home=home;self.repo=repo=home/"local-fixture-git";repo.mkdir();git(repo,"init","-q","-b",TARGET)
        (repo/"fictional-only").write_text("No remote; no real cases or funds.");prior=commit(repo,"Empty synthetic ancestor")
        shutil.copytree(src,repo/"source")
        for k in ("contract.py","episode.py","worker.py","supervisor.py","ingress.py","contrasts.py","score_after.py","source-closure.json"):write(repo/"adapter"/k,(ROOT/k).read_bytes())
        srccommit=commit(repo,"Pinned allowed native and adapter source")
        self.std=std=study_doc(src,self.case,source_commit=prior if bad_source else srccommit,order=list(order))
        sid=dig(std);self.aid=aid=dig(["fictional-authority",sid]);self.pid=pid=batch_id(TARGET,aid,sid)
        self.gt={"case":CASE,"capture":std["capture"],"nonce":"fixture-private-nonce","truth":{"fault_object":"namespace/"+self.ns,"root_cause":"invented-1"}}
        self.mem=mem=Mem(fakecut());hp=paths(TARGET);self.hp=hp
        self.env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="770202")
        self.budget=NS(MODEL=MODEL,ENDPOINT=ENDPOINT,REQUEST_RESERVATION=RESERVE,billed_tokens=lambda u:u.total_tokens if u else None)
        act=mem.config[TARGET,hp+"activation.json"];act["peer_genesis_commit"]=prior;act["legacy_writer_retired"]=True
        act["validation_cap_qualification"]["upper"]=30000000-remaining-(RESERVE if hold else 0)
        (home/"receipts").mkdir()
        if hold:
            pg=approve(TARGET);mem.approve(TARGET,pg);g=Guard(mem,env=self.env|{"GITHUB_RUN_ID":"880001"},head=H,plan=P,approved_digest=dig(pg),checked_out_source=SRC,budget=self.budget,receipt_dir=home/"receipts",slot_for_index=lambda i:(i,pg["slots"][i]))
            transition(mem,TARGET,g.head,dict(kind="reserve",plan=P,run="880001",index=0,slot=pg["slots"][0],request=pg["slots"][0]),mem.cut,mem.op)
        j=mem.docs[TARGET,mem.current_head(TARGET)]
        self.outer=outer={"private_evaluation_commitment":dig(self.gt),"domain":"old-or-unknown" if legacy else PROFILE,"kind":"native","study":std,"plan_id":pid,"arm_token_cap":4000000,"on_clean_arm_cap":"seal-arm-continue-frozen-order","accounting":{"journal_git":blob(canonical(j)),"open_new":RESERVE if hold else 0,"retain_existing":True}}
        self.grant=gr=dict(repo=REPO,owner=TARGET,plan=pid,study_id=sid,auth_id=aid,source_commit=std["source"],model=MODEL,timeout=180,calls=12,slots=[bind(std,r) for r in order for i in range(4)],kind="native",reserve=RESERVE,batch_cap=12000000,arm_token_cap=4000000,on_clean_arm_cap="seal-arm-continue-frozen-order",plan_document_sha256=dig(outer),output_handling="encrypted-new-run-only")
        mem.approve(TARGET,gr);rec={k:gr[k] for k in ("auth_id","source_commit","calls","batch_cap","arm_token_cap","on_clean_arm_cap","plan_document_sha256")}
        if bad_native_record:rec["calls"]+=1 # must be rejected by the original preflight, not out-of-band
        rec.update(authority="specific-owner-grant",reviewed_authority_ref=dig(["explicitly-synthetic-only",pid,sid]),approval_sha256=dig(gr),profile=PROFILE);act["authorized_plans"]={pid:rec}
        for k,v in [(hp+"plans/"+pid+".json",outer),(hp+"approvals/"+pid+".json",gr),(hp+"activation.json",act),(hp+"opening.json",mem.cut),(hp+"journal.json",j)]:putjson(repo,k,v)
        self.reg=commit(repo,"Fictitious whole-profile registration");self.j=j;self.head=self.reg
        self.http=[];self.sup=None;self.observe=[];self.tx_mode="ok"
        def tx(req):
            o=self.sup;role=o.active;idx,slot=o.slot_for_index(None);ix=o.call_no;payload=json.loads(req.content)
            held=mem.docs[TARGET,mem.current_head(TARGET)]["events"][-1]
            need(held["kind"]=="reserve" and held["slot"]==slot and held["index"]==idx and held["request"]==dig([TARGET,"770202",pid,slot,idx,payload]),"SDK not bound to one genuine reserve")
            need(bytes(req.content)==raw_bytes({k:o.proposals[-1][1][k] for k in ("messages","model","max_tokens","temperature")}),"final SDK bytes changed")
            self.http.append((role,bytes(req.content)))
            if self.tx_mode=="timeout" and role==order[1]:raise httpx.ReadTimeout("fictional transport timeout",request=req)
            amt=1320000 if self.tx_mode=="arm_cap" and role==order[0] else 12
            return httpx.Response(200,json=dict(id="fictional-"+str(len(self.http)),object="chat.completion",created=1,model=MODEL,choices=[dict(index=0,message=dict(role="assistant",content=self.script[ix]),finish_reason="stop")],usage=dict(prompt_tokens=amt-2,completion_tokens=2,total_tokens=amt)))
        self.sdk=openai.OpenAI(api_key="fake-never-live",base_url=ENDPOINT,max_retries=0,timeout=180,http_client=httpx.Client(transport=httpx.MockTransport(tx),trust_env=False,follow_redirects=False))
    def marker(self,mode):
        from branch_ledger import TARGET
        before=self.head;rel=self.hp+("preflight-request.json" if mode=="offline" else "live-request.json");putjson(self.repo,rel,dict(schema=2,mode=mode,owner=TARGET,parent=before,plan=self.pid,approval_sha256=dig(self.grant)))
        self.head=commit(self.repo,"Simulated "+mode+" request");self.ev=event_for(before,self.head,TARGET);self.mem.head[TARGET]=self.head;self.mem.docs[TARGET,self.head]=copy.deepcopy(self.j)
        return self
    def gate(self,sender=False):
        return enter(self.repo,self.ev,self.env,self.mem,self.src,self.case,self.home,**({"budget":self.budget,"sdk":self.sdk} if sender else {}))
    def start(self,*,fault=None):
        self.sup=self.gate(sender=True);return self.sup.run(fault=fault)
def golden(n,rig,home):
    seen=[];case=rig.case;script=rig.script
    def tx(req):
        i=len(seen);seen.append(bytes(req.content));return httpx.Response(200,json=dict(id="gold-"+str(i),object="chat.completion",created=1,model=MODEL,choices=[dict(index=0,message=dict(role="assistant",content=script[i]),finish_reason="stop")],usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12)))
    mdl=dict(model=MODEL,provider="openai_compatible",api_base=ENDPOINT,api_key="fixture",temperature=0.0,max_tokens=4096,timeout=180)
    runner=n.build_model_runner(mdl);old=runner.client
    sdk=openai.OpenAI(api_key="fixture",base_url=ENDPOINT,max_retries=0,http_client=httpx.Client(transport=httpx.MockTransport(tx),trust_env=False,follow_redirects=False))
    runner.client=sdk;skills=n.SymptomDagRegistry.load(n.PROJECT_ROOT/"harness/skills/boutique",expected_system="boutique")
    out=home/"gold";cfg=dict(model=mdl,diagnosis=dict(system="boutique",fault_category=case.parent.name,case_name=case.name,dataset_root=str(case.parents[3]),save_root=str(out),max_iterations=4))
    try:
        with contextlib.redirect_stdout(io.StringIO()):n.run_case(cfg,case,runner,skills)
    finally:sdk.close();old.close()
    tr=unpack((out/"boutique"/MODEL/case.parent.name/case.name/(case.name+".json")).read_bytes());return seen,tr
class Canary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need(lock_science(network_only=True)=={"socket":True},"no kernel network cutoff")
        old={k:os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")};cls.addClassCleanup(os.environ.update,old)
        cls.t=tempfile.TemporaryDirectory(prefix="rq1-canary-src-");cls.addClassCleanup(cls.t.cleanup);cls.src=Path(cls.t.name);cls.n=read_code_only_tree(cls.src)
    def create(self,**opts):
        td=tempfile.TemporaryDirectory(prefix="rq1-canary-");self.addCleanup(td.cleanup);r=Rig(Path(td.name),self.src,**opts);self.addCleanup(r.sdk.close);return r
    def test_full_entry_and_native_surfaces(self):
        from branch_ledger import TARGET,RESERVE,fold
        schemas={}
        for profile in PROFILES:
            for present in (True,False):
                with self.subTest(profile=profile,present=present):
                    rig=self.create(profile=profile,has_code=present,has_logs=present and profile=="fictitious-A");rig.marker("offline");n=rig.mem.n
                    info=rig.gate();self.assertEqual((info["remaining"],info["open_new"],rig.mem.n,len(rig.http)),(18496931,RESERVE,n,0))
                    rig.marker("live");s=rig.start();self.assertEqual([s.rows[r]["status"] for r in ROLES],["complete"]*3,s.events)
                    self.assertEqual(list(s.reaped),rig.std["order"]);self.assertTrue(s.barrier());self.assertEqual(len(set(s.reaped.values())),3)
                    score=s.score(lambda _:rig.gt);self.assertEqual(score["scored"],3);self.assertEqual(score["contrasts"]["complete_triples"],1)
                    self.assertEqual(s.score(lambda _:self.fail("truth accessed a second time")),score)
                    wires={r:[b for t,b in rig.http if t==r] for r in ROLES};gold,trace=golden(self.n,rig,rig.home)
                    self.assertEqual(gold,wires["A0"]);self.assertEqual(len(gold),4);self.assertEqual(trace["final_answer"],s.rows["A0"]["done"]["answer"])
                    self.assertIn(rig.inv,json.loads(gold[1])["messages"][-1]["content"])
                    self.assertIn(rig.code,json.loads(gold[-1])["messages"][-1]["content"])
                    self.assertEqual(wires["K0"],wires["KC-parent"]) # real zero intervention on source-only prefix
                    for k,a in zip(wires["K0"],gold,strict=True):
                        q=json.loads(k);sysmsg=q["messages"].pop(0);self.assertEqual(sysmsg["role"],"system");self.assertEqual(raw_bytes(q),a)
                    self.assertEqual(sum(x[1]=="physical_tool" for x in s.events),9)
                    doc=rig.mem.docs[TARGET,rig.mem.current_head(TARGET)];self.assertEqual(fold(doc,rig.mem.cut,TARGET,rig.mem.op)["open_new"],RESERVE)
                    self.assertEqual([e["index"] for e in doc["events"] if e["plan"]==rig.pid and e["kind"]=="reserve"],list(range(12)))
                    reg=registry_for(rig.src,rig.case);fields=set(reg["GetResources"].args_schema.model_fields)
                    self.assertEqual(("label_selector" in fields,"output_yaml" in fields),(profile=="fictitious-A",profile=="fictitious-B"));schemas[profile]=rig.std["registry"]
        self.assertEqual(len(set(schemas.values())),2)
    def test_nonempty_parent_intervention(self):
        r=self.create(flow="mechanism",profile="fictitious-B");r.marker("offline");r.gate();r.marker("live");s=r.start()
        self.assertTrue(s.barrier());self.assertEqual(s.score(lambda _:r.gt)["scored"],3)
        self.assertEqual([e[2] for e in s.events if e[:2]==("KC-parent","settled_provider_frame")],[(),(2,)])
        self.assertEqual(sum(e[1]=="physical_tool" for e in s.events),4)
    def test_gate_and_staleness(self):
        from branch_ledger import TARGET,RESERVE
        for opts in ({"remaining":11999999},{"legacy":True},{"bad_source":True},{"bad_native_record":True}):
            with self.subTest(opts=opts):
                r=self.create(**opts).marker("offline");old=r.mem.n
                from unittest.mock import patch
                read=Path.read_bytes
                def no_case(path):
                    if path.is_relative_to(r.case):self.fail("another profile or failed headroom read case contents")
                    return read(path)
                with patch.object(Path,"read_bytes",no_case),self.assertRaises((ValueError,PermissionError)):r.gate()
                self.assertEqual((old,len(r.http)),(r.mem.n,0))
        r=self.create().marker("live");old=r.mem.n
        with self.assertRaisesRegex(ValueError,"no fresh successful prior free"):r.start()
        self.assertEqual((r.mem.n,len(r.http)),(old,0))
        r=self.create(remaining=12000000).marker("offline");self.assertEqual(r.gate()["remaining"],12000000)
        r.marker("live");old=r.mem.n;r.mem.move_other_file(TARGET)
        with self.assertRaises((ValueError,PermissionError)):r.start()
        self.assertEqual((r.mem.n,len(r.http)),(old+1,0))
    def test_allowlist_drift_and_whole_stop(self):
        from branch_ledger import TARGET,RESERVE,fold
        r=self.create().marker("offline");extra=r.case/"code/frontend/unlisted.txt";write(extra,b"not authorized");n=r.mem.n
        with self.assertRaises(ValueError):r.gate()
        self.assertEqual(r.mem.n,n)
        # Even a maliciously extended manifest cannot authorize reading data not in the native listing.
        orig=(r.case.parent/".synthetic-sealed-input.json").read_bytes();bad=unpack(orig);b=b"not authorized";bad["regular_files"]["code/frontend/unlisted.txt"]=["100644",len(b),blob(b),sha(b)]
        write(r.case.parent/".synthetic-sealed-input.json",canonical(bad))
        from unittest.mock import patch
        read=Path.read_bytes
        def checked_read(path):
            if path==extra:self.fail("disallowed file body was opened")
            return read(path)
        with patch.object(Path,"read_bytes",checked_read),self.assertRaises(ValueError):capture_manifest(r.case)
        write(r.case.parent/".synthetic-sealed-input.json",orig);extra.unlink();r.gate();r.marker("live")
        def drift(stage,s,role,msg):
            if stage=="before_check" and msg.get("frame",{}).get("tool")=="GetSourceCode":write(r.case/REL,b"changed invented text")
        s=r.start(fault=drift);self.assertTrue(s.barrier());self.assertEqual(s.rows["K0"]["status"],"interrupted")
        self.assertEqual(len(r.http),3);self.assertTrue(all(b"changed invented text" not in z for _,z in r.http));self.assertFalse(any(e[1]=="physical_tool" and e[2]=="GetSourceCode" for e in s.events))
        for mode in ("timeout","arm_cap"):
            q=self.create().marker("offline");q.gate();q.marker("live");q.tx_mode=mode;s=q.start()
            self.assertEqual(sum(x[1]=="whole_batch_stop" for x in s.events),1)
            self.assertEqual(sum(x[1]=="sealed_no_send" for x in s.events),0)
            d=q.mem.docs[TARGET,q.mem.current_head(TARGET)]
            self.assertEqual(fold(d,q.mem.cut,TARGET,q.mem.op)["open_new"],RESERVE*(2 if mode=="timeout" else 1))
    def test_changed_source_return_never_reaches_worker_or_sdk(self):
        # Inject only a fictional mutable-filesystem race: the genuine original tool reads
        # different bytes, but the pathname and both surrounding hashes have been restored.
        from unittest.mock import patch
        r=self.create().marker("offline");r.gate();r.marker("live");real=self.n.ToolExecutor.execute;file=r.case/REL;saved=file.read_bytes()
        def raced(ex,tool,args):
            if tool!="GetSourceCode":return real(ex,tool,args)
            file.write_bytes(b"Error: synthetic substituted source that must not be projected")
            try:return real(ex,tool,args)
            finally:file.write_bytes(saved)
        with patch.object(self.n.ToolExecutor,"execute",raced):s=r.start()
        self.assertTrue(s.barrier());self.assertEqual(s.rows["K0"]["status"],"interrupted")
        self.assertEqual(sum(e[1:] == ("physical_tool","GetSourceCode") for e in s.events),1)
        self.assertFalse(any(e[1:] == ("verified_tool_return","GetSourceCode") for e in s.events))
        self.assertEqual(len(r.http),3);self.assertFalse(any(b"synthetic substituted source" in wire for _,wire in r.http))
    def test_regime_and_single_use(self):
        from branch_ledger import TARGET
        r=self.create(profile="fictitious-B").marker("offline")
        original=r.ev
        for bad in (original|{"forced":0},original|{"deleted":0},original|{"ref":"refs/heads/elsewhere"}):
            r.ev=bad;n=r.mem.n
            with self.assertRaises(ValueError):r.gate()
            self.assertEqual(r.mem.n,n)
        r.ev=original;r.gate();r.marker("live");s=r.start()
        self.assertEqual(len(r.http),12);self.assertEqual(s.score(lambda _:r.gt)["scored"],3)
        old=r.mem.n
        with self.assertRaises((ValueError,PermissionError)):r.start()
        self.assertEqual((len(r.http),r.mem.n),(12,old))
        # A real third native registry, as a *capability boundary* only. This canary
        # does not claim TT three-arm end-to-end support or stage that system's skills.
        reg=self.n.build_tool_registry(self.n.create_k8s_tools(str(r.case),system=self.n.TOOL_SYSTEM["trainticket"],fault_category="startup"))
        self.assertIn("output_yaml",reg["GetResources"].args_schema.model_fields)
        self.assertNotIn("ListCodeFiles",reg);self.assertNotIn("GetSourceCode",reg)
    def test_denominators(self):
        grades=[(0,0,0),(0,None,1),(1,0,None),(None,0,1)]
        blocks=[(str(i),dict(zip(ROLES,g))) for i,g in enumerate(grades)];r=contrasts(blocks)
        self.assertEqual([x["n"] for x in r["pair_specific"].values()],[2,2,2]);self.assertEqual([x["delta"] for x in r["pair_specific"].values()],[.5,.5,-.5])
        self.assertEqual(r["complete_triples"],1);self.assertTrue(all(v["delta"]==0 for v in r["common_triples"].values()))
        absent=contrasts([(k,{s:None for s in ROLES}) for k,_ in blocks]);self.assertTrue(all(v["delta"] is None for v in absent["pair_specific"].values()))
        with self.assertRaises(ValueError):contrasts(blocks+blocks)
        for a in (None,0,1):
            for b in (None,0,1):
                for c in (None,0,1):
                    r=contrasts([("one",dict(zip(ROLES,(a,b,c))))])
                    self.assertEqual(r["complete_triples"],int(None not in (a,b,c)))
