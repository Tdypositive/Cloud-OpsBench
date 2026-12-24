"""End-to-end Service spelling regression on new synthetic snapshots only.

Uses native_treatment.execute with a scripted SDK reply stream. No provider,
real benchmark data, labels, scorer, or live credentials are consulted.
A separate interpreter per case isolates the native adapter imports.
"""
import argparse, json, hashlib, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as NS

ROOT=Path(__file__).resolve().parents[3]
RT=Path(__file__).resolve().parent
APPS=("frontend","currencyservice")  # valid native tool arguments, entirely synthetic snapshots
SPELLINGS=("services","service","svc","SVC","SERVICE","SeRvIcEs")
NSP="boutique"
CASE="boutique/service/99888888"
MODEL="qwen3.8-flash"
SETTINGS=dict(tools=200,models=200,diagnostic_tokens=4096,review_tokens=16384)
UNKNOWN=dict.fromkeys("BMLX","unknown")
MATCH=dict(UNKNOWN,B="supported")
DIFFERENT=dict(MATCH,M="supported",L="supported")
def dump(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def key(tool,args):return tool+":"+json.dumps(args,separators=(",",":"))
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def args(kind,name,ns=NSP):return dict(resource_type=kind,name=name,namespace=ns)

def synthetic(app,variant):
    pod,rs=app+"-fixture-r-p",app+"-fixture-r"
    inv="NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\n"+app+" ClusterIP 10.0.0.11 <none> 80/TCP 1m\n"
    ns="foreign" if variant=="foreign" else NSP
    selector="app="+app if variant in ("normal-selector","named","named-missing-template") else "role=different"
    endpoint="10.0.0.7:8080" if variant=="normal-selector" else "<none>"
    target="api" if variant.startswith("named") else "8080"
    raw=f"Name: {app}\nNamespace: {NSP}\nType: ClusterIP\nSelector: {selector}\nPort: api 80/TCP\nTargetPort: {target}/TCP\nEndpoints: {endpoint}\n"
    if variant=="other-name":inv=inv.replace(app+" ","synthetic-other ")
    p=f"Name: {pod}\nNamespace: {NSP}\nLabels: app={app}\n        pod-template-hash=abc\nControlled By: ReplicaSet/{rs}\nStatus: Running\nIP: 10.0.0.7\nContainers:\n  main:\n    Port: 8080/TCP\n    State: Running\n    Ready: True\n    Readiness: grpc <pod>:8080  delay=5s\nConditions:\n  Ready True\n  ContainersReady True\n"
    cache={
        key("DescribeResource",args("pods",pod)):p,
        key("DescribeResource",args("replicasets",rs)):f"Name: {rs}\nNamespace: {NSP}\nControlled By: Deployment/{app}\n",
        key("DescribeResource",args("deployments",app)):f"Name: {app}\nNamespace: {NSP}\nNewReplicaSet: {rs} (1/1 replicas created)\n"}
    if variant!="missing-inventory":cache[key("GetResources",args("services","",ns))]=inv
    if variant!="missing-detail":cache[key("DescribeResource",args("services",app))]=raw
    if variant.startswith("named"):
        # No Deployment/Pod/ReplicaSet measurements: a failed initial discovery must not imply binding.
        cache={key("DescribeResource",args("services",app)):raw,key("GetAlerts",{}):"No active metric anomalies detected at this time."}
    if variant=="named":
        cache[key("GetAppYAML",{"app_name":app})]=f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app}\n  namespace: {NSP}\nspec:\n  template:\n    metadata:\n      labels:\n        app: {app}\n    spec:\n      containers:\n      - name: main\n        ports:\n        - name: api\n          containerPort: 8080\n"
    return cache,inv,raw,ns,pod,rs

def work(out,app,spelling,variant):
    # The copied native source is unmodified and only receives the new fixture.
    out=Path(out);out.mkdir()
    root=out/"synthetic";agent=root/"agents/cloudops_skill_agent"
    shutil.copytree(ROOT/"agents/cloudops_skill_agent",agent,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    cache,inv,raw,ns,pod,rs=synthetic(app,variant)
    fixture=root/"benchmark"/CASE;fixture.mkdir(parents=True)
    (fixture/"metadata.json").write_text(dump({"namespace":NSP,"query":"Synthetic service receipt regression; not a scored incident."}))
    (fixture/"tool_cache.json").write_text(dump(cache))
    os.environ["TMPDIR"]=str(out.resolve());tempfile.tempdir=str(out.resolve())
    sys.dont_write_bytecode=True;sys.path.insert(0,str(agent));sys.path.insert(0,str(RT))
    # Allow only runtime and its known source-only archive in the science tree.
    archive=RT.parent/"pilots/evidence/archive.tar.xz";rules=RT.parent/"evidence_rules.json";source_index=RT.parent/"pilots/manifest.csv"
    def guard(event,argv):
        if event.startswith(("socket.","subprocess.","os.system","os.exec","os.spawn")):
            raise PermissionError("synthetic worker cannot use network or processes")
        if event=="open" and isinstance(argv[0],(str,bytes,os.PathLike)):
            p=Path(os.fsdecode(argv[0])).resolve()
            if p.is_relative_to(ROOT) and not (p.is_relative_to(RT) or p in (archive,rules,source_index) or p.is_relative_to(out.resolve())):
                raise PermissionError("non-source science path unavailable to synthetic worker")
    sys.addaudithook(guard)
    from native_treatment import execute
    from tools.snapshot import KubernetesTools
    tools=KubernetesTools(str(fixture),system="boutique",namespace=NSP)
    named=variant.startswith("named")
    if named:
        got=tools.DescribeResource(spelling,app,NSP)
        canonical=tools.DescribeResource("services",app,NSP)
        stimulus=[("DescribeResource",args(spelling,app)),("GetAlerts",{})]
    else:
        got=tools.GetResources(spelling,namespace=ns)
        canonical=tools.GetResources("services",namespace=ns)
        stimulus=[("DescribeResource",args("pods",pod)),("DescribeResource",args("replicasets",rs)),
                  ("DescribeResource",args("deployments",app)),("GetResources",dict(resource_type=spelling,namespace=ns))]
        if variant=="manual-detail":stimulus.append(("DescribeResource",args("services",app)))
    dummy=dict(key_evidence_summary="Synthetic transport fixture; not a diagnostic prediction.",
        top_3_predictions=[dict(rank=i,fault_object="app/fixture-only",root_cause="fixture-transport-"+str(i)) for i in (1,2,3)])
    stimulus.append(("Submit",dummy));prompts=[]
    def fake(**kw):
        j=len(prompts)
        assert kw["model"]==MODEL and j<len(stimulus)
        prompts.append(kw["messages"][0]["content"])
        tool,a=stimulus[j]
        reply="Thought: scripted transport test, not inference.\nAction: "+tool+"\nAction Input: "+dump(a)
        usage=dict(prompt_tokens=10,completion_tokens=10,total_tokens=20)
        return NS(id="synthetic-response-"+str(j),model=MODEL,choices=[NS(message=NS(content=reply),finish_reason="stop")],usage=NS(model_dump=lambda **kw:usage))
    os.environ["RCA_CAPTURE_MODEL_PROMPTS"]="1"
    output=out/"run"
    result=execute(root,CASE,output,cdea=True,asrs=False,settings=SETTINGS,model=MODEL,temperature=0.0,qwen=False,
        sdk=NS(chat=NS(completions=NS(create=fake))),stateful_cdea=True)
    rows=json.loads((output/"ledger.json").read_text());trace=json.loads((output/"trace.json").read_text())
    sdk=[json.loads(line) for line in (output/"model.jsonl").read_text().splitlines()]
    assert len(sdk)==len(prompts)==len(stimulus)==len(trace["steps"])
    assert all(r["prompt"]==s["prompt"]==p and r["prompt_sha256"]==sha(p) for r,s,p in zip(sdk,trace["steps"],prompts,strict=True))
    lookup="DescribeResource" if named else "GetResources"
    native=[r for r in rows if r["step"]>0 and r["tool"]==lookup and r["args"].get("resource_type")==spelling and (not named or r["args"].get("name")==app)]
    assert native, "must retain original requested spelling"
    n=native[0]
    auto_tool="GetAppYAML" if named else "DescribeResource"
    automatic=[r for r in rows if r["step"]<0 and r["tool"]==auto_tool and (named or r["args"].get("resource_type")=="services")]
    body=cache.get(key("GetAppYAML",{"app_name":app})) if named else raw
    values=result["online_evidence"]["state"]["V"]
    ret=dict(exact=got==canonical,native_status=n["status"],native_hash=n["observation_sha256"],
        native_delivered=got in prompts[-1] if isinstance(got,str) else False,wire=n["args"]["resource_type"],
        state=values.get("service_selector_mismatch@app/"+app),
        routes={h:v for h,v in values.items() if h.startswith("service_")},
        auto=[dict(status=r["status"],args=r["args"],delivered=bool(body and (body in prompts[-1] or json.dumps(body,ensure_ascii=False)[1:-1] in prompts[-1]))) for r in automatic],
        requests=len(prompts),terminal=result["status"])
    print("SERVICE_ALIAS_RESULT="+dump(ret))

class NativeServiceAlias(unittest.TestCase):
    def worker(self,app,spelling,variant):
        with tempfile.TemporaryDirectory(prefix="synthetic-service-alias-") as d:
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1")
            proc=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),"--worker",str(Path(d)/"case"),app,spelling,variant],
                env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
            if proc.returncode:self.fail(proc.stderr[-2500:])
            raw=[l.removeprefix("SERVICE_ALIAS_RESULT=") for l in proc.stdout.splitlines() if l.startswith("SERVICE_ALIAS_RESULT=")]
            self.assertEqual(len(raw),1)
            r=json.loads(raw[0]);self.assertEqual(r["wire"],spelling);self.assertEqual(r["terminal"],"accept")
            return r
    def test_inventory_six_legal_spellings_with_identical_native_receipt(self):
        for app in APPS:
            base=None
            for spelling in SPELLINGS:
                with self.subTest(app=app,spelling=spelling):
                    r=self.worker(app,spelling,"positive")
                    self.assertTrue(r["exact"] and r["native_delivered"]);self.assertEqual(r["native_status"],"observed")
                    base=base or r["native_hash"];self.assertEqual(r["native_hash"],base)
                    self.assertEqual(r["state"],DIFFERENT);self.assertEqual(len(r["routes"]),3)
                    [a]=r["auto"];self.assertEqual(a["args"],dict(resource_type="services",namespace=NSP,name=app));self.assertTrue(a["delivered"])
                    self.assertEqual(r["requests"],5)
    def test_inventory_negative_controls_and_normal_selector(self):
        for app in APPS:
            r=self.worker(app,"svc ","positive");self.assertFalse(r["exact"]);self.assertEqual(r["native_status"],"error");self.assertFalse(r["routes"] or r["auto"])
            for spell in ("services","SVC"):
                for variant in ("foreign","other-name","missing-inventory","missing-detail","normal-selector","manual-detail"):
                    with self.subTest(app=app,spelling=spell,scenario=variant):
                        r=self.worker(app,spell,variant)
                        if variant=="normal-selector":
                            self.assertEqual(r["state"],MATCH);self.assertTrue(r["auto"][0]["delivered"])
                        elif variant=="manual-detail":
                            self.assertEqual(r["state"],DIFFERENT);self.assertLessEqual(len(r["auto"]),1)
                        elif variant=="missing-detail":
                            self.assertEqual(r["state"],UNKNOWN)
                            [a]=r["auto"];self.assertEqual(a["status"],"unknown");self.assertFalse(a["delivered"])
                        else:self.assertFalse(r["routes"] or r["auto"])
    def test_named_service_template_six_spellings(self):
        for app in APPS:
            base=None
            for spelling in SPELLINGS:
                with self.subTest(app=app,spelling=spelling):
                    r=self.worker(app,spelling,"named")
                    self.assertTrue(r["exact"] and r["native_delivered"]);self.assertEqual(r["native_status"],"observed")
                    base=base or r["native_hash"];self.assertEqual(r["native_hash"],base)
                    [a]=r["auto"];self.assertEqual(a["args"],{"app_name":app});self.assertEqual(a["status"],"observed");self.assertTrue(a["delivered"])
                    self.assertEqual(r["requests"],3)
    def test_named_service_missing_template_not_new_evidence(self):
        for app in APPS:
            for spell in ("services","SVC"):
                with self.subTest(app=app,spelling=spell):
                    r=self.worker(app,spell,"named-missing-template")
                    [a]=r["auto"];self.assertNotEqual(a["status"],"observed");self.assertFalse(a["delivered"])
                    self.assertTrue(all(v=="unknown" for c in r["routes"].values() for v in c.values()))

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--worker":
        work(*sys.argv[2:])
    else:unittest.main()
