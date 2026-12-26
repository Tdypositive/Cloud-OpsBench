"""Offline CDEA proposal. Only a scoped ledger and the ordinary tool schema enter this module."""
from collections import defaultdict
import re
from types import SimpleNamespace

from asrs_scheduling import event_counts
from cdea_node_probe import node_history
from cdea_actions import select_check, validated_arguments
from cdea_advisor import CDEAAdvisor
from cdea_gap_guidance import frontier, identity
from observation_helpers import inventory, resource_type, rows
from controller87 import EMPTY

# These messages constrain inferences. They never select a winning mechanism.
NOTES = {
    "toward_disabled": "The named node went from schedulable to unschedulable. The order relative to the incident is unknown.",
    "toward_enabled": "The named node went from unschedulable to schedulable. Recheck any claim that it is still disabled.",
    "node_uncertain": "The node receipt does not establish a consistent transition. Keep the initiating change open.",
    "mixed": "Several scheduler restrictions were reported. Counts alone do not identify the initiating change.",
    "image_lookup": "Image pull reported a resolver error. Distinguish name lookup failure from a wrong image reference.",
    "probe_restart": "An event attributes a restart to a failed liveness probe. Exit code 137 alone cannot establish OOM.",
    "empty_selector": "An empty selector lookup does not establish either Pod existence or a label mismatch.",
    "missing_name": "The requested name was not found. Do not assume it is a live Pod.",
    "unsupported": "Tool capability is missing. This return cannot establish service reachability.",
    "ready_gap": "Compare desired and ready counts. Zero ready with positive desired is not a zero replica target.",
    "creation": "A controller reports failed creation. Check the active owner's rejection before attributing cause.",
    "lookup": "Keep the caller, queried host and configuration owner separate. A lookup error alone cannot locate the defect.",
    "quota": "A quota refusal is recorded. Bind its object and compare the named limit before attributing impact."
}


def signals(step, entry, ns):
    """Only direct, same-response distinctions. Unknown responses can trigger cautions only."""
    raw, a = step.observation or "", entry["args"]
    tool, status = entry["tool"], entry["status"]
    kind = resource_type(a)
    if a.get("namespace", ns) != ns:
        return []
    if status != "observed" or entry.get("error"):
        if status == "unknown" and tool == "GetResources" and kind == "pods" and a.get("namespace") == ns:
            if (a.get("label_selector") and raw.startswith("No matching pods found")
                    and '"'+a["label_selector"]+'"' in raw):
                return ["empty_selector"]
            if (a.get("name") and raw.startswith("Error from server (NotFound)")
                    and '"'+a["name"]+'"' in raw):
                return ["missing_name"]
        if status == "error" and "not supported" in raw.lower():
            return ["unsupported"]
        return []
    found = []
    if tool=="DescribeResource" and kind=="nodes" and a.get("name"):
        status=node_history(raw,a["name"])["status"]
        found.append(status if status in ("toward_disabled","toward_enabled") else "node_uncertain")
    pod = entry["facts"].get("pod")
    if pod:
        for e in pod.get("scheduler_events", []):
            counts, _, unknown = event_counts(e["restrictions"])
            if len(counts) > 1 and not unknown:
                found.append("mixed")
                break
        events = raw.partition("Events:")[2].splitlines()
        if any(re.search(r'Warning\s+Failed\s+.*pull image.*lookup .*no such host', line, re.I)
               for line in events):
            found.append("image_lookup")
        if any(re.search(r'Normal\s+Killing\s+.*failed liveness probe, will be restarted', line, re.I)
               for line in events):
            found.append("probe_restart")
    if tool == "GetResources" and kind == "deployments" and a.get("namespace") == ns:
        if any(len(v)>1 and re.fullmatch(r"0/[1-9]\d*",v[1])
               for v in rows(raw,["NAME","READY"]).values()):
            found.append("ready_gap")
    if entry["facts"].get("deployments") and re.search(r"ReplicaFailure\s+True\s+FailedCreate",raw):
        found.append("creation")
    if entry["facts"].get("replicasets") and re.search(r"FailedCreate[^\n]*exceeded quota",raw,re.I):
        found.append("quota")
    if tool in ("GetErrorLogs", "GetRecentLogs") and re.search(r"\blookup [\w.-]+ [^\n]{0,120}no such host",raw,re.I):
        found.append("lookup")
    return found


def annotate(ledger):
    notes = []
    for s,e in zip(ledger.steps,ledger.entries,strict=True):
        for code in signals(s,e,ledger.namespace):
            notes.append(dict(ref=e["step"],code=code,text=NOTES[code]))
    return notes


def agreement(ledger, registry, mode):
    """Resolve a shared B dependency, with explicit ownership and no lexical tie breaks."""
    # A shared identity read cannot distinguish coexisting restrictions by itself.
    triggers={"image_lookup","probe_restart"}
    if mode=="focused":
        triggers.add("mixed")
    focused=mode!="broad"
    sources={n["ref"] for n in annotate(ledger) if n["code"] in triggers}
    pods = dict(ledger.facts("pod"))
    replicas = dict(ledger.facts("replicasets"))
    groups = defaultdict(dict)
    for c,info in ledger.evaluated:
        if (info.get("candidate_source")!="observed" or c.conditions.get("B")!="unknown"
                or info.get("next_check_obligations")!=["B"]):
            continue
        for w in info.get("next_checks",[]):
            a,ref = w["arguments"],w["basis"]
            if w["tool"]!="DescribeResource" or a.get("namespace")!=ledger.namespace or not a.get("name"):
                continue
            if resource_type(a)=="replicasets":
                pod=pods.get(ref)
                if not pod or pod.get("owner")!="ReplicaSet/"+a["name"] or (focused and ref not in sources):
                    continue
            elif resource_type(a)=="deployments":
                rs=replicas.get(ref)
                if not rs or rs.get("owner")!="Deployment/"+a["name"]:
                    continue
                if not any(p.get("owner")=="ReplicaSet/"+rs["name"] and (not focused or j in sources)
                           for j,p in pods.items()):
                    continue
            else:
                continue
            approved,_=select_check([w],ledger,registry)
            if approved:
                key=identity(w["tool"],validated_arguments(w["tool"],a,registry,ledger.namespace))
                groups[key,ref,c.identity.partition("@")[2]][c.identity]=approved
    shared=[v for v in groups.values() if len(v)>=2]
    if len(groups)!=1 or len(shared)!=1:
        return None
    options,=shared
    wires=list(options.values())
    if any(w!=wires[0] for w in wires[1:]):
        return None
    return wires[0]


def discovery(ledger, registry):
    """Do not infer a missing workload from the names or number of running Pods."""
    state=SimpleNamespace(metadata={"namespace":ledger.namespace},history=ledger.steps)
    _,choices,refs=CDEAAdvisor(None,registry,None).discovery_choices(state)
    if len(choices)!=1 or len(refs)!=1:
        return None
    check,ref=choices[0],refs[0]
    kind=resource_type(check.arguments)
    if check.tool=="GetResources" and kind=="deployments":
        # Reject selective inventories and incomplete parses.
        source=next(e for e in ledger.entries if e["step"]==ref)
        if source["args"].get("field_selector") or source["args"].get("limit"):
            return None
        if len(inventory(ledger.raw(ref)))!=len(ledger.raw(ref).strip().splitlines())-1:
            return None
        pods=inventory(ledger.raw(ref))
        if not pods or any(p["status"]!="Running" or p["ready"]!=p["expected"] or p["restarts"]
                           for p in pods.values()):
            return None
        # Require open scope after a confirmed quiet alert, no competing local explanation.
        alerts=[s.observation if e["status"]=="observed" and not e.get("error") else None
                for s,e in zip(ledger.steps,ledger.entries,strict=True)
                if e["tool"]=="GetAlerts" and e["args"].get("namespace",ledger.namespace)==ledger.namespace]
        if (not alerts or not all((a or "").strip()==EMPTY for a in alerts)
                or ledger.evaluated):
            return None
        goal="coverage"
    elif check.tool=="DescribeResource" and kind in ("deployments","replicasets"):
        if kind=="replicasets" and not any(j==ref and x.get("active_replica")==[check.arguments["name"]]
                                           for j,x in ledger.facts("deployments")):
            return None
        goal="readiness" if kind=="deployments" else "rejection"
    else:
        return None
    wire=dict(tool=check.tool,arguments=check.arguments,basis=ref,
              supports="Check whether readiness or creation is blocked in the observed controller chain.",
              challenges="The scoped observation does not corroborate a readiness or creation issue.")
    chosen,_=select_check([wire],ledger,registry)
    return (goal,chosen) if chosen else None


def plan(ledger,registry,mode):
    if mode not in ("current","discovery","broad","focused","direct"):
        raise ValueError(mode)
    offered,reason=frontier(ledger,registry)
    if reason=="offer":
        return "+".join(offered[0]["goals"]),offered[0]["check"]
    if mode=="current" or reason!="no_admissible_check":
        return reason,None
    shared=None if mode=='discovery' else agreement(ledger,registry,mode)
    if shared:
        return "shared_binding",shared
    if any(c.conditions["B"]=="supported" and c.conditions["M"]=="supported" for c,_ in ledger.evaluated):
        return "local_evidence",None
    return discovery(ledger,registry) or ("handoff",None)

def feedback(ledger):
    """Project source-bound local alternatives without selecting a winner or issuing Submit."""
    valid={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    alternatives=[]
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return dict(cautions=annotate(ledger),alternatives=[],limit="Resolve conflicting sources first.")
    for c,info in ledger.evaluated:
        if (info.get("candidate_source")!="observed" or
                not all(c.conditions.get(k)=="supported" for k in "BM") or
                any(v in ("conflict","refuted") for v in c.conditions.values())):
            continue
        refs={}
        for k in "BMLX":
            fact=info.get("conditions",{}).get(k,{})
            if c.conditions.get(k)!="supported":
                continue
            basis=set(fact.get("positive",[]))
            if (fact.get("verdict")!="supported" or not basis or not basis<=valid or fact.get("negative") or fact.get("source_conflicts")):
                break
            refs[k]=sorted(basis)
        else:
            cause,_,obj=c.identity.partition("@")
            alternatives.append(dict(fault_object=obj,root_cause=cause,refs=refs))
    return dict(cautions=annotate(ledger),alternatives=alternatives,
                limit="Unranked local evidence only. Check the incident link and competing explanations separately.")
