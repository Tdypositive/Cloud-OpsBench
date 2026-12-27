"""Read-only decision rationale for a single existing v3 offer. Alternatives stay in shadow."""
import re
from cdea_actions import select_check
from cdea_state_summary import visible
from observation_helpers import resource_type

MARK = "\n\n## Decision check (optional)\n"
LIMIT = 480
# Scope the uncertainty. Never call a hypothesis established, require a tool or rank predictions.
QUESTIONS = {
    "coverage": ("workload coverage", "A healthy sample may omit missing replicas. Compare desired and ready counts before inferring normal operation."),
    "readiness": ("workload mechanism", "A replica deficit alone cannot distinguish failure to create from failure to become ready."),
    "rejection": ("creation mechanism", "The active controller's rejection record could distinguish a creation failure from problems after creation."),
    "shared_binding": ("object identity", "The apparent shared cause depends on the instances having the same owner. Distinct owners weaken that interpretation."),
    "owner_binding": ("object identity", "A different owner would change which workload can explain the observation."),
    "anti_owner": ("object identity", "An observed placement condition may not belong to the active workload."),
    "independent_state": ("independent corroboration", "A past event and current state can differ. A conflicting reading would limit what can be attributed to the current configuration."),
    "local_link": ("local causal link", "A condition on an object alone does not show that it affected the observed operation."),
    "service_impact": ("service impact", "A local failure alone does not establish service impact. Empty backends can support an outage only with a verified service link. Ready backends weaken that claim."),
    "route_service": ("destination identity", "The destination needs to match the failing request before attributing a routing failure."),
    "route_inventory": ("backend availability", "A service entry can exist without a ready backend. Check which case the current evidence supports."),
}


def rationale(ledger,history,advice,prompt,fmt):
    if not history or not advice or advice.get("reason")!="offer":
        return ""
    last = history[-1]
    packet = advice.get("packet") or {}
    if (last.action_type!="tool" or last.error or not ledger.entries or
            ledger.entries[-1]["step"]!=last.step_id or advice["request"]!=last.step_id+1 or
            ledger.state.get("conflicts") or ledger.state.get("conflicting_pods") or
            any("conflict" in v.values() for v in ledger.state.get("V",{}).values())):
        return ""
    goals = packet.get("goals",[])
    check = packet.get("check")
    refs = set(packet.get("refs",[]))
    if (not check or len(goals)!=1 or goals[0] not in QUESTIONS or check["basis"] not in refs
            or not visible(ledger, history, prompt, refs, fmt)):
        return ""
    topic, risk = QUESTIONS[goals[0]]
    text = (MARK + "Question from steps " + ", ".join(map(str, sorted(refs))) + ": " + topic + ". " + risk +
            " If your conclusion depends on this, use the proposed check or equivalent evidence. "
            "Skip if already established or irrelevant. An unavailable result leaves the question open.")
    return text if len(text)<=LIMIT else ""


def observed_impact_channel(ledger):
    # A conservative abstention, never proof of a resolved impact or an outage.
    for e in ledger.entries:
        if e["args"].get("namespace",ledger.namespace)!=ledger.namespace:
            continue
        if e["tool"] in ("GetErrorLogs","GetRecentLogs","CheckServiceConnectivity"):
            return True
        if resource_type(e["args"]) in ("endpoints","endpoint","ep"):
            return True
    return False


def earlier_check(ledger,registry):
    """Shadow only. Require a complete inventory with one unambiguous zero-ready workload."""
    if (not ledger.entries or observed_impact_channel(ledger) or ledger.state.get("conflicts")
            or ledger.state.get("conflicting_pods") or
            any("conflict" in row.values() for row in ledger.state.get("V",{}).values())):
        return None
    e = ledger.entries[-1]
    args = e["args"]
    if (e["tool"]!="GetResources" or resource_type(args)!="deployments"
            or args.get("namespace")!=ledger.namespace or e["status"]!="observed" or e.get("error")
            or any(args.get(k) for k in ("name","label_selector","field_selector","limit","output_yaml"))):
        return None
    rows = [x.split() for x in ledger.raw(e["step"]).splitlines() if x.strip()]
    if len(rows)<2 or rows[0][:2]!=["NAME","READY"]:
        return None
    names = set()
    zero = 0
    for row in rows[1:]:
        if (len(row)!=len(rows[0]) or row[0] in names or not re.fullmatch(r"\d+/\d+",row[1])):
            return None
        names.add(row[0])
        ready,wanted = map(int,row[1].split("/"))
        zero += ready==0 and wanted>0
    if zero!=1:
        return None
    wire = dict(tool="GetResources",arguments=dict(namespace=ledger.namespace,resource_type="endpoints"),
                basis=e["step"],supports="Inspect whether a service has no ready backends. Verify its binding separately.",
                challenges="Ready backends weaken a claim of service-wide unavailability.")
    return select_check([wire],ledger,registry)[0]


def impact_first(ledger,advice):
    """Isolate order from generation. Shadow alternative only among existing v3 options."""
    if advice.get("reason")!="offer" or observed_impact_channel(ledger):
        return None
    rows = advice["frontier"]
    if len(rows)!=2 or [r.get("goals") for r in rows]!=[["independent_state"],["service_impact"]]:
        return None
    if not set(rows[0]["refs"]).intersection(rows[1]["refs"]):
        return None
    return rows[1]["check"]


class GapHistory:
    """Shadow state per scoped proposition, never equate a received response with resolution."""
    def __init__(self):
        self.current = {}
        self.transitions = []

    def update(self, step, values, scopes, *, actionable=(), blocked=(), exhausted=(), retired=()):
        marks = [set(g) for g in (actionable,blocked,exhausted,retired)]
        if any(g & h for i,g in enumerate(marks) for h in marks[:i]):
            raise ValueError("Ambiguous obligation")
        current = {}
        for candidate, axes in values.items():
            scope = tuple(scopes.get(candidate) or ())
            for axis, verdict in axes.items():
                key = (candidate,scope,axis)
                if verdict in ("supported","refuted"):
                    status = "resolved"
                elif verdict == "conflict":
                    status = "conflict"
                elif verdict == "unknown":
                    status = next((s for group,s in zip(marks,("actionable","blocked","unavailable","superseded"))
                                   if key in group), "open")
                else:
                    raise ValueError("Invalid verdict")
                current[key] = status
        for key in self.current.keys()-current.keys():
            current[key] = "superseded" if key in marks[3] else "untracked"
        for k,new in current.items():
            old = self.current.get(k)
            if new!=old:
                self.transitions.append((step,k,old,new))
        self.current = current

    def follow(self,ledger,advice):
        scopes = {k:v.get("scope") for k,v in ledger.state["Q"].items()}
        actionable = set()
        # Only direct local-link obligations can be bound without guessing a candidate.
        for candidate,info in ledger.evaluated:
            scope = tuple(scopes.get(candidate.identity) or ())
            if not scope or "L" not in (info.get("next_check_obligations") or []):
                continue
            for r in advice.get("frontier",[]):
                if "local_link" in r.get("goals",[]) and r.get("check") in (info.get("next_checks") or []):
                    actionable.add((candidate.identity,scope,"L"))
        self.update(advice["request"],ledger.state["V"],scopes,actionable=actionable)
