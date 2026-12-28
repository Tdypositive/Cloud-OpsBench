"""Evaluate identical natural autonomous drafts and their actual observation prefix.

No model review, new query, hidden cache read or label access is performed.
This is the stopping-gate component of RQ2, not the entire ASRS policy.
"""
import argparse
from collections import Counter
from pathlib import Path

from run_development import ROOT, arm_path, read, revision, verify_plan, write
from evidence_ledger import EvidenceLedger
from asrs_decision import decide
from types import SimpleNamespace


def restore_prefix(path, namespace):
    observed = read(path / "observations.json")
    persisted = read(path / "ledger.json")
    ledger = EvidenceLedger(namespace)
    for row in observed:
        ledger.append(SimpleNamespace(step_id=row["step"], action_name=row["tool"],
                      action_input=row["arguments"], observation=row["observation"], error=row["error"]))
    if ledger.entries != persisted:
        raise ValueError("Fixed prefix does not reproduce the original evidence ledger")
    return ledger


def compare_prefix(ledger, predictions, runtime, rules):
    from asrs_snapshot import evaluate_snapshot_candidates
    assessed = evaluate_snapshot_candidates(ledger, predictions, runtime.component, rules)
    candidates = [candidate for candidate, _ in assessed]
    lead = predictions[0]
    proposed = lead["root_cause"] + "@" + lead["fault_object"]
    settings = dict(scope="snapshot", proposed=proposed, format_valid=True,
                    remaining_tools=0, remaining_models=0)
    strict = decide(candidates, **settings)
    local = decide(candidates, **settings, acceptance_policy="bml_ablation")
    from asrs_bounded import graded_decide
    graded = graded_decide(assessed, proposed=proposed, format_valid=True,
                           remaining_tools=0, remaining_models=0)
    # Re-run the observable validators on the same ledger, since the
    # policy changes some M/L predicates, not just the stopping gate.
    observed = evaluate_snapshot_candidates(ledger, predictions, runtime.component, rules, observable=True)
    observable = graded_decide(observed, proposed=proposed, format_valid=True,
                               remaining_tools=0, remaining_models=0, observable=True)
    return {"proposed": proposed, "strict": strict, "local_bml_ablation": local, "graded_bounded": graded,
            "observable_sufficient": observable,
            "native_observations":len(ledger.entries), "new_model_calls":0, "new_tool_calls":0}


def summarize(rows, scores=None):
    counts = {}
    for row in rows:
        arm = counts.setdefault(row["arm"], Counter())
        arm["autonomous_drafts"] += 1
        key = (row["case"], row["arm"])
        for policy in ("strict", "local_bml_ablation", "graded_bounded", "observable_sufficient"):
            if policy not in row:
                continue
            if policy == "graded_bounded":
                arm["graded_status_"+row[policy]["terminal_status"]] += 1
            accept = row[policy]["decision"] == "accept"
            arm[policy+"_accepted"] += accept
            arm[policy+"_blocked"] += not accept
            if scores is not None and key in scores:
                correct = scores[key] == 1
                arm[policy+"_scored"] += 1
                arm[policy+("_correct_accepted" if accept else "_correct_blocked")] += correct
                arm[policy+("_wrong_accepted" if accept else "_wrong_blocked")] += not correct
    return {arm:dict(values) for arm,values in counts.items()}


def audit(root, output, official=None):
    from adapters import engine
    plan = read(output / "plan.json")
    verify_plan(root, plan, revision(ROOT))
    scores = {(r["case"],r["arm"]):r["metrics"]["JRA"] for r in
              (official or {}).get("per_case_official_metrics", [])}
    rows, missing = [], []
    with engine(root) as runtime:
        rules = runtime.component.load_rules()
        for item in plan["assignments"]:
            case = item["case"]
            for arm in ("direct_autonomous", "cdea_autonomous"):
                if arm not in plan["arms"]:
                    continue
                path = arm_path(output, case, arm)
                if not (path/"result.json").is_file():
                    missing.append({"case":case,"arm":arm,"reason":"missing_run"})
                    continue
                result = read(path/"result.json")
                if result["status"] != "accept" or not result["predictions"]:
                    missing.append({"case":case,"arm":arm,"reason":"no_autonomous_accepted_draft"})
                    continue
                if not (path/"observations.json").is_file():
                    missing.append({"case":case,"arm":arm,"reason":"raw_prefix_unavailable"})
                    continue
                trace = read(path/"trace.json")
                namespace = trace.get("metadata",{}).get("namespace")
                if not namespace:
                    raise ValueError("Prefix namespace not recorded")
                ledger = restore_prefix(path, namespace)
                if any(e["step"] < 0 for e in ledger.entries):
                    # Do not mix later automatic reads into the common prefix.
                    missing.append({"case":case,"arm":arm,"reason":"automatic_read_prefix_not_isolated"})
                    continue
                rows.append({"case":case,"arm":arm,**compare_prefix(ledger,result["predictions"],runtime,rules)})
    return {"scope":"same_autonomous_draft_gate_only_no_model_review_or_followup",
            "counts":summarize(rows, scores if official is not None else None),
            "rows":rows,"missing":missing,"new_model_calls":0,"new_tool_calls":0,
            "note":"Zero strict acceptance does not establish same-coverage reliability."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,default=ROOT)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--official",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    result=audit(args.data_root.resolve(),args.output,read(args.official) if args.official else None)
    write(args.out,result)
    print(__import__("json").dumps({k:v for k,v in result.items() if k!="rows"},ensure_ascii=False))


if __name__=="__main__":
    main()
