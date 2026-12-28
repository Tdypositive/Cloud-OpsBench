"""Scope-only completion after a native, observed static dependency tree.

Never walk outward from a discovered descendant. The entire universe of
eligible roots comes from a *single* observed alert window. A result
cannot establish a request path, mechanism or causal linkage.
"""
from dataclasses import replace
from decimal import Decimal

from asrs_scheduling import check
from cdea_candidate_sets import usable_refs
from incident_path_witness import directed_paths
from native_semantic_acquisition import alert_comparison_context, semantic_input_choices
from network_scope import scope_questions

TOOL = "GetServiceDependencies"


def cohorts(ledger):
    """Require an unambiguous alert plus same-quantile measured increases."""
    context = alert_comparison_context(ledger)
    observed = usable_refs(ledger)
    ref = context["source_ref"]
    if (context.get("status") != "observed_aggregate" or ref not in observed
            or context["source_conflicts"] or getattr(ledger,"state",{}).get("conflicts")):
        return
    for question in scope_questions(context):
        window = question["window"]
        apps = {target[4:] for target in question["latency_scopes"]}
        if (len(apps)<2 or any(row["window"] != window and row["target"] in question["latency_scopes"]
                               for row in context["rows"])):
            continue
        rows = [row for row in context["rows"] if row["window"]==window]
        by_app = {row["target"][4:]:{p["quantile"] for p in row.get("service_latency",())}
                  for row in rows if row["target"] in question["latency_scopes"]}
        if (by_app.keys() != apps or not set.intersection(*by_app.values())
                or not any(r.get("retransmission") and
                           Decimal(r["retransmission"]["current"])>Decimal(r["retransmission"]["normal"])
                           for r in rows)):
            continue
        trees, invalid = {}, False
        for e in ledger.entries:
            root = e["args"].get("service_name")
            if e["tool"]!=TOOL or root not in apps:
                continue
            rid = e["step"]
            if e["args"]!={"service_name":root} or rid not in observed or root in trees:
                invalid=True
                break
            paths = directed_paths(ledger.raw(rid),root)
            # A root with an unfinished branch or no admitted path cannot
            # ground automatic acquisition. Ignore annotated terminal nodes.
            lines = ledger.raw(rid).strip().splitlines()
            if not paths or not any(line.startswith("└──") for line in lines[4:]):
                invalid=True
                break
            trees[root] = (rid, {p[-1] for p in paths})
        if not invalid and trees:
            yield ref, window, apps, trees


def completion(ledger,registry):
    """At most one missing root after an actual user-model-directed read."""
    if not ledger.entries:
        return None
    last = ledger.entries[-1]
    if last["tool"]!=TOOL or last["step"]<=0:
        return None
    found=[]
    for ref, window, apps, trees in cohorts(ledger):
        missing = apps - trees.keys()
        if len(missing)!=1 or last["args"].get("service_name") not in trees:
            continue
        # No completion from an earlier automatic chain.
        if any(r<=0 for r,_ in trees.values()):
            continue
        target, = missing
        proposal=check(TOOL,{"service_name":target},ref,
            "The displayed static trees share a downstream component, a possible common context.",
            "No shared downstream component appears in the validated rows; request execution remains unknown.")
        plan=semantic_input_choices([],ledger,registry,None,scoped_source_offers=[[proposal]])
        if not plan or len(plan[1])!=1:
            continue
        candidate,=plan[1]
        if candidate.arguments != {"service_name":target}:
            continue
        refs=sorted({ref}|{r for r,_ in trees.values()})
        found.append(("CDEA diagnostic question: complete_observed_static_comparison",
                      [replace(candidate,evidence_refs=tuple(refs))],refs))
    return found[0] if len(found)==1 else None


def observed_comparison(ledger,recent):
    """Positive static context only. Never infer a negative from missing rows."""
    fresh={a["ref"] for a in recent if a["tool"]==TOOL and a["ref"]<0}
    if not fresh:
        return None
    results=[]
    for ref, window, apps, trees in cohorts(ledger):
        if apps!=trees.keys() or not fresh.intersection(r for r,_ in trees.values()):
            continue
        shared=sorted(set.intersection(*(children for _,children in trees.values())))
        results.append(dict(aggregate_window=window,alert_ref=ref,
            displayed_trees=[dict(root=name,ref=trees[name][0]) for name in sorted(trees)],
            shared_displayed_descendants=shared[:6],omitted=len(shared[6:]),
            limit="Static paths only; no executed request, time alignment, mechanism or causal verdict. "
                  "Missing overlap does not exclude a shared cause."))
    return results[0] if len(results)==1 else None
