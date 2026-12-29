"""Native Cloud-OpsBench harness with independently enabled research modules.

The source Agent remains unchanged. Construct the same native question,
ContextBuilder, parser, symptom registry and tool executor as run_case.
Only the treatment hooks, CDEA advisor, and shared request/read accounting
are additional. No historical research question or history rewriting.
"""
from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace

from adapters import engine
from native_baseline import native_module
from evidence_ledger import EvidenceLedger
from semantic_shadow import semantic_shadow
from native_cdea_acquisition import NativeCDEA
from native_receipt_reuse import NativeReceiptReuse
from native_context_projection import project_state
from asrs import snapshot_hooks
from shared_output_protocol import add_reminder


class ExecutionHooks:
    """Retain native denied attempts in the trace, never as tool observations."""

    def __init__(self, hooks):
        self.hooks = hooks
        self.limits = []

    def before_action(self, state, action_name, action_input):
        return self.hooks.before_action(state, action_name, action_input)

    def after_action(self, state, step):
        if step.action_type == "tool" and step.error == "Shared tool budget exhausted":
            self.limits.append(dict(status="execution_limit", resource="tools",
                                    step=step.step_id, tool=step.action_name, arguments=step.action_input))
            return step
        return self.hooks.after_action(state, step)


class ChargedNativeTools:
    def __init__(self, executor, limit):
        self.executor,self.limit=executor,limit
        self.calls=0
        self.budget_blocked=0
        self.reused,self.rejected={},{}
    @property
    def remaining(self):
        return self.limit-self.calls
    def execute(self,action_name,action_input):
        if self.remaining<=0:
            self.budget_blocked+=1
            return {"observation":None,"error":"Shared tool budget exhausted","latency":None}
        self.calls+=1
        return self.executor.execute(action_name,action_input)


def execute(root,case,output,*,cdea,asrs,settings,model,temperature,qwen,sdk,shared_output_protocol=True,best_effort=False,adaptive_review=False,joint_review=False,bounded_code_review=False,focused_cdea=False,selective_review=False,stateful_cdea=False,source_batch_pause=None,node_event_lines=False,quiet_placement=False,retain_after_symptom=False,gap_guidance=False,evidence_guidance=False,address_guidance=False,state_summary=False,decision_gap=False,gap_lifecycle=False,compare_priorities=False,supplemental_checks=False,selective_supplement=False):
    if type(selective_supplement) is not bool or (selective_supplement and supplemental_checks is not True):
        raise ValueError("Selective admission requires supplemental reads")
    if type(supplemental_checks) is not bool or (supplemental_checks and (
            gap_lifecycle is not True or compare_priorities or state_summary or decision_gap)):
        raise ValueError("Supplemental reads require standalone v3 with gap tracking")
    if type(compare_priorities) is not bool or (compare_priorities and gap_lifecycle is not True):
        raise ValueError("Priority comparison requires gap tracking")
    if type(gap_lifecycle) is not bool or (gap_lifecycle and address_guidance is not True):
        raise ValueError("Gap lifecycle requires standalone v3")
    if type(decision_gap) is not bool or (decision_gap and (address_guidance is not True or state_summary)):
        raise ValueError("Decision rationale requires v3 alone")
    if type(state_summary) is not bool or (state_summary and address_guidance is not True):
        raise ValueError("State summary requires standalone v3")
    if type(address_guidance) is not bool or (address_guidance and evidence_guidance is not True):
        raise ValueError("Address comparison requires standalone evidence guidance")
    if type(evidence_guidance) is not bool or (evidence_guidance and gap_guidance is not False):
        raise ValueError("Select only one CDEA guidance version")
    if type(gap_guidance) is not bool or ((gap_guidance or evidence_guidance) and (
            not cdea or asrs or quiet_placement or stateful_cdea or focused_cdea or node_event_lines)):
        raise ValueError("Gap guidance requires standalone CDEA")
    if type(retain_after_symptom) is not bool or (retain_after_symptom and not quiet_placement):
        raise ValueError("Symptom retention requires quiet placement")
    if type(quiet_placement) is not bool or (quiet_placement and (
            not cdea or asrs or stateful_cdea or focused_cdea or node_event_lines)):
        raise ValueError("Quiet placement requires standalone CDEA")
    if type(node_event_lines) is not bool or (node_event_lines and (asrs or not stateful_cdea or not cdea)):
        raise ValueError("Node event lines require standalone stateful CDEA")
    if source_batch_pause is not None and (source_batch_pause not in ("one_file","polling")
            or not stateful_cdea or not cdea or asrs):
        raise ValueError("Source pause experiment requires standalone stateful CDEA")
    if type(stateful_cdea) is not bool or (stateful_cdea and (not cdea or focused_cdea)):
        raise ValueError("Stateful and legacy focused guidance are separate CDEA policies")
    if type(selective_review) is not bool or (selective_review and not bounded_code_review):
        raise ValueError("Selective review requires bounded ASRS")
    if type(focused_cdea) is not bool or (focused_cdea and not cdea):
        raise ValueError("Focused progress requires CDEA")
    if type(bounded_code_review) is not bool or (bounded_code_review and not joint_review):
        raise ValueError("Bounded code review requires joint ASRS")
    if type(joint_review) is not bool or (joint_review and not adaptive_review):
        raise ValueError("Joint review requires adaptive ASRS")
    """No network creation here: caller supplies the approved/mocked SDK."""
    import re
    if type(adaptive_review) is not bool or (adaptive_review and not best_effort):
        raise ValueError("Adaptive review requires ranked ASRS")
    if type(best_effort) is not bool or (best_effort and not asrs):
        raise ValueError("Ranked stopping requires ASRS")
    if type(shared_output_protocol) is not bool:
        raise ValueError("Expected boolean shared output protocol")
    if not (type(cdea) is bool and type(asrs) is bool and (cdea or asrs)):
        raise ValueError("Use the separate native baseline entry for both disabled")
    if not re.fullmatch(r"boutique/[a-z_]+/[0-9]+",case):
        raise ValueError("Invalid native case")
    if set(settings)!={"tools","models","diagnostic_tokens","review_tokens"} or any(
        type(v) is not int or v<=0 for v in settings.values()):
        raise ValueError("Invalid shared budgets")
    root=Path(root).resolve()
    output=Path(output).resolve()
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    system,category,name=case.split("/")
    with engine(root) as runtime:
        native=native_module(root)
        from model_runtime import BudgetModel
        from experiment_execution import model_accounting
        import model_runtime
        from harness.hooks import HarnessHooks
        model_runtime.MODEL=model
        model_runtime.TEMPERATURE=temperature
        metadata=json.loads((root/"benchmark"/case/"metadata.json").read_text(encoding="utf-8"))
        namespace=str(metadata.get("namespace") or native.DEFAULT_NAMESPACE[system])
        query=str(metadata.get("query") or "")
        registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/case),
            system=native.TOOL_SYSTEM[system],fault_category=category))
        skills=native.SymptomDagRegistry.load(native.PROJECT_ROOT/"harness"/"skills"/system,
                                             expected_system=system)
        description=native.render_tools_description(registry)
        base=native.ContextBuilder.from_system_prompt(description,skills,
                                                     native.build_expected_output(native.TOOL_SYSTEM[system]))
        state=native.init_case_state(case_id=name,system_name=system,
            question=(f"The Kubernetes environment in namespace `{namespace}` is experiencing a fault. "
                      f"A high-level symptom has been reported: '{query}'. Diagnose the root cause of this incident."),
            case_path=str(root/"benchmark"/case),max_steps=settings["models"],
            metadata={"namespace":namespace,"query":query,"fault_category":category,"model_name":model})
        if quiet_placement or gap_guidance or evidence_guidance:
            from cdea_quiet_placement import PlacementLedger
            ledger=PlacementLedger(namespace,runtime.component,runtime.component.load_rules())
        elif stateful_cdea:
            from cdea_online_state import OnlineLedger
            from runtime.contracts import root_cause_list_str, VALID_NODES, SYSTEM_VALID_SERVICES, SYSTEM_VALID_NAMESPACES
            from semantic_candidate_check import public_catalog
            system_key=native.TOOL_SYSTEM[system]
            catalog=public_catalog(root_cause_list_str,VALID_NODES,SYSTEM_VALID_SERVICES[system_key],SYSTEM_VALID_NAMESPACES[system_key])
            ledger=OnlineLedger(namespace,runtime.component,runtime.component.load_rules(),candidate_catalog=catalog)
        else:
            ledger=EvidenceLedger(namespace)
        if supplemental_checks:
            from cdea_supplement import Supplements
            supplements = Supplements(selective=selective_supplement)
        if gap_lifecycle:
            from cdea_lifecycle import OnlineGapHistory
            ledger.gap_history = OnlineGapHistory()
            if compare_priorities:
                from cdea_priority import PriorityAudit
                ledger.priority_audit = PriorityAudit()
        tools=ChargedNativeTools(native.ToolExecutor(registry),settings["tools"])
        r=runtime.kernel.r
        options=r.Settings(acquisition="cdea" if cdea else "native",**settings)
        def diagnostic_create(**kwargs):
            # Native ModelRunner uses max_tokens; normalize only this request
            # spelling to match its native request contract exactly.
            kwargs["max_tokens"]=kwargs.pop("max_completion_tokens")
            if not qwen:
                kwargs.pop("extra_body",None)
            return sdk.chat.completions.create(**kwargs)
        def review_create(**kwargs):
            # Structured ASRS reviews use a separate output ceiling but
            # retain default model thinking, just like native diagnosis.
            # No thinking override unless the frozen legacy flag requests it.
            from review_execution_policy import review_parameters
            return sdk.chat.completions.create(**review_parameters(kwargs,model,qwen))
        diag_sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=diagnostic_create)))
        review_sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=review_create)))
        with semantic_shadow() if asrs else nullcontext():
            model_owner=BudgetModel(r.with_token_limit(diag_sdk,settings["diagnostic_tokens"]),state,output/"model.jsonl")
            agent=runtime.kernel.core.CaseBudgetModel(model_owner,state)
            if asrs:
                hooks=snapshot_hooks(runtime,observable=True,semantic_assisted=True,
                    automatic_acquisition=cdea,native_isolation=True,best_effort=best_effort,adaptive_review=adaptive_review,joint_review=joint_review,bounded_code_review=bounded_code_review,selective_review=selective_review)(
                        ledger,tools,agent,registry,description,settings=options,
                        review_model=r.ReviewView(model_owner,review_sdk,options))
            else:
                class AcquisitionOnly(HarnessHooks):
                    events=[]
                    pending=None
                    def after_action(self,state,step):
                        if step.action_type=="tool":
                            ledger.append(step)
                            if gap_lifecycle:
                                ledger.gap_history.observe(ledger, registry)
                        return step
                hooks=AcquisitionOnly()
            acquisition=NativeCDEA(ledger,tools,registry,runtime.component,runtime.component.load_rules()) if cdea else None
            if source_batch_pause is not None:
                acquisition.source_batch_pause=source_batch_pause
            from native_progress import NativeProgress,guidance
            progress=NativeProgress() if cdea else None
            from native_feedback import HeldFeedback
            held_feedback=HeldFeedback() if asrs else None
            from semantic_fact_shadow import SemanticShadow, visible_receipts
            from semantic_fact_state import extraction_due
            from candidate_checkpoint import checkpoint
            from evidence_span_handles import offer_spans
            from semantic_sidecar_parser import SemanticSidecarParser
            parser=SemanticSidecarParser(native.OutputParser()) if stateful_cdea else native.OutputParser()
            semantic_audit=SemanticShadow(parser) if stateful_cdea else None
            from adaptive_intervention import layered_decide as intervention_decision, run_ordinary_acquisition, record_semantic_use
            interventions, semantic_use = [], []
            class Context:
                def build(self,state):
                    if gap_guidance or evidence_guidance:
                        original=base.build(state)
                        if evidence_guidance:
                            from cdea_integrated import advance
                            # Make prior supplemental sources verifiable without
                            # inserting a synthetic step into the Agent history.
                            history = state.history
                            if supplemental_checks and supplements.steps:
                                history = supplements.steps + history
                            notice=advance(acquisition,history,address=address_guidance)
                            if supplemental_checks and state.history:
                                supplements.after_native(acquisition, state.history[-1], original,
                                                         native.ContextBuilder._format_step)
                                notice += supplements.render()
                        else:
                            from cdea_gap_guidance import advance
                            notice=advance(acquisition,state.history)
                        if decision_gap:
                            from cdea_gap_decision import rationale
                            last = acquisition.records[-1] if acquisition.records else {}
                            notice += rationale(ledger, state.history, last, original, native.ContextBuilder._format_step)
                        if state_summary:
                            from cdea_state_summary import project, render
                            last = acquisition.records[-1] if acquisition.records else {}
                            update = project(ledger, state.history, last, original, native.ContextBuilder._format_step)
                            notice += render(*update)
                        return add_reminder(original+notice,
                                            shared_output_protocol)
                    if quiet_placement:
                        from cdea_quiet_placement import advance, after_symptom
                        prompt=base.build(state)
                        notice=advance(acquisition,state.history,agent.remaining)
                        if retain_after_symptom and not notice:
                            notice=after_symptom(state.history,acquisition.records,prompt)
                        return add_reminder(prompt+notice,shared_output_protocol)
                    frame=None
                    if semantic_audit is not None and state.history:
                        frame=semantic_audit.consume(state.history[-1])
                        ledger.handoff_lifecycle.observe(state.history[-1])
                        ledger.update_semantics(frame["proposals"])
                        semantic_use.append(record_semantic_use(frame,ledger,acquisition.records))
                    acquired=None
                    reason=None
                    record_start=len(acquisition.records) if stateful_cdea else 0
                    intervention={"mode":"ordinary"}
                    if acquisition is not None:
                        intervention=intervention_decision(ledger,state.history,frame=frame,
                            previous_frames=semantic_audit.frames[:-1] if frame is not None else (),
                            previous_intervention=interventions[-1] if interventions else None) if stateful_cdea else intervention
                        if stateful_cdea:
                            interventions.append(dict(intervention,request_step=state.current_step+1,
                                                      tool_calls_before=tools.calls))
                        acquire=run_ordinary_acquisition
                        if node_event_lines:
                            from cdea_event_delivery import advance as acquire
                        acquired=acquire(acquisition,state.history,agent.remaining,intervention)
                    view,_=project_state(state,ledger,aggregate_reuses=True,compact_identical_thoughts=True) if cdea else (state,[])
                    prompt=base.build(view)
                    # Only delay the one-shot retry. Recheck its evidence after
                    # recovery and source-identity reads in this request.
                    retry_redraft = (held_feedback is not None and held_feedback.redraft is not None
                                     and not hooks.pending)
                    if held_feedback is not None and not retry_redraft:
                        prompt+=held_feedback.render(state,ledger,hooks.events,hooks.pending)
                        hooks.pending=None
                    if progress is not None:
                        reason=progress.update(state,ledger,registry)
                        if reason:
                            recovery=acquisition.recover(reason,agent.remaining) if acquired is None and intervention["mode"]!="yield" else None
                            prompt+=guidance(reason)
                            if recovery is not None:
                                prompt+="\nA scoped CDEA recovery read was attempted; inspect its actual recorded return below before choosing the next action."
                                acquisition.complete_comparison_batch(recovery,agent.remaining)
                                acquisition.complete_dependency_path(recovery,agent.remaining)
                                acquisition.complete_effect_context(agent.remaining)
                                progress.update(state,ledger,registry)
                            if reason!="repeated_invalid_diagnostic_output" and not stateful_cdea:
                                prompt+=acquisition.recovery_frontier()
                        elif state.history and not stateful_cdea:
                            prompt+=acquisition.reuse_investigation_context(state.history[-1])
                    # A combined-arm automatic read is not a native history
                    # step; explicitly show the actual observed receipt.
                    automatic=[{"ref":e["step"],"tool":e["tool"],"arguments":e["args"],
                                "observation":ledger.raw(e["step"])} for e in ledger.entries if e["step"]<0]
                    if node_event_lines:
                        from cdea_event_delivery import split_observations, render as render_events
                        automatic,event_views=split_observations(ledger,acquisition.records,automatic)
                    visible=visible_receipts(ledger,view.history,automatic) if semantic_audit is not None else {}
                    if stateful_cdea and reason is None and intervention["mode"]!="yield":
                        from cdea_bound_source_identity import complete_visible_source_identity
                        # Native raw bytes must be present in the rendered prompt.
                        # Automatic refs are the exact objects serialized below.
                        present={ref for ref,(_,raw) in visible.items() if ref<0 or raw in prompt}
                        length=len(ledger.entries)
                        complete_visible_source_identity(acquisition,
                            fresh_records=acquisition.records[record_start:],visible_refs=present,
                            request_step=state.current_step+1,remaining_models=agent.remaining)
                        if len(ledger.entries)!=length:
                            automatic=[{"ref":e["step"],"tool":e["tool"],"arguments":e["args"],
                                        "observation":ledger.raw(e["step"])} for e in ledger.entries if e["step"]<0]
                            if node_event_lines:
                                automatic,event_views=split_observations(ledger,acquisition.records,automatic)
                            visible=visible_receipts(ledger,view.history,automatic)
                    if cdea:
                        question_guidance=progress.question_guidance(len(state.history),acquisition)
                        if stateful_cdea:
                            # Yield only defers optional acquisition this turn. The
                            # per-question clocks, not a global yield, decide what is stale.
                            prompt+=ledger.project(acquisition,agent.remaining,progress.stalled_questions(),
                                                   request_step=state.current_step+1,visible_refs=visible.keys())
                        else:
                            prompt+=question_guidance
                        from cdea_prompt_context import render_cdea_context
                        prompt+=render_cdea_context(ledger,acquisition)
                        if focused_cdea and question_guidance:
                            from cdea_focused_progress import render,FRONTIER_MARKER
                            prompt+=render(question_guidance,acquisition,
                                frontier_already_visible=FRONTIER_MARKER in prompt)
                    spans={}
                    if semantic_audit is not None:
                        previous=semantic_audit.frames[-1]["visible_refs"] if semantic_audit.frames else []
                        if extraction_due(ledger,visible,previous):
                            spans=offer_spans(visible,previous)
                            prompt+=checkpoint(visible,previous,spans)
                    if retry_redraft:
                        prompt+=held_feedback.render(state,ledger,hooks.events,None)
                    # The shared protocol and receipt reuse parse the final JSON block to EOF.
                    if node_event_lines:
                        prompt+=render_events(event_views)
                    if automatic:
                        prompt+="\n\nThe complete automatic observations below are already acquired evidence. Inspect them directly; do not call a tool merely to reread an identical receipt. Only request a materially different observation when needed. Reuse bookkeeping is not a callable tool."
                        prompt+="\n\n## Recorded CDEA automatic observations\n"+json.dumps(automatic,ensure_ascii=False,separators=(",",":"))
                    prompt=add_reminder(prompt,shared_output_protocol)
                    if semantic_audit is not None:
                        semantic_audit.capture(state.current_step+1,prompt,ledger,view.history,automatic,spans=spans)
                        ledger.handoff_lifecycle.bind_prompt(state.current_step+1,prompt)
                        interventions[-1]["tool_calls_after"]=tools.calls
                    return prompt
            # Reuse is CDEA acquisition control, not ASRS stopping control.
            # Only native model-directed reads use this wrapper. CDEA's own
            # admitted reads still use the charged underlying executor.
            boundary=ExecutionHooks(hooks)
            reuse=NativeReceiptReuse(tools,ledger,registry,boundary) if cdea and not (quiet_placement or gap_guidance or evidence_guidance) else None
            logger=native.TraceLogger(output/"native")
            final=native.CloudOpsHarness(Context(),agent,parser,reuse or tools,logger,skills,
                                         hooks=reuse or boundary).run_case(state)
            if semantic_audit is not None and final.history:
                frame=semantic_audit.consume(final.history[-1])
                ledger.handoff_lifecycle.observe(final.history[-1])
                ledger.update_semantics(frame["proposals"])
                semantic_use.append(record_semantic_use(frame,ledger,acquisition.records))
        trace_path=output/"native"/(name+".json")
        (output/"trace.json").write_bytes(trace_path.read_bytes())
        account=model_accounting(output/"model.jsonl")
        status="accept" if final.stop_reason=="submit" else final.stop_reason
        predictions=json.loads(final.final_answer)["top_3_predictions"] if status=="accept" else []
        if account["requests"] is None or account["requests"]>settings["models"] or tools.calls>settings["tools"]:
            raise RuntimeError("Shared budget exceeded")
        if not cdea and any(e["step"]<0 for e in ledger.entries):
            raise RuntimeError("Acquisition-disabled arm performed automatic reads")
        if not asrs and hooks.events:
            raise RuntimeError("Stopping-disabled arm invoked ASRS")
        result={"case":case,"status":status,"predictions":predictions,"tools":tools.calls,
                "model_calls":account["requests"],"native_steps":final.current_step,"settings":settings,
                "budget_blocked_native_attempts":tools.budget_blocked,
                "native_execution_limits":boundary.limits,
                "reused_native_attempts":len(reuse.records) if reuse else 0,
                "cdea":cdea,"asrs":asrs,"native_entry":"agents/cloudops_skill_agent/harness/harness.py:CloudOpsHarness.run_case"}
        if best_effort:
            result["asrs_policy_version"]=("selective_observable_v1" if selective_review else
                "bounded_observable_v1" if bounded_code_review else
                "joint_observable_v1" if joint_review else
                "adaptive_observable_v1" if adaptive_review else "ranked_observable_v1")
        if evidence_guidance:
            from cdea_integrated import POLICY, ADDRESS_POLICY
            result["cdea_policy_version"]=ADDRESS_POLICY if address_guidance else POLICY
        if supplemental_checks:
            from cdea_supplement import POLICY, SELECTIVE_POLICY
            blocked = sum(e["reason"] == "execution_limit" for e in supplements.events)
            result.update(supplement_version=SELECTIVE_POLICY if selective_supplement else POLICY, supplemental_reads=len(supplements.steps),
                          budget_blocked_supplements=blocked,
                          budget_blocked_native_attempts=tools.budget_blocked-blocked)
            if tools.calls != len(ledger.entries) or len(boundary.limits) != tools.budget_blocked-blocked:
                raise RuntimeError("Supplemental accounting mismatch")
            (output/"supplement.json").write_text(
                json.dumps(supplements.events, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        if decision_gap:
            result["decision_gap_version"]="scoped_rationale_v1"
        if state_summary:
            result["state_summary_version"]="local_evidence_delta_v1"
        if gap_guidance:
            from cdea_gap_guidance import POLICY
            result["cdea_policy_version"]=POLICY
        if quiet_placement:
            from cdea_quiet_placement import POLICY, RETENTION_POLICY
            result["cdea_policy_version"]=RETENTION_POLICY if retain_after_symptom else POLICY
        if stateful_cdea:
            from cdea_online_state import POLICY
            result["cdea_policy_version"]=POLICY
            if node_event_lines:
                result["node_event_lines"]=True
            result["online_evidence"]=ledger.export(acquisition.records)
            result["online_evidence"]["semantic_shadow"]=semantic_audit.export()
            result["online_evidence"]["interventions"]=interventions
            result["online_evidence"]["semantic_use"]=semantic_use
        if focused_cdea:
            from cdea_focused_progress import POLICY
            result["cdea_policy_version"]=POLICY
        if cdea:
            result["comparison_progress"]=progress.question_events
        if compare_priorities:
            (output/"priority_comparison.json").write_text(
                json.dumps(ledger.priority_audit.frames, ensure_ascii=False, sort_keys=True),
                encoding="utf-8")
        if gap_lifecycle:
            history_export = ledger.gap_history.export()
            result["gap_lifecycle_version"] = history_export["version"]
            (output/"gap_history.json").write_text(
                json.dumps(history_export, ensure_ascii=False, sort_keys=True),
                encoding="utf-8")
        from independent_evidence import observation_rows
        for filename,value in (("result.json",result),("ledger.json",ledger.entries),
                               ("observations.json",observation_rows(ledger)),("reviews.json",hooks.events),
                               ("advice.json",acquisition.records if acquisition else [])):
            (output/filename).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
        return result


def verify_tracking(root, case, path, trace, entries, observations, advice, result, *, supplemental, selective):
    """Reconstruct v3 decisions in order from receipts. Never call tools or a model here."""
    from cdea_integrated import advance, gap
    from cdea_lifecycle import OnlineGapHistory
    from cdea_quiet_placement import PlacementLedger
    from cdea_supplement import MARKER, Supplements
    from shared_output_protocol import REMINDER

    def same(actual, expected, what):
        # Compare JSON types too. Python's False, 0 and 0.0 are distinct on the wire.
        if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("Tracking mismatch: " + what)

    def saved(name):
        return json.loads((path / name).read_bytes())

    system, category, _ = case.split("/")
    folder = Path(root) / "benchmark" / case
    with engine(root) as runtime:
        native = native_module(root)
        meta = json.loads((folder / "metadata.json").read_bytes())
        ns = str(meta.get("namespace") or native.DEFAULT_NAMESPACE[system])
        registry = native.build_tool_registry(native.create_k8s_tools(
            str(folder), system=native.TOOL_SYSTEM[system], fault_category=category))
        component = runtime.component
        rules = component.load_rules()
        ledger = PlacementLedger(ns, component, rules)
        ledger.gap_history = OnlineGapHistory()
        history, limits = [], []
        supplements = Supplements(selective=selective)

        def recorded(tool, args):
            # Only consume the next row after the planner independently admits the read.
            pos = len(ledger.entries)
            if pos >= len(observations):
                raise ValueError("Missing supplemental receipt")
            row = observations[pos]
            same([row["step"], row["tool"], row["arguments"]],
                 [-history[-1].step_id, tool, args], "supplement parent or action")
            return dict(observation=row["observation"] if row["observation"] or not row["error"] else None,
                        error=row["error"])

        tools = ChargedNativeTools(SimpleNamespace(execute=recorded), result["settings"]["tools"])
        acquisition = NativeCDEA(ledger, tools, registry, component, rules)
        for index, data in enumerate(trace["steps"], 1):
            step = SimpleNamespace(**data)
            same(step.step_id, index, "native order")
            prompt = step.prompt.removesuffix(REMINDER)
            original = prompt.partition(gap.MARKER)[0].partition(MARKER)[0]
            notice = advance(acquisition, supplements.steps + history, address=True)
            if supplemental and history:
                supplements.after_native(acquisition, history[-1], original, native.ContextBuilder._format_step)
                notice += supplements.render()
            if original + notice + REMINDER != step.prompt:
                raise ValueError("Changed, missing or premature evidence delivery")
            history.append(step)
            if step.action_type != "tool":
                continue
            if not tools.remaining:
                if step.error != "Shared tool budget exhausted":
                    raise ValueError("Uncharged native tool")
                limits.append(dict(status="execution_limit", resource="tools", step=index,
                                   tool=step.action_name, arguments=step.action_input))
                continue
            if step.error == "Shared tool budget exhausted":
                raise ValueError("Premature tool denial")
            tools.calls += 1
            ledger.append(step)
            ledger.gap_history.observe(ledger, registry)

        from independent_evidence import observation_rows
        same(entries, ledger.entries, "ledger")
        same(observations, observation_rows(ledger), "observations")
        same(advice, acquisition.records, "v3 advice")
        same(saved("gap_history.json"), ledger.gap_history.export(), "lifecycle")
        same(result["native_execution_limits"], limits, "native limits")
        same(result["tools"], tools.calls, "charged reads")
        if supplemental:
            same(saved("supplement.json"), supplements.events, "supplement decisions")
            same(result.get("supplemental_reads"), len(supplements.steps), "supplement count")
            same(result.get("budget_blocked_supplements"), tools.budget_blocked, "supplement limits")
