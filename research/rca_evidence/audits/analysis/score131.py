"""Stage 131.1. Validate private reply projection, freeze one local read, score separately.

Use a private temporary directory (never the repository) containing review.json
from extract131.py. The 'collect' command reserves each file exclusively before
a snapshot read. An interrupted read is not retried. 'score' never calls a tool.
"""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import panel131 as p
from extract131 import PLAN, RUN, INPUT

require, digest = p.require, p.digest


def reconcile(folder):
    with TemporaryDirectory() as tmp:
        _, panel, slots, payloads, study = p.build(Path(tmp))
    require(p.validate(slots, payloads), "request drift")
    journal_dir = p.u.ROOT / p.paths(p.DOCS)
    journal = p.u.read(journal_dir / "journal.json")
    events = journal["events"]
    bound = [i for i, e in enumerate(events) if e["plan"] == PLAN]
    require(len(bound) == 81 and bound == list(range(bound[0], bound[0]+81)), "incomplete journal")
    cut = dict(journal, events=events[:bound[-1]+1])
    totals = p.fold(cut, p.u.read(journal_dir / "opening.json"), p.DOCS, p.DOCS_OPENING)
    log = cut["events"][-81:]
    a = log[0]["approval"]
    require(log[0]["run"] == RUN and a["study_id"] == study and
            a["source_commit"] == "2f142d3717dce2f39194d0ae09edbf2b297e75b2" and
            a["encrypted_input_sha256"] == INPUT and a["slots"] == [s["payload"] for s in slots],
            "approval mismatch")
    data = p.u.read(folder / "review.json")
    for slot, r, hold, paid in zip(slots, data, log[1::2], log[2::2], strict=True):
        debit = p.billed_tokens(dict(r, completion_tokens_details=dict(reasoning_tokens=r["reasoning_tokens"])))
        require(hold["kind"] == "reserve" and paid["kind"] == "settle" and
                hold["index"] == paid["index"] == slot["index"] == r["index"] and
                slot["payload"] == r["request"] == paid["request"] and
                r["receipt"] == paid["receipt"] and paid["debit"] == debit, "receipt mismatch")
        r["charged"] = debit
    return panel, slots, data, totals


def parse(row, r):
    reg = p.registry(row["case"])
    parsed = p.OutputParser().parse(r["content"])
    require(parsed["type"] == "tool", "stop and review invalid format")
    name, args = parsed["action_name"], parsed["action_input"]
    if name == "SelectSymptom":
        skills = p.u.SymptomDagRegistry.load(p.u.AGENT/"harness/skills/boutique")
        require(set(args) == {"symptom_id"} and skills.has_symptom(args["symptom_id"]), "invalid selection")
        return reg, name, args, (name, args["symptom_id"])
    action = p.prev.canonical(name, args, reg, "boutique")
    require(action is not None, "stop and review internal or invalid action")
    return reg, name, args, action


def collect(folder, panel, slots, data):
    checks = [parse(panel[s["panel"]], r) for s, r in zip(slots, data, strict=True)]
    for r, (reg, name, args, _) in zip(data, checks, strict=True):
        dest = folder / (r["receipt"] + ".json")
        if dest.exists():
            require(p.u.read(dest)["receipt"] == r["receipt"], "incomplete local read")
            continue
        with dest.open("x", encoding="utf-8") as out:
            if name == "SelectSymptom":
                record = dict(step_id=3, action_type="internal", action_name=name, action_input=args,
                              observation=None, error=None)
                json.dump(dict(receipt=r["receipt"], reply=p.sha(r["content"]), step=record), out)
                continue
            with redirect_stdout(StringIO()):
                response = p.ToolExecutor(reg).execute(name, deepcopy(args))
            record = dict(step_id=3, action_type="tool", action_name=name, action_input=args,
                          observation=response["observation"], error=response["error"])
            json.dump(dict(receipt=r["receipt"], reply=p.sha(r["content"]), step=record), out)
        require(response["success"] and not response["error"], "local tool failure")


def snapshot(ledger):
    state = ledger.state
    return dict(counts={k: len(state[k]) for k in ("E","F","R","H","Q","A","V","conflicts")},
                gaps=digest(ledger.gap_history.frames), verdicts=digest(state["V"]))


def project(folder, s, row, r):
    reg, name, args, action = parse(row, r)
    saved = p.u.read(folder / (r["receipt"] + ".json"))
    obs = saved["step"]
    require(saved["receipt"] == r["receipt"] and saved["reply"] == p.sha(r["content"]) and
            (obs["action_name"], obs["action_input"]) == (name, args) and not obs["error"], "local join")
    check = row["packet"]["check"]
    suggested = p.prev.canonical(check["tool"], check["arguments"], reg, "boutique")
    ledger = p.u.audit.PlacementLedger("boutique")
    ledger.gap_history = p.prev.OnlineGapHistory()
    ac = NS(ledger=ledger, registry=reg)
    prior = []
    for step in row["prefix"]:
        require(step["observation"] in row[s["arm"]], "missing history")
        prior.append(p.prev.canonical(step["action_name"], step["action_input"], reg, "boutique"))
        p.prev.observe(ac, NS(**step))
    before = snapshot(ledger)
    internal = name == "SelectSymptom"
    if not internal:
        p.prev.observe(ac, NS(**obs))
    after = snapshot(ledger)
    detail = dict(s, case=row["case"], trace=row["trace"], reply=p.sha(r["content"]),
                  receipt=r["receipt"], tool=name, args=digest(args), normalized=digest(action),
                  matches=action == suggested, repeat=action in prior, observation=None if internal else p.sha(obs["observation"]),
                  status="internal" if internal else ledger.entries[-1]["status"], before=before, after=after,
                  effect="no_snapshot" if internal else ledger.actions[-1]["delta"]["kind"], next_request=None,
                  usage={k:r[k] for k in ("prompt_tokens","completion_tokens","total_tokens",
                                           "reasoning_tokens","cached_tokens","charged")})
    return detail, obs


def metrics(rows):
    groups = {}
    for arm in "ab":
        part = [x for x in rows if x["arm"] == arm]
        groups[arm] = dict(n=len(part), gain=sum(bool(x["added"]) for x in part),
                           matches=sum(x["matches"] for x in part),
                           matched_gain=sum(x["matches"] and bool(x["added"]) for x in part),
                           repeat=sum(x["repeat"] for x in part),
                           costs={k:sum(x["usage"][k] for x in part)
                                  for k in ("prompt_tokens","completion_tokens","total_tokens",
                                            "reasoning_tokens","charged")})
    groups["net"] = groups["b"]["gain"] - groups["a"]["gain"]
    return groups


def summarize(rows):
    require(len(rows) == 40 and len({(r["panel"], r["rep"], r["arm"]) for r in rows}) == 40,
            "missing pair")
    cases = {r["case"]:metrics([x for x in rows if x["case"] == r["case"]]) for r in rows}
    total = metrics(rows)
    by_rep = [metrics([r for r in rows if r["rep"] == i]) for i in (1,2)]
    family = {f:metrics([r for r in rows if r["case"].split("/")[1] == f])
              for f in ("admission", "service")}
    pairs = []
    noise = {}
    for case in cases:
        block = {(r["arm"], r["rep"]):r for r in rows if r["case"] == case}
        for rep in (1, 2):
            a,b = block["a",rep], block["b",rep]
            pairs.append(dict(case=case, rep=rep, a=a["index"], b=b["index"],
                              changed=[k for k in ("reply","args","normalized","observation","added")
                                       if a[k] != b[k]],
                              delta=int(bool(b["added"]))-int(bool(a["added"])),
                              tokens=b["usage"]["total_tokens"]-a["usage"]["total_tokens"]))
        for arm in "ab":
            x, y = block[arm,1], block[arm,2]
            require(x["prompt"] == y["prompt"], "repeat drift")
            counter = noise.setdefault(arm, Counter())
            for k in ("reply", "normalized", "observation"):
                counter[k] += int(x[k] != y[k])
            counter["gain"] += int(bool(x["added"]) != bool(y["added"]))
    loo = {c:total["net"]-v["net"] for c,v in cases.items()}
    require(sum(p["delta"] for p in pairs) == total["net"], "pair sum")
    by_order = {order:metrics([r for r in rows if
                ((r["arm"]=="a") == (r["index"]%2==0)) == (order=="ab")]) for order in ("ab","ba")}
    return dict(total=total, family=family, rounds=by_rep, order=by_order, cases=cases, pairs=pairs,
                leave_one_out_net=loo, repeat_changes=noise,
                increased=sum(v["net"] > 0 for v in cases.values()),
                decreased=sum(v["net"] < 0 for v in cases.values()))


def inputs(row):
    cache = p.u.read(p.u.ROOT/"benchmark"/row["case"]/"tool_cache.json")
    views = {k:v for k,v in cache.items() if k.startswith("GetServiceDependencies:")}
    require(views and row["a"].count("## Open evidence checks") == 1, "scope")
    pods, alerts = row["prefix"]
    listed = [l.split() for l in pods["observation"].splitlines()[1:] if l.strip()]
    require(listed and all(l[1:4] == ["1/1","Running","0"] for l in listed), "prefix drift")
    return dict(case=row["case"], trace=row["trace"], dependency_bundle=digest(views),
                prefix=digest([s["observation"] for s in row["prefix"]]), pods=len(listed),
                wide=pods["action_input"].get("output_wide",False), alerts=p.sha(alerts["observation"]),
                partial="Partial Service Unreachability" in row["a"].split("## Current Case")[1].split("## Output Protocol")[0],
                budget_steps=int(row["a"].split("Budget Steps: ")[-1].split()[0]),
                packet=digest(row["packet"]))


def mask(folder, panel, slots, data):
    # This package contains private text. Keep the join key separate. Output
    # language can reveal the treatment even with the recommendation hidden.
    from secrets import SystemRandom
    order = list(range(len(data)))
    SystemRandom().shuffle(order)
    pack, key = [], {}
    for number, i in enumerate(order, 1):
        r = data[i]
        row = panel[slots[i]["panel"]]
        saved = p.u.read(folder/(r["receipt"]+".json"))
        require(saved["reply"] == p.sha(r["content"]), "reply mismatch")
        key[number] = i
        pack.append(dict(number=number, shared=row["a"].split("## Open evidence checks")[0],
                         reply=r["content"], observation=saved["step"]["observation"]))
    for name, obj in (("join", key), ("masked", pack)):
        with (folder/(name+".json")).open("x", encoding="utf8") as f:
            json.dump(obj, f, ensure_ascii=False)


# Whole seconds between reserve and settle commits, not provider latency.
# Source: job 164090692690, ACCOUNTING_COMMIT_TIMES (claim, then 40 pairs).
WINDOWS = [8, 8, 8, 12, 8, 19, 8, 11, 18, 8, 6, 14, 7, 10, 7, 12, 12, 7, 12, 10, 13, 9, 10, 12, 19, 14, 8, 21, 7, 11, 8, 8, 7, 11, 8, 6, 15, 7, 7, 11]


def score(folder, panel, slots, data, totals):
    projected = [project(folder, s, panel[s["panel"]], r) for s,r in zip(slots, data, strict=True)]
    # Inspect the replies and freeze record hashes before joining the automatic milestones.
    require(digest(projected) == (folder/"frozen.sha").read_text().strip(), "review changed")
    rows = []
    for detail, obs in projected:
        row = panel[detail["panel"]]
        before = p.auto(row["case"], row["prefix"])
        after = before if detail["status"] == "internal" else p.auto(row["case"], row["prefix"]+[obs])
        detail.update(initial=sorted(before), added=sorted(after-before))
        args = obs["action_input"]
        require(set(args) <= {"namespace","resource_type","output_wide","name","service_name","symptom_id"},
                "check parameter schema")
        resource = args.get("resource_type")
        require(resource in (None, "service", "services", "deployments", "endpoints"), "unexpected resource")
        text = data[detail["index"]]["content"]
        try:
            strict = json.loads(text.split("Action Input:")[-1].strip()) == args
        except ValueError:
            strict = False
        detail.update(resource=resource, wide=args.get("output_wide", False), strict_json=strict,
                      finish=data[detail["index"]]["finish"], slot_seconds=WINDOWS[detail["index"]])
        rows.append(detail)
    return dict(run=RUN, study=p.FROZEN, plan=PLAN, totals_at_close=totals,
                peak=p.RESERVE+sum(x["charged"] for x in data[:-1]),
                inputs=list(map(inputs, panel)), rows=rows, summary=summarize(rows))


def public_json(doc):
    # Keep one request per line for review and diffs.
    encoded = {k:v for k,v in doc.items() if k != "rows"}
    head = json.dumps(encoded, sort_keys=True, indent=2).rstrip()[:-1].rstrip()
    lines = [json.dumps(r, sort_keys=True, separators=(",",":")) for r in doc["rows"]]
    return head + ',\n  "rows": [\n    ' + ',\n    '.join(lines) + '\n  ]\n}'


if __name__ == "__main__":
    os.umask(0o077)
    mode, location = sys.argv[1:]
    folder = Path(location).resolve()
    if mode == "public":
        doc = p.u.read(folder)
        require(doc["summary"] == summarize(doc["rows"]), "summary mismatch")
        events = p.u.read(p.u.ROOT/p.paths(p.DOCS)/"journal.json")["events"]
        paid = [e for e in events if e["plan"] == PLAN and e["kind"] == "settle"]
        for e,r in zip(paid, doc["rows"], strict=True):
            require((e["index"],e["request"],e["receipt"],e["debit"]) ==
                    (r["index"],r["payload"],r["receipt"],r["usage"]["charged"]), "receipt mismatch")
        print("Stage 131.1 public pairs and journal verified")
        sys.exit(0)
    require(not folder.is_relative_to(p.u.ROOT), "use a private folder outside the repository")
    panel, slots, data, totals = reconcile(folder)
    if mode == "collect":
        collect(folder, panel, slots, data)
    elif mode == "mask":
        mask(folder, panel, slots, data)
    elif mode == "freeze":
        records = [project(folder, s, panel[s["panel"]], r) for s,r in zip(slots, data, strict=True)]
        with (folder/"frozen.sha").open("x") as f:
            f.write(digest(records))
    elif mode == "score":
        print(public_json(score(folder, panel, slots, data, totals)))
    else:
        raise ValueError("expected collect, mask, freeze or score")
