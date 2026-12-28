"""Post-census sensitivity check. Same frozen prefix, different node, no labels."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from adapters import REPO, engine
from blind_contrast import rebuild
from blind_design import line_view
from blind_event_coverage import (USABLE, event_body, require, scan, visible_nodes)
from blind_event_evidence import Evidence
from blind_node_review import INSTRUCTION, dump, digest
from cdea_node_probe import opportunity
from cdea_online_state import OnlineLedger


def binding(focus, state, answer, checked):
    """Annotate a local claim. No change to individual evidence scores."""
    if not checked or checked["event"] != "ordered" or state not in (
            "toward_enabled", "toward_disabled"):
        return "unknown"
    if not focus or answer["event"]["state"] != state:
        return "unknown"
    return "same_node" if answer["event"]["node"] == focus else "other_node"


def recover(before, rt, rules, registry):
    rows = before["observations"]
    namespaces = {r["arguments"].get("namespace") for r in rows if r["arguments"].get("namespace")}
    require(len(namespaces) == 1, "Unbound namespace")
    ledger = OnlineLedger(next(iter(namespaces)), rt.component, rules)
    for r in rows:
        raw = "".join(s["text"] for s in r["spans"])
        ledger.append(SimpleNamespace(step_id=r["step"], action_name=r["tool"],
                                      action_input=r["arguments"], observation=raw, error=None))
    offer = opportunity(ledger, registry)
    reason, nodes = visible_nodes(ledger)
    require(reason == "available" and offer and offer["node"] in nodes, "Unbound focus")
    return offer["node"], nodes


def audit(samples, rt):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    rules = rt.component.load_rules()
    project = lambda b: rebuild(b, rt.component, rules)
    counts, cases, views = Counter(), defaultdict(set), []
    for s in samples:
        case = tuple(s["case"])
        registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                        system="boutique", fault_category=case[0]))
        before = json.loads(s["prompts"][-2][len(INSTRUCTION):])
        focus, nodes = recover(before, rt, rules, registry)
        source = json.loads(line_view(s["prompts"][-1])[len(INSTRUCTION):])
        require(source["observations"][-1]["arguments"]["name"] == focus, "Focus mismatch")
        original = Evidence(source, project)
        require(original.joint, "Missing original cover")
        cache, _ = scan(registry)
        require(set(nodes) <= cache.keys(), "Unobserved node")
        observed = set()

        def add(k):
            counts[k] += 1
            cases[k].add(case)

        for node in nodes:
            state, raw = cache[node]
            where = "target" if node == focus else "other"
            add(where + "_" + state)
            if state not in USABLE:
                continue
            body, uid = event_body(before, node, raw, state)
            require(dict(body, observations=body["observations"][:-1]) == before, "Pre-read drift")
            if node == focus:
                require(source == body, "Original view not recovered")
            proof = Evidence(body, project)
            require(proof.joint == original.joint, "Joint support changed")
            views.append(uid)
            claim = max(proof.events, key=lambda x: len(x["lines"]), default=None)
            answer = dict(choice=None, joint=original.joint[0], event=claim)
            checked = proof.score(dump(answer))
            require(checked["joint"] == "supported" and checked["trigger"] == "unknown", "Overclaim")
            scope = binding(focus, state, answer, checked)
            add("binding_" + scope)
            if scope == "other_node":
                observed.add(state)
                # A true statement about B is not an observation about A.
                forged = dict(answer, event=dict(claim, node=focus))
                require(proof.score(dump(forged))["event"] == "unsupported", "False attribution")
                add("relabel_rejected")
        if "toward_enabled" in observed:
            add("prefix_other_enabled_given_" + s["status"])
        add("prefixes")
    return dict(by_item={k: [v, len(cases[k])] for k, v in counts.items()},
                plan=dict(usable=len(views), unique=len(set(views)), sha256=digest(dump(views)),
                          model_calls=0, labels_read=0))


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as folder:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(folder))
        samples = json.loads((Path(folder)/"views.json").read_bytes())
        verified(samples)
    with engine(REPO) as rt, redirect_stdout(StringIO()):
        result = audit(samples, rt)
    print("AUDIT63 scope", dump(result))


if __name__ == "__main__":
    main()
