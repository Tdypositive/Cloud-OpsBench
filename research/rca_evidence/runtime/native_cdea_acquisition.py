"""Native-loop CDEA acquisition, shared by the CDEA-only and combined arms.

Rank independently admitted validator batches over the complete actual
ledger. Start one scoped read per new native observation or recovery trigger.
A selected source comparison batch can finish before the next diagnostic
request, with each read independently replanned, admitted and charged.
No Submit handling,
semantic review, root-cause acceptance, or ASRS stopping control here.
"""
from advisor_plan import candidate_choices
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_route_inventory import add_missing_route_candidates
from cdea import advice_decision
from cdea_mechanism_context import mechanism_pool, acquisition_basis
from cdea_actions import validated_arguments
from observation_helpers import action_key
from asrs_runtime_plan import execute_planned_read
from cdea_query_identity import contract_of, comparison_key, attempted_keys, operational_receipt, query_allowed


def observed_identity(entry,registry,namespace,*,query_contract=None):
    return operational_receipt(entry,registry,namespace,query_contract)


def cdea_evidence_version(ledger,registry):
    """Canonical observed request identities shared by all CDEA triggers.

    Schema-equivalent requests with identical returns add no information.
    A different validated scope or changed observation remains novel.
    Unregistered, invalid and unsuccessful requests cannot reset a stall.
    """
    return frozenset(identity for e in ledger.entries
                     if (identity:=observed_identity(e,registry,ledger.namespace,query_contract=contract_of(ledger,registry))) is not None)


def new_native_receipt(ledger,registry):
    """A native read of an already acquired snapshot receipt adds no trigger.

    Compare with ALL earlier observed receipts, including automatic reads.
    Changed content is new evidence, and errors or invalid scopes do not
    create an observation identity. Canonicalize only existing registered
    tool schema aliases/defaults, not guessed equivalences.
    """
    if not ledger.entries or ledger.entries[-1]["step"]<=0:
        return False
    current=observed_identity(ledger.entries[-1],registry,ledger.namespace,query_contract=contract_of(ledger,registry))
    return current is not None and not any(
        observed_identity(e,registry,ledger.namespace,query_contract=contract_of(ledger,registry))==current for e in ledger.entries[:-1])


def defer_unrelated_discovery(planned, ledger, audit=None):
    """Yield an optional side search when a different scoped comparison is active.

    Only defer a standalone name-based Service -> Deployment guess. Keep
    validators, dependency chains, corroborated targets and mixed plans intact.
    The model can still read it. Re-evaluate on each new observation.
    """
    def keep(reason):
        if audit is not None:
            audit["discovery_basis"] = reason
        return False

    groups = (getattr(ledger, "state", {}) or {}).get("candidate_sets", {}).get("sets", [])
    routes = [g["scope"] for g in groups if g["kind"] == "bound_local"
              and len(g["members"]) >= 2 and len(g.get("scope") or ()) == 5
              and g["scope"][0] == "captured_local_route_configuration"
              and g["scope"][1] == ledger.namespace]
    if not planned or not routes:
        return keep("no_bound_route")
    entries = ledger.entries
    if not entries or entries[-1]["step"] <= 0:
        return keep("no_new_native_entry")
    from observation_helpers import resource_type, rows
    from cdea_log_roles import log_roles
    import re
    checks = planned[1]
    for check in checks:
        if (check.role != "service_workload_discovery" or check.tool != "DescribeResource"
                or resource_type(check.arguments) != "deployments"
                or check.condition_groups or check.decision_groups or check.competition_groups
                or check.candidate_groups or check.candidate_read_capabilities
                or any(goal != {check.signature} for _,goal in check.read_groups)
                or not check.evidence_refs):
            return keep("mixed_or_typed_plan")
        name = check.arguments.get("name")
        if not name or any(scope[2] == "app/"+name for scope in routes):
            return keep("same_route_or_unnamed")
        # A new Service by itself cannot corroborate a same-name Deployment.
        # A second targeted observation, inventory of workloads, or symptom
        # mentioning that target keeps the automatic investigation available.
        target = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])")
        for entry in entries:
            if entry["step"] in check.evidence_refs or entry.get("status") != "observed" or entry.get("error"):
                continue
            args = entry["args"]
            if args.get("namespace", ledger.namespace) != ledger.namespace:
                continue
            if entry["tool"] in {"GetErrorLogs", "GetRecentLogs"}:
                roles = log_roles(ledger.raw(entry["step"]), name, ledger.namespace)
                if args.get("service_name") == name:
                    roles.append("queried_service")
                if roles and audit is not None:
                    audit.setdefault("discovery_log_roles", []).append(
                        dict(ref=entry["step"], roles=roles, target=name))
                # A DNS lookup only identifies a name. It cannot bind a
                # same-name Deployment. A failed peer connection remains
                # a discovery lead, never B, M, L or evidence of causation.
                if "connection_target" in roles:
                    return keep("failed_connection_target")
                if "queried_service" in roles:
                    return keep("targeted_log_read")
                continue
            if name in args.values():
                return keep("targeted_read")
            if entry["tool"] == "GetResources":
                # A table cell (age, status, namespace, etc.) is not a
                # workload identity. Use the typed name column only.
                if resource_type(args) == "deployments" and args.get("namespace") == ledger.namespace:
                    raw = ledger.raw(entry["step"])
                    if isinstance(raw, str) and name in rows(raw, ["NAME", "READY"]):
                        return keep("deployment_inventory_row")
                continue
            if entry["tool"] in {"GetAlerts","GetServiceDependencies"}:
                raw = ledger.raw(entry["step"])
                if isinstance(raw, str) and target.search(raw):
                    return keep("mention_in_" + entry["tool"])
        anchors = [e for e in entries if e["step"] in check.evidence_refs]
        if len(anchors) != len(set(check.evidence_refs)) or not all(
                e["tool"] == "DescribeResource" and resource_type(e["args"]) in {"service","services","svc"}
                and e["args"].get("name") == name for e in anchors):
            return keep("additional_anchor")
    if audit is not None and checks:
        audit["discovery_basis"] = "name_only_side_search"
    return bool(checks)


class NativeCDEA:
    def __init__(self,ledger,tools,registry,component,rules,*,typed_source_system=None):
        self.ledger,self.tools,self.registry=ledger,tools,registry
        self.component,self.rules=component,rules
        self.records=[]
        self.last_native_ref=None
        self.recovery_versions=set()
        self.consumed_comparison_receipts=set()
        self.effect_context_versions=set()
        self.completed_resource_batches=set()
        self._frontier_cache=None
        self._local_evidence_cache=None
        self.pending_placement=None
        self.consumed_placement=set()
        self.typed_source_system=typed_source_system
        self.shown_typed_source_apps=set()

    def continue_bound_local_test(self,history,remaining_models,decision):
        """Allow one fresh local validator test after a positive binding."""
        from adaptive_intervention import layered_decide
        if (not history or not self.ledger.entries or decision!=layered_decide(self.ledger,history)
                or decision.get("reason")!="new_bound_object_finding"
                or len(decision.get("witnesses",()))!=1):
            return None
        w=decision["witnesses"][0]
        ref=w["ref"]
        h=w["candidate"]
        v=self.ledger.state["V"].get(h,{})
        if (w["verdict"]!="supported" or ref==self.last_native_ref
                or self.ledger.entries[-1]["step"]!=ref or not new_native_receipt(self.ledger,self.registry)
                or v.get("B")!="supported" or v.get("X")!="unknown"
                or any(v.get(k)!="unknown" for k in ("M","L"))):
            return None
        plan,_=self._plan()
        if not plan:
            return None
        # Use the same mechanism filter as ordinary planning. Permit only
        # independent binding-only siblings to fall outside this singleton.
        selected,_=mechanism_pool(plan[1],None)
        if len(selected)!=1 or selected[0] not in plan[1]:
            return None
        c=selected[0]
        for other in plan[1]:
            if other==c:
                continue
            if (other.role!="validator_read" or other.competition_groups or other.decision_groups
                    or other.candidate_read_capabilities or not other.candidate_groups
                    or not other.condition_groups or any(k!="B" for _,_,k in other.condition_groups)
                    or any(k!="B" or target==h or goal!={other.signature}
                           for _,goal,target,k in other.candidate_groups)
                    or any(goal!={other.signature} for _,goal in other.read_groups)):
                return None
        if (c.role!="validator_read" or set(c.evidence_refs)!={ref}
                or c.competition_groups or not c.candidate_groups
                or any(target!=h or axis not in ("M","L") or goal!={c.signature}
                       or (label,goal) not in c.decision_groups
                       or (label,goal,axis) not in c.condition_groups
                       for label,goal,target,axis in c.candidate_groups)
                or any(cap.kind!="direct_discriminator" for cap in c.candidate_read_capabilities)):
            return None
        self.last_native_ref=ref
        record=dict(source_step=ref,trigger="bound_single_local_test",candidate=h,
                    status="no_admitted_read",read=None)
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=False,proactive=True,bound_plan=(plan[0],tuple(plan[1])))

    def advance(self,remaining_models):
        # No acquisition without a new actual native observation. Negative
        # IDs belong to automatic reads, not fresh model-directed steps.
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not latest or latest["step"]<=0 or latest["status"]!="observed"
                or latest["step"]==self.last_native_ref):
            return None
        self.last_native_ref=latest["step"]
        if not new_native_receipt(self.ledger,self.registry):
            self.records.append({"source_step":self.last_native_ref,
                                 "status":"no_new_observed_receipt","read":None})
            return None
        # An independent effect channel can be more useful before an
        # already admissible source batch. This is optional, not a hard
        # prerequisite. Re-plan from the actual observation before selecting
        # source or any other action, including after an unavailable return.
        from native_semantic_acquisition import early_effect_input
        resume_app=None
        if not any(
                e["tool"]=="GetAlerts" for e in self.ledger.entries):
            planned,_=self._plan()
            early=early_effect_input(planned,self.ledger,self.registry,None)
            if early is not None:
                context_record={"source_step":self.last_native_ref,
                    "trigger":"independent_effect_before_source","status":"no_admitted_read","read":None}
                self.records.append(context_record)
                read=self._acquire(context_record,remaining_models,recovery=False,early_effect=True)
                if context_record["status"]=="execution_limit":
                    return None
                if read and read.get("status")=="read":
                    resume_app=planned[1][0].arguments["app_name"]
        record={"source_step":self.last_native_ref,"status":"no_admitted_read","read":None}
        self.records.append(record)
        read=self._acquire(record,remaining_models,recovery=False,proactive=True,resume_app=resume_app)
        if read and latest["tool"]=="DescribeResource":
            from cdea_route_continuation import finish as finish_route
            from cdea_creation_contrast import finish as finish_creation
            finish_route(self,read,remaining_models)
            finish_creation(self,read,remaining_models)
            from cdea_selector_continuation import finish as finish_selector
            finish_selector(self,read,remaining_models)
        return read



    def complete_named_service_template(self,read,remaining_models):
        """Finish one specifically re-admitted named route comparison input."""
        from asrs_workload import PORT, scoped_named_service_anchor
        from advisor_plan import admit_read_batch
        receipt=(read or {}).get("receipt") or {}
        if (not self.ledger.entries or receipt!=self.ledger.entries[-1]
                or receipt.get("tool")!="DescribeResource" or receipt.get("status")!="observed"
                or receipt.get("error") or receipt["step"]>=0):
            return None
        args=receipt.get("args",{})
        app=args.get("name")
        namespace=self.ledger.namespace
        from observation_helpers import resource_type,named
        if (args.get("namespace")!=namespace
                or resource_type(args) not in {"service","services","svc","deployments"}
                or not isinstance(app,str) or not app
                or not named(self.ledger.raw(receipt["step"]),namespace,app)):
            return None
        anchor_refs={e["step"] for e in self.ledger.entries if e["tool"]=="DescribeResource"
                     and e["status"]=="observed" and not e.get("error")
                     and e["args"].get("name")==app and e["args"].get("namespace")==namespace
                     and resource_type(e["args"]) in {"service","services","svc"}
                     and scoped_named_service_anchor(self.ledger.raw(e["step"]),namespace,app)}
        if not anchor_refs:
            return None
        identity=PORT+"@app/"+app
        offers=[]
        for c,i in self._evaluated_local():
            if (c.identity==identity and i.get("cdea_named_template_context")
                    and all(c.conditions[k]=="unknown" for k in "BMLX")):
                offers.extend(o for o in i.get("named_route_template_prerequisite",())
                              if o.get("basis") in anchor_refs and o.get("tool")=="GetAppYAML"
                              and o.get("arguments")=={"app_name":app})
        admitted,rejected=admit_read_batch(offers,self.ledger,self.registry)
        if len(offers)!=1 or len(admitted)!=1 or rejected:
            return None
        check,refs=next(iter(admitted.values()))
        recorded=dict(source_step=self.last_native_ref,prerequisite_receipt=receipt["step"],
                      trigger="scoped_named_service_template_continuation",status="no_admitted_read",read=None,
                      acquisition_scope="same_service_template_context_not_backend_identity",
                      selected_signature=check.signature,
                      selected_basis=dict(basis_refs=sorted(set(refs)|{receipt["step"]}),role="scoped_template_prerequisite"))
        self.records.append(recorded)
        found=self._dispatch(recorded,remaining_models,dict(tool=check.tool,arguments=check.arguments))
        if found is None:
            return None
        recorded.update(status=found["status"],read=found)
        from diagnostic_effect import attach_action_feedback
        attach_action_feedback(recorded,self.ledger)
        return found

    def continue_named_endpoint_on_yield(self,history,remaining_models,decision):
        """One bound endpoint receipt, not a general override of native yield."""
        from asrs_workload import PORT
        from advisor_plan import admit_read_batch
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not history or not latest or history[-1].step_id!=latest["step"]
                or latest["step"]<=0 or latest["tool"]!="GetAppYAML"
                or latest["status"]!="observed" or latest.get("error")):
            return None
        ref=latest["step"]
        if any(record.get("source_step")==ref and record.get("trigger")=="named_route_snapshot_continuation"
               for record in self.records):
            return None
        app=latest["args"].get("app_name")
        if not isinstance(app,str) or not app:
            return None
        identity=PORT+"@app/"+app
        if not any(w.get("candidate")==identity and w.get("condition")=="M"
                   and w.get("verdict")=="supported" and w.get("ref")==ref
                   for w in decision.get("witnesses",())):
            return None
        exact=[]
        for candidate,info in self._evaluated_local():
            if (candidate.identity!=identity or ref not in candidate.mechanism.positive
                    or any(v in {"conflict","refuted"} for v in candidate.conditions.values())
                    or candidate.conditions["B"]!="supported"
                    or info.get("named_target_status")!="named_target_not_declared_by_template"
                    or (info.get("named_route_endpoint_capture") or {}).get("state")!="unread"):
                continue
            for offer in info.get("next_checks",()):
                if (offer.get("tool")=="GetResources" and offer.get("arguments")=={
                    "resource_type":"endpoints","namespace":self.ledger.namespace,"name":app}):
                    exact.append(offer)
        selected,rejected=admit_read_batch(exact,self.ledger,self.registry)
        if len(exact)!=1 or len(selected)!=1 or rejected:
            return None
        check,basis=next(iter(selected.values()))
        record=dict(source_step=ref,trigger="named_route_snapshot_continuation",
                    status="no_admitted_read",read=None,
                    acquisition_scope="bound_snapshot_route_availability_not_causal_proof",
                    selected_signature=check.signature,
                    selected_basis=dict(basis_refs=sorted(set(basis)|{ref}),
                        role="scoped_named_route_context",declared_tests=[],
                        declared_competition_test=False,declared_decision_test=False))
        self.records.append(record)
        self.last_native_ref=ref
        read=self._dispatch(record,remaining_models,dict(tool=check.tool,arguments=check.arguments))
        if read is None:
            return None
        record.update(status=read["status"],read=read)
        from diagnostic_effect import attach_action_feedback
        attach_action_feedback(record,self.ledger)
        return read

    def complete_comparison_batch(self,read,remaining_models):
        """Finish one selected same-app displayed-source batch, without a model reread.

        Re-evaluate after each actual read. Do not continue if a different
        higher-priority validator goal appears or a receipt is not observed.
        Bound continuation by the displayed source inventory.
        """
        from performance_semantic_review import MAX_FILES
        if not read or read.get("status")!="read":
            return 0
        completed=0
        app=None
        resume_bound=False
        for _ in range(MAX_FILES):
            latest=read.get("receipt",{})
            previous=next((r for r in reversed(self.records) if r.get("read") is read),None)
            args=latest.get("args",{})
            if (not previous or previous.get("acquisition_scope")!="semantic_comparison_input_not_causal_proof"
                    or latest.get("tool") not in {"ListCodeFiles","GetSourceCode"}
                    or latest.get("status")!="observed" or latest.get("error")
                    or not self.ledger.entries or self.ledger.entries[-1]!=latest
                    or type(latest.get("step")) is not int or latest["step"]>=0
                    or not isinstance(args.get("app_name"),str) or not args["app_name"]):
                break
            if app is None:
                app=args["app_name"]
                resume_bound=bool(previous.get("resumed_bound_source"))
            if args["app_name"]!=app or latest["step"] in self.consumed_comparison_receipts:
                break
            from performance_code_scope import ledger_source_scope
            scope=ledger_source_scope(self.ledger,app)
            if (scope["status"] not in {"listed_no_verified_source","partial_listed_sources_observed"}
                    or type(scope["listed_count"]) is not int or not 0<scope["listed_count"]<=MAX_FILES):
                break
            self.consumed_comparison_receipts.add(latest["step"])
            record={"source_step":self.last_native_ref,"trigger":"selected_comparison_batch_continuation",
                    "comparison_source_ref":latest["step"],"status":"no_admitted_read","read":None}
            self.records.append(record)
            read=self._acquire(record,remaining_models,recovery=False,comparison_app=app,
                               resume_app=app if resume_bound else None)
            if not read or read.get("status")!="read":
                break
            completed+=1
        return completed

    @staticmethod
    def pure_discovery_plan(planned):
        # Only explicitly untyped discovery is lower priority. An unknown
        # role or even an identity-test obligation must retain precedence.
        return bool(planned and planned[1] and all(
            c.role in {"component_discovery","service_workload_discovery","performance_workload_discovery","endpoint_backend_discovery"}
            and not (c.condition_groups or c.decision_groups or c.competition_groups)
            for c in planned[1]))

    def proactive_dependency_plan(self,planned,*,target_app=None):
        if planned is not None and not self.pure_discovery_plan(planned):
            return None
        from cdea_dependency_plan import dependency_plan
        plan=dependency_plan(self.ledger,self.registry,None,
                             proactive=True,target_app=target_app)
        return plan if plan["wire"] and plan["comparison_goal"] else None

    def complete_resource_comparison(self,read,remaining_models):
        """One complementary configuration read after an actual source batch.

        The triggering source read and the final complete listing scope must
        belong to the same app and current acquisition event. Do not continue
        a partial/failed batch, reuse a stale completion, or override a typed
        validator or another material source plan. No causal or stop credit.
        """
        if not read or not self.ledger.entries:
            return None
        first=read.get("receipt",{})
        previous=next((r for r in reversed(self.records) if r.get("read") is read),None)
        app=first.get("args",{}).get("app_name")
        if (read.get("status")!="read" or not previous
                or previous.get("acquisition_scope")!="semantic_comparison_input_not_causal_proof"
                or first.get("status")!="observed" or first.get("error")
                or first.get("tool") not in {"ListCodeFiles","GetSourceCode"}
                or type(first.get("step")) is not int or first["step"]>=0
                or not isinstance(app,str) or not app):
            return None
        latest=self.ledger.entries[-1]
        last=next((r for r in reversed(self.records)
                   if (r.get("read") or {}).get("receipt")==latest),None)
        if (not last or last.get("acquisition_scope")!="semantic_comparison_input_not_causal_proof"
                or last.get("source_step")!=previous.get("source_step")
                or latest.get("args",{}).get("app_name")!=app
                or latest.get("tool")!="GetSourceCode" or latest.get("status")!="observed"
                or latest.get("error") or latest["step"]>=0 or latest["step"]>first["step"]
                or latest["step"] in self.completed_resource_batches):
            return None
        from performance_code_scope import ledger_source_scope
        scope=ledger_source_scope(self.ledger,app)
        if scope["status"]!="all_listed_sources_observed" or latest["step"] not in scope["source_refs"]:
            return None
        from asrs_code_defect import app_binding
        if app_binding(self.ledger,app)[0].verdict!="supported":
            return None
        planned,_=self._plan()
        plan=self.proactive_dependency_plan(planned,target_app=app)
        if plan is None:
            return None
        self.completed_resource_batches.add(latest["step"])
        record={"source_step":self.last_native_ref,"trigger":"completed_source_resource_comparison",
                "comparison_source_ref":latest["step"],"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._dependency_recovery(record,remaining_models,plan=plan)

    def complete_effect_context(self,remaining_models):
        """Acquire at most one fresh missing effect channel, no extra LLM call."""
        from native_semantic_acquisition import scoped_effect_inquiries
        offers=scoped_effect_inquiries(self.ledger)
        if not offers:
            return None
        version=cdea_evidence_version(self.ledger,self.registry)
        if not version or version in self.effect_context_versions:
            return None
        self.effect_context_versions.add(version)
        record={"source_step":self.last_native_ref,"trigger":"missing_independent_effect_channel",
                "status":"no_admitted_read","read":None}
        self.records.append(record)
        read=self._acquire(record,remaining_models,recovery=False,effect_context_offers=offers)
        # An actual topology receipt can open an association question before
        # the model sees the next prompt. Replan once, on that exact receipt.
        # No extra LLM invocation or mandatory stopping condition.
        if (read and read.get("status")=="read" and read.get("receipt")==self.ledger.entries[-1]
                and read["receipt"].get("tool")=="GetServiceDependencies"
                and read["receipt"].get("status")=="observed" and not read["receipt"].get("error")):
            planned,_=self._plan()
            if planned and planned[0]=="CDEA diagnostic question: request_effect_association":
                follow={"source_step":self.last_native_ref,"trigger":"observed_dependency_opens_association",
                        "question_source_ref":read["receipt"]["step"],"status":"no_admitted_read","read":None}
                self.records.append(follow)
                self._acquire(follow,remaining_models,recovery=False)
        return read

    def advance_reused_comparison(self,step,remaining_models):
        """One fresh scoped comparison read after actual reuse of our latest receipt.

        The model has elected to inspect that observation. Its reuse adds
        no evidence itself; consume the preceding automatic receipt once.
        Replan from the real ledger and retain the ordinary validator priority.
        Never recurse, cross scopes or continue on an invalid/failed action.
        """
        if (step is None or step.action_type!="internal" or step.action_name!="ReuseObservation"
                or step.error or not isinstance(step.action_input,dict)):
            return None
        args=step.action_input
        latest=self.ledger.entries[-1] if self.ledger.entries else None
        if (not latest or type(args.get("source_step")) is not int or latest["step"]>=0
                or latest["step"]!=args["source_step"] or latest["step"] in self.consumed_comparison_receipts
                or latest["status"]!="observed" or latest.get("error")
                or latest["tool"]!=args.get("requested_tool") or latest["args"]!=args.get("requested_arguments")
                or latest["observation_sha256"]!=args.get("observation_sha256")):
            return None
        previous=next((r for r in reversed(self.records)
                       if r.get("read") and r["read"].get("receipt",{}).get("step")==latest["step"]),None)
        app=latest["args"].get("app_name")
        if (not previous or previous.get("acquisition_scope")!="semantic_comparison_input_not_causal_proof"
                or not isinstance(app,str) or not app):
            return None
        self.consumed_comparison_receipts.add(latest["step"])
        record={"source_step":self.last_native_ref,"trigger":"reused_comparison_receipt",
                "comparison_source_ref":latest["step"],"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=False,comparison_app=app)

    def recover(self,reason,remaining_models):
        # Format failures need protocol guidance, not a new observation.
        # A recovery attempt cannot recursively trigger itself. The next
        # recovery requires a fresh detector warning and evidence version.
        if reason not in {"extended_investigation_without_new_evidence",
                          "repeated_symptom_selection_without_new_evidence",
                          "repeated_receipt_reuse_without_new_evidence",
                          "repeated_failed_request_without_new_evidence"}:
            return None
        version=cdea_evidence_version(self.ledger,self.registry)
        if not version or version in self.recovery_versions:
            return None
        self.recovery_versions.add(version)
        record={"source_step":self.last_native_ref,"trigger":"investigation_stall",
                "progress_reason":reason,"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._acquire(record,remaining_models,recovery=True)

    def _evaluated_local(self):
        from cdea_online_state import OnlineLedger
        if isinstance(self.ledger,OnlineLedger):
            return self.ledger.evaluated
        key=tuple((e['step'],e['status'],e['observation_sha256']) for e in self.ledger.entries)
        if self._local_evidence_cache is None or self._local_evidence_cache[0]!=key:
            observed=evaluate_snapshot_candidates(self.ledger, [], self.component, self.rules, observable=True)
            evaluated=add_missing_route_candidates(observed, self.ledger, self.component, self.rules)
            self._local_evidence_cache=(key,evaluated)
        return self._local_evidence_cache[1]

    def local_evidence_context(self,*,compact=False):
        from cdea_mechanism_context import local_evidence_view, local_evidence_prompt
        from cdea_diagnostic_goals import diagnostic_question_prompt
        return (local_evidence_prompt(local_evidence_view(self._evaluated_local(),self.ledger),compact=compact)
                +diagnostic_question_prompt(self.ledger,self.registry,None,compact=compact))

    def _placement_choices(self):
        from cdea_placement_contrast import prerequisites
        return prerequisites(self.ledger,self._evaluated_local(),self.registry)

    def current_placement_prerequisite(self):
        """Return the unchanged scoped obligation, not a stale plan or a new rank."""
        if self.pending_placement is None:
            return None
        pending,_,opened_after=self.pending_placement
        # A newer native receipt supersedes this optional offer even on a
        # yielded turn (which must not run acquisition housekeeping).
        if any(e["step"]>opened_after for e in self.ledger.entries):
            return None
        # If another scope now also qualifies, do not resolve it by ordering.
        options=self._placement_choices()
        return pending if options==[pending] else None

    def _open_placement_prerequisite(self, read, record):
        receipt=read.get("receipt") or {}
        ref=receipt.get("step")
        if (read.get("status")!="read" or not self.ledger.entries or receipt!=self.ledger.entries[-1]
                or type(ref) is not int or ref>=0 or receipt.get("tool") not in {"GetClusterConfiguration","GetAppYAML"}
                or observed_identity(receipt,self.registry,self.ledger.namespace,query_contract=contract_of(self.ledger,self.registry)) is None
                or any(observed_identity(e,self.registry,self.ledger.namespace,query_contract=contract_of(self.ledger,self.registry))==
                       observed_identity(receipt,self.registry,self.ledger.namespace,query_contract=contract_of(self.ledger,self.registry)) for e in self.ledger.entries[:-1])):
            return
        choices=self._placement_choices()
        if (len(choices)!=1 or ref not in choices[0].source_refs
                or choices[0].identity in self.consumed_placement):
            return
        opened_after=max((r for r in choices[0].source_refs if r>0),default=0)
        self.pending_placement=(choices[0],ref,max(opened_after,self.last_native_ref or 0))
        record["opened_placement_prerequisite"]=choices[0].descriptor()

    def expire_placement_prerequisite(self,history):
        if self.pending_placement is None or not history:
            return
        pending,_,opened_after=self.pending_placement
        step=history[-1]
        if step.step_id<=opened_after:
            return
        compatible=(step.step_id==opened_after+1 and step.action_type=="internal"
                    and step.action_name=="SelectSymptom" and not step.error
                    and isinstance(step.action_input,dict)
                    and step.action_input.get("symptom_id") in pending.compatible_symptoms)
        if not compatible:
            # Preserve native tool choice and do not surface an earlier offer
            # after the model has moved to another action or diagnostic skill.
            self.pending_placement=None
            self.consumed_placement.add(pending.identity)

    def continue_placement_prerequisite(self,history,remaining_models):
        """Finish at most one re-admitted scoped read after a compatible internal action.

        An ordinary new native observation gets precedence. This path does not
        add a read in the same request that opened the obligation, seize a
        different native skill, or count a rejected dispatch as evidence.
        """
        if not self.pending_placement or not history:
            return None
        pending,ref,opened_after=self.pending_placement
        prior=history[-1]
        if (prior.action_type!="internal" or prior.action_name!="SelectSymptom"
                or prior.error or not isinstance(prior.action_input,dict)):
            return None
        current=self.current_placement_prerequisite()
        self.pending_placement=None
        self.consumed_placement.add(pending.identity)
        if (current is None or prior.action_input.get("symptom_id") not in current.compatible_symptoms
                or prior.step_id!=opened_after+1):
            return None
        record=dict(source_step=self.last_native_ref,trigger="scoped_placement_prerequisite_continuation",
                    prerequisite_receipt=ref,continuation_after_step=prior.step_id,
                    status="no_admitted_read",read=None,
                    selected_basis=dict(basis_refs=current.source_refs,role="scoped_template_prerequisite",
                        declared_tests=["M"],declared_decision_test=False,declared_competition_test=False,
                        cdea_read_capability_kinds=["prerequisite_context"],
                        candidate_obligations=[dict(candidate=current.candidate,condition="M")]),
                    acquisition_scope="conditional_scoped_comparison_input_not_causal_proof")
        self.records.append(record)
        action=dict(tool=current.tool,arguments=current.arguments)
        read=self._dispatch(record,remaining_models,action)
        if read is None:
            return None
        record.update(status=read["status"],read=read)
        from diagnostic_effect import attach_action_feedback
        attach_action_feedback(record,self.ledger)
        return read

    def placement_comparison_context(self):
        from cdea_placement_contrast import render
        return render(self.ledger,self._evaluated_local(),self.current_placement_prerequisite())

    def _plan(self, *, audit=None):
        evaluated=self._evaluated_local()
        from cdea_workload_discovery import aggregate_only_discovery_targets
        deferred=aggregate_only_discovery_targets(evaluated)
        planned=candidate_choices(evaluated,self.ledger,self.registry,None,
                                  defer_aggregate_only_discovery=True)
        from native_semantic_acquisition import prefer_semantic_inputs
        from asrs_code_defect import listed_source_inquiries,oom_source_inquiries
        from cdea_diagnostic_goals import relevant_listed_sources,diagnostic_question_plan
        listed=relevant_listed_sources(self.ledger,listed_source_inquiries(self.ledger))
        planned=prefer_semantic_inputs(planned,evaluated,self.ledger,self.registry,None,
                                       scoped_source_offers=listed+oom_source_inquiries(self.ledger))
        question=diagnostic_question_plan(self.ledger,self.registry,None,planned,audit=audit)
        if question is not None:
            goal,plan=question
            return ("CDEA diagnostic question: "+goal,plan[1],plan[2]),len(deferred)
        if planned is None:
            from cdea_endpoint_discovery import endpoint_discovery_plan
            planned=endpoint_discovery_plan(self.ledger,self.registry)
        return planned,len(deferred)

    def _material_recovery_checks(self,checks):
        checks=[c for c in checks if c.condition_groups or c.decision_groups
                or c.competition_groups or c.role=="semantic_comparison_input"]
        available={c.signature for c in checks}
        return [c for c in checks if any(goal and goal<=available
                                        for _,goal in c.read_groups)]

    def material_frontier(self):
        """Current admitted material reads, for model-directed reconsideration only.

        This is a bounded view of the existing acquisition planner, not a
        claim that all other native tool actions are invalid or unavailable.
        No new tool call, candidate verdict or stopping decision.
        """
        import json
        from semantic_candidate_frontier import frontier_key, candidate_frontier
        key=(tuple((e["step"],e["status"],e["observation_sha256"])
                                       for e in self.ledger.entries),frontier_key(self.ledger))
        if self._frontier_cache is not None and self._frontier_cache[0]==key:
            return self._frontier_cache[1]
        planned,_=self._plan()
        checks=self._material_recovery_checks(planned[1]) if planned else []
        # Admission already verifies scope, novelty, registry and basis;
        # preserve batch lower bounds and identify only currently viable goals.
        available={c.signature for c in checks}
        rows=[]
        for c in sorted(checks,key=lambda c:c.signature)[:4]:
            sizes=[len(goal) for _,goal in c.read_groups if goal<=available]
            rows.append({"tool":c.tool,"arguments":c.arguments,"basis_refs":list(c.evidence_refs),
                         "minimum_batch_reads":min(sizes),"role":c.role})
        conditional=None
        if not checks and self.ledger.entries:
            from cdea_dependency_plan import dependency_plan
            plan=dependency_plan(self.ledger,self.registry,None)
            if plan["wire"] is not None:
                conditional={"tool":plan["wire"]["tool"],"arguments":plan["wire"]["arguments"],
                             "basis_refs":plan["basis_refs"],"comparison_goal":plan["comparison_goal"],
                             "scope":"conditional_comparison_input_not_causal_proof"}
        total=len(checks)
        if not checks and conditional is None:
            # Do not override any existing admitted material or conditional
            # path. This fallback is advice only, never an automatic plan.
            suggestions=candidate_frontier(self.ledger,self.registry,None)
            if suggestions:
                rows=suggestions[:4]
                total=len(suggestions)
        data={"scope":"current_material_cdea_plan_not_exhaustive_native_action_space",
              "admitted_options":rows,
              "conditional_comparison_option":conditional,
              "additional_options_not_listed":total-len(rows)}
        self._frontier_cache=(key,data)
        return data

    def typed_source_options(self, *, visible_refs=None):
        """View only; never inserts source inventory in the automatic planner."""
        if self.typed_source_system is None:
            return []
        from cdea_typed_source_inquiry import opportunities
        rows=opportunities(self.ledger,self.registry,self.typed_source_system,
                           visible_refs=visible_refs,shown=self.shown_typed_source_apps)
        if rows:
            # Existing material/conditional/candidate choices have priority.
            frontier=self.material_frontier()
            if frontier["admitted_options"] or frontier["conditional_comparison_option"]:
                return []
        return rows

    def recovery_frontier(self):
        import json
        data=self.material_frontier()
        message=("\n\n## CDEA current investigation options\n"
                 "These are current admitted material evidence actions, not required actions or causal findings. "
                 "Choose a new action only if relevant to the unresolved diagnosis. "
                 "A conditional option is an observation-bound comparison input, not a verified mechanism or required action. "
                 "If neither admitted nor conditional options are listed, no material action is offered by the current CDEA plan; "
                 "this does not establish sufficiency, exclude other native investigations or authorize Submit. "
                 "Reconsider the evidence already present and use the ordinary diagnostic protocol.\n"
                 +json.dumps(data,ensure_ascii=False,sort_keys=True))
        return message

    def reuse_investigation_context(self,step):
        """Show actual alternatives immediately after a verified no-op read.

        Do not wait for a second reuse to expose the current planner
        frontier. No acquisition, budget charge, verdict or stop decision.
        The original raw observation remains in the native/automatic block.
        """
        from native_receipt_reuse import reusable_receipt
        if (step is None or step.action_type!="internal" or step.action_name!="ReuseObservation"
                or step.error or not isinstance(step.action_input,dict)):
            return ""
        args=step.action_input
        tool,wire=args.get("requested_tool"),args.get("requested_arguments")
        if not isinstance(tool,str) or not isinstance(wire,dict):
            return ""
        source=reusable_receipt(self.ledger,self.registry,tool,wire)
        if (source is None or source["step"]!=args.get("source_step")
                or source["observation_sha256"]!=args.get("observation_sha256")):
            return ""
        return self.recovery_frontier()

    def complete_dependency_path(self,read,remaining_models):
        """At most one next read on an unfinished conditional recovery path.

        Continue only when the actual preceding receipt validated a missing
        prerequisite for a previously planned action, and the independently
        rebuilt graph now selects that action. No unrelated channel sweep,
        no continuation after an immediate goal completion, and no recursive
        execution. Ordinary material validator goals retain priority.
        """
        if (not read
                or read.get("status")!="read" or not self.ledger.entries):
            return None
        receipt=read.get("receipt",{})
        if (receipt!=self.ledger.entries[-1] or receipt.get("step",0)>=0
                or receipt.get("status")!="observed" or receipt.get("error")):
            return None
        previous=next((r for r in reversed(self.records) if r.get("read") is read),None)
        if not previous or previous.get("trigger")!="investigation_stall":
            return None
        old=(previous.get("dependency_recovery") or {}).get("decision") or {}
        if not old.get("selected") or old.get("nominal_completion"):
            return None
        selected=next((a for a in old.get("pool",[]) if a["signature"]==old["selected"]),None)
        if selected is None:
            return None
        outputs=set(selected["nominal_outputs"])
        deferred={a["signature"]:set(a["missing_prerequisites"])
                  for a in old["pool"] if a["missing_prerequisites"]
                  and set(a["missing_prerequisites"])<=outputs}
        if not deferred:
            return None
        planned,_=self._plan()
        if planned and self._material_recovery_checks(planned[1]):
            return None
        from cdea_dependency_plan import dependency_plan
        plan=dependency_plan(self.ledger,self.registry,None)
        decision=plan.get("decision") or {}
        chosen=decision.get("selected")
        # Verify that actual new evidence, not a predicted nominal output,
        # enabled the exact previously deferred action.
        if chosen not in deferred or not deferred[chosen]<=set(decision.get("verified_slots",())):
            return None
        record={"source_step":self.last_native_ref,"trigger":"conditional_dependency_continuation",
                "prerequisite_receipt":receipt["step"],"status":"no_admitted_read","read":None}
        self.records.append(record)
        return self._dependency_recovery(record,remaining_models,plan=plan)

    def _dispatch(self,record,remaining_models,action):
        """Enforce execution limits only after the intended decision is recorded.

        A denied dispatch is not an attempted observation. Never call the
        executor, alter the evidence ledger, or emit candidate feedback.
        """
        contract=contract_of(self.ledger,self.registry)
        if (contract is not None and action["tool"] in {"GetResources","DescribeResource"}
                and (contract.query(action["tool"],action["arguments"]) is None
                     or (contract.operation_scope(action["tool"],action["arguments"])
                         and not query_allowed(self.ledger,action["tool"],action["arguments"],self.registry)))):
            record.update(status="selected_action_not_currently_admissible",read=None)
            return None
        resource = ("tools" if self.tools.remaining <= 0 else
                    "models" if remaining_models <= 0 else None)
        if resource is None:
            from shared_gap_loop import append_observation
            read = execute_planned_read(self.ledger, self.tools, action, append=append_observation)
            if read["status"] not in {"budget", "execution_limit"}:
                # An identity-only continuation may explicitly keep its receipt
                # out of the separate scheduling follow-up lifecycle.
                if record.get("allow_placement_continuation") is not False:
                    self._open_placement_prerequisite(read,record)
                return read
            resource = "tools"
        record.update(status="execution_limit", read=None,
                      execution_limit={"resource":resource, "action":action})
        return None

    def _dependency_recovery(self,record,remaining_models,*,plan=None):
        # The old planner only sees currently admitted validator goals.
        # Reopen a conditional, observation-scoped channel graph when those
        # goals are exhausted. No guessed scope, repeated read or stop gate.
        from cdea_dependency_plan import dependency_plan
        plan=dependency_plan(self.ledger,self.registry,None) if plan is None else plan
        record["dependency_recovery"]=plan
        wire=plan["wire"]
        if wire is None:
            return None
        args=validated_arguments(wire["tool"],wire["arguments"],self.registry,self.ledger.namespace)
        observed={e["step"] for e in self.ledger.entries
                  if e["status"]=="observed" and not e.get("error")}
        if (args is None or not plan["basis_refs"] or not set(plan["basis_refs"])<=observed
                or not query_allowed(self.ledger,wire["tool"],wire["arguments"],self.registry)):
            record["status"]="dependency_action_not_currently_admissible"
            return None
        record["selected_basis"]={"basis_refs":list(plan["basis_refs"]),
            "declared_tests":[],"declared_competition_test":False,
            "declared_decision_test":False,"role":"conditional_comparison_input",
            "comparison_goal":plan.get("comparison_goal")}
        record["acquisition_scope"]="conditional_scoped_comparison_input_not_causal_proof"
        read=self._dispatch(record,remaining_models,{"tool":wire["tool"],"arguments":args})
        if read is None:
            return None
        record.update(status=read["status"],read=read)
        from diagnostic_effect import attach_action_feedback
        attach_action_feedback(record,self.ledger)
        return read

    def _complete_capacity_batch(self, record, read, remaining_models, goal):
        """Finish only still-admitted members of the original capacity batch."""
        pending=set(goal["batch"])-{record["decision"]["selected"]}
        current=read
        targets=frozenset(goal["targets"])
        scope=tuple(goal["scope"])
        while pending:
            receipt=(current or {}).get("receipt") or {}
            if receipt.get("status")!="observed" or receipt.get("error"):
                break
            if not self.ledger.entries or self.ledger.entries[-1]!=receipt:
                break
            follow=dict(source_step=self.last_native_ref,trigger="same_scope_capacity_batch_continuation",
                        prior_capacity_ref=receipt["step"],status="no_admitted_read",read=None)
            self.records.append(follow)
            current=self._acquire(follow,remaining_models,recovery=False,
                capacity_continuation=dict(scope=scope,targets=targets,remaining=frozenset(pending)))
            chosen=(follow.get("decision") or {}).get("selected")
            if not current or chosen not in pending:
                break
            pending.remove(chosen)

    def _acquire(self,record,remaining_models,*,recovery,comparison_app=None,effect_context_offers=None,proactive=False,early_effect=False,resume_app=None,question_continuation=None,capacity_continuation=None,route_input=None,creation_input=None,bound_plan=None):
        plan_audit={}
        planned,deferred=self._plan(audit=plan_audit)
        if bound_plan is not None and (not planned or (planned[0],tuple(planned[1]))!=bound_plan):
            record["status"]="bound_test_replanned"
            return None
        record["deferred_aggregate_discovery_count"]=deferred
        if route_input is not None:
            from cdea_route_continuation import readmit
            planned=readmit(self,planned,*route_input)
            if planned is None:
                record["status"]="local_route_input_not_currently_admitted"
                return None
        if creation_input is not None:
            from cdea_creation_contrast import readmit
            planned=readmit(self,planned,*creation_input)
            if planned is None:
                record["status"]="creation_contrast_not_currently_admitted"
                return None
        if resume_app is not None:
            from native_semantic_acquisition import resume_bound_source
            resumed=resume_bound_source(planned,self.ledger,self.registry,None,resume_app)
            if resumed is not None:
                planned=resumed
                record["resumed_bound_source"]=True
                record.setdefault("trigger","revalidated_bound_source_after_effect")
        if early_effect:
            from native_semantic_acquisition import early_effect_input
            planned=early_effect_input(planned,self.ledger,self.registry,None)
            if planned is None:
                record["status"]="early_effect_not_currently_admitted"
                return None
        if effect_context_offers is not None:
            # Preserve higher-priority independent tests and already
            # offered source batches. This input may precede speculative
            # discovery only. No mandatory causal/competition credit.
            if planned and any(c.condition_groups or c.decision_groups or c.competition_groups
                    or c.role=="semantic_comparison_input" for c in planned[1]):
                record["status"]="higher_priority_observation_pending"
                return None
            from native_semantic_acquisition import semantic_input_choices
            planned=semantic_input_choices([],self.ledger,self.registry,None,
                scoped_source_offers=effect_context_offers)
        if proactive and not recovery and comparison_app is None and effect_context_offers is None:
            plan=self.proactive_dependency_plan(planned)
            if plan is not None:
                record["trigger"]="typed_observation_dependency_acquisition"
                record["preempted_pure_discovery"]=self.pure_discovery_plan(planned)
                return self._dependency_recovery(record,remaining_models,plan=plan)
        if (proactive and not recovery and question_continuation is None and comparison_app is None
                and effect_context_offers is None and not resume_app and self.pure_discovery_plan(planned)
                and defer_unrelated_discovery(planned, self.ledger, record)):
            record["status"] = "deferred_uncorroborated_service_discovery"
            record["deferred_discovery_count"] = len(planned[1])
            return None
        if question_continuation is not None:
            # Continue only the same freshly re-admitted complete question.
            # Never override a newly appeared native test or broaden a batch.
            if (not planned or planned[0]!=question_continuation["question"]
                    or not {c.signature for c in planned[1]}<=set(question_continuation["remaining"])):
                record["status"]="question_batch_replanned"
                return None
        if planned is None:
            return self._dependency_recovery(record,remaining_models) if recovery else None
        question,checks,refs=planned
        if comparison_app is not None:
            # Do not bypass a higher-priority native validator plan, and
            # never select a subset that cannot finish its current batch.
            checks=[c for c in checks if c.role=="semantic_comparison_input"
                    and c.arguments.get("app_name")==comparison_app]
            available={c.signature for c in checks}
            checks=[c for c in checks if any(goal and goal<=available
                                            for _,goal in c.read_groups)]
            if not checks:
                record["status"]="no_reachable_scoped_comparison_batch"
                return None
        if recovery:
            # Only typed validator obligations or complete displayed-source
            # inputs are recovery goals. Do not expand speculative discovery.
            checks=[c for c in checks if c.condition_groups or c.decision_groups
                    or c.competition_groups or c.role=="semantic_comparison_input"]
            if not checks:
                record["status"]="no_material_recovery_goal"
                return self._dependency_recovery(record,remaining_models)
            # Removing discovery must not make a joint goal look reachable.
            checks=self._material_recovery_checks(checks)
            if not checks:
                record["status"]="no_reachable_recovery_batch"
                return self._dependency_recovery(record,remaining_models)
        checks, priority = mechanism_pool(checks, None)
        if capacity_continuation is not None:
            from cdea_placement_controls import CAPACITY_PREDICATE
            remaining=capacity_continuation["remaining"]
            targets=capacity_continuation["targets"]
            scope=capacity_continuation["scope"]
            # All pending nodes must still have the same direct, conjunctive
            # L-capability in this scope. No replacement or generic reads.
            checks=[c for c in checks if c.signature in remaining
                    and targets<={cap.candidate for cap in c.candidate_read_capabilities
                                  if cap.condition=="L" and cap.scope==scope
                                  and cap.kind=="direct_discriminator"
                                  and cap.predicate==CAPACITY_PREDICATE
                                  and cap.validator=="snapshot_scheduling" and cap.goal==remaining}]
            if {c.signature for c in checks}!=remaining:
                record["status"]="capacity_batch_no_longer_admitted"
                return None
        record["mechanism_priority"] = priority
        record["acquisition_scope"]=("semantic_comparison_input_not_causal_proof"
            if all(c.role=="semantic_comparison_input" for c in checks)
            else "declared_native_tests_or_scoped_discovery")
        candidate_state=(self.ledger.state if hasattr(self.ledger,"semantic_evaluated")
                         and question_continuation is None and comparison_app is None
                         and resume_app is None and not early_effect and effect_context_offers is None else None)
        decision=advice_decision(question,checks,None,"cdea",contrast_ledger=self.ledger,
                                 candidate_state=candidate_state)
        record["decision"]=decision
        chosen=next((check for check in checks if check.signature==decision.get("selected")),None)
        if chosen is None:
            return None
        args=validated_arguments(chosen.tool,chosen.arguments,self.registry,self.ledger.namespace)
        observed={e["step"] for e in self.ledger.entries if e["status"]=="observed"}
        if (args is None or not chosen.evidence_refs or not set(chosen.evidence_refs)<=observed
                or not query_allowed(self.ledger,chosen.tool,chosen.arguments,self.registry)):
            record["status"]="selected_action_not_currently_admissible"
            return None
        record["selected_basis"] = acquisition_basis(chosen)
        if hasattr(self.ledger,"semantic_evaluated"):
            from candidate_action_value import obligations
            record["selected_basis"]["candidate_obligations"]=[dict(candidate=h,condition=k)
                for h,k in obligations(chosen,checks,None)]
        if decision.get("candidate_value_priority"):
            priority=decision["candidate_value_priority"]
            if "selected_nway_tests" in priority:
                record["selected_basis"]["nway_tests"]=priority["selected_nway_tests"]
            elif "selected_pair_tests" in priority:
                record["selected_basis"]["candidate_pair_tests"]=priority["selected_pair_tests"]
        question_group=None
        if question.startswith("CDEA diagnostic question: "):
            available={c.signature for c in checks}
            groups=[goal for _,goal in chosen.read_groups if chosen.signature in goal
                    and goal and goal<=available
                    and all(goal in {g for _,g in c.read_groups} for c in checks if c.signature in goal)]
            if not groups:
                record["status"]="question_batch_not_reachable"
                return None
            question_group=min(groups,key=sorted)
            if "entry_comparison" in plan_audit and chosen.tool == "GetErrorLogs":
                record.update(plan_audit)
            record["diagnostic_question"]=question
            record["question_batch"]=sorted(question_group)
            record["selected_basis"]["diagnostic_question"]=question
        endpoint_before=None
        if chosen.role=="endpoint_backend_discovery":
            from cdea_backend_routes import backend_routes, endpoint_read_effect
            endpoint_before=backend_routes(self.ledger,private_join=True)
        record["selected_signature"]=chosen.signature
        read=self._dispatch(record,remaining_models,{"tool":chosen.tool,"arguments":args})
        if read is None:
            return None
        record.update(status=read["status"],read=read)
        from diagnostic_effect import attach_action_feedback
        attach_action_feedback(record,self.ledger)
        nway=record["selected_basis"].get("nway_tests",[])
        receipt=read.get("receipt") or {}
        if endpoint_before is not None:
            record["endpoint_read_effect"]=endpoint_read_effect(
                endpoint_before,backend_routes(self.ledger,private_join=True),receipt,args["name"])
        feedback=record.get("actual_diagnostic_effect")
        record["candidate_read_outcome"]=dict(
            declared_direct_potential="direct_discriminator" in record["selected_basis"]["cdea_read_capability_kinds"],
            scoped_complete_nway_potential=bool(nway),
            new_read_response_received=(read["status"]=="read" and bool(receipt)),
            usable_observation=(receipt.get("status")=="observed" and not receipt.get("error")),
            receipt_bound_declared_ml_effect=(None if feedback is None else
                any(x["condition"] in ("M","L") for x in feedback["declared_candidate_matches"])),
            scope="declaration_response_and_receipt_attribution_not_causal_acceptance")
        if nway:
            goal=nway[0]
            record["nway_execution"]=dict(
                declared_batch=goal["batch"],executed_first=chosen.signature,
                remaining_for_re_admission=[s for s in goal["batch"] if s!=chosen.signature],
                observed_ref=receipt.get("step"),
                observed_status=receipt.get("status"),
                complete_batch_receipt_returned=(len(goal["batch"])==1
                    and receipt.get("status")=="observed" and not receipt.get("error")),
                scope="nominal_obligation_replan_before_any_followup_not_verified_discrimination")
        if (capacity_continuation is None and question_group is None and nway
                and nway[0].get("captured_predicate_comparators")
                and len(nway[0]["batch"])>1):
            self._complete_capacity_batch(record,read,remaining_models,nway[0])
        if decision.get("contrast_priority"):
            from cdea_contrast import observe
            record["contrast_return"] = observe(self.ledger, chosen, read, decision["contrast_priority"])
        if (question_group and len(question_group)>1 and question_continuation is None
                and read.get("status")=="read" and read.get("receipt")==self.ledger.entries[-1]
                and read["receipt"].get("status")=="observed" and not read["receipt"].get("error")):
            # One bounded follow-up for the current two-input scope group.
            # The actual receipt may invalidate the remaining plan; no
            # assumed success, retry, recursion, or ASRS stopping credit.
            pending=sorted(question_group-{chosen.signature})
            follow={"source_step":self.last_native_ref,"trigger":"diagnostic_question_batch_continuation",
                    "question_source_ref":read["receipt"]["step"],"status":"no_admitted_read","read":None}
            self.records.append(follow)
            self._acquire(follow,remaining_models,recovery=False,
                          question_continuation={"question":question,"remaining":pending})
        return read
