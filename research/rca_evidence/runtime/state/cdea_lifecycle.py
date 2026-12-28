"""Optional per-diagnosis CDEA side channel. No tool, prompt or stop authority."""
from copy import deepcopy

from cdea_actions import condition_targets, select_check
from cdea_candidate_sets import usable_refs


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
        for key in sorted(self.current.keys()-current.keys(), key=repr):
            current[key] = "superseded" if key in marks[3] or self.current[key] == "superseded" else "untracked"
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


def _checks(info, ledger, registry, valid):
    """Use only explicit validator targets. A general service hint has no axis."""
    wires = [w for w in info.get("next_checks") or ()
             if isinstance(w, dict) and w.get("basis") in valid]
    if not wires:
        return [], []
    _, accepted = select_check(wires, ledger, registry)
    if accepted:
        return deepcopy(accepted), []
    # Do not call a failed read, an absent tool or a rejected scope a prerequisite.
    missing = []
    for wire in wires:
        schema = getattr(registry.get(wire.get("tool")), "args_schema", None)
        args = wire.get("arguments")
        if not schema or not isinstance(args, dict) or args.get("namespace", ledger.namespace) != ledger.namespace:
            return [], []
        fields = sorted(k for k, field in schema.model_fields.items()
                        if field.is_required() and args.get(k) is None)
        if not fields:
            return [], []
        missing.append(dict(tool=wire["tool"], fields=fields, basis=wire["basis"]))
    return [], missing


def _assessment(info, axis, valid):
    """Optional validator contract, never derived from planner silence or free text.

    The producer must have checked the exact candidate and scope in this
    evaluation. A terminal decision needs an explicit basis and is rechecked
    after every new observation. No source-completeness inference here.
    """
    review = info.get("gap_reviews", {}).get(axis, {})
    refs = review.get("refs", [])
    if not refs or not all(type(r) is int and r in valid for r in refs):
        return None
    if (review.get("replacement") and review["replacement"] != info["candidate"]
            and review.get("replacement_verified") is True):
        return "superseded", dict(replacement=review["replacement"], refs=sorted(set(refs)))
    if (review.get("sources") and all(review.get(k) is True for k in
            ("sources_exhausted", "alternatives_exhausted", "prerequisites_exhausted"))):
        return "unavailable", dict(sources=sorted(set(review["sources"])), refs=sorted(set(refs)))
    return None


def _proposition(info, axis, valid, checks, missing):
    proof = info["conditions"][axis]
    pos, neg, disputed = (set(proof.get(k, ())) for k in ("positive", "negative", "source_conflicts"))
    refs = pos | neg | disputed
    verdict = proof["verdict"]
    detail = dict(verdict=verdict, refs=sorted(refs & valid))
    if not refs <= valid or any(type(r) is not int for r in refs):
        return "open", dict(detail, verdict="unknown", reason="unverified_source")
    if disputed or (pos and neg):
        return "conflict", dict(detail, verdict="conflict", reason="incompatible_observations")
    if (verdict == "supported" and pos) or (verdict == "refuted" and neg):
        return "resolved", dict(detail, reason="observed_" + verdict)
    if verdict != "unknown" or refs:
        return "open", dict(detail, verdict="unknown", reason="incomplete_proof")
    assessment = _assessment(info, axis, valid)
    if assessment and assessment[0] == "superseded":
        return "superseded", dict(detail, **assessment[1], reason="verified_replacement")
    if axis in (condition_targets(info) or ()):
        if checks:
            return "actionable", dict(detail, checks=checks, reason="admitted_check")
        if missing:
            return "blocked", dict(detail, requires=missing, reason="missing_parameters")
    if assessment:
        return "unavailable", dict(detail, **assessment[1], reason="verified_source_exhaustion")
    return "open", dict(detail, reason="insufficient_evidence")


class OnlineGapHistory:
    """One instance per native v3 run. Access snapshot() before planning.

    A receipt changes the local view, an internal selection never does.
    Keep retired and untracked keys for audit only. No raw user query is saved.
    """
    def __init__(self):
        self.history = GapHistory()
        self._rows = {}
        self.frames = []
        self.initial = dict(step=0, question="bind_reported_anomaly_to_object_and_mechanism",
                            status="open", kind="Missing", source="initial_query")

    def snapshot(self):
        return deepcopy([r for r in self._rows.values()
                         if r["status"] not in ("superseded", "untracked")])

    def observe(self, ledger, registry, *, supplemental=False):
        entry = ledger.entries[-1]
        step = entry["step"]
        # A supplement immediately follows its positive native parent once.
        previous = self.frames[-1]["step"] if self.frames else 0
        if supplemental:
            if previous <= 0 or step != -previous:
                raise ValueError("Expected a unique supplemental receipt after its native parent")
        elif step <= abs(previous):
            raise ValueError("Expected one ordered update per tool receipt")
        frame = dict(step=step, receipt=entry["status"], changes=[], unbound=[])
        self.frames.append(frame)
        if entry["status"] != "observed" or entry.get("error"):
            frame["reason"] = "no_usable_observation"
            # A failed read is an attempt, never a finding. Retain alternatives
            # but remove the attempted wire under the same admission rules.
            for key, prior in self._rows.items():
                if prior["status"] != "actionable":
                    continue
                _, remaining = select_check(prior["checks"], ledger, registry)
                if remaining == prior["checks"]:
                    continue
                row = dict(prior, reason="attempt_without_evidence")
                if remaining:
                    row["checks"] = remaining
                else:
                    row.pop("checks")
                    row["status"] = "open"
                    self.history.current[key] = "open"
                    self.history.transitions.append((step, key, "actionable", "open"))
                frame["changes"].append(dict(previous="actionable", **row))
                self._rows[key] = row
            return

        valid = usable_refs(ledger)
        values, scopes, details = {}, {}, {}
        marks = dict(actionable=[], blocked=[], exhausted=[], retired=[])
        mark = dict(actionable="actionable", blocked="blocked",
                    unavailable="exhausted", superseded="retired")
        for candidate, info in ledger.evaluated:
            name = candidate.identity
            scope = tuple(info.get("competition_scope_key") or ())
            if not scope or any(x is None or x == "" for x in scope) or info.get("candidate_source") != "observed":
                frame["unbound"].append(dict(candidate=name, reason="no_observed_scope"))
                continue
            checks, missing = _checks(info, ledger, registry, valid)
            axes = values[name] = {}
            scopes[name] = scope
            for axis in "BMLX":
                key = name, scope, axis
                status, detail = _proposition(info, axis, valid, checks, missing)
                axes[axis] = detail["verdict"]
                details[key] = detail
                if status in mark:
                    marks[mark[status]].append(key)

        self.history.update(step, values, scopes, **marks)
        for key, status in self.history.current.items():
            candidate, scope, axis = key
            old = self._rows.get(key)
            if status == "superseded" and key not in details:
                # Explicit retirement persists while the candidate is absent.
                continue
            detail = details.get(key, dict(verdict="unknown", refs=[], reason="scope_not_seen"))
            kind = "Conflict" if status == "conflict" else "Coverage" if axis == "X" else "Missing"
            row = dict(candidate=candidate, scope=list(scope), axis=axis, kind=kind,
                       status=status, **detail)
            if old != row:
                frame["changes"].append(dict(previous=old["status"] if old else None, **row))
                self._rows[key] = row

    def export(self):
        return dict(version="cdea_lifecycle_v1", initial=self.initial,
                    frames=self.frames, current=list(self._rows.values()))
