"""Branch an authenticated native prefix once; probe all named service anchors.

The static-completion path is a stand-alone fixture on the CDEA acquisition
class. No original-agent, scorer, provider, or live launch modifications.
"""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

from openai.types.chat import ChatCompletion
from cdea_static_contrast import completion,observed_comparison
from native_cdea_acquisition import NativeCDEA
from native_main_experiment import ROOT
from native_treatment import execute
from overnight_pair_readback import FROZEN, PLAN, SEALED
from overnight_matrix_replay import reverse_projection
from paired_cdea_development import install_denials
from paired_cdea_execution_preflight import reply_fixture
from route_cdea_paired_preflight import SETTINGS, raw_cache
from route_paid_readback import read
import route_paid_readback as archive
from asrs_workload import PROTOCOL


def fixture(tool,args):
    return "Thought: Offline step.\nAction: "+tool+"\nAction Input: "+json.dumps(args)


def run(out,case,replies):
    prompts=[]
    def provide(**kwargs):
        assert kwargs["model"]=="qwen3.8-flash"
        assert kwargs["temperature"]==0.0
        assert kwargs["max_tokens"]==SETTINGS["diagnostic_tokens"]
        idx=len(prompts)
        assert idx <= len(replies)
        prompts.append(kwargs["messages"][0]["content"])
        record=reply_fixture()
        if idx<len(replies):
            row=replies[idx]
            if isinstance(row,str):
                record["choices"][0]["message"]["content"]=row
            else:
                return NS(id=row["response_id"],model=row["model"],usage=NS(model_dump=lambda **_:row["usage"]),
                          choices=[NS(finish_reason=row["finish_reason"],message=NS(content=row["text"]))])
        return ChatCompletion.model_validate(record)
    sdk=NS(chat=NS(completions=NS(create=provide)))
    with (out.parent/"worker.private").open("a") as private,redirect_stdout(private):
        execute(ROOT,case,out,cdea=True,asrs=False,settings=SETTINGS,model="qwen3.8-flash",
                temperature=0.0,qwen=False,sdk=sdk,stateful_cdea=True,shared_output_protocol=True)
    assert len(prompts)==len(replies)+1
    result=read(out/"result.json")
    assert not result["asrs"] and not read(out/"reviews.json")
    steps=read(out/"trace.json")["steps"]
    assert [s["prompt"] for s in steps]==prompts
    return prompts,steps,read(out/"ledger.json"),result["online_evidence"],read(out/"advice.json")


def topology(tmp,verified):
    case="boutique/performance/24"
    folder=verified/case/"native_cdea"
    original=read(folder/"trace.json")["steps"]
    rows=[json.loads(s) for s in (folder/"model.jsonl").read_text().splitlines()]
    n=next(i for i,s in enumerate(original,1) if s["action_name"]=="GetServiceDependencies")
    assert n==7
    for row,step in zip(rows[:n],original[:n],strict=True):
        assert row["prompt"]==step["prompt"] and sha256(row["prompt"].encode()).hexdigest()==row["prompt_sha256"]
    original_plan=NativeCDEA._plan
    checks=[]
    def contrast(self,*,audit=None):
        planned,deferred=original_plan(self,audit=audit)
        if planned is None:
            planned=completion(self.ledger,self.registry)
            if planned is not None:
                checks.append((self.ledger,planned))
        return planned,deferred
    with patch.object(NativeCDEA,"_plan",contrast):
        prompts,steps,entries,online,advice=run(tmp/"fixed",case,rows[:n])
    assert [reverse_projection(p) for p in prompts[:n]]==[s["prompt"] for s in original[:n]]
    old=read(folder/"ledger.json")
    prefix=read(folder/"result.json")["online_evidence"]["frames"][n]["prefix"]
    assert prefix==n+1 and entries[:prefix]==old[:prefix]
    assert online["frames"][:n]==read(folder/"result.json")["online_evidence"]["frames"][:n]
    added=entries[prefix:]
    summary=dict(historical_replies=n,first_n_requests_exactly_reconstructed=True,identical_head_receipts=prefix,
                 appended_reads=len(added),admitted=bool(checks),external_calls=0,labels_read=0)
    if added:
        new,=added
        assert new["step"]<0 and new["tool"]=="GetServiceDependencies" and new["status"]=="observed"
        selected,=[a for a in advice if (a.get("read") or {}).get("receipt")==new]
        assert selected["selected_basis"]["role"]=="semantic_comparison_input"
        assert not selected["candidate_read_outcome"]["declared_direct_potential"]
        assert not selected["candidate_read_outcome"]["receipt_bound_declared_ml_effect"]
        contrast_view=observed_comparison(checks[-1][0],online["state"]["A"][-1:])
        assert contrast_view and len(contrast_view["displayed_trees"])==2
        assert len({t["root"] for t in contrast_view["displayed_trees"]})==2
        raw=read(tmp/"fixed"/"observations.json")[-1]["observation"]
        assert raw and json.dumps(raw,ensure_ascii=False) in prompts[-1]
        summary.update(common_displayed_descendants=len(contrast_view["shared_displayed_descendants"]),
            automatic_receipt_visible=True,basis_refs=checks[-1][1][2],root_count=len(contrast_view["displayed_trees"]),
            bound_mechanism_or_linkage=False,limit="next_request_only_static_not_executed_path")
    print("STATIC_PREFIX "+json.dumps(summary),flush=True)


def services(tmp):
    case="boutique/service/25"
    ns="boutique"
    cache=raw_cache(ROOT/"benchmark"/case/"tool_cache.json")
    # Enumerate every name in the raw unfiltered Service inventory. No
    # sorting/filtering by transport, port, workload name or correctness.
    inventory=dict(resource_type="services",name="",namespace=ns)
    table=next(v for k,v in cache.items() if k.startswith("GetResources:") and json.loads(k.partition(":")[2])==inventory)
    names=sorted({line.split()[0] for line in table.strip().splitlines()[1:] if line.strip()})
    counts=Counter()
    automatic=Counter()
    for idx,name in enumerate(names):
        scope=dict(resource_type="services",name=name,namespace=ns)
        script=[fixture("GetResources",inventory),
                fixture("GetResources",dict(resource_type="pods",name="",namespace=ns,output_wide=True)),
                fixture("DescribeResource",scope),
                fixture("GetResources",dict(resource_type="endpoints",name="",namespace=ns)),
                fixture("GetAlerts",{})]
        prompts,steps,entries,online,advice=run(tmp/("route"+str(idx)),case,script)
        if all(s["action_type"]=="tool" and not s["error"] for s in steps[:3]):
            counts["first_three_native_ok"]+=1
        if any(e["step"]==3 and e["status"]=="observed" and e["args"]==scope for e in entries):
            counts["native_detail_observed"]+=1
        auto=[e for e in entries if e["step"]<0]
        for e in auto:
            automatic[e["tool"]+"/"+e["args"].get("resource_type","")]+=1
        findings=online["state"]["V"]
        counts["protocol_bound_BML"]+=int(any(h.startswith(PROTOCOL+"@") and all(v.get(k)=="supported" for k in "BML")
                                                 for h,v in findings.items()))
        counts["local_route_deliveries"]+=int(any('"verified_local_route_comparison":' in p for p in prompts))
        counts["automatic_routes"]+=bool(auto)
    print("SERVICE_PREFIX "+json.dumps(dict(scripts=len(names),native_prefix="inventory; wide pods; each Service; endpoints; alerts",
          counts=dict(counts),automatic=dict(automatic),external_calls=0,labels_read=0)),flush=True)


def main():
    install_denials(ROOT)
    with TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        if len(sys.argv)==1:
            return services(tmp)
        archive.SEALED_SHA=SEALED
        verified=archive.unpack(Path(sys.argv[1]),tmp,os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(verified/"plan.json")
        assert plan["code_revision"]==FROZEN and plan["plan_id"]==PLAN
        topology(tmp,verified)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("PREFIX_ERROR "+type(exc).__name__+" "+str(where))
