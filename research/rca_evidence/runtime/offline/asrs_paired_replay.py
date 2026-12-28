"""Exact-revision paired native replay; exposed scripted fixtures, not accuracy.

Each process imports one pinned checkout only. Initial diagnostic actions,
candidate drafts and review policy are identical across revisions. Later
observations may diverge due to the policy: do not call those equal prefixes.
No label access or live provider calls. Private prefix digests stay on runner.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

BASE = "8d8484f09499220cf59487aba0fef06854c166a2"
NEW = "2d974a04407dacc31331aec1007a6031b6923f28"
STRATEGIES = ("direct_fill", "cdea")
FIXTURES = ("stable_route", "unreachable_lead", "no_read_budget", "qualified_alternative",
            "provisional_quota", "component")


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def fixture(name):
    ns="boutique"
    if name=="provisional_quota":
        app="recommendationservice"
        actions=[("GetResources",{"resource_type":"deployments","namespace":ns}),
                 ("DescribeResource",{"resource_type":"deployment","name":app,"namespace":ns}),
                 ("DescribeResource",{"resource_type":"replicaset","name":"recommendationservice-7bf5b7d9b8","namespace":ns})]
        predictions=[("namespace_pod_quota_exceeded","namespace/"+ns),
                     ("kubernetes_object_creation_failure","app/"+app),
                     ("namespace_cpu_quota_exceeded","namespace/"+ns)]
        return "boutique/admission/41",3,actions,predictions,("exceeded quota:", "pods=")
    if name=="component":
        actions=[("CheckNodeServiceStatus",{"node_name":"worker-01","service_name":"containerd"}),
                 ("DescribeResource",{"resource_type":"nodes","name":"worker-01"}),
                 ("DescribeResource",{"resource_type":"pods","namespace":ns,"name":"adservice-d68dfc56-lbl9p"})]
        return "boutique/infrastructure/1",4,actions,[(x,"node/worker-01") for x in
            ("containerd_unavailable","kubelet_unavailable","kube_proxy_unavailable")],("inactive (dead)","container runtime is down","FailedCreatePodSandBox")
    app="checkoutservice"
    actions=[("DescribeResource",{"resource_type":kind,"name":obj,"namespace":ns})
             for kind,obj in (("pods","checkoutservice-8445f8b6cb-ddpmg"),
                              ("replicasets","checkoutservice-8445f8b6cb"),("deployments",app))]
    if name in {"stable_route","qualified_alternative"}:
        actions.append(("DescribeResource",{"resource_type":"services","name":app,"namespace":ns}))
    predictions=[(cause,"app/"+app) for cause in ("service_protocol_mismatch","service_selector_mismatch","service_port_mapping_mismatch")]
    return "boutique/service/25",3 if name=="no_read_budget" else 4,actions,predictions,("5050/UDP","5050/TCP")


def sdk_for(name, actions, predictions, terms):
    def draft(rows):
        return {"key_evidence_summary":"Controlled paired native fixture.",
                "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":obj}
                                      for i,(cause,obj) in enumerate(rows,1)]}
    initial=predictions
    if name in {"unreachable_lead","no_read_budget","qualified_alternative"}:
        initial=[("pod_cpu_overload",predictions[0][1]),*predictions[:2]]
    queue=iter([*actions,("Submit",draft(initial))])
    issued=[]
    def completion(**kwargs):
        if kwargs.get("response_format"):
            context=json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
            spans=[span for obs in context["observations"] if obs["status"]=="observed"
                   for span in obs["spans"]]
            ids=[s["id"] for s in spans if any(term in s["text"] for term in terms)]
            content=json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown","evidence_ids":ids[:3]})
            issued.append("review")
        else:
            action,args=next(queue,(None,None))
            if action is None:
                if issued.count("redraft")>=1:
                    raise AssertionError("unexpected repeated scripted draft request")
                action,args="Submit",draft(predictions)
                issued.append("redraft")
            else:
                issued.append("diagnostic")
            content=f"Thought: Controlled paired native fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                               usage=None,model="local-paired-fixture",id="local-fixture")
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))),issued


def run(root,out):
    revision=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if revision not in {BASE,NEW}:
        raise ValueError("not a pinned experiment revision")
    runtime_dir=root/"research/rca_evidence/runtime"
    sys.path.insert(0,str(runtime_dir))
    from adapters import engine
    from asrs import snapshot_hooks
    from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation, CANARY
    import asrs_snapshot
    if not Path(asrs_snapshot.__file__).resolve().is_relative_to(runtime_dir.resolve()):
        raise ValueError("wrong runtime import origin")
    original=asrs_snapshot.evaluate_snapshot_candidates
    rows=[]
    with TemporaryDirectory(prefix="asrs-pair-") as temp, engine(root) as runtime:
        import quota_online
        for strategy in STRATEGIES:
            for name in FIXTURES:
                case,budget,actions,predictions,terms=fixture(name)
                sdk,issued=sdk_for(name,actions,predictions,terms)
                prefixes=[]
                def capture(ledger,proposals,component,rules):
                    proposals=list(proposals)
                    observed=[{k:e[k] for k in ("step","tool","args","status","observation_sha256")} for e in ledger.entries]
                    identity=[(p["root_cause"],p["fault_object"]) for p in proposals]
                    evaluated=original(ledger,proposals,component,rules)
                    prefixes.append({"digest":digest([observed,identity]),
                         "observations":len(observed),
                         "logic_digest":digest(sorted((c.identity,dict(c.conditions)) for c,_ in evaluated))})
                    return evaluated
                dest=Path(temp)/strategy/name
                with patch.object(asrs_snapshot,"evaluate_snapshot_candidates",capture), metadata_canary(root/"benchmark"/case) as isolation:
                    sdk.chat.completions.create=guarded_completion(sdk.chat.completions.create,isolation)
                    result=runtime.kernel.dispatch(case,dest,runtime.kernel.r.Settings(tools=budget,models=15,acquisition=strategy),
                         sdk,snapshot_hooks(runtime,graded_bounded=True),quota_online.QuotaContext)
                verify_isolation(isolation)
                events=json.loads((dest/"reviews.json").read_text(encoding="utf-8"))
                if not events or not prefixes or any(e.get("asrs_error") for e in events) or result["status"] not in {"accept","abstain"}:
                    raise ValueError("paired fixture failed: "+name)
                for filename in ("trace.json","reviews.json","ledger.json","result.json"):
                    if CANARY in (dest/filename).read_text(encoding="utf-8"):
                        raise ValueError("metadata canary leaked")
                last=events[-1]
                reads=[r for event in events for r in event.get("strict_followups",[])]
                rows.append({"fixture":name,"strategy":strategy,"status":result["status"],
                    "tools":result["tools"],"models":result["model_calls"],"reviews":issued.count("review"),
                    "redrafts":issued.count("redraft"),"automatic_reads":len(reads),
                    "terminal":last["asrs_decision"].get("terminal_status"),
                    "prefixes":prefixes})
    out.write_text(json.dumps({"revision":revision,"rows":rows},indent=2),encoding="utf-8")


def compare(old,new):
    if old["revision"]!=BASE or new["revision"]!=NEW:
        raise ValueError("wrong comparison revisions")
    def index(data):
        rows={(r["strategy"],r["fixture"]):r for r in data["rows"]}
        if len(rows)!=len(data["rows"]) or set(rows)!={(s,f) for s in STRATEGIES for f in FIXTURES}:
            raise ValueError("incomplete paired fixture matrix")
        return rows
    a,b=index(old),index(new)
    results=[]
    for key in sorted(a):
        before,after=a[key],b[key]
        left,right=before["prefixes"],after["prefixes"]
        common=0
        for x,y in zip(left,right):
            if x["digest"]!=y["digest"]:
                break
            if x["logic_digest"]!=y["logic_digest"]:
                raise ValueError("logical conditions changed on identical observed prefix")
            common+=1
        if common==0:
            raise ValueError("different initial observations or candidate draft")
        # Export counts and fixed fixture identifiers only, not receipt hashes.
        result={"strategy":key[0],"fixture":key[1],"identical_initial_prefix":True,
                "shared_prefix_count":common,"same_complete_prefix_sequence":common==len(left)==len(right)}
        for label,row in (("before",before),("after",after)):
            result[label]={k:row[k] for k in ("status","tools","models","reviews","redrafts","automatic_reads","terminal")}
        results.append(result)
    for row in results:
        if row["fixture"]=="unreachable_lead":
            if row["before"]["status"]!="abstain" or row["after"]["status"]!="accept":
                raise ValueError("expected multi-candidate recovery not reproduced")
        elif row["before"]["status"]!=row["after"]["status"]:
            raise ValueError("unexpected control fixture acceptance change")
    return {"scope":"exposed_scripted_native_pairs_not_accuracy_or_full_counterfactual_trajectory",
            "baseline":BASE,"refactored":NEW,"pairs":len(results),
            "baseline_accept":sum(r["before"]["status"]=="accept" for r in results),
            "refactored_accept":sum(r["after"]["status"]=="accept" for r in results),
            "live_model_requests":0,"rows":results}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    p=sub.add_parser("run");p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p=sub.add_parser("compare");p.add_argument("--baseline",type=Path,required=True);p.add_argument("--refactored",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.mode=="run":
        run(args.root.resolve(),args.out)
    else:
        report=compare(json.loads(args.baseline.read_text()),json.loads(args.refactored.read_text()))
        args.out.write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report))
