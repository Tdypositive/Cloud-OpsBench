"""Case-free native SDK contract: an optional menu is not an action or a verdict."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from contextlib import redirect_stdout
import io, json, hashlib, os, sys, subprocess, shutil, unittest

def worker(science, policy, response):
    sys.path.insert(0,str(science/"research/rca_evidence/runtime"))
    from native_treatment import execute
    def guard(event,args):
        if event.startswith(("socket.","subprocess.","os.spawn","os.exec","os.system")):
            raise PermissionError("external access forbidden")
        if (event=="open" and isinstance(args[0],(str,bytes,os.PathLike)) and
                Path(os.fsdecode(args[0])).resolve().is_relative_to(science/"benchmark")):
            raise PermissionError("real cases forbidden")
    sys.addaudithook(guard)
    def dump(obj):return json.dumps(obj,ensure_ascii=False,separators=(",",":"))
    def key(t,a):return t+":"+dump(a)
    def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True).encode()).hexdigest()
    app="paymentservice"; ns="boutique"; case="boutique/performance/989763455"
    desc_args=dict(resource_type="deployments",name=app,namespace=ns)
    desc=f"Name: {app}\nNamespace: {ns}\nSelector: app={app}\nReplicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n"
    line="FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=0B/s -> Current=48B/s (New Spike) | Peak=50B/s"
    if response=="invalid":line=line.replace("48B/s","48ms")
    alert=dict(status="has_anomalies",alert_count=1,alerts=[dict(type="Service",name=app,status="ABNORMAL",
               time_range="2030-11-13 02:00:00 ~ 2030-11-13 02:03:00",evidence=[line])])
    listed="src/worker.py"; text="def write_local(p):\n    for i in range(20):\n        with open(p, 'a') as f:\n            f.write(str(i))\n"
    cache={key("GetAlerts",{}):alert,key("DescribeResource",desc_args):desc,
           key("ListCodeFiles",{"app_name":app}):dict(service=app,root="code/"+app,files=[dict(path=listed)])}
    submit=dict(key_evidence_summary="Synthetic transport only.",top_3_predictions=[
        dict(rank=i,fault_object="app/synthetic",root_cause="test-"+str(i)) for i in (1,2,3)])
    with TemporaryDirectory() as td:
        root=Path(td);fixture=root/"benchmark"/case; fixture.mkdir(parents=True)
        shutil.copytree(science/"agents/cloudops_skill_agent",root/"agents/cloudops_skill_agent")
        (fixture/"tool_cache.json").write_text(dump(cache));(fixture/"metadata.json").write_text(dump(dict(namespace=ns,query="Synthetic local processing issue.")))
        file=fixture/"code"/app/listed;file.parent.mkdir(parents=True);file.write_text(text)
        calls=[]; menus=[]; acts=[]; received=[]
        def reply(**kw):
            i=len(calls);calls.append(digest(kw));p=kw["messages"][0]["content"]
            # Only the actual structured CDEA message, never tool names in global instructions.
            tag="## CDEA evidence update\n"; tail=p.rsplit(tag,1)
            view=json.JSONDecoder().raw_decode(tail[1])[0] if len(tail)==2 else {}
            options=view.get("typed_source_opportunities",[])
            menus.append(options); received.append(text in p or json.dumps(text)[1:-1] in p)
            if i==0:t,a="GetAlerts",{}
            elif i==1:t,a="DescribeResource",desc_args
            elif i==2 and (response=="spontaneous" or (response=="select" and
                    any(o["tool"]=="ListCodeFiles" and o["arguments"]=={"app_name":app} for o in options))):
                t,a="ListCodeFiles",{"app_name":app}
            elif i==2 and response=="decline":t,a="GetClusterConfiguration",{}
            else:t,a="Submit",submit
            acts.append((t,a))
            s="Thought: scripted transport.\nAction: "+t+"\nAction Input: "+dump(a)
            u=dict(prompt_tokens=8,completion_tokens=4,total_tokens=12)
            return NS(id="test-"+str(i),model="test",choices=[NS(message=NS(content=s),finish_reason="stop")],
                      usage=NS(model_dump=lambda **kw:u))
        opts={}
        if policy=="on":
            from cdea_typed_source_inquiry import VERSION
            opts["typed_source_version"]=VERSION
        with redirect_stdout(io.StringIO()):
            result=execute(root,case,root/"out",cdea=True,asrs=False,stateful_cdea=True,**opts,
                 settings=dict(tools=50,models=50,diagnostic_tokens=4096,review_tokens=16384),
                 model="test",temperature=0.,qwen=False,sdk=NS(chat=NS(completions=NS(create=reply))))
        entries=json.loads((root/"out/ledger.json").read_text())
        return dict(prompts=calls,menus=menus,acts=acts,observations=[[e["step"],e["tool"],e["args"],e["status"],e["observation_sha256"]] for e in entries],
                    received=received,verdicts=result["online_evidence"]["state"]["V"],terminal=result["status"])

def run_worker(science,policy,response):
    return json.loads(subprocess.check_output([sys.executable,"-B",__file__,"--fixture",str(science),policy,response],text=True,timeout=60))

class NativeInquiry(unittest.TestCase):
    def run_case(self,policy,response):
        return run_worker(Path(__file__).resolve().parents[3],policy,response)
    def test_ineligible_sdk_byte_equivalent(self):
        self.assertEqual(self.run_case("off","invalid"),self.run_case("on","invalid"))
    def test_decline_or_submit_remain_native(self):
        for action,last in (("decline","GetClusterConfiguration"),("early","Submit")):
            r=self.run_case("on",action)
            self.assertEqual(r["acts"][2][0],last)
            self.assertEqual([i+1 for i,m in enumerate(r["menus"]) if m],[3])
            self.assertFalse(any(r["received"]))
            self.assertFalse(any(e[1] in {"ListCodeFiles","GetSourceCode"} for e in r["observations"]))
            self.assertEqual(r["terminal"],"accept")
    def test_identical_evidence_keeps_truth_identical_regardless_of_acquisition(self):
        accepted=self.run_case("on","select");native=self.run_case("off","spontaneous")
        self.assertEqual([i+1 for i,m in enumerate(accepted["menus"]) if m],[3])
        self.assertFalse(any(native["menus"]))
        for k in ("acts","observations","received","verdicts","terminal"):
            self.assertEqual(accepted[k],native[k],k)
        self.assertTrue(accepted["received"][-1]);self.assertEqual(accepted["acts"][-1][0],"Submit")
        self.assertTrue(any(e[0]<0 and e[1]=="GetSourceCode" for e in accepted["observations"]))
        self.assertEqual(accepted["prompts"][:2],native["prompts"][:2])

if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="--fixture":
        print(json.dumps(worker(Path(sys.argv[2]).resolve(),sys.argv[3],sys.argv[4])))
    else:unittest.main()
