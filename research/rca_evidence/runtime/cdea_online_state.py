"""Versioned online view over actual tool receipts. No scores or stopping authority."""
from hashlib import sha256
import json

from native_semantic_acquisition import alert_comparison_context
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_route_inventory import add_missing_route_candidates
from cdea_diagnostic_goals import diagnostic_questions
from cdea_stagnation import HandoffLifecycle, scoped_stalls, synthesis_handoff
from native_progress import QUESTION_FIELDS, question_key
from evidence_ledger import EvidenceLedger
from incident_path_witness import directed_paths
from performance_code_scope import ledger_source_scope
from network_scope import placement_context
from observation_helpers import action_key
from cdea_candidate_sets import build_sets, bounded_view, connectivity_readback, POLICY as CANDIDATE_SET_POLICY

POLICY = "online_evidence_v1"
MARKER = "\n\n## CDEA evidence update\n"
PAUSE = ("The tracked comparison is unchanged and the planner offers no material read. "
         "Set that line of inquiry aside until a distinguishing observation or path appears. "
         "Investigate other explanations only on independent evidence. Keep unresolved alternatives explicit. "
         "This does not establish truth or authorize submission.")


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def alert_facts(ledger):
    ctx = alert_comparison_context(ledger)
    return [dict(row, ref=ctx["source_ref"]) for row in ctx["rows"]], ctx["source_conflicts"]


def evaluate(rows):
    """Keep the four verdicts distinct. No numeric confidence or implicit exclusion."""
    questions, values, gaps = {}, {}, []
    for c, info in rows:
        questions[c.identity] = dict(validator=info["validator"], conditions=info["conditions"],
                                     scope=info.get("competition_scope_key"))
        values[c.identity] = {k:v.value for k,v in c.conditions.items()}
        for key, status in values[c.identity].items():
            if status in ("unknown", "conflict"):
                kind = "Conflict" if status == "conflict" else "Coverage" if key == "X" else "Missing"
                gaps.append([c.identity, key, kind])
    return questions, values, gaps


def transitions(before, after):
    changes = []
    for h in sorted(set(before) | set(after)):
        for k in "BMLX":
            old, new = before.get(h, {}).get(k), after.get(h, {}).get(k)
            if old != new and (old or "unknown") != (new or "unknown"):
                changes.append([h, k, old, new])
    return changes


def scoped_witness_sources(evaluated, entries, ref):
    """Audit a receipt cited by a local comparison, without changing X or stop policy."""
    valid={e["step"] for e in entries if e.get("status")=="observed" and not e.get("error")}
    if ref not in valid:
        return []
    rows=[]
    for candidate,info in evaluated:
        proof=info.get("bounded_discrimination") or {}
        domain=proof.get("domain")
        scope=info.get("competition_scope_key")
        if (not domain or not scope or candidate.scope!="snapshot"
                or any(candidate.conditions.get(k)!="supported" for k in "BML")
                or candidate.conditions.get("X")!="unknown"):
            continue
        coverage=set(proof.get("coverage_refs",()))
        if ref not in coverage or not coverage<=valid:
            continue
        for rival,w in proof.get("rival_counterwitnesses",{}).items():
            if not isinstance(w,dict) or not w.get("predicate"):
                continue
            refs=set(w.get("refs",()))
            if ref in refs and refs<=coverage:
                rows.append(dict(candidate=candidate.identity,domain=domain,scope=list(scope),
                                 rival=rival,predicate=w["predicate"],refs=sorted(refs)))
    return rows


class OnlineLedger(EvidenceLedger):
    """Update after each real read, including intermediate automatic batch members."""
    def __init__(self, namespace, component=None, rules=None, candidate_catalog=None, *, query_contract=None):
        super().__init__(namespace,query_contract=query_contract)
        self.component, self.rules = component, rules or {}
        self.evaluated = []
        self.actions, self.frames = [], []
        self.seen = set()
        self.state = dict(E=[], F=[], R=[], H=[], Q={}, A=self.actions, C={},
                          G=[], V={}, P=None, comparisons=[], conflicts=[],
                          candidate_sets=dict(policy=CANDIDATE_SET_POLICY,sets=[],coverage="unknown",exclusion="not_inferred"))
        self.previous_request = 0
        self.previous_rendered_prerequisites = None
        self.delivered_creation_chains = set()
        self.delivered_source_effect_contrasts = set()
        self.last_matrix_inputs = set()
        self.repeated_matrices = set()
        self.delivered_synthesis = set()
        self.handoff_lifecycle = HandoffLifecycle()
        from semantic_fact_state import TentativeState
        self.tentative = TentativeState()
        self.candidate_catalog = candidate_catalog
        self.semantic_updates = []
        self.semantic_evaluated = []
        self.previous_semantic_feedback = {}
        self.previous_claim_comparisons = {}
        self.previous_scope_reconsideration = {}
        self.previous_backend_routes = {}
        self.current_backend_routes = {}
        self.last_stalled_comparison = None
        self.last_stalled_candidates = ()
        self.last_typed_candidate_view = None

    def semantic_view(self):
        from semantic_candidate_check import evaluate_semantic
        semantic = self.tentative.project(self.entries,query_contract=self.query_contract)
        extra = evaluate_semantic(self, semantic, self.evaluated, self.candidate_catalog, self.component, self.rules)
        self.semantic_evaluated = extra
        evaluated=evaluate(self.evaluated + extra)
        from candidate_claim_comparison import claim_comparisons
        semantic["claim_comparisons"]=claim_comparisons(semantic,evaluated[1],query_contract=self.query_contract)
        return semantic,evaluated

    def update_semantics(self, proposals):
        previous = self.state["V"]
        self.tentative.update(proposals)
        semantic, (questions, values, gaps) = self.semantic_view()
        from diagnostic_effect import comparable_pairs
        self.state.update(semantic=semantic, H=sorted(values), Q=questions, V=values, G=gaps,
                          local_candidate_comparisons=comparable_pairs(questions))
        self.semantic_updates.append(dict(prefix=len(self.entries), changes=transitions(previous, values),
            added=sorted(set(values)-set(previous)), removed=sorted(set(previous)-set(values))))

    def append(self, step):
        super().append(step)
        entry = self.entries[-1]
        ref = entry["step"]
        identity = (action_key(entry["tool"], entry["args"]), entry["observation_sha256"])
        if self.query_contract is not None:
            from cdea_query_identity import operational_receipt
            identity=operational_receipt(entry,self.query_contract.registry,self.namespace,
                                        self.query_contract,raw_legacy=True)
        fresh = entry["status"] == "observed" and identity is not None and identity not in self.seen
        if fresh:
            self.seen.add(identity)
        previous = self.state
        observed = evaluate_snapshot_candidates(self, [], self.component, self.rules, observable=True)
        self.evaluated = add_missing_route_candidates(observed, self, self.component, self.rules)
        semantic, (questions, values, gaps) = self.semantic_view()
        facts, conflicts = alert_facts(self)
        place = placement_context(self)
        relations = [dict(app=app, node=node, refs=place["basis_refs"], kind="displayed_placement")
                     for app, nodes in sorted(place["app_nodes"].items()) for node in nodes]
        for e in self.entries:
            if e["status"] != "observed" or not e["facts"]:
                continue
            facts.append(dict(ref=e["step"], fields=e["facts"]))
            for kind in ("pod", "deployments", "replicasets"):
                obj = e["facts"].get(kind)
                if obj and obj.get("owner"):
                    relations.append(dict(kind="displayed_owner", resource=kind, name=obj["name"],
                                          owner=obj["owner"], refs=[e["step"]]))
        # A static edge or a displayed file never certifies execution.
        dependencies = {}
        for e in self.entries:
            root = e["args"].get("service_name")
            if e["tool"]=="GetServiceDependencies" and e["status"]=="observed" and isinstance(root,str):
                dependencies.setdefault(root, {}).setdefault(e["observation_sha256"], []).append(e["step"])
        for root, groups in dependencies.items():
            if len(groups) != 1:
                conflicts = sorted(set(conflicts).union(*groups.values()))
                continue
            refs = next(iter(groups.values()))
            for path in directed_paths(self.raw(refs[0]),root):
                relations.append(dict(kind="static_dependency", caller=path[-2], callee=path[-1], refs=refs))
        apps = sorted({e["args"]["app_name"] for e in self.entries if e["tool"]=="ListCodeFiles"
                       and isinstance(e["args"].get("app_name"),str)})
        coverage = {}
        for app in apps:
            scope = ledger_source_scope(self,app)
            coverage[app] = scope
            if scope["status"] in ("conflicting_listing","conflicting_source"):
                conflicts = sorted(set(conflicts) | {e["step"] for e in self.entries
                    if e["tool"] in ("ListCodeFiles","GetSourceCode") and e["status"]=="observed"
                    and e["args"].get("app_name")==app})
            if scope["listed_count"] is not None:
                facts.append(dict(app=app, displayed_source=scope))
        source_delta = sorted(app for app in apps if any(
            coverage[app].get(k)!=previous.get("sources",{}).get(app,{}).get(k)
            for k in ("listed_count","observed_count","status")))
        changes = transitions(previous["V"], values)
        def edges(records):
            return {digest({k:v for k,v in r.items() if k != "refs"}) for r in records}
        relation_change = edges(previous["R"]) != edges(relations)
        comparisons = diagnostic_questions(self)
        from native_progress import question_signature
        def compare_inputs(records, candidates):
            # Keep unavailability distinct from the diagnostic verdict.
            return {tuple(q.get(k) for k in ("goal","window","entry","target","dimension")):
                    question_signature(q,candidates) for q in records}
        current = compare_inputs(comparisons, self.evaluated)
        prior = getattr(self, "_inputs", {})
        changed_goals = sorted({key[0] for key in set(prior) | set(current)
                                if current.get(key) != prior.get(key)})
        self._inputs = current
        # Ref-only differences, unavailable data and new unknown candidates never
        # count as evidence supporting a mechanism.
        if not fresh:
            outcome = "repeat" if entry["status"] == "observed" and identity is not None else "unavailable"
        elif conflicts or place["conflicting_pod_count"] or any(v[3]=="conflict" for v in changes):
            outcome = "conflict_present"
        elif any(v[1] in "MLX" and v[3] in ("supported","refuted") for v in changes):
            outcome = "mechanism_link_or_exclusion_changed"
        elif changes or relation_change or set(values) != set(previous["V"]):
            outcome = "scope_or_candidate_changed"
        elif source_delta:
            outcome = "displayed_source_coverage_changed"
        elif changed_goals:
            outcome = "comparison_input_changed"
        else:
            outcome = "no_tracked_verdict_or_scope_change"
        progress = dict(kind=outcome, source_delta=source_delta, changed_goals=changed_goals, changes=changes, relation_change=relation_change,
                        added=sorted(set(values)-set(previous["V"])),
                        removed=sorted(set(previous["V"])-set(values)))
        from diagnostic_effect import receipt_effect, comparable_pairs
        effect=receipt_effect(previous, questions, progress, ref, fresh,
                              entry["status"] if identity is not None else "unavailable")
        action=dict(ref=ref, tool=entry["tool"], status=entry["status"],
                    sha256=entry["observation_sha256"], delta=progress, effect=effect)
        provenance=connectivity_readback(entry,self.raw(ref))
        if provenance:
            action["measurement_provenance"]=provenance
        if fresh and not effect["conflicts"] and not effect["lost"]:
            witnesses=scoped_witness_sources(self.evaluated,self.entries,ref)
            if witnesses:
                action["scoped_witness_sources"]=witnesses
        self.actions.append(action)
        # Use the independent evaluator, never the semantic overlay. The
        # same scope may contain several simultaneously possible causes, and
        # neither a bounded catalogue nor missing capture proves exclusion.
        independent,_,_=evaluate(self.evaluated)
        from cdea_placement_controls import add_placement_controls
        from cdea_candidate_sets import usable_refs
        population=add_placement_controls(
            build_sets(self,independent,comparisons),self.evaluated,usable_refs(self))
        self.state = dict(E=previous["E"]+[ref], F=facts, R=relations, H=sorted(values),
                          Q=questions, A=self.actions, C={"mode":"pending_reassessment"}, G=gaps, V=values, P=progress,
                          comparisons=comparisons, conflicts=conflicts, sources=coverage,
                          conflicting_pods=place["conflicting_pod_count"],
                          local_candidate_comparisons=comparable_pairs(questions),candidate_sets=population)
        if self.tentative.proposals:
            self.state["semantic"] = semantic

    def project(self, acquisition, remaining_models, stalled, *, request_step=None, visible_refs=None, intervention=None, previous_prompt=None):
        """Recheck capability on each request. Never freeze a tool or a candidate."""
        tools = acquisition.tools.remaining
        comparisons = diagnostic_questions(self, acquisition.registry)
        stalled = scoped_stalls(comparisons, stalled)
        view = acquisition.material_frontier() if stalled and self.entries else None
        if not self.entries:
            mode = "initial"
        elif not stalled:
            mode = "monitor"
        elif view["admitted_options"]:
            mode = "material_offer"
        elif view["conditional_comparison_option"]:
            mode = "conditional_offer"
        else:
            mode = "pause_unchanged"
        # append() reconstructs C. A separate one-request delivery bookmark
        # survives reassessment without treating a computed plan as delivered.
        previous=()
        prior=self.previous_rendered_prerequisites
        if (prior and request_step==prior[0]+1 and isinstance(previous_prompt,str) and self.frames
                and previous_prompt.count(self.frames[-1]["projection"])==1):
            previous=prior[1]
        self.previous_rendered_prerequisites=None
        offered_keys=()
        self.state["C"] = dict(mode=mode, frontier=view,
                               registered=sorted(acquisition.registry))
        self.state["comparisons"] = comparisons
        from cdea_context_matrix import repeated_scope_keys
        self.last_matrix_inputs, self.repeated_matrices = repeated_scope_keys(
            comparisons, self.state["V"], self.last_matrix_inputs)
        if self.state["conflicts"] or self.state.get("conflicting_pods"):
            self.last_matrix_inputs, self.repeated_matrices = set(), set()
        recent = self.actions[self.previous_request:]
        self.previous_request = len(self.actions)
        body = ""
        handoff = recovery = None
        if self.entries:
            summary = dict(recent=[[a["ref"],a["delta"]["kind"]] for a in recent[-6:]],
                           omitted=max(0,len(recent)-6), mode=mode,
                           unchanged_goals=sorted({key[0] for key in stalled}))
            # Names are just a display summary. Disambiguate overlapping
            # questions; a new window or object must not inherit a pause.
            if stalled and any(question_key(q) not in stalled and
                               q["goal"] in summary["unchanged_goals"] for q in comparisons):
                summary["unchanged_scopes"] = [
                    {k:q[k] for k in QUESTION_FIELDS if q.get(k) is not None}
                    for q in comparisons if question_key(q) in stalled]
            typed=bounded_view(self.state["candidate_sets"])
            ident=digest(typed)
            if typed["sets"] and ident!=self.last_typed_candidate_view:
                summary["typed_candidate_sets"]=typed
                self.last_typed_candidate_view=ident
            elif not typed["sets"] and self.last_typed_candidate_view is not None:
                summary["typed_candidate_sets"]=dict(typed,withdrawn=True)
                self.last_typed_candidate_view=None
            from cdea_candidate_sets import comparison_update, usable_refs
            update = comparison_update(self.state["candidate_sets"], recent, self.evaluated, usable_refs(self))
            if update:
                summary["candidate_reconsideration"] = update
            from cdea_creation_contrast import project as creation_time_contrast, local_chain_deltas
            visible = usable_refs(self) if visible_refs is None else set(visible_refs)
            creation=creation_time_contrast(self,recent,visible_refs=visible)
            if creation:
                summary["captured_creation_time_contrast"]=creation
            chain=local_chain_deltas(self,visible,recent,self.delivered_creation_chains)
            if chain:
                summary["local_creation_proof_gains"]=chain
            from cdea_source_effect_contrast import contrast_updates
            contrast=contrast_updates(self, visible, recent, self.delivered_source_effect_contrasts,questions=comparisons)
            if contrast["rows"]:
                summary["visible_source_effect_inputs"]=contrast
                summary["source_effect_comparison_task"]=(
                    "Compare the displayed operations and their execution prerequisites against the "
                    "already observed effect and plausible competing explanations. These receipts "
                    "share a bound application, but do not prove execution, timing or causation. "
                    "Do not conclude a fault or add a read just because the inputs are grouped.")
            from cdea_route_comparison import route_comparison_update
            route=route_comparison_update(self.evaluated,recent,usable_refs(self))
            if route:
                summary["verified_local_route_comparison"]=route
                summary["local_route_limit"]=(
                    "These checks distinguish displayed route settings for the bound backend only. "
                    "They neither prove listener coverage or a failed request, nor eliminate "
                    "mechanisms elsewhere. Seek an independent request witness only if one is available.")
            from cdea_selector_context import selector_context
            mismatch=selector_context(self,recent,usable_refs(self))
            if mismatch:
                summary["selector_template_contrast"]=dict(rows=mismatch[:2],omitted=len(mismatch[2:]),
                    limit="Only the displayed template differs. Same names do not prove ownership. "
                          "Compare actual Pod labels, readiness and controller if available. "
                          "Empty endpoints alone do not identify a cause or a failed request.")
            from cdea_backend_routes import backend_routes, route_delta
            if recent:
                self.current_backend_routes=backend_routes(self)
            backend,self.previous_backend_routes=route_delta(
                self.current_backend_routes,self.previous_backend_routes)
            if backend["changed"] or backend["withdrawn"]:
                summary["captured_backend_routes"]=backend
                summary["backend_route_limit"]=(
                    "Each match is an address and port in this captured Service configuration, "
                    "not proof of traffic, complete endpoint or listener coverage, or a request failure. "
                    "A mixed predicate means the replica configurations differ; it does not mean a "
                    "listener is missing or identify the replica that handled the request. "
                    "Do not generalize one backend's findings to unmatched endpoints or another request.")
            ambiguous=[dict(ref=x["ref"],status=x["measurement_provenance"]) for x in recent
                       if x.get("measurement_provenance")=="uncaptured_or_failed_indistinguishable"]
            if ambiguous:
                summary["connectivity_provenance_unknown"]=ambiguous[-3:]
            mapped={h["canonical_identity"]:self.state["V"][h["canonical_identity"]]
                    for h in self.state.get("semantic",{}).get("H_proposed",{}).values()
                    if h.get("canonical_status")=="mapped"}
            changed=[dict(candidate=h,verdicts=mapped[h],scope="independent_validator_only")
                     for h in sorted(mapped) if mapped[h]!=self.previous_semantic_feedback.get(h)]
            removed=sorted(set(self.previous_semantic_feedback)-set(mapped))
            # Advance the delivery cursor only for rows actually emitted.
            for row in changed[:4]:
                self.previous_semantic_feedback[row["candidate"]]=row["verdicts"]
            for h in removed[:4]:
                self.previous_semantic_feedback.pop(h,None)
            if changed or removed:
                summary["semantic_candidate_updates"]=changed[:4]
                summary["semantic_candidates_no_longer_proposed"]=removed[:4]
                summary["semantic_updates_omitted"]=max(0,len(changed)-4)+max(0,len(removed)-4)
                summary["semantic_update_limit"]="Candidate verdicts are not proof of a model interpretation or a stopping instruction."
            from candidate_claim_comparison import comparison_delta, withdrawal_context
            comparison,self.previous_claim_comparisons=comparison_delta(
                self.state.get("semantic",{}).get("claim_comparisons",[]),self.previous_claim_comparisons)
            withdrawn=comparison["withdrawn"]
            if comparison["changed"] or withdrawn:
                summary["candidate_claim_comparison"]=comparison
                summary["comparison_limit"]="Shared citation sources do not distinguish candidates by themselves; separately cited sources are not verified independent support. Compare actual source details and execution conditions."
            if not self.state.get("semantic",{}).get("claim_comparisons"):
                from candidate_checkpoint import comparison as candidate_comparison
                contrast = candidate_comparison(self.state)
                if contrast is None:
                    if self.last_stalled_candidates:
                        withdrawn = withdrawn + [list(self.last_stalled_candidates)]
                    self.last_stalled_candidates = ()
                    self.last_stalled_comparison = None
                elif mode == "pause_unchanged" and digest(contrast) != self.last_stalled_comparison:
                    summary["stalled_candidate_comparison"] = contrast
                    self.last_stalled_comparison = digest(contrast)
                    self.last_stalled_candidates = tuple(r["candidate"] for r in contrast["rows"])
            if withdrawn:
                summary["candidate_comparison_withdrawal"]=withdrawal_context(
                    withdrawn, self.state["Q"], usable_refs(self))
                summary["comparison_withdrawal_limit"]=(
                    "Withdrawal ends a prompt comparison, not a diagnosis. A snapshot finding applies "
                    "only to its validated object, mechanism or local effect; it does not prove "
                    "an alternate cause or rule one out for the full incident.")
            from cdea_scope_comparison import reconsideration, deliver_reconsiderations
            reconsideration_rows=reconsideration(self,recent,self.state["comparisons"])
            reconsider,omitted=deliver_reconsiderations(reconsideration_rows,self.previous_scope_reconsideration)
            if reconsider:
                summary["scope_reconsideration"]={"events":reconsider,
                    "omitted":omitted,
                    "task":"Before promoting a new local explanation, identify the distinct observed effect and execution conditions it explains. A source read or ordinary code pattern alone does not resolve the existing location/mechanism comparison. Retain unresolved alternatives; the planner may miss useful raw evidence. Continue normal investigation."}
            effects=[dict(ref=a["ref"],outcome=a["effect"]["outcome"]) for a in recent
                     if a["effect"]["outcome"] in ("receipt_bound_conflict","receipt_bound_local_contrast","receipt_bound_key_verdict")]
            if effects:
                summary["receipt_bound_diagnostic_changes"]=effects[-4:]
            if request_step is not None:
                observed = usable_refs(self)
                if visible_refs is not None:
                    observed &= set(visible_refs)
                handoff, recovery = self.handoff_lifecycle.prepare(
                    request_step, comparisons, stalled, observed, self.evaluated,
                    empty_frontier=mode == "pause_unchanged", facts=self.state["F"])
                if recovery is not None:
                    summary["synthesis_format_recovery"] = recovery
            elif mode == "pause_unchanged":
                handoff = synthesis_handoff(comparisons, stalled, usable_refs(self), self.evaluated,
                                            self.delivered_synthesis, facts=self.state["F"])
            if handoff is not None:
                summary["synthesis_handoff"] = handoff
            if handoff is None and mode=="monitor" and intervention and intervention.get("mode")=="yield":
                from cdea_yield_context import optional_prerequisite
                offered=optional_prerequisite(self,acquisition,intervention,recent,visible_refs,previous)
                if offered is not None:
                    summary["optional_prerequisite"],key=offered
                    offered_keys=(key,)
            if (type(request_step) is int and visible_refs is not None and mode=="monitor"
                    and handoff is None and recovery is None and "optional_prerequisite" not in summary
                    and getattr(acquisition,"typed_source_system",None) is not None):
                rows=acquisition.typed_source_options(visible_refs=visible_refs)[:4]
                if rows:
                    summary["typed_source_opportunities"]=rows
                    # Only rows actually rendered, not previewed/hidden rows.
                    # Listing inventory is one unchanged native action per
                    # app in this snapshot, not one tool call per window.
                    acquisition.shown_typed_source_apps.update(r["arguments"]["app_name"] for r in rows)
            body = MARKER + json.dumps(summary, separators=(",",":"))
            if handoff is not None:
                body += "\n" + PAUSE
            elif mode in ("material_offer","conditional_offer"):
                rendered=acquisition.recovery_frontier()
                body += rendered
                if mode=="material_offer" and request_step is not None:
                    from cdea_yield_context import displayed_bindings
                    offered_keys=displayed_bindings(acquisition,view,rendered)
        if offered_keys and type(request_step) is int:
            self.previous_rendered_prerequisites=(request_step,offered_keys)
        self.frames.append(dict(prefix=len(self.entries), mode=mode, projection=body,
                                remaining_tools=tools, remaining_models=remaining_models,
                                synthesis_handoff=handoff is not None,
                                synthesis_format_recovery=recovery is not None,
                                options=len(view["admitted_options"]) if view else None,
                                conditional=view["conditional_comparison_option"] is not None if view else None,
                                state_hash=digest(self.state)))
        return body

    def export(self, advice):
        origins = {r["read"]["receipt"]["step"]:r for r in advice
                   if (r.get("read") or {}).get("receipt")}
        observed = {e["step"]: e for e in self.entries if e["status"] == "observed" and not e.get("error")}
        dependents = {}
        for ref, record in origins.items():
            # Only independently re-admitted continuation paths bind
            # the prerequisite explicitly. Basis overlap is not enough.
            source = record.get("prerequisite_receipt")
            if (source in observed and ref in observed and record["read"]["receipt"] == observed[ref]
                    and source in record.get("selected_basis", {}).get("basis_refs", ())
                    and record.get("trigger") in {"conditional_dependency_continuation",
                                                  "scoped_placement_prerequisite_continuation",
                                                         "conditional_local_route_identity"}):
                dependents.setdefault(source, set()).add(ref)
        from diagnostic_effect import contribution
        actions = []
        for a in self.actions:
            record = origins.get(a["ref"])
            origin = "native" if a["ref"]>0 else "cdea" if record else "other_automatic"
            actions.append(dict(a, origin=origin, goal=(record or {}).get("diagnostic_question"),
                                contribution=contribution(a["effect"], dependents.get(a["ref"], ()))))
        result=dict(policy=POLICY, frames=self.frames, state=dict(self.state, A=actions),
                    semantic_updates=self.semantic_updates)
        if self.query_contract is not None:
            result["query_identity_audit"]=self.query_contract.audit(self.entries)
        return result


def verify_delivery(trace, ledger, result, enabled):
    audit = result.get("online_evidence")
    if not enabled:
        if audit is not None:
            raise ValueError("Unexpected online state")
        return
    if not audit or audit.get("policy") != POLICY:
        raise ValueError("Missing online state")
    state = audit["state"]
    if (state["E"] != [e["step"] for e in ledger]
            or [(a["ref"],a["tool"],a["status"],a["sha256"]) for a in state["A"]]
            != [(e["step"],e["tool"],e["status"],e["observation_sha256"]) for e in ledger]):
        raise ValueError("Unbound online receipt")
    last = 0
    if audit["frames"] and audit["frames"][0]["prefix"] != 0:
        raise ValueError("Evidence before any diagnostic call")
    for step, frame in zip(trace["steps"],audit["frames"],strict=True):
        block, count = frame["projection"], frame["prefix"]
        if frame["options"] is not None:
            expected = ("material_offer" if frame["options"] else
                        "conditional_offer" if frame["conditional"] else "pause_unchanged")
            if frame["mode"] != expected:
                raise ValueError("Capability mismatch")
        delivered = frame.get("synthesis_handoff", frame["mode"] == "pause_unchanged")
        if (type(delivered) is not bool or (delivered and frame["mode"] != "pause_unchanged")
                or ("synthesis_handoff" in frame and ('"synthesis_handoff":' in block) != delivered)):
            raise ValueError("Unexpected synthesis handoff")
        if ("synthesis_format_recovery" in frame
                and (type(frame["synthesis_format_recovery"]) is not bool
                     or ('"synthesis_format_recovery":' in block) != frame["synthesis_format_recovery"])):
            raise ValueError("Unexpected synthesis format recovery")
        if (not last <= count <= len(ledger) or bool(count) != bool(block)
                or (block and (not block.startswith(MARKER) or block not in step["prompt"]))
                or delivered != (PAUSE in block)):
            raise ValueError("Online state projection mismatch")
        last = count
