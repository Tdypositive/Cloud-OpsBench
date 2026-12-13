"""Paired CDEA pilot reporting readiness: use archived metrics, never labels.

This reducer never executes diagnoses or the benchmark scorer. It consumes
later official case metrics and the label-free report/event log separately.
"""
from collections import Counter
import hashlib
import json
import sys
from pathlib import Path

ARMS=("native_baseline","native_cdea")
EXTERNAL_INCOMPLETE={"worker_failed","arm_validation_failed","provider_halt"}
METRICS=("CA","FA","JRA")


def by_pair(rows):
    out={}
    for row in rows:
        k=(row["case"],row["arm"])
        if k in out:
            raise ValueError("Duplicate case-arm output")
        out[k]=row
    return out


def summarize(plan,label_free,official,events):
    if plan["arms"]!=list(ARMS):
        raise ValueError("Not the frozen paired CDEA-only design")
    if label_free["plan_id"]!=plan["plan_id"]:
        raise ValueError("Mismatched label-free report plan")
    expected={(x["case"],arm) for x in plan["assignments"] for arm in x["arms"]}
    if (len(plan["assignments"])!=3 or len(expected)!=6
            or any(tuple(sorted(x["arms"]))!=tuple(sorted(ARMS)) for x in plan["assignments"])):
        raise ValueError("Expected three cases with precisely two distinct arms")
    results=by_pair(label_free.get("runs",[]))
    scores=by_pair(official.get("per_case_metrics",[]))
    if not results.keys()<=expected or not scores.keys()<=expected:
        raise ValueError("Unexpected case/arm")
    if official:
        other=official.get("diagnostics",{})
        if other.get("plan_id")!=plan["plan_id"] or by_pair(other.get("runs",[]))!=results:
            raise ValueError("Official scorer diagnostics differ from the label-free report")
    starts=Counter()
    failures={}
    for e in events:
        key=(e.get("case"),e.get("arm"))
        kind=e.get("event")
        if key not in expected:
            raise ValueError("Run event outside cohort")
        if kind=="started":
            starts[key]+=1
            if starts[key]>1:
                raise ValueError("Attempted arm repeated")
        if kind in EXTERNAL_INCOMPLETE:
            failures[key]=kind

    output={}
    for case,arm in sorted(expected):
        key=case,arm
        row=results.get(key)
        score=scores.get(key,{}).get("metrics")
        account=(row or {}).get("model_accounting") or {}
        counts=account.get("status_counts") or {}
        native_status=(row or {}).get("status")
        if key in failures:
            state=failures[key]
        elif row is None:
            state="started_without_result" if starts[key] else "not_started"
        elif account.get("provider_stop") is not None or any(k!="received" for k in counts):
            state="provider_or_transport_incomplete"
        elif native_status!="accept":
            state="native_no_valid_submission"
        elif (not isinstance(score,dict) or not all(score.get(k) in (0,1) for k in METRICS)
              or score["JRA"]!=int(bool(score["CA"] and score["FA"]))):
            state="official_score_missing_or_ineligible"
        else:
            state="correct" if score["JRA"] else "incorrect"
        safe_status=native_status if native_status in {"accept","run_failure","max_steps","format_incomplete","abstain"} else None
        charged=(row or {}).get("tools")
        automatic=(row or {}).get("automatic_reads")
        charged_native=charged-automatic if type(charged) is int and type(automatic) is int and charged>=automatic>=0 else None
        output[key]=dict(state=state,native_status=safe_status,official_report_has_metric=score is not None,
            official_metrics={k:score[k] for k in METRICS} if state in ("correct","incorrect") else None,
            model_requests=account.get("requests"),missing_provider_usage=account.get("usage_missing_requests"),
            provider_input_tokens=account.get("input_tokens"),provider_output_tokens=account.get("output_tokens"),
            provider_total_tokens=account.get("total_tokens"),
            known_provider_input_tokens=account.get("known_input_tokens"),
            known_provider_output_tokens=account.get("known_output_tokens"),
            charged_native_reads=charged_native,automatic_reads=automatic,charged_tools=charged)

    paired={}
    table=[]
    for case in sorted({case for case,_ in expected}):
        pair={a:output[case,a] for a in ARMS}
        table.append(dict(case=case,arms=pair))
        if all(r["state"] in ("correct","incorrect") for r in pair.values()):
            delta=pair["native_cdea"]["official_metrics"]["JRA"]-pair["native_baseline"]["official_metrics"]["JRA"]
            paired[case]="gain" if delta==1 else "loss" if delta==-1 else "same"
    arm_summary={}
    for arm in ARMS:
        states=Counter(output[case,arm]["state"] for case,present_arm in expected if present_arm==arm)
        known=states["correct"]+states["incorrect"]
        arm_summary[arm]=dict(planned=3,known=known,correct=states["correct"],statuses=dict(states),
            known_correct_over_planned_bounds=[states["correct"],states["correct"]+(3-known)],
            bound_denominator=3)
    return dict(plan_id=plan["plan_id"],planned=6,known_scored_valid_arms=sum(x["known"] for x in arm_summary.values()),
                paired_common_cases=len(paired),paired_cases=paired,case_statuses=table,arms=arm_summary)


def exercise(plan):
    """No labels/provider. Invented metric fixtures, not experiment results."""
    names=[a["case"] for a in plan["assignments"]]
    a,b,c=names
    baseline,cdea=ARMS
    def row(case,arm,*,name="accept",statuses=None,usage=0):
        return dict(case=case,arm=arm,status=name,tools=4,automatic_reads=int(arm==cdea),model_accounting={
            "requests":3,"status_counts":{"received":3} if statuses is None else statuses,
            "usage_missing_requests":usage})
    def score(case,arm,correct):
        return dict(case=case,arm=arm,metrics={"CA":int(correct),"FA":int(correct),"JRA":int(correct)})
    runs=[row(a,baseline),row(a,cdea,usage=1),row(b,baseline),
          row(b,cdea,name="run_failure",statuses={"received":1,"provider_error":1}),
          row(c,baseline,name="max_steps")]
    labels=[score(a,baseline,False),score(a,cdea,True),score(b,baseline,True),
            score(b,cdea,False),score(c,baseline,False)]
    report={"plan_id":plan["plan_id"],"runs":runs}
    official={"per_case_metrics":labels,"diagnostics":report}
    events=[dict(case=b,arm=cdea,event="started"),dict(case=b,arm=cdea,event="provider_halt")]
    out=summarize(plan,report,official,events)
    assert out["paired_common_cases"]==1 and out["paired_cases"]=={a:"gain"}
    assert out["known_scored_valid_arms"]==3
    assert out["arms"][baseline]["known_correct_over_planned_bounds"]==[1,2]
    assert out["arms"][cdea]["known_correct_over_planned_bounds"]==[1,3]
    by={x["case"]:x["arms"] for x in out["case_statuses"]}
    assert by[a][cdea]["missing_provider_usage"]==1 and by[a][cdea]["state"]=="correct"
    assert by[b][cdea]["official_report_has_metric"] and by[b][cdea]["official_metrics"] is None
    assert by[c][baseline]["state"]=="native_no_valid_submission" and by[c][cdea]["state"]=="not_started"
    try:
        summarize(plan,report,official,events+[events[0]])
    except ValueError:
        pass
    else:
        raise AssertionError("Repeated attempted arm not rejected")
    empty=summarize(plan,{"plan_id":plan["plan_id"],"runs":[]},{},[])
    assert len(empty["case_statuses"])==3 and empty["paired_common_cases"]==0
    return dict(reporter_fixture_verified=True,paired_failure_and_cost_accounting_verified=True,
        incomplete_official_zero_not_completed_diagnosis=True,missing_usage_is_not_diagnosis_failure=True,
        no_label_reads=True,fixture_only={"examples":6,"scored_fixture_pairs":1,"retry_rejected":True},
        providers_called=0,official_cases_scored=0,paid_launch_enabled=False)


if __name__=="__main__":
    if len(sys.argv)==7 and sys.argv[1]=="--summarize":
        plan,label_free,official=[json.loads(Path(x).read_text()) for x in sys.argv[2:5]]
        events=[json.loads(row) for row in Path(sys.argv[5]).read_text().splitlines() if row.strip()]
        results=summarize(plan,label_free,official,events)
        output=Path(sys.argv[6])
    elif len(sys.argv)==3:
        plan=json.loads(Path(sys.argv[1]).read_text())
        results=exercise(plan)
        results["plan_id"]=plan["plan_id"]
        output=Path(sys.argv[2])
    else:
        raise SystemExit("Supply PLAN FIXTURE_OUTPUT or --summarize PLAN REPORT SCORE EVENTS OUTPUT")
    results["reporting_code_sha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    output.write_text(json.dumps(results,sort_keys=True,indent=2)+"\n")
    print(json.dumps(results,sort_keys=True))
