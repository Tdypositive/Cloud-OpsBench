"""Stage 131: offline-only fixed-input design; no model client, dispatch or ledger writes."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from copy import deepcopy
from hashlib import sha256
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import coverage129 as q
import use127 as u
import offers124 as prev
from runtime.core import OutputParser, ToolExecutor
from evaluation import agent_trajectory, evaluate_trajectory, load_process_annotation

sys.path.insert(0, str(u.STUDY/"accounting"))
from branch_ledger import digest, RESERVE, DOCS, DOCS_OPENING, CAP as LIMITS, paths, fold
from overnight_budget import MODEL, billed_tokens
from branch_budget import can_reserve

require = u.require
RESULTS = u.STUDY/"experiments/results"
CAP = 2_000_000
N = 10
COUNT = N * 4
FROZEN = "6d53b1ef3075cbed5457c27951c0a40d95d5485f5635ba4a4a71c8d1a60cb301"


def sha(s):
    return sha256(s.encode()).hexdigest()


def bank(tmp):
    prev.restore_helpers(tmp)
    u.restore(tmp, include=lambda p: p.name in {"trace.json", "model.jsonl", "result.json",
                                                "summary.json", "advice.json", "routing.json"})
    with (u.STUDY/"exposure_inventory.csv").open(encoding="utf8") as f:
        allowed = {r["id"] for r in csv.DictReader(f) if r["system"] == "boutique" and r["role"] == "development"}
    targets = {r["trace"]: r["visits"][0]["step"] for r in u.read(RESULTS/"COVERAGE129.json")["projected"]["coverage"]}
    previous = {x["a"]: r["trace"] for r in u.read(RESULTS/"GAP_PAIRS101.json")["rows"]
                if r["trace"] in (125, 137) for x in r["notes"] if x["goal"] == "coverage"}
    require(len(previous) == 2, "101.4 input inventory")
    builders = u.context()
    with u.patch.object(u.cloudops, "KubernetesTools"):
        registry = u.cloudops.build_tool_registry(u.cloudops.create_k8s_tools(str(u.AGENT), system="boutique"))
    pool = []
    for p in sorted(tmp.rglob("trace.json")):
        key = sha256(p.read_bytes()).hexdigest()[:9]
        if key not in targets:
            continue
        n, v, case = targets[key], u.read(p), u.case(p)
        require(sha(case)[:20] in allowed and v["system_name"] == "boutique", "not development")
        seq = v["steps"]
        journal = u.logs(p.with_name("model.jsonl"))
        links = u.align(seq, journal)
        require(links and all(journal[i]["model"] == MODEL for i in links), "model log")
        rendered = list(u.reconstruct(p, v, builders))
        require(all(rendered), "archived prompt mismatch")
        ac = NS(ledger=u.audit.PlacementLedger("boutique"), registry=registry, records=[])
        ac.ledger.gap_history = prev.OnlineGapHistory()
        state = NS(history=[], active_symptom_id=None, current_step=0, question=v["question"], max_steps=v["max_steps"])
        events = []
        for j, s in enumerate(seq[:n-1]):
            require(s["action_type"] == "tool" and not s["error"], "prefix")
            notice = u.audit.advance(ac, state.history, address=True)
            base = builders[0].build(state)
            require(rendered[j][1].startswith(base), "prefix context")
            x = NS(**s, prompt=q.protocol.add_reminder(base + notice, True))
            prev.observe(ac, x)
            state.history.append(x)
            state.current_step += 1
            events.append(q.event(x, ac.ledger.entries[-1]["status"]))
        base = builders[0].build(state)
        require(rendered[n-1][1].startswith(base), "current context")
        notice = u.audit.advance(ac, state.history, address=True)
        packet = ac.records[-1]["packet"]
        require(q.target(packet) and notice == q.render(packet), "not coverage")
        a = q.protocol.add_reminder(base + notice, True)
        b = q.compose(a, packet, events)
        require(b == base + notice + q.DELTA + q.END and q.compose(a, packet, events, False) == a,
                "extra change")
        require(a.count(q.MARKER) == 1 and q.NOTE not in a and b.count(q.NOTE) == 1, "duplicate")
        pool.append(dict(trace=key, case=case, request=n, a=a, b=b, previous=previous.get(sha(a)),
                         packet=packet, prefix=seq[:n-1], archived=seq[n-1]))
    require(len(pool) == len(targets) == 29 and len({r["case"] for r in pool}) == 22, "129 sample")
    return pool


def select(pool):
    # Fixed length prefixes. Family quotas for offline sampling only, never prompt inputs.
    picked, seen = [], set()
    for family in ("admission", "service"):
        rank = sorted((r for r in pool if r["request"] == 3 and r["case"].split("/")[1] == family),
                      key=lambda r: sha("coverage131/v1/" + sha(r["a"])))
        for r in rank:
            if r["case"] in seen:
                continue
            picked.append(r)
            seen.add(r["case"])
            if sum(x["case"].split("/")[1] == family for x in picked) == N//2:
                break
    require(len(picked) == len(seen) == N, "missing case")
    return sorted(picked, key=lambda r: sha("order131/v1/" + sha(r["a"])))


def schedule(panel):
    requests, slots = [], []
    for rep in (1, 2):
        for j, row in enumerate(panel):
            for arm in ("ab" if (rep+j)%2 else "ba"):
                prompt = row[arm]
                idx = len(requests)
                payload = dict(model=MODEL, messages=[dict(role="user", content=prompt)], temperature=0,
                               max_tokens=4096, extra_headers={"X-Client-Request-Id":
                               sha(f"coverage131/v1/{idx}/{sha(prompt)}")[:32]})
                requests.append(payload)
                slots.append(dict(index=idx, rep=rep, panel=j, arm=arm, prompt=sha(prompt), payload=digest(payload)))
    require(len(slots) == len(set(map(digest, requests))) == COUNT, "duplicate slot")
    for j, r in enumerate(panel):
        group = [s for s in slots if s["panel"] == j]
        require("".join(s["arm"] for s in group) in ("abba", "baab"), "crossover")
        for s in group:
            require(s["prompt"] == sha(r[s["arm"]]), "wrong prompt")
            require(requests[s["index"]]["messages"][0]["content"].replace(q.DELTA, "") == r["a"], "diff")
    return slots, requests


def auto(case, steps):
    # Only called after panel and actions are locked; exclude manual milestones.
    folder = u.ROOT/"process-label"/case
    ann = load_process_annotation(folder.parent, folder.name)
    scored = evaluate_trajectory(ann, agent_trajectory(dict(steps=steps)))
    return set(scored.established_ids) - set(scored.manual_review_milestones)


def registry(case):
    tools = u.cloudops.create_k8s_tools(str(u.ROOT/"benchmark"/case), system="boutique",
                                        fault_category=case.split("/")[1])
    return u.cloudops.build_tool_registry(tools)


def execute(reg, tool, args):
    with redirect_stdout(StringIO()):
        response = ToolExecutor(reg).execute(tool, deepcopy(args))
    require(response["success"] and not response["error"], "tool failed")
    return response["observation"]


def replay_prefix(r):
    reg = registry(r["case"])
    require(u.cloudops.render_tools_description(reg) in r["a"], "tool schema")
    for s in r["prefix"]:
        require(execute(reg, s["action_name"], s["action_input"]) == s["observation"], "prefix drift")
    return reg


def probe(r, reg, output):
    parsed = OutputParser().parse(output)
    require(parsed["type"] == "tool", "fixture parse")
    name, args = parsed["action_name"], parsed["action_input"]
    require(name in reg and prev.canonical(name, args, reg, "boutique"), "fixture arguments")
    raw = execute(reg, name, args)
    obs = dict(step_id=r["request"], action_type="tool", action_name=name, action_input=args,
               observation=raw, error=None)
    ledger = u.audit.PlacementLedger("boutique")
    ledger.gap_history = prev.OnlineGapHistory()
    ac = NS(ledger=ledger, registry=reg)
    for s in r["prefix"]:
        prev.observe(ac, NS(**s))
    before = digest(ledger.gap_history.frames)
    prev.observe(ac, NS(**obs))
    check = r["packet"]["check"]
    match = prev.canonical(name, args, reg, "boutique") == prev.canonical(
        check["tool"], check["arguments"], reg, "boutique")
    return obs, dict(reply=sha(output), tool=name, arguments=digest(args), observation=sha(raw),
                     status=ledger.entries[-1]["status"], matches=match, before=before,
                     after=digest(ledger.gap_history.frames))


def mock(tool, args):
    return "Thought: Offline fixture.\nAction: " + tool + "\nAction Input: " + json.dumps(args)


def build(tmp):
    pool = bank(tmp)
    panel = select(pool)
    slots, requests = schedule(panel)
    study = digest(dict(schema=1, domain="fixed", payload_sha256=list(map(digest, requests))))
    require(study == FROZEN, "unexpected payload drift")
    return pool, panel, slots, requests, study


def fixtures(panel):
    # An archived log query is used as an offline instrument, not sent as advice.
    seen = {json.dumps(r["archived"]["action_input"], sort_keys=True) for r in panel
            if r["archived"]["action_name"] == "GetErrorLogs"}
    require(len(seen) == 1, "ambiguous log fixture")
    frozen = []
    for j, r in enumerate(panel):
        reg = replay_prefix(r)
        current, check = r["archived"], r["packet"]["check"]
        receipts = {}
        for mode, raw in (("historical", current["raw_model_output"]),
                          ("proposed", mock(check["tool"], check["arguments"])),
                          ("services", mock("GetResources", dict(resource_type="services", namespace="boutique"))),
                          ("logs", mock("GetErrorLogs", json.loads(next(iter(seen)))))):
            obs, state = probe(r, reg, raw)
            if mode == "historical":
                require(all(obs[k] == current[k] for k in obs), "historical fixture drift: " + r["trace"])
            receipts[mode] = obs, state
        frozen.append(receipts)
    return frozen


def validate(slots, payloads):
    return (len(payloads) == len(slots) == COUNT
            and all(digest(p) == s["payload"] and s["index"] == i and
                    sha(p["messages"][0]["content"]) == s["prompt"]
                    for i, (s, p) in enumerate(zip(slots, payloads)))
            and digest(dict(schema=1, domain="fixed", payload_sha256=list(map(digest, payloads)))) == FROZEN)


def check_replies(slots, frozen):
    # Four deterministic fixture choices per case, never interpret them as A/B outcomes.
    simulated, charges = [], 0
    history = u.read(RESULTS/"GAP_PANEL_RESULTS.json")["rows"]
    require(len(history) == COUNT, "budget fixture size")
    for s, old in zip(slots, history, strict=True):
        j = s["panel"]
        mode = ("historical", "proposed", "services", "logs")[2*(s["rep"]-1) + (s["index"] % 2)]
        record, state = frozen[j][mode]
        usage = dict(prompt_tokens=old["prompt"], completion_tokens=old["output"], total_tokens=old["tokens"],
                     completion_tokens_details=dict(reasoning_tokens=old["reasoning"]))
        cost = billed_tokens(usage)
        require(cost == old["charged"] and charges + RESERVE <= CAP, "fixture budget")
        charges += cost
        simulated.append(digest(dict(slot=s["index"], payload=s["payload"], input=s["prompt"], usage=usage,
                                     state=state, observation=sha(record["observation"]))))
    require(len(set(simulated)) == COUNT and billed_tokens({}) is None, "fixture receipt linkage")
    return dict(simulated_receipts=len(simulated), linkage=digest(simulated), historical_charge=charges,
                historical_peak=charges-history[-1]["charged"]+RESERVE)


def budget():
    folder = u.ROOT/paths(DOCS)
    doc = u.read(folder/"journal.json")
    totals = fold(doc, u.read(folder/"opening.json"), DOCS, DOCS_OPENING)
    prior = totals["conservative_cap_occupancy"]

    def ok(spent, occupied=prior):
        return can_reserve(spent=spent, reserve=RESERVE, batch_limit=CAP,
                           prior=occupied, cumulative=LIMITS[DOCS])
    require(ok(CAP-RESERVE) and not ok(CAP-RESERVE+1) and not ok(0, LIMITS[DOCS]-RESERVE+1),
            "reservation boundary")
    return dict(journal=digest(doc), events=len(doc["events"]), cumulative=LIMITS[DOCS],
                occupied=prior, outstanding=totals["open_new"], remaining=LIMITS[DOCS]-prior)


def report(tmp):
    pool, panel, slots, requests, study = build(tmp)
    # In-memory envelope shape only. Never save plaintext messages, headers or raw observations.
    wire = json.dumps(dict(schema="new-v2-fixed-input", owner=DOCS, payloads=requests))
    decoded = json.loads(wire)["payloads"]
    require(validate(slots, decoded), "container round trip")
    decoded[0]["messages"][0]["content"] += " "
    require(not validate(slots, decoded) and not validate(slots, requests[:-1])
            and not validate(slots, requests[::-1]), "tamper checks")
    frozen = fixtures(panel)
    simulation = check_replies(slots, frozen)
    items = []
    for j, (r, probes) in enumerate(zip(panel, frozen, strict=True)):
        initial = auto(r["case"], r["prefix"])
        obs = {}
        for mode, (receipt, state) in probes.items():
            gain = sorted(auto(r["case"], r["prefix"]+[receipt]) - initial)
            obs[mode] = dict(**state, added=gain)
        require(obs["proposed"]["matches"], "recommendation identity")
        items.append(dict(index=j, case=r["case"], trace=r["trace"], request=r["request"],
                          a=sha(r["a"]), b=sha(r["b"]), chars=len(r["a"]), delta=len(r["b"])-len(r["a"]),
                          refs=r["packet"]["refs"], prefix=digest([s["observation"] for s in r["prefix"]]),
                          same_input_101=r["previous"], fixtures=obs))
    require(any(r["fixtures"]["historical"]["matches"] for r in items), "lost direct control")
    counts = {family: {m: sum(bool(x["fixtures"][m]["added"]) for x in items
                             if x["case"].split("/")[1] == family) for m in frozen[0]}
              for family in ("admission", "service")}
    return dict(study=study, model=MODEL, temperature=0, timeout=300, max_tokens=4096, requests=COUNT,
                reserve=RESERVE, cap=CAP, allowed_before_send=CAP-RESERVE, linked=simulation,
                provider_calls=0, signed_approval=False, sample=dict(available=len(pool),
                at_third=sum(r["request"] == 3 for r in pool), cases=len({r["case"] for r in pool
                if r["request"] == 3}), previous_exact=sum(bool(r["previous"]) for r in pool)),
                offline_gains=counts, panel=items, order=slots)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(report(Path(tmp)), ensure_ascii=False, sort_keys=True, indent=2))
