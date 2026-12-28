"""Exact revision Advisor offer expansion probe (pool change allowed).

Previously exposed development cases only. Fixed initial reads; no cache-key
enumeration, no label access, no model calls. Advisor-only trajectories,
not autonomous Agent diagnosis or official accuracy. Private fingerprints
are temporary; only aggregate results are exported.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

BASE="78f0da0c3d31c7cc43f1cbd9e1b2111d48dd5266"
NEW="c4d17338a14c102e0b81deecb472098770ace94a"
LIMIT=50
STRATEGIES=("direct_fill","cdea")


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def cases_at(root):
    path=root/"research/rca_evidence/runtime"
    cohort=json.loads((path/"development_cohort.json").read_text())
    pilot=json.loads((path/"graded_pilot_cohort.json").read_text())
    return sorted(set(cohort["cases"])|set(cohort["provenance"]["detailed_reads_this_development_sequence"])
                  |set(pilot["cases"])|set(pilot["provenance"]["additional_detailed_reads_stage28"]))


def append(ledger,registry,tool,args):
    # Match native ToolExecutor string representation. No raw output export.
    try:
        raw=str(registry[tool]._run(**args))
        error=None
    except (ValueError,TypeError,KeyError) as exc:
        raw,error="",type(exc).__name__
    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
        action_name=tool,action_input=args,observation=raw,error=error))


def summarize_plan(plan):
    comparison=plan["policy_comparison"]
    quality=plan.get("quality_priority",{})
    joint=plan.get("joint_priority",{})
    return {"pool":digest(sorted(plan["pool"],key=lambda x:x["signature"])),
            "selected":digest(plan["selected"]),
            "cdea":digest(comparison["cdea"]),
            "direct":digest(comparison["direct_fill"]),
            "feasible":comparison["feasible_actions"],
            "status":comparison["status"],
            "quality":quality.get("status"),"quality_changed":quality.get("changed_selection",False),
            "joint":joint.get("status"),"joint_changed":joint.get("changed_selection",False)}


def opportunity_counts(evaluated,checks):
    from asrs_relations import assess_relation,Obligation
    result=Counter()
    result["prefixes"]=1
    result["candidates"]=len(evaluated)
    anchors=[(c,d) for c,d in evaluated if d.get("competition_scope_key")
             and all(c.conditions[k]=="supported" for k in "BML")
             and c.conditions["X"]!="conflict"]
    result["prefix_with_candidates"]=bool(evaluated)
    result["prefix_with_local_anchor"]=bool(anchors)
    result["local_anchors"]=len(anchors)
    for c,d in evaluated:
        if not any(c.conditions[k]=="unknown" for k in "BML"):
            continue
        result["incomplete_local_candidates"]+=1
        result["incomplete_with_scope"]+=bool(d.get("competition_scope_key"))
        result["incomplete_with_next_checks"]+=bool(d.get("next_checks") or d.get("advisor_read_batch"))
        result["incomplete_with_binding_discovery"]+=bool(d.get("graded_binding_next_checks"))
        result["incomplete_with_declared_targets"]+=bool(d.get("next_check_obligations"))
        result["incomplete_with_x_refuted"]+=c.conditions["X"]=="refuted"
        for anchor,detail in anchors:
            if anchor.identity==c.identity or detail.get("competition_scope_key")!=d.get("competition_scope_key"):
                continue
            result["same_scope_incomplete_pairs"]+=1
            rel=assess_relation(anchor,detail,c,d)
            if rel.obligation==Obligation.BLOCKING and rel.reason!="conflicting_evidence":
                result["blocking_pairs"]+=1
                result["blocking_pairs_with_offers"]+=bool(d.get("next_checks") or d.get("advisor_read_batch"))
                result["blocking_pairs_with_targets"]+=bool(d.get("next_check_obligations"))
    result["admitted_pair_groups"]=len({p for check in checks for p in getattr(check,"competition_groups",())})
    result["prefix_with_admitted_pair"]=bool(result["admitted_pair_groups"])
    return dict(result)


def run(root,out):
    revision=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if revision not in {BASE,NEW}:
        raise ValueError("unexpected revision")
    runtime_dir=root/"research/rca_evidence/runtime"
    sys.path.insert(0,str(runtime_dir))
    from adapters import engine
    from diagnostic_isolation_probe import metadata_canary
    from evidence_ledger import EvidenceLedger
    from cdea import advice_decision
    from cdea_advisor import CDEAAdvisor
    from advisor_plan import validator_advice
    from asrs_snapshot import evaluate_snapshot_candidates
    from snapshot_read_plan import snapshot_read_plan
    from asrs_bounded import graded_decide
    import cdea
    if not Path(cdea.__file__).resolve().is_relative_to(runtime_dir.resolve()):
        raise ValueError("wrong CDEA import")
    records=[]
    with engine(root) as runtime, validator_advice(runtime.component,runtime.component.load_rules()):
        from tools.cloudops import build_tool_registry,create_k8s_tools
        rules=runtime.component.load_rules()
        for case in cases_at(root):
            system,category,_=case.split("/")
            case_dir=root/"benchmark"/case
            for strategy in STRATEGIES:
                with metadata_canary(case_dir) as isolation:
                    registry=build_tool_registry(create_k8s_tools(str(case_dir),system=system,fault_category=category))
                    ledger=EvidenceLedger(system)
                    for kind in ("pods","deployments"):
                        append(ledger,registry,"GetResources",{"namespace":system,"resource_type":kind})
                    append(ledger,registry,"GetAlerts",{})
                    tools=SimpleNamespace(remaining=LIMIT-len(ledger.entries))
                    advisor=CDEAAdvisor(None,registry,tools)
                    prefixes=[]
                    while True:
                        tools.remaining=LIMIT-len(ledger.entries)
                        evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,rules)
                        logic=sorted((c.identity,dict(c.conditions)) for c,_ in evaluated)
                        state=SimpleNamespace(metadata={"namespace":system},history=ledger.steps,
                                              current_step=len(ledger.steps))
                        question,checks,_=advisor.choices(state) if tools.remaining else (None,[],[])
                        plan=advice_decision(question,checks,tools.remaining,strategy)
                        prefix={"fingerprint":digest([(e["tool"],e["args"],e["status"],e["observation_sha256"]) for e in ledger.entries]),
                                "logic":digest(logic),"advisor":summarize_plan(plan),"opportunity":opportunity_counts(evaluated,checks),"snapshots":{}}
                        local=[c for c,_ in evaluated if all(c.conditions[k]=="supported" for k in "BML")
                               and c.conditions["X"]=="unknown"]
                        for lead in local:
                            snap,wire=snapshot_read_plan(evaluated,lead.identity,ledger,registry,(),tools.remaining,strategy,
                                investigate_competitors=True,include_material_rivals=True,multi_candidate=True)
                            prefix["snapshots"][digest(lead.identity)]=summarize_plan(snap)
                        prefixes.append(prefix)
                        if plan["selected"] is None:
                            break
                        check=next(c for c in checks if c.signature==plan["selected"])
                        if not tools.remaining:
                            raise ValueError("budget exceeded")
                        append(ledger,registry,check.tool,check.arguments)
                    qualified=[c.identity for c in local if graded_decide(evaluated,proposed=c.identity,
                        format_valid=True,remaining_tools=0,remaining_models=0)["decision"]=="accept"]
                    if isolation["label_read_attempts"]:
                        raise ValueError("label access")
                    records.append({"case":case,"strategy":strategy,"prefixes":prefixes,
                                    "reads":len(ledger.entries),"observed":sum(e["status"]=="observed" for e in ledger.entries),
                                    "final_local":sorted(digest(c.identity) for c in local),
                                    "final_qualified":sorted(digest(c) for c in qualified),
                                    "ceiling_reached":len(ledger.entries)==LIMIT})
    out.write_text(json.dumps({"revision":revision,"limit":LIMIT,"records":records}),encoding="utf-8")


def compare(old,new):
    if (old["revision"],new["revision"],old["limit"],new["limit"])!=(BASE,NEW,LIMIT,LIMIT):
        raise ValueError("revision or ceiling mismatch")
    def index(data):
        rows={(r["case"],r["strategy"]):r for r in data["records"]}
        if len(rows)!=len(data["records"]):
            raise ValueError("duplicate records")
        return rows
    a,b=index(old),index(new)
    if not a or set(a)!=set(b):
        raise ValueError("unpaired cases")
    counts=Counter()
    by_category={}
    plan_counts={k:Counter() for k in ("advisor","snapshot")}
    totals={k:Counter() for k in STRATEGIES}
    opportunities={k:Counter() for k in ("old","new")}
    def compare_plan(left,right,kind):
        c=plan_counts[kind]
        c["shared_prefix_plans"]+=1
        if left["pool"]!=right["pool"]:
            c["changed_pool"]+=1
        else:
            c["same_pool"]+=1
            c["same_pool_cdea_changed"]+=left["cdea"]!=right["cdea"]
        c["direct_changed"]+=left["direct"]!=right["direct"]
        c["feasible"]+=bool(right["feasible"])
        c["multiple_feasible"]+=right["feasible"]>1
        c["cdea_changed"]+=left["cdea"]!=right["cdea"]
        c["quality_evaluated"]+=right["quality"]=="evaluated"
        c["quality_limited"]+=right["quality"]=="search_limited"
        c["joint_evaluated"]+=right["joint"]=="evaluated"
        c["joint_limited"]+=right["joint"]=="search_limited"
        c["joint_changed"]+=right["joint_changed"]
    for key in sorted(a):
        before,after=a[key],b[key]
        strategy=key[1]
        local=by_category.setdefault(key[0].split("/")[1],Counter())
        flags={"pairs":1,"different_final_local":before["final_local"]!=after["final_local"],
               "different_final_qualified":before["final_qualified"]!=after["final_qualified"],
               "new_only_qualified":bool(set(after["final_qualified"])-set(before["final_qualified"])),
               "old_only_qualified":bool(set(before["final_qualified"])-set(after["final_qualified"]))}
        common=0
        for x,y in zip(before["prefixes"],after["prefixes"]):
            if x["fingerprint"]!=y["fingerprint"]:
                break
            if x["logic"]!=y["logic"] or set(x["snapshots"])!=set(y["snapshots"]):
                raise ValueError("validator state changed at same observations")
            common+=1
            compare_plan(x["advisor"],y["advisor"],"advisor")
            for k in x["snapshots"]:
                compare_plan(x["snapshots"][k],y["snapshots"][k],"snapshot")
        if not common:
            raise ValueError("initial prefix mismatch")
        flags["same_full_trajectory"]=common==len(before["prefixes"])==len(after["prefixes"])
        # This intervention changes admission; either strategy may diverge.
        for k,v in flags.items():
            counts[k]+=v;local[k]+=v;totals[strategy][k]+=v
        for label,row in (("old",before),("new",after)):
            for prefix in row["prefixes"]:
                opportunities[label].update(prefix["opportunity"])
            totals[strategy][label+"_reads"]+=row["reads"]
            totals[strategy][label+"_observed"]+=row["observed"]
            totals[strategy][label+"_qualified_runs"]+=bool(row["final_qualified"])
            totals[strategy][label+"_ceiling_reached"]+=row["ceiling_reached"]
    return {"scope":"exposed_fixed_seed_offer_expansion_not_pure_ranking_or_accuracy",
            "baseline":BASE,"refactored":NEW,"cases":len({k[0] for k in a}),"tool_ceiling":LIMIT,
            "opportunities":{k:dict(v) for k,v in opportunities.items()},
            "counts":dict(counts),"by_category":{k:dict(v) for k,v in by_category.items()},
            "plans":{k:dict(v) for k,v in plan_counts.items()},
            "strategies":{k:dict(v) for k,v in totals.items()},"live_model_requests":0}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    p=sub.add_parser("run");p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p=sub.add_parser("compare");p.add_argument("--baseline",type=Path,required=True);p.add_argument("--refactored",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.mode=="run":
        run(args.root.resolve(),args.out)
    else:
        result=compare(json.loads(args.baseline.read_text()),json.loads(args.refactored.read_text()))
        args.out.write_text(json.dumps(result,indent=2),encoding="utf-8")
        print(json.dumps(result))
