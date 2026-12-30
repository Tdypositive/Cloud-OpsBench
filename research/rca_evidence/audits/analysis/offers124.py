"""Read-only stage 119 audit. Keep recorded decisions separate from offline pool probes."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

import receipt123 as base
from cdea_lifecycle import OnlineGapHistory
from cdea_supplement import canonical, choose
from ledger import restore

require = base.require


def restore_helpers(folder):
    # The same quota validators as the archived native entry. No model adapter.
    restore(folder, include=lambda p: p.suffix == ".py" and (
        len(p.parts) == 2 or p.name == "scope_gate.py" or
        "端口对照接入预实验/source" in str(p) or "准入配额范围核验预实验" in str(p)))
    for filename in ("quota_scope.py", "scope_gate.py", "run_pilot.py"):
        path, = Path(folder).rglob(filename)
        sys.path.append(str(path.parent))


def observe(acq, item):
    acq.ledger.append(item)
    acq.ledger.gap_history.observe(acq.ledger, acq.registry, supplemental=item.step_id < 0)


def replay(r, api, registry):
    ledger = base.PlacementLedger("boutique")
    ledger.gap_history = OnlineGapHistory()
    acq = NS(ledger=ledger, registry=registry, records=[])
    history, extra, pool = [], [], {}
    events = {x["request"]: x for x in r["supplement"]}
    for s in r["steps"]:
        n = s["step_id"]
        prompt = s["prompt"]
        notice = base.advance(acq, extra + history, address=True)
        require(bool(notice) == ("## Open evidence checks" in prompt) and notice in prompt, "notice")
        if n > 1:
            original = r["advice"][n-2]
            require(all(original[k] == acq.records[-1][k] for k in ("request", "reason", "packet")),
                    f"advice at {n}")
        if n in events:
            e = events[n]
            require(e["native"] == n-1 and history[-1].action_type == "tool", "parent")
            if e["reason"] != "no_observation":
                # Inspect direct candidates even if the actual planner deferred. No execution.
                choice, reason = choose(ledger, registry)
                pool[n] = dict(reason=reason, active_propositions=len(ledger.gap_history.snapshot()))
                if choice:
                    t, args = choice["key"]
                    pool[n]["read"] = [t, json.loads(args).get("resource_type")]
                    actual_key = canonical(s["action_name"], s["action_input"], registry, "boutique")
                    pool[n]["matches_current_action"] = actual_key == choice["key"]
                    if e["charged"]:
                        require(t == e["tool"] and json.loads(args) == e["arguments"], "automatic action")
            if e["charged"]:
                require(pool[n]["reason"] == "selected", "automatic admission")
                raw, source = base.probe(api, e["tool"], e["arguments"])
                require(source == "content", "automatic origin")
                item = NS(step_id=1-n, action_type="tool", action_name=e["tool"], action_input=e["arguments"],
                          observation=raw, error=None, prompt="")
                observe(acq, item)
                extra.append(item)
        item = NS(**s)
        history.append(item)
        if item.action_type == "tool":
            item.observation = base.probe(api, item.action_name, item.action_input)[0]
            observe(acq, item)
    for saved, frame in zip(r["gap"], ledger.gap_history.frames, strict=True):
        require(all(frame.get(k) == saved.get(k) for k in ("step", "receipt", "reason")), "receipt")
        def changes(row):
            return sorted((x["candidate"], x["axis"], x["status"], x["verdict"]) for x in row["changes"])
        require(changes(frame) == changes(saved), "gap changes")
    return acq.records, pool


def steps_before(r, api, n, drop=None):
    require(not r["automatic"], "native-only probe")
    seq = []
    for s in r["steps"][:n-1]:
        if s["step_id"] == drop:
            continue
        t, a = s["action_name"], s["action_input"]
        text = base.probe(api, t, a)[0] if s["action_type"] == "tool" else s["observation"]
        seq.append((t, a, text, None))
    return seq


def pod_test(r, api, n, wire, refs):
    """Leave out one prior service detail, then separately follow a proposed Pod read."""
    earlier = r["steps"][:n-1]
    svc, = [s for s in earlier if s["action_name"] == "DescribeResource" and
            s["action_input"]["resource_type"] in ("service", "services")]
    i = svc["step_id"]
    reduced = base.replay(r["case"], steps_before(r, api, n, i))[0].records[-1]
    before = steps_before(r, api, n)
    require(i == n - 1, "not the immediate source")
    fields = {}
    for field in ("Endpoints", "Selector", "Events"):
        t, a, value, err = before[-1]
        lines = value.splitlines(keepends=True)
        keep = [line for line in lines if not line.startswith(field + ":")]
        require(len(keep) + 1 == len(lines), "field not unique")
        altered = before[:-1] + [(t, a, "".join(keep), err)]
        result = base.replay(r["case"], altered)[0].records[-1]
        fields[field] = [result["reason"], (result["packet"] or {}).get("goals")]
    tool, args = wire
    raw, origin = base.probe(api, tool, args)
    require(origin == "content", "Pod evidence")
    sequence = before + [(tool, args, raw, None)]
    packet = base.replay(r["case"], sequence)[0].records[-1]["packet"]
    check = packet["check"]
    owner, source = base.probe(api, check["tool"], check["arguments"])
    require(source == "content", "owner evidence")
    end = base.replay(r["case"], sequence + [(check["tool"], check["arguments"], owner, None)])[0]
    return dict(service_detail=i, listed_in_refs=i in refs, field_deletion=fields, without_detail_next=reduced["reason"],
                without_detail_goal=(reduced["packet"] or {}).get("goals"),
                pod_shows_address="productcatalogservice:3551" in raw,
                after_pod=packet["goals"], after_owner=end.records[-1]["reason"],
                limit=(end.records[-1]["packet"] or {}).get("limit"))


def analyze(rows):
    results = {}
    for i in [1, 2]:
        data = json.loads((base.RESULTS / f"NATIVE119_{i}.json").read_bytes())
        for row in data["rows"]:
            results[i, row["case"], row["arm"]] = row
    pairs, offers, auto, deferrals = [], [], [], []
    reasons, advice_counts = Counter(), Counter()
    for r in rows:
        if r["arm"] != "native_cdea":
            continue
        case, repeat = r["case"], r["round"]
        a, = [x for x in rows if x["case"] == case and x["round"] == repeat
              and x["arm"] == "native_baseline"]
        ar, br = [results[repeat, case, x["arm"]] for x in (a, r)]
        ident = dict(case=case, repeat=repeat)
        path = str(base.ROOT / "benchmark" / case)
        api = base.KubernetesTools(path)
        registry = base.build_tool_registry(base.create_k8s_tools(
            path, system="boutique", fault_category=case.split("/")[1]))
        rec, pool = replay(r, api, registry)
        def key(t, args):
            return canonical(t, args, registry, "boutique")

        def matches(trace, k):
            return [s["step_id"] for s in trace["steps"] if s["action_type"] == "tool"
                    and key(s["action_name"], s["action_input"]) == k]

        def action(s):
            return s["action_name"], s["action_input"]

        diff = next((i for i, (left, right) in enumerate(zip(a["steps"], r["steps"]), 1)
                     if action(left) != action(right)), None)
        first = next((s["step_id"] for s in r["steps"] if "## Open evidence checks" in s["prompt"]
                      or "## CDEA supplemental tool receipts" in s["prompt"]), None)
        pairs.append(dict(**ident, first_raw_action_difference=diff, first_visible=first,
                          jra=[ar["metrics"]["JRA"], br["metrics"]["JRA"]],
                          delta_tokens=br["tokens"]-ar["tokens"], delta_tools=br["tools"]-ar["tools"],
                          repeated_b=br["audit"]["repeated"]))
        advice_counts.update(o["reason"] for o in rec)
        for o in rec:
            n = o["request"]
            if o["reason"] != "offer":
                continue
            packet = o["packet"]
            c = packet["check"]
            wire = c["tool"], c["arguments"]
            k = key(*wire)
            require(k is not None, "invalid proposal")
            hit = next((i for i in matches(r, k) if i >= n), None)
            label, = [x for x in br["audit"]["offers"] if x["request"] == n]
            require(label["comparable"] and label["match"] == hit, "historical matching")
            step = r["steps"][hit-1] if hit else None
            goal, = packet["goals"]
            record = dict(**ident, request=n, goal=goal, refs=packet["refs"],
                          actual_tool=action(r["steps"][n-1])[0], matched=hit,
                          same_read_in_a=matches(a, k), shadow=pool[n],
                          prior_milestones=r["steps"][n-2]["score"]["all"],
                          match_added=step["score"]["add"] if step else None,
                          next_reference=step["use"] if step else None,
                          carry=[], suppressed=[])
            text, origin = base.probe(api, *wire)
            require(origin == "content", "probe unavailable")
            if step:
                require(base.masked(text) == base.masked(step["observation"]), "different receipt")
            if goal == "route_pod":
                record["probe"] = pod_test(r, api, n, wire, packet["refs"])
            if goal == "coverage":
                # Same display fields only, never relabel a different wire as an exact match.
                def table(value):
                    return [line.split()[:4] for line in value.splitlines() if line.strip()]
                record["display_equivalent"] = [
                    s["step_id"] for s in r["steps"][n-1:] if s["action_name"] == wire[0]
                    and s["action_input"].get("resource_type") == wire[1]["resource_type"]
                    and s["action_input"].get("namespace") == wire[1]["namespace"]
                    and table(text) == table(s["observation"])]
                record["readiness_shortfalls"] = sum(len(set(row[1].split("/"))) > 1
                                                     for row in table(text)[1:])
            for later in rec[n-1:]:
                if later["reason"] not in ("carry", "unchanged"):
                    continue
                top = (later["frontier"] or [{}])[0].get("check")
                if top and key(top["tool"], top["arguments"]) == k:
                    field = "carry" if later["reason"] == "carry" else "suppressed"
                    record[field].append(later["request"])
            offers.append(record)
        for event in r["supplement"]:
            n = event["request"]
            reasons[event["reason"]] += 1
            if event["reason"] == "defer_to_v3":
                deferrals.append(dict(**ident, request=n, advice=rec[n-2]["reason"], shadow=pool[n]))
            if not event["charged"]:
                continue
            k = key(event["tool"], event["arguments"])
            require(k and not matches(r, k), "unexpected native duplication")
            no_extra = []
            for s in r["steps"][:-1]:
                t, args = action(s)
                text = base.probe(api, t, args)[0] if s["action_type"] == "tool" else s["observation"]
                no_extra.append((t, args, text, None))
            removed = base.replay(case, no_extra)[0].records
            def scopes(records):
                return [v["packet"].get("scope") for v in records if v["reason"] == "reuse"]
            frame, = [f for f in r["gap"] if f["step"] == -event["native"]]
            auto.append(dict(**ident, parent=event["native"], target_count=len(event["targets"]),
                             b_supported=sum(x["axis"] == "B" and x["verdict"] == "supported"
                                             for x in frame["changes"]),
                             same_read_in_a=matches(a, k), with_extra=scopes(rec), without_extra=scopes(removed),
                             delivery=[s["step_id"] for s in r["steps"]
                                       if "## CDEA supplemental tool receipts" in s["prompt"]],
                             native_correct_bm=br["audit"]["native_correct_bm"],
                             combined_bm=[[x["ref"], x["correct_bm"], x["other_bm"]]
                                          for x in br["audit"]["frames"]],
                             extra_milestones=br["audit"]["milestone_gain"]))
    require((len(pairs), len(offers), len(auto), len(deferrals)) == (12, 14, 2, 29), "coverage")
    matched = [x for x in offers if x["matched"]]
    selected = [x for x in deferrals if x["shadow"]["reason"] == "selected"]
    unmatched = [x for x in offers if not x["matched"]]
    require(len(matched) == 7 and sum(bool(x["same_read_in_a"]) for x in matched) == 6,
            "action overlap")
    require(len(selected) == 2 and all(x["shadow"]["matches_current_action"] for x in selected),
            "unexpected additional eligible action")
    require(all(x["shadow"]["reason"] == "no_actionable_direct_gap" for x in unmatched),
            "eligibility of unmatched proposals")
    require(sum(len(o["suppressed"]) for o in offers) == advice_counts["unchanged"] == 12,
            "suppression attribution")
    return dict(pairs=pairs, proposals=offers, automatic=auto, deferred=deferrals,
                decision_counts=reasons, guidance_counts=advice_counts)


def main():
    with TemporaryDirectory() as tmp:
        restore_helpers(tmp)
        rows = base.records()
        base.review(rows)
        result = analyze(rows)
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
