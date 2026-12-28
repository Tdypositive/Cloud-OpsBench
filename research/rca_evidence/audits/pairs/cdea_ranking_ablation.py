"""Within-revision ranking ablation on exposed native Advisor trajectories.

Same validators, offer generation, ceiling, and observations at each common
prefix. Disable only quality/joint ranking in the legacy arm. Two fixed seed
profiles; the second extends the seed from actual service inventory only.
No model calls or correctness labels. Aggregate qualification is not accuracy.
"""
import argparse
from collections import Counter
from pathlib import Path
import json
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

from paired_replay_helpers import append, cases_at, digest

REVISION="96a7b3cbf53ce7704821b20c21811e8e58256e99"
LIMIT=50
POLICIES=("direct_fill","legacy_cdea","quality_cdea")
PROFILES=("inventory_alert","service_inventory")


def compare_plans(plans):
    """Check that all three policies receive identical admitted goals/pool."""
    if set(plans)!=set(POLICIES):
        raise ValueError("incomplete ranking controls")
    full=plans["quality_cdea"]
    for p in plans.values():
        if (p["pool"]!=full["pool"] or p["branches"]!=full["branches"]
                or p["verified_slots"]!=full["verified_slots"]
                or p.get("remaining_calls")!=full.get("remaining_calls")
                or p["policy_comparison"]["feasible_actions"]!=full["policy_comparison"]["feasible_actions"]):
            raise ValueError("ranking-only intervention changed pool or goal state")
    if plans["direct_fill"]["selected"]!=full["policy_comparison"]["direct_fill"]:
        raise ValueError("direct-fill control mismatch")
    selected={k:p["selected"] for k,p in plans.items()}
    q=full.get("quality_priority",{})
    j=full.get("joint_priority",{})
    return {"prefixes":1,"feasible":bool(full["policy_comparison"]["feasible_actions"]),
            "multiple_feasible":full["policy_comparison"]["feasible_actions"]>1,
            "legacy_vs_quality_different":selected["legacy_cdea"]!=selected["quality_cdea"],
            "direct_vs_quality_different":selected["direct_fill"]!=selected["quality_cdea"],
            "direct_vs_legacy_different":selected["direct_fill"]!=selected["legacy_cdea"],
            "quality_evaluated":q.get("status")=="evaluated",
            "quality_limited":q.get("status")=="search_limited",
            "joint_evaluated":j.get("status")=="evaluated",
            "joint_limited":j.get("status")=="search_limited",
            "joint_changed":j.get("changed_selection",False)}


def run(root, *, limit=LIMIT, profiles=PROFILES):
    if type(limit) is not int or limit<50 or not profiles or any(p not in PROFILES for p in profiles):
        raise ValueError("invalid sensitivity configuration")
    rev=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if rev!=REVISION:
        raise ValueError("unexpected frozen revision")
    runtime_dir=root/"research/rca_evidence/runtime"
    sys.path.insert(0,str(runtime_dir))
    import cdea
    import snapshot_read_plan as snap
    from adapters import engine
    from advisor_plan import validator_advice
    from cdea_advisor import CDEAAdvisor
    from cdea_actions import validated_arguments
    from evidence_ledger import EvidenceLedger
    from diagnostic_isolation_probe import metadata_canary
    from observation_helpers import rows,RESOURCE_NAME
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_bounded import graded_decide
    if not Path(cdea.__file__).resolve().is_relative_to(runtime_dir.resolve()):
        raise ValueError("incorrect runtime import")
    original_select=cdea.select

    def legacy_select(*a,**kw):
        return original_select(*a,**(kw|{"quality_first":False}))

    def plans_for(fn):
        full=fn("cdea")
        direct=fn("direct_fill")
        with patch.object(cdea,"select",legacy_select),patch.object(snap,"select",legacy_select):
            old=fn("cdea")
        return {"quality_cdea":full,"direct_fill":direct,"legacy_cdea":old}

    def seed(ledger,registry,profile):
        for kind in ("pods","deployments"):
            append(ledger,registry,"GetResources",{"namespace":ledger.namespace,"resource_type":kind})
        append(ledger,registry,"GetAlerts",{})
        if profile=="service_inventory":
            args={"namespace":ledger.namespace,"resource_type":"services"}
            if validated_arguments("GetResources",args,registry,ledger.namespace) is not None:
                append(ledger,registry,"GetResources",args)
                if ledger.entries[-1]["status"]=="observed":
                    names=rows(ledger.steps[-1].observation,["NAME","TYPE"])
                    # Select only displayed identities, never hidden cache keys.
                    # Retain at least one call for the decision phase.
                    for name in sorted(names):
                        if len(ledger.entries)>=LIMIT-1:  # freeze original seed cap even when sensitivity ceiling increases
                            break
                        if not re.fullmatch(RESOURCE_NAME,name):
                            continue
                        args={"namespace":ledger.namespace,"resource_type":"services","name":name}
                        if validated_arguments("DescribeResource",args,registry,ledger.namespace) is not None:
                            append(ledger,registry,"DescribeResource",args)

    counts={profile:{"advisor":Counter(),"snapshot":Counter(),"seed":Counter(),
                     "policies":{p:Counter() for p in POLICIES},"pairs":Counter(),
                     "categories":{}} for profile in profiles}
    cases=cases_at(root)
    with engine(root) as runtime,validator_advice(runtime.component,runtime.component.load_rules()):
        from tools.cloudops import build_tool_registry,create_k8s_tools
        rules=runtime.component.load_rules()
        for case in cases:
            system,category,_=case.split("/")
            for profile in profiles:
                report=counts[profile]
                category_counts=report["categories"].setdefault(category,Counter())
                seen=set()
                results={}
                expected_seed=None
                for policy in POLICIES:
                    with metadata_canary(root/"benchmark"/case) as isolation:
                        registry=build_tool_registry(create_k8s_tools(str(root/"benchmark"/case),system=system,fault_category=category))
                        ledger=EvidenceLedger(system)
                        seed(ledger,registry,profile)
                        def fingerprint():
                            return digest([(e["tool"],e["args"],e["status"],e["observation_sha256"]) for e in ledger.entries])
                        seed_fp=fingerprint()
                        if expected_seed is None:
                            expected_seed=seed_fp
                            report["seed"]["cases"]+=1
                            report["seed"]["reads"]+=len(ledger.entries)
                            report["seed"]["service_detail_reads"]+=sum(e["tool"]=="DescribeResource" and e["args"].get("resource_type")=="services" for e in ledger.entries)
                            report["seed"]["service_detail_observed"]+=sum(e["tool"]=="DescribeResource" and e["args"].get("resource_type")=="services" and e["status"]=="observed" for e in ledger.entries)
                        elif expected_seed!=seed_fp:
                            raise ValueError("seed mismatch")
                        tools=SimpleNamespace(remaining=limit-len(ledger.entries))
                        advisor=CDEAAdvisor(None,registry,tools)
                        trace=[]
                        first_qualified=None
                        while True:
                            tools.remaining=limit-len(ledger.entries)
                            evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,rules)
                            local=[c for c,_ in evaluated if all(c.conditions[k]=="supported" for k in "BML")]
                            qualified={c.identity for c in local if graded_decide(evaluated,proposed=c.identity,
                                format_valid=True,remaining_tools=0,remaining_models=0)["decision"]=="accept"}
                            if qualified and first_qualified is None:
                                first_qualified=len(ledger.entries)
                            fp=fingerprint()
                            trace.append(fp)
                            state=SimpleNamespace(metadata={"namespace":system},history=ledger.steps,current_step=len(ledger.steps))
                            question,checks,_=advisor.choices(state) if tools.remaining else (None,[],[])
                            plans=plans_for(lambda strategy:cdea.advice_decision(question,checks,tools.remaining,strategy))
                            comparison=compare_plans(plans)
                            if fp not in seen:
                                seen.add(fp)
                                report["advisor"].update(comparison)
                                category_counts.update(comparison)
                                for lead in local:
                                    p=plans_for(lambda strategy:snap.snapshot_read_plan(
                                        evaluated,lead.identity,ledger,registry,(),tools.remaining,strategy,
                                        investigate_competitors=True,include_material_rivals=True,multi_candidate=True)[0])
                                    report["snapshot"].update(compare_plans(p))
                            selected=plans[policy]["selected"]
                            if selected is None:
                                break
                            if tools.remaining<=0:
                                raise ValueError("ceiling exceeded")
                            check=next(c for c in checks if c.signature==selected)
                            append(ledger,registry,check.tool,check.arguments)
                        if isolation["label_read_attempts"]:
                            raise ValueError("label access")
                        r={"qualified":qualified,"first":first_qualified,"trace":trace}
                        results[policy]=r
                        counter=report["policies"][policy]
                        counter["cases"]+=1
                        counter["terminal_qualified"]+=bool(qualified)
                        counter["ever_qualified"]+=first_qualified is not None
                        counter["reads"]+=len(ledger.entries)
                        counter["observed"]+=sum(e["status"]=="observed" for e in ledger.entries)
                        counter["ceiling_reached"]+=len(ledger.entries)==limit
                        counter["unqualified_ceiling_reached"]+=len(ledger.entries)==limit and not qualified
                        counter["no_selection_before_ceiling"]+=len(ledger.entries)<limit
                        counter["unknown_or_error_reads"]+=sum(e["status"]!="observed" for e in ledger.entries)
                        from observation_helpers import action_key
                        keys=[]
                        for e in ledger.entries:
                            args=validated_arguments(e["tool"],e["args"],registry,ledger.namespace)
                            if args is not None:
                                keys.append(action_key(e["tool"],args))
                        counter["repeated_canonical_reads"]+=len(keys)-len(set(keys))
                        if first_qualified is not None:
                            counter["reads_to_first_qualification_sum"]+=first_qualified
                for other in ("direct_fill","legacy_cdea"):
                    x,y=results[other],results["quality_cdea"]
                    pair=report["pairs"]
                    pair[other+"_pairs"]+=1
                    pair[other+"_same_trajectory"]+=x["trace"]==y["trace"]
                    pair[other+"_new_only_terminal_qualified"]+=not x["qualified"] and bool(y["qualified"])
                    pair[other+"_old_only_terminal_qualified"]+=bool(x["qualified"]) and not y["qualified"]
                    pair[other+"_different_qualified_set"]+=x["qualified"]!=y["qualified"]
                    if x["first"] is not None and y["first"] is not None:
                        pair[other+"_quality_earlier"]+=y["first"]<x["first"]
                        pair[other+"_quality_later"]+=y["first"]>x["first"]
    return {"scope":"same_revision_ranking_only_exposed_native_advisor_not_llm_accuracy",
            "revision":rev,"cases":len(cases),"tool_ceiling":limit,"seed_cap":LIMIT-1,"profiles":counts,"live_model_requests":0}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--tools",type=int,default=LIMIT)
    p.add_argument("--profile",choices=PROFILES,action="append")
    a=p.parse_args()
    report=run(a.root.resolve(),limit=a.tools,profiles=tuple(a.profile or PROFILES))
    a.out.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report))
