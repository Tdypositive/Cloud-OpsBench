"""Label-free fixed-prefix qualification comparison of ASRS policies.

Input is private runtime validator output from the SAME admitted evidence
prefix, not model text or a public redacted audit. Never re-query tools,
consult labels or assume an independent confirmation is correct.
This compares qualification only; a final review is still required.
"""
from asrs_decision import Candidate, Finding, decide
from asrs_bounded import graded_decide
from asrs_stop import choose


def compare_prefix(event):
    rows=event.get("asrs_conditions")
    gate=event.get("asrs_decision",{})
    proposed=gate.get("proposed")
    if not isinstance(rows,list) or not rows or not isinstance(proposed,str):
        raise ValueError("missing fixed prefix")
    evaluated=[]
    for info in rows:
        conditions=info["conditions"]
        findings=[]
        for key in "BMLX":
            raw=conditions[key]
            refs=[raw[name] for name in ("positive","negative","source_conflicts")]
            if any(not isinstance(part,list) or any(type(x) is not int or x==0 for x in part) for part in refs):
                raise ValueError("invalid observation identifiers")
            finding=Finding(*(frozenset(part) for part in refs))
            if finding.verdict.value!=raw["verdict"]:
                raise ValueError("inconsistent validator finding")
            findings.append(finding)
        evaluated.append((Candidate(info["candidate"],"snapshot",*findings),info))
    candidates=[c for c,_ in evaluated]
    expected={c.identity:{k:v.value for k,v in c.conditions.items()} for c in candidates}
    if expected!=gate.get("conditions") or proposed not in expected:
        raise ValueError("prefix and decision do not match")
    common=dict(proposed=proposed,format_valid=True,remaining_tools=0,remaining_models=0)
    strict=decide(candidates,scope="snapshot",**common)
    bml=decide(candidates,scope="snapshot",acceptance_policy="bml_ablation",**common)
    bounded=graded_decide(evaluated,**common)
    observable=graded_decide(evaluated,observable=True,**common)
    # A fresh draft with one model call left must request review before
    # accepting. The caller cannot infer actual review or accuracy.
    stop=choose(bounded,remaining_tools=0,remaining_models=1,draft_fresh=True)
    return {"scope":"same_final_evidence_prefix_qualification_only_not_accuracy",
            "candidate_count":len(candidates),
            "strict_qualified":strict["decision"]=="accept",
            "bml_qualified":bml["decision"]=="accept",
            "bounded_qualified":bounded["decision"]=="accept",
            "bounded_terminal":bounded["terminal_status"],
            "observable_qualified":observable["decision"]=="accept",
            "observable_terminal":observable["terminal_status"],
            "unified_next_action":stop.action.value,
            "global_x":expected[proposed]["X"]}
