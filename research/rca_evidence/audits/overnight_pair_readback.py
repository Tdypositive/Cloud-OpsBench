"""Verify each completed turn and report only bounded, label-free process facts."""
from collections import Counter
import ast
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from asrs_performance import alert_rows
from incident_path_witness import directed_paths
from cdea_online_state import MARKER
from observation_helpers import resource_type
import route_paid_readback as audit
from route_paid_readback import read, safe, typ

FROZEN = "35bf3d47762bddee1235569d31d9eab0b8c4eebd"
PLAN = "80e925d7da7b35e57760556f9b691c3fb10a43e27f2a3d9275b3b932e98ca5cb"
SEALED = "ed9c8c3cb7c77b517227aad5e304ed697c9d3671d0fd565ffea3f9bdd86251a6"
CASES = {"boutique/service/53", "boutique/performance/24"}


def emit(key, **fields):
    print(key + " " + json.dumps(fields, separators=(",",":")), flush=True)


def identity(tool, args):
    """Same named target != same query. Distinguish namespace, type and dimension."""
    if not isinstance(args,dict):
        return None, None
    normalized = dict(args)
    if "resource_type" in args:
        normalized["resource_type"] = typ(dict(args, resource_type=resource_type(args)))
    if tool == "DescribeResource" and normalized.get("resource_type") == "nodes":
        normalized.pop("namespace",None)
    candidate = tuple((k,normalized[k]) for k in (
        "namespace","resource_type","name","service_name","node_name","pod_name","app_name"
    ) if normalized.get(k))
    return ((tool,json.dumps(normalized,sort_keys=True)),
            (tool,json.dumps(candidate)) if candidate else None)


def temporal(raw, windows):
    """Count explicit timestamp shapes. Never assume an alert timezone."""
    parsed = []
    items = [raw]
    if raw.lstrip().startswith("[") and len(raw.encode())<=512_000:
        try:
            decoded = ast.literal_eval(raw)
            if isinstance(decoded,list) and len(decoded)<=1000 and all(isinstance(s,str) for s in decoded):
                items = decoded
        except (ValueError, SyntaxError, TypeError, RecursionError):
            pass
    headers=Counter()
    for line in (line for item in items for line in item.splitlines()):
        if line.startswith("From "):
            headers["previous" if "previous" in line.lower() else "proxy" if "proxy" in line.lower() else "unclassified"]+=1
            continue
        m = re.match(r"^\s*\[?(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?)",line)
        if m:
            try:
                parsed.append(datetime.fromisoformat(m[1]))
            except ValueError:
                pass
    return dict(items=len(items), source_headers=dict(headers),explicit_timestamps=len(parsed), with_zone=sum(t.tzinfo is not None for t in parsed),
                alert_windows=len(windows), relation="unknown_alert_timezone_or_missing_anchor")


def inspect(root, case, arm, ids):
    folder = root/case/arm
    result = read(folder/"result.json")
    steps = read(folder/"trace.json")["steps"]
    journal = [json.loads(s) for s in (folder/"model.jsonl").read_text().splitlines() if s.strip()]
    assert len(journal) == len(steps) == result["model_calls"]
    # The original Agent has no research review log. The augmented
    # arm must have a present, empty review log, not a missing one.
    assert result["asrs"] is False
    if arm!="native_baseline" or (folder/"reviews.json").exists():
        assert not read(folder/"reviews.json")
    online = result.get("online_evidence") or {}
    frames = online.get("frames",[])
    entries = read(folder/"ledger.json") if arm=="native_cdea" else []
    if arm=="native_cdea":
        assert len(frames)==len(journal)
        for e,o in zip(entries,read(folder/"observations.json"),strict=True):
            assert (e["step"],e["tool"],e["args"]) == (o["step"],o["tool"],o["arguments"])
            assert sha256((o["observation"] or "").encode()).hexdigest()==e["observation_sha256"]
    refs = {e["step"]:e for e in entries}
    actual = {a["ref"]:a for a in online.get("state",{}).get("A",[])}
    auto_advice = {d["read"]["receipt"]["step"]:d for d in read(folder/"advice.json")
                   if (d.get("read") or {}).get("receipt")} if frames else {}
    for ref,advice in auto_advice.items():
        assert refs[ref]==advice["read"]["receipt"]
    effects = {a["ref"]:a["effect"]["attributed"] for a in online.get("state",{}).get("A",[])}
    cited = {r for f in online.get("semantic_use",[]) for r in f["cited_cdea_refs"]}
    exact, targets, windows = set(), set(), set()
    count = Counter()
    exposed = []
    paused = []
    slow, topology = {}, {}
    seen_auto = set()
    shown_sets=[]
    location_rows=[]
    submitted=[p.get("root_cause","")+"@"+p.get("fault_object","") for p in result.get("predictions",[])[:3]]

    def receipt(tool, args, origin, ref, error):
        sig, key = identity(tool,args)
        repeated, revisit = sig in exact, key in targets
        if sig is not None:
            exact.add(sig)
        item = dict(origin=origin,tool=safe(tool),kind=typ(args),error=bool(error),
                    ref=ref,repeated_query=repeated,same_tool_target=revisit)
        if key:
            targets.add(key)
            item["target_alias"] = ids.setdefault(key,len(ids)+1)
        count[origin] += 1
        count["repeated_queries"] += int(repeated)
        count["same_tool_target"] += int(revisit)
        if ref in effects:
            changes = sorted(set(x["condition"] for x in effects[ref]))
            item["receipt_bound_changes"] = changes
            count["ml_receipts"] += bool({"M","L"}.intersection(changes))
        if ref in auto_advice:
            a=auto_advice[ref]
            item["trigger"]=safe(a.get("trigger"))
            item["basis_role"]=safe((a.get("selected_basis") or {}).get("role"))
            item["targets_tested"]=sorted({v for v in (a.get("selected_basis") or {}).get("declared_tests",[]) if v in ("B","M","L","X")})
        if ref in refs:
            item["effect"]=safe(actual[ref]["effect"]["outcome"]) if ref in actual else None
            item["observed"] = refs[ref]["status"]=="observed" and not refs[ref]["error"]
            item["structured_citation"] = ref in cited
        return item

    for turn,(step,call) in enumerate(zip(steps,journal,strict=True),1):
        assert call["prompt"]==step["prompt"] and call["status"]=="received"
        assert sha256(call["prompt"].encode()).hexdigest()==call["prompt_sha256"]
        usage=call["usage"]
        assert usage["total_tokens"]==usage["prompt_tokens"]+usage["completion_tokens"]
        kind, tool, args = step["action_type"],step["action_name"],step.get("action_input") or {}
        tokens=usage["total_tokens"]
        reasoning=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        if type(reasoning) is int:
            count["reported_reasoning_tokens"]+=reasoning
            count["reasoning_coverage"]+=1
        count["input"] += usage["prompt_tokens"]
        count["output"] += usage["completion_tokens"]
        count["prompt_bytes"]+=len(call["prompt"].encode())
        count["all_tokens"] += tokens
        count["tail_after_7"] += tokens if turn>7 else 0
        count["submit_tokens"] += tokens if kind=="submit" else 0
        detail=dict(case=case,arm=arm,turn=turn,input=usage["prompt_tokens"],tokens=tokens,reasoning=reasoning,
                    action=safe(kind),tool=safe(tool))
        if frames:
            frame=frames[turn-1]
            projection=frame["projection"]
            assert projection in call["prompt"]
            count["state_projection_bytes"]+=len(projection.encode())
            delim="\n\n## Recorded CDEA automatic observations\n"
            if call["prompt"].count(delim)==1:
                data=call["prompt"].split(delim)[1]
                _,end=json.JSONDecoder().raw_decode(data)
                count["automatic_payload_bytes"]+=len(data[:end].encode())
            detail.update(mode=safe(frame["mode"]),options=frame["options"])
            if frame["mode"]=="pause_unchanged":
                paused.append(turn)
                count["all_stall_tokens"] += tokens
                if kind!="submit":
                    count["pre_submit_stalls"] += 1
                    count["pre_submit_stall_tokens"] += tokens
            shown=[]
            for e in entries[:frame["prefix"]]:
                if e["step"]<0 and e["step"] not in seen_auto:
                    shown.append(receipt(e["tool"],e["args"],"automatic",e["step"],e.get("error")))
                    seen_auto.add(e["step"])
            if shown:
                detail["auto_before_request"]=shown
            if projection.startswith(MARKER):
                block=json.JSONDecoder().raw_decode(projection[len(MARKER):])[0]
                if "typed_candidate_sets" in block:
                    names={member["candidate"] for group in block["typed_candidate_sets"]["sets"]
                           for member in group["members"]}
                    shown_sets.append(dict(turn=turn,members=len(names),
                                           submitted_ranks=[i for i,h in enumerate(submitted,1) if h in names]))
                marker="\n\n## CDEA unresolved diagnostic questions\n"
                if call["prompt"].count(marker)==1:
                    data=call["prompt"].split(marker,1)[1]
                    if data.startswith("["):
                        questions=json.JSONDecoder().raw_decode(data)[0]
                        nodes=[r for q in questions for r in q.get("location_comparison",{}).get("rows",[])]
                        if nodes:
                            presented={h+"@"+r["location"] for r in nodes for h in r["independent_candidate_verdicts"]}
                            location_rows.append(dict(turn=turn,pairs=len(presented),
                                submitted_ranks=[i for i,h in enumerate(submitted,1) if h in presented],
                                path_receipts=sum(bool(r["incident_path_refs"]) for r in nodes)))
                signals=[name for name in ("selector_template_contrast","verified_local_route_comparison",
                        "candidate_reconsideration","scope_reconsideration","synthesis_handoff",
                        "receipt_bound_diagnostic_changes") if name in block]
                for row in block.get("synthesis_handoff",{}).get("comparisons",[]):
                    context=row.get("same_window_signals")
                    if context:
                        signals.append("same_window_signals")
                        detail["quantiles"]=[safe(x["quantile"]) for x in context["service_latency_not_network_rtt"]]
                        detail["node_comparisons"]=len(context["node_retransmission_not_loss_rate"])
                        detail["scope_disclaimer"]="Neither is an executed path" in context["compare"]
                        detail["verified_window"]=context["window"] in windows
                        detail["context_observability_only"]=bool(row.get("capability_boundary"))
                if signals:
                    detail["exposure"]=signals
                    exposed.append([turn,signals])
        if kind=="tool":
            ref=step.get("step_id",turn)
            native=receipt(tool,args,"native_tool",ref,step.get("error"))
            if frames:
                match=refs.get(ref)
                native["ledger_match"]=bool(match and identity(match["tool"],match["args"])[0]==identity(tool,args)[0])
            detail["native"]=native
            native["returned_nonempty"]=bool(step.get("observation")) and not step.get("error")
            raw=step.get("observation") or ""
            if tool=="GetAlerts" and isinstance(raw,str):
                parsed=alert_rows(raw) or []
                windows.update(row["window"] for row in parsed)
                for row in parsed:
                    if row["target"].startswith("app/") and "service_latency" in row["categories"]:
                        slow.setdefault(row["window"],set()).add(row["target"][4:])
                detail["alert_windows"]=len(windows)
            elif tool=="GetServiceDependencies" and isinstance(raw,str) and isinstance(args,dict) and args.get("service_name"):
                target=args["service_name"]
                paths=directed_paths(raw,target)
                topology.setdefault(target,{})[sha256(raw.encode()).hexdigest()]={p[-1] for p in paths}
                detail["static_paths_observed"]=len(paths)
                detail["slow_service_root"]=any(target in apps for apps in slow.values())
            elif tool in ("GetRecentLogs","GetErrorLogs") and isinstance(raw,str):
                detail["log_time"]=temporal(raw,windows)
        elif kind=="internal" and tool=="ReuseObservation":
            count["internal_receipt_reuses"]+=1
        emit("NIGHT_TURN",**detail)
    assert seen_auto == {s for s in refs if s<0}
    static=[]
    for apps in slow.values():
        covered=[name for name in sorted(apps) if len(topology.get(name,{}))==1]
        if len(apps)<2:
            continue
        common=(set.intersection(*(next(iter(topology[name].values())) for name in covered))
                if len(covered)==len(apps) else None)
        static.append(dict(slow_services=len(apps),unambiguous_dependency_roots=len(covered),
                           common_displayed_descendants=len(common) if common is not None else None))
    roles={}
    for q in online.get("state",{}).get("comparisons",[]):
        for app in q.get("latency_scopes",[]):
            roles.setdefault(app,set()).add("aggregate_service_latency")
        for node,origins in q.get("node_comparison",{}).get("origins",{}).items():
            roles.setdefault(node,set()).update(o.partition(":")[0] for o in origins
                                               if o=="tcp_retransmission" or o.startswith("placement_of:"))
    top_roles=[sorted(roles.get(p.get("fault_object"),())) for p in result.get("predictions",[])[:3]]
    emit("NIGHT_ARM",case=case,arm=arm,calls=len(journal),native_status=safe(result["status"]),
         typed_set_exposures=shown_sets,location_exposures=location_rows,
         aggregate_roles_of_top_objects=top_roles if online else None,
         displayed_static_only_not_executed_paths=static,
         structured_citation_frames=len(online.get("semantic_use",[])),
         pauses=paused,exposed=exposed,summary=dict(count),structured_citation_refs=sorted(cited),
         adoption="not_inferred_from_exposure_or_final_rank",
         top_types=[safe(p.get("root_cause")) for p in result.get("predictions",[])[:3]])
    return count



def verify_live_format_recovery(root, directory, plan):
    """Replay authenticated replies locally; no provider or scoring."""
    from contextlib import redirect_stdout
    from types import SimpleNamespace
    from native_main_experiment import ROOT
    from native_treatment import execute

    case = "boutique/performance/24"
    original = root / case / "native_cdea"
    prior = read(original / "result.json")
    steps = read(original / "trace.json")["steps"]
    received = [json.loads(x) for x in (original / "model.jsonl").read_text().splitlines() if x.strip()]
    assert len(received) == len(steps) == prior["model_calls"] == 19
    assert all(item["status"] == "received" and item["prompt"] == step["prompt"]
               and sha256(item["prompt"].encode()).hexdigest() == item["prompt_sha256"]
               for item, step in zip(received, steps, strict=True))
    before = steps[7]
    assert before["action_type"] == "invalid"
    assert not (before.get("error") or "").startswith("ModelRunner error:")
    assert received[7]["text"].strip()
    assert '"synthesis_handoff":' in received[7]["prompt"]
    assert plan["stateful_cdea"] is True
    prompts = []
    captures = {}
    def fixed_reply(**kwargs):
        row = received[len(prompts)]
        assert kwargs["model"] == plan["model"] and kwargs["temperature"] == plan["temperature"]
        assert kwargs["max_tokens"] == plan["settings"]["diagnostic_tokens"]
        prompts.append(kwargs["messages"][0]["content"])
        if len(prompts) == 9:
            from copy import deepcopy
            captures[9] = deepcopy(kwargs)
        return SimpleNamespace(id=row["response_id"], model=row["model"],
            choices=[SimpleNamespace(finish_reason=row["finish_reason"],
                                     message=SimpleNamespace(content=row["text"]))],
            usage=SimpleNamespace(model_dump=lambda **_: row["usage"]))

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fixed_reply)))
    out = directory / "single-format-recovery"
    with (directory / "format-replay.private").open("w") as private, redirect_stdout(private):
        new = execute(ROOT,case,out,cdea=True,asrs=False,settings=plan["settings"],model=plan["model"],
            temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
            shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
    def actions(trace):
        return [(s["action_type"],s["action_name"],s["action_input"],s["error"]) for s in trace]
    assert actions(read(out / "trace.json")["steps"]) == actions(steps)
    assert new["status"] == prior["status"] and new["predictions"] == prior["predictions"]
    assert new["tools"] == prior["tools"] and len(prompts) == new["model_calls"] == 19
    assert read(out / "ledger.json") == read(original / "ledger.json") and not read(out / "reviews.json")
    frames = new["online_evidence"]["frames"]
    turns = [i for i, f in enumerate(frames, 1) if f.get("synthesis_format_recovery")]
    emit("FORMAT_REPLAY_POSITION", opening=[i for i,f in enumerate(frames,1) if f.get("synthesis_handoff")],
         recoveries=turns, fixed_replies=len(prompts))
    assert turns == [9] and frames[7]["synthesis_handoff"] and not frames[8]["synthesis_handoff"]
    body = frames[8]["projection"]
    assert body in prompts[8]
    fallback = json.JSONDecoder().raw_decode(body[len(MARKER):])[0]["synthesis_format_recovery"]["unresolved"]
    assert fallback and all(set(row) == {"scope","basis_refs","gaps","ids"} for row in fallback)
    ids = {i for row in fallback for i in row["ids"]}
    opening = frames[7]["projection"]
    assert opening in prompts[7]
    sent = json.JSONDecoder().raw_decode(opening[len(MARKER):])[0]["synthesis_handoff"]["comparisons"]
    sent_ids = {i for row in sent for i in row["ids"]}
    assert ids and ids <= sent_ids
    # Isolate the recovery instruction, rather than comparing two versions
    # with unrelated changes in receipt display or prompt structure.
    from copy import deepcopy
    assert prompts[8].count(body) == 1 and body.startswith(MARKER)
    raw_body = body[len(MARKER):]
    exact_summary, end = json.JSONDecoder().raw_decode(raw_body)
    assert json.dumps(exact_summary, separators=(",", ":")) == raw_body[:end]
    without = dict(exact_summary)
    assert without.pop("synthesis_format_recovery")["unresolved"] == fallback
    assert exact_summary == dict(without, synthesis_format_recovery=exact_summary["synthesis_format_recovery"])
    reduced = MARKER + json.dumps(without, separators=(",", ":")) + raw_body[end:]
    assert reduced != body
    assert json.JSONDecoder().raw_decode(reduced[len(MARKER):])[0] == without
    treatment = captures[9]
    assert treatment["messages"][0]["content"] == prompts[8]
    control = deepcopy(treatment)
    control["messages"][0]["content"] = prompts[8].replace(body, reduced, 1)
    restored = deepcopy(control)
    restored["messages"][0]["content"] = restored["messages"][0]["content"].replace(reduced, body, 1)
    assert restored == treatment and control != treatment
    def payload_digest(payload):
        return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    frozen = dict(version="native_recovery_request_pair_v1", case=case, request_step=9,
        input_archive_sha256=SEALED, source_plan=PLAN,
        common_prefix_sha256=payload_digest(received[:8]),
        variants={"without_recovery":payload_digest(control),"with_recovery":payload_digest(treatment)},
        prompt_bytes={"without_recovery":len(control["messages"][0]["content"].encode()),
                      "with_recovery":len(treatment["messages"][0]["content"].encode())},
        model=treatment["model"],temperature=treatment["temperature"],
        max_completion_tokens=treatment["max_tokens"],provider_requests=0,
        execute_returned_actions=False,automatic_retries=0,
        exact_difference="synthesis_format_recovery only",
        endpoints_and_billing_not_validated=True)
    emit("FORMAT_DECISION_PAIR_FROZEN", **frozen, pair_id=payload_digest(frozen))
    emit("FORMAT_REPLAY_VERIFIED", case=case, invalid_native_response_turn=8, recovery_turns=turns,
         fixed_replies=19, added_requests=0, provider_requests=0, label_reads=0,
         same_actions=True, same_receipts=True, same_fixed_reply_predictions=True)
    return frozen, {"without_recovery": control, "with_recovery": treatment}


def main():
    audit.SEALED_SHA=SEALED
    with TemporaryDirectory() as directory:
        root=audit.unpack(Path(sys.argv[1]),Path(directory),os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(root/"plan.json")
        assert plan["plan_id"]==PLAN and plan["code_revision"]==FROZEN
        assert plan["arms"]==list(audit.ARMS) and set(r["case"] for r in plan["assignments"])==CASES
        total=Counter()
        for case in sorted(CASES):
            ids={}
            for arm in audit.ARMS:
                total.update(inspect(root,case,arm,ids))
        verify_live_format_recovery(root,Path(directory),plan)
        emit("NIGHT_PROOF",revision=FROZEN,plan=PLAN,manifest_hashes=len(read(root/"archive-manifest.json")["sha256"]),
             provider_calls=0,label_reads=0,all_turns_verified=True,total_tokens=total["all_tokens"])


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("Readback failed: "+type(exc).__name__+" "+str(where))
