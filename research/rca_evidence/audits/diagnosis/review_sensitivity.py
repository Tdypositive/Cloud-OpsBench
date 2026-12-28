"""Offline review sensitivity. Fixed replies, no scores, no model client."""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from adapters import REPO, engine
import binding_batch as batch
from binding_probe import wrap, scope_choices
from native_cdea_acquisition import observed_identity
from question_routing import histories, restore, locate
from asrs_code_defect import CAUSES, code_conditions
from code_semantic_review import prepare_packet, compatible_effect, packet_qualification
from asrs_selective import code_response, clear
from asrs_snapshot import evaluate_snapshot_candidates
from snapshot_read_plan import snapshot_read_plan
from asrs_bounded import graded_decide
from performance_semantic_review import prepare_packet as performance_packet
import selection_dispatch as dispatch


def inspect_draft(agent, draft, counts):
    if not draft:
        counts["no_draft"] += 1
        return
    l = agent.ledger
    rows = evaluate_snapshot_candidates(l, draft, l.component, l.rules, observable=True)
    c, info = rows[0]
    plan, action = snapshot_read_plan(rows,c.identity,l,agent.registry,l.attempted,None,"cdea",
        investigate_competitors=True, include_material_rivals=True, multi_candidate=True,
        include_semantic_sources=True, material_only=True)
    gate = graded_decide(rows,proposed=c.identity,format_valid=True,next_action=action,
                         competition=plan.get("competition_gaps"),observable=True)
    counts["drafts"] += 1
    counts[gate["terminal_status"]] += 1
    domain = info["validator"]
    if domain not in {"snapshot_code_defect_context","snapshot_performance_context"}:
        counts["other_lead"] += 1
        return
    kind = "code" if domain == "snapshot_code_defect_context" else "performance"
    packet = (prepare_packet if kind == "code" else performance_packet)(l,c,info)
    counts[kind+"_"+packet["status"]] += 1
    if packet["packet"] is not None:
        counts["ready"] += 1
        counts["ready_and_clear_stall"] += bool(
            gate["terminal_status"]=="stalled" and gate["decision"]=="abstain"
            and clear(gate) and action is None and plan.get("selected") is None)


def synthetic(packet, cause, effect):
    rows = []
    cited = False
    for source in packet["sources"]:
        line = next((i for i,text in source["lines"] if text.strip()),None)
        mark = not cited and line is not None
        rows.append(dict(ref=source["ref"],status="mechanism_indicated" if mark else "no_specific_mechanism",
                         cause=cause if mark else None,line_start=line if mark else None,
                         line_end=line if mark else None,reason="Fixed audit control."))
        cited |= mark
    assert cited
    return dict(packet_id=packet["packet_id"],verdict="code_more_supported",
                selected_cause=cause,files=rows,effect_id=effect["id"],
                effect_quote=effect["text"],rationale="Fixed audit control.")


def inspect_packet(ledger,app,stats):
    before = deepcopy(ledger.state["V"])
    candidates = {}
    packets = {}
    for cause in sorted(CAUSES):
        c, info = code_conditions(ledger,dict(root_cause=cause,fault_object="app/"+app),observable=True)
        candidates[cause] = c
        packet = prepare_packet(ledger,c,info)["packet"]
        assert packet is not None
        packets[packet["packet_id"]] = packet
    assert len(packets) == 1
    p, = packets.values()
    stats["inputs"]["packets"] += 1
    stats["inputs"]["files"] += len(p["sources"])
    eligible = [e for e in p["effects"] if e.get("effect_eligible") and e["text"].strip()]
    assert eligible
    for e in eligible:
        width = sum(compatible_effect(e,cause) for cause in candidates)
        stats["width"][width] += 1
        stats["sources"][e["source"]] += 1
    # For each packet hold the selected effect, lines and rationale fixed.
    # This exercises schema and citation checks only. Never route mock outputs to Submit.
    effect = eligible[0]
    n = 0
    for cause,c in candidates.items():
        answer = synthetic(p,cause,effect)
        review = code_response(p,answer)
        stats["controls"]["tested"] += 1
        if review:
            assert review["native_acceptance_authorized"] is False
            stats["controls"]["valid"] += 1
            n += 1
            stats["controls"]["local_qualified"] += packet_qualification(p,review,c)["qualified"]
            other = next(x for k,x in candidates.items() if k!=cause)
            assert not packet_qualification(p,review,other)["qualified"]
        for name, invalid in (
                ("stale",dict(answer,packet_id="different")),
                ("empty_quote",dict(answer,effect_quote="")),
                ("partial",dict(answer,files=answer["files"][:-1]))):
            assert code_response(p,invalid) is None
            stats["rejected"][name] += 1
    stats["accepted_per_packet"][n] += 1
    assert before == ledger.state["V"]


def screen(stats):
    panel = []
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        root = Path(folder)
        restore(root, include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        rules = rt.component.load_rules()
        original = dispatch.run_ordinary_acquisition
        for path, ns, steps in histories(root,Counter(),include_path=True):
            case = locate(path)
            if not case:
                continue
            reg = build_tool_registry(create_k8s_tools(
                str(REPO/"benchmark/boutique"/case[0]/case[1]),system="boutique",fault_category=case[0]))
            drafts = [s["action_input"]["top_3_predictions"] for s in steps if s["action_type"]=="submit"]
            assert len(drafts)<=1 and (not drafts or steps[-1]["action_type"]=="submit")
            draft = drafts[0] if drafts else None
            prior = wrap(original,[])
            panel_hit = False
            owner = None
            def hook(agent,history,remaining,decision):
                nonlocal owner, panel_hit
                owner = agent
                result = prior(agent,history,remaining,decision)
                l = agent.ledger
                e = l.entries[-1]
                if (decision["mode"] == "ordinary" and e["step"]==history[-1].step_id
                        and e["args"].get("app_name") and scope_choices(l,reg,e)):
                    identity = observed_identity(e,reg,ns)
                    first = next((x["step"] for x in l.entries if identity and
                                  observed_identity(x,reg,ns)==identity),0)
                    panel_hit |= first<0
                return result
            with patch.object(dispatch,"run_ordinary_acquisition",hook):
                dispatch.replay(ns,steps,reg,rt,rules,stats,"prior")
            stats["sample"]["traces"] += 1
            if owner is not None:
                inspect_draft(owner,draft,stats["ordinary_draft"])
            else:
                stats["ordinary_draft"]["no_tool_history"] += 1
            if panel_hit:
                journal = [json.loads(s) for s in path.with_name("model.jsonl").read_text().splitlines()]
                panel.append(("boutique/"+"/".join(case),journal,draft))
    assert len(panel)==3 and stats["sample"]["traces"]==107
    assert stats["prior"]["reads"]==215
    return panel


def main():
    stats = defaultdict(Counter)
    panel = screen(stats)
    original = batch.original.complete_visible_source_identity
    for case, journal, draft in panel:
        owner = None
        def inspect(agent, **kwargs):
            nonlocal owner
            owner = agent
            n = len(agent.ledger.entries)
            original(agent,**kwargs)
            if len(agent.ledger.entries) > n:
                app = agent.ledger.entries[-1]["args"]["app_name"]
                inspect_packet(agent.ledger,app,stats)
        with patch.object(batch.original,"complete_visible_source_identity",inspect):
            batch.native(case,journal,"prior",defaultdict(Counter))
        inspect_draft(owner,draft,stats["native_draft"])
        from review_boundary_controls import controls
        controls(case,journal,draft,synthetic,stats)
    for name in ("sample","ordinary_draft","native_draft","inputs","sources","width",
                 "controls","accepted_per_packet","rejected"):
        print("REVIEW",name,json.dumps(stats[name],sort_keys=True))
    for name in sorted(stats):
        if name.startswith("route_"):
            print("REVIEW",name,json.dumps(stats[name],sort_keys=True))
    assert stats["inputs"]["packets"]==3


if __name__=="__main__":
    main()
