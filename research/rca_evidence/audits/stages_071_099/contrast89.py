"""Offline-only evidence comparisons. No labels, draft, history suffix or score input."""
import re
from pygments import lex
from pygments.lexers.go import GoLexer
from pygments.token import Comment, String

from asrs_scheduling import ANTI, CORDON, SELECTOR, TAINT, event_counts
from cdea_node_probe import node_history
from evidence88 import annotate, plan as prior
from observation_helpers import resource_type
from performance_code_scope import ledger_source_scope

from cdea_scoped_checks import (address_deltas, anti_path, ask, description, observed, peer_selector,
                                ports, route, scoped_read, selected, unique, wide)

__all__ = ["address_deltas", "ask", "description", "peer_selector", "ports", "scoped_read", "selected", "wide",
           "route", "anti_path", "observed", "unique", "plan", "packet", "comparisons", "verification", "code_signals",
           "ANTI", "CORDON", "SELECTOR", "TAINT", "MODES"]


def code_signals(raw):
    """Narrow syntactic leads from displayed Go. Exclude comments and string literals."""
    code="".join(" " if t in Comment or t in String else v for t,v in lex(raw,GoLexer()))
    compact=re.sub(r"\s+","",code)
    found=[]
    if re.search(r"(\w+):=time\.Now\(\)for\{iftime\.Now\(\)\.Sub\(\1\)>[1-9]\d*\*time\.\w+\{break\}\}",compact):
        found.append("code_busy_loop")
    for loop in re.finditer(r"for(\w+):=0;\1<([1-9]\d{0,7});\1\+\+\{([^{}]*)\}",compact):
        if int(loop[2])>=2 and re.search(r"os\.Open\([^)]*\).*?\.ReadAll\(\)",loop[3]):
            found.append("code_excessive_file_reads")
            break
    if found and "time.Sleep(" in compact:
        found.append("code_artificial_delay")
    return found


def comparisons(l):
    """Only same-object, source-bound assertions. No inference of last constraint or recovery."""
    out=[]
    for c,i in l.evaluated:
        cause,_,app=c.identity.partition("@")
        if (cause!=CORDON or i.get("candidate_source")!="observed"
                or not all(c.conditions.get(k)=="supported" for k in "BM")
                or i.get("unclassified_restrictions")):
            continue
        w=i.get("displayed_removal_witnesses") or {}
        evidence=i.get("captured_placement_predicates") or {}
        blocked=evidence.get("blocked",{})
        if not w.get(CORDON) or not w.get(SELECTOR) or set(w)!={CORDON,SELECTOR,TAINT}:
            continue
        if not i.get("competition_scope_key") or not any(k.identity==SELECTOR+"@"+app and info.get("competition_scope_key")==i.get("competition_scope_key")
                   and info.get("candidate_source")=="observed" and all(k.conditions.get(key)=="supported" for key in "BM")
                   for k,info in l.evaluated):
            continue
        reads=[(j,node_history(raw,a["name"])["status"]) for j,a,raw in observed(l,"DescribeResource")
               if resource_type(a) in ("node","nodes") and a.get("name") in w[CORDON]]
        transition=unique(reads)
        out.append(dict(fault_object=app,kind="placement",refs=sorted(set(evidence["refs"]+[j for j,_ in reads])),
                        exclusive={k:len(w[k]) for k in sorted(w)},ordinary_taint_seen=bool(blocked[TAINT]),
                        direction=transition[1] if transition else "unknown",incident_order="unknown",
                        limit="Both restrictions contribute. Neither alone covers all displayed nodes. No inferred winner."))
    return out


def packet(l,reg):
    if l.state.get("conflicts") or l.state.get("conflicting_pods") or any(
            "conflict" in c.conditions.values() for c,_ in l.evaluated):
        return []
    results=comparisons(l)
    _,delta=route(l,reg)
    if delta:
        results.append(delta)
    for j,a,raw in observed(l,"GetSourceCode"):
        app=a.get("app_name")
        if not app or not isinstance(a.get("file_path"),str) or not a["file_path"].endswith(".go"):
            continue
        scope=ledger_source_scope(l,app)
        if scope["conflict_count"] or j not in scope["source_refs"]:
            continue
        for cause in code_signals(raw):
            results.append(dict(kind="source",refs=sorted({j,*scope["listing_refs"]}),fault_object="app/"+app,
                                root_cause=cause,limit="Displayed structure only. Execution and effect unknown."))
    pods=dict(l.facts("pod"))
    for n in annotate(l):
        j=n["ref"]
        if j not in pods:
            continue
        raw=l.raw(j)
        if n["code"]=="probe_restart" and re.search(r"(?m)^\s*Warning\s+Unhealthy\s+.*Liveness probe failed: timeout:",raw):
            if re.search(r"(?m)^\s*Liveness:\s+.*delay=\d+s timeout=\d+s period=\d+s .*#failure=\d+",raw):
                results.append(dict(kind="probe_timeout",refs=[j],exit137=bool(re.search(r"Exit Code:\s+137\b",raw)),
                                    explicit_oom=bool(re.search(r"Reason:\s+OOMKilled\b",raw)),
                                    limit="Probe triggered restart. Do not infer timing defect or OOM from exit code alone."))
        if n["code"]=="image_lookup":
            results.append(dict(kind="pull_resolver",refs=[j],
                                limit="Resolver failed during pull. Verify registry identity separately."))
    return results


MODES=("current","direct","route","anti","combined","defer_history","defer_broad","screen","one","reverse","selective")


def plan(l,reg,mode):
    if mode not in MODES:
        raise ValueError(mode)
    goal,wire=prior(l,reg,"current" if mode=="current" else "direct")
    if mode in ("current","direct") or goal in ("conflict","reuse","unresolved_tie"):
        return goal,wire
    if (mode in ("defer_history","selective") and wire and goal=="independent_state"
            and resource_type(wire["arguments"])=="nodes" and comparisons(l)):
        return "history_deferred",None
    if mode!="route" and goal in ("handoff","local_evidence"):
        extra=anti_path(l,reg,reverse=mode=="reverse",one=mode in ("one","reverse","selective"))
        if extra:
            if mode=="screen" and extra[0]=="anti_peer":
                return "peers_deferred",None
            return extra
    if mode!="anti" and goal in ("coverage","handoff") and any(n["code"]=="lookup" for n in annotate(l)):
        extra,delta=route(l,reg)
        if extra:
            return extra
        if delta:
            return "address_delta",None
        # A scoped route question is still open; a controller census does not test it.
        return "route_unresolved",None
    if mode=="defer_broad" and goal=="coverage":
        return "coverage_deferred",None
    return goal,wire


def verification(l,alternatives):
    """Keep observed mixed placement claims visible as open issues without promoting a lone verified cause."""
    scopes=[]
    open_objects=set()
    for j,pod in l.facts("pod"):
        events=pod["scheduler_events"]
        app=(pod.get("labels") or {}).get("app")
        if not app or pod["status"]!="Pending" or len(events)!=1:
            continue
        counts,_,unknown=event_counts(events[0]["restrictions"])
        if len(counts)<2 and not unknown:
            continue
        obj="app/"+app
        verified={h["root_cause"] for h in alternatives if h["fault_object"]==obj}
        if not verified:
            continue
        missing=set(counts)-verified
        scope=dict(ref=j,reported=len(counts),open=len(missing),unknown=bool(unknown))
        if missing or unknown:
            open_objects.add(obj)
        if ANTI in counts:
            record=unique(i for c,i in l.evaluated if c.identity==ANTI+"@"+obj
                          and i.get("pod")==pod["name"] and i.get("candidate_source")=="observed")
            if record:
                witnesses=record.get("anti_affinity_witness_refs",{})
                rem=set(record.get("non_cordoned_nodes",[]))
                scope.update(remaining=len(rem),peer_nodes=len(rem & set(witnesses)),
                             peer_refs=sorted({r for v in witnesses.values() for r in v}),
                             coverage_complete=bool(rem and rem<=set(witnesses)))
        scopes.append(scope)
    return dict(issues=scopes,alternatives=[h for h in alternatives if h["fault_object"] not in open_objects])

