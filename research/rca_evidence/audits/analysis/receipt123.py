"""Offline only. Replay the screened 119 records, then remove cache entries IN MEMORY.
No model, cluster, gold labels, private trace, scoring or benchmark writes.
"""
from collections import Counter
from contextlib import redirect_stdout
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
STUDY = ROOT / "research/rca_evidence"
RUNTIME = STUDY / "runtime"
SNAP = ROOT / "agents/cloudops_skill_agent/tools"
RESULTS = STUDY / "experiments/results"
sys.path[:0] = [str(SNAP), str(RUNTIME / "state"), str(RUNTIME), str(Path(__file__).parent)]

from snapshot import KubernetesTools
from evidence_ledger import EvidenceLedger
from review119 import redact


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def records():
    page = RESULTS / "CDEA119_review.html"
    for path, expected in (
        (page, "e7c69e882bf5475ca802fe037ef704dc09c9510701f0f1eb072570a58ea8bc3e"),
        (SNAP / "snapshot.py", "9a1178a2e49c2154a7595e219c549edb6870b0896eb0989d53cd5ef38d70f06b"),
        (RUNTIME / "state/observation_helpers.py", "f927e50223bb18d8a49cafb3cdf538e435e33ff5195720321e98d1b582276c4d"),
        (RUNTIME / "state/evidence_ledger.py", "700085ae5f188297d1f8bb5642190d3023e5a681d808b1de664638cc36ee2346"),
    ):
        require(digest(path) == expected, "Frozen input changed: " + path.name)
    # Read JSON literals only. Never execute HTML or JavaScript.
    data = page.read_text(encoding="utf-8").split("\nconst lines119=", 1)[1]
    decoder = json.JSONDecoder()
    lines, end = decoder.raw_decode(data)
    rows, _ = decoder.raw_decode(data[end:].split(", packed=", 1)[1])
    for row in rows:
        for step in row["steps"]:
            step["prompt"] = "\n".join(lines[n] for n in step["prompt"])
    require(len(rows) == 24 and sum(len(r["steps"]) for r in rows) == 161, "coverage")
    return rows


class Reads(dict):
    def __init__(self, source):
        super().__init__(source)
        self.hits = set()
        self.attempted = False

    def __contains__(self, key):
        self.attempted = True
        return super().__contains__(key)

    def __getitem__(self, key):
        self.attempted = True
        value = super().__getitem__(key)
        self.hits.add(key)
        return value

    def get(self, key, default=None):
        return self[key] if key in self else default


def probe(api, tool, args, source=None):
    before = api.tool_cache
    cache = Reads(before if source is None else source)
    api.tool_cache = cache
    try:
        with redirect_stdout(StringIO()):
            text = getattr(api, tool)(**args)
    finally:
        api.tool_cache = before
    # A key containing an empty value is different from no key.
    present = any(dict.__getitem__(cache, k) not in ("", None, [], {}) for k in cache.hits)
    if not cache.attempted:
        return str(text), "no_lookup"
    origin = "content" if present else "empty" if cache.hits else "missing"
    return str(text), origin


def status(tool, args, text, error=None):
    # Only public action/receipt fields enter this single-receipt offline classification.
    log = EvidenceLedger("boutique")
    log.append(SimpleNamespace(step_id=1, action_name=tool, action_input=args,
                               error=error, observation=text))
    return log.entries[-1]["status"]


def masked(text):
    text = re.sub(r"\[IP-\d+\]", "[IP]", redact(text))
    return re.sub(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", "[UUID]", text, flags=re.I).strip()


def review(rows):
    details = []
    for r in rows:
        api = KubernetesTools(str(ROOT / "benchmark" / r["case"]))
        frames = {x["step"]: x for x in r.get("gap", [])}
        steps = r["steps"]
        events = [(s["step_id"], s["action_name"], s["action_input"], s["observation"], s["use"])
                  for s in steps if s["action_type"] == "tool"]
        events.extend((x["step"], x["tool"], x["arguments"], x["observation"], "N")
                      for x in r.get("automatic", []))
        treated = r["arm"] == "native_cdea"
        require(set(frames) == ({x[0] for x in events} if treated else set()), "gap IDs")
        for i, tool, args, logged, use in sorted(events, key=lambda x: abs(x[0])):
            raw, origin = probe(api, tool, args)
            require(masked(raw) == masked(logged), "receipt mismatch")
            replay = status(tool, args, raw)
            frame = frames.get(i)
            if treated:
                require(replay == frame["receipt"], "online/replay disagree")
            nxt = steps[abs(i)]
            prompt = nxt["prompt"]
            if i > 0:
                require("Observation: " + logged in prompt, "native delivery")
            else:
                packed = prompt.split("## CDEA supplemental tool receipts", 1)[1].splitlines()[1]
                require(any(x["ref"] == i and x["observation"] == logged for x in json.loads(packed)),
                        "supplement delivery")
            require(i > 0 or (abs(i) == 2 and r["case"].split("/")[1] == "scheduling"),
                    "reassess manual supplemental use annotation")
            details.append(dict(case=r["case"], arm=r["arm"], repeat=r["round"], ref=i, tool=tool,
                                source=origin, visible=logged if origin != "content" else "see_119",
                                online=frame["receipt"] if treated else None, replay=replay,
                                changes=len(frame["changes"]) if treated else None,
                                next_request=nxt["step_id"], delivered=True,
                                next_packet="## Open evidence checks" in prompt,
                                next_supplement="## CDEA supplemental tool receipts" in prompt,
                                next_use=use))
    counts = Counter(x["source"] for x in details)
    require(counts == dict(content=105, empty=6, missing=4), "source regression")
    require(sum(x["ref"] < 0 for x in details) == 2, "supplemental count")
    return dict(counts=counts, by_source_and_online=Counter(
        x["source"] + "/" + (x["online"] or "baseline") for x in details), receipts=details)


def cohort(rows):
    with (STUDY / "exposure_inventory.csv").open(encoding="utf-8") as stream:
        known = {r["id"] for r in csv.DictReader(stream) if r["role"] == "development"
                 and r["system"] == "boutique" and r["aligned_replays"].isdigit()
                 and int(r["aligned_replays"]) > 0}
    excluded = {r["case"] for r in rows}
    candidates = ("boutique/%s/%s" % (family, n)
                  for family in ("runtime", "startup", "service", "infrastructure")
                  for n in range(1000))
    cases = [c for c in candidates if c not in excluded and sha256(c.encode()).hexdigest()[:20] in known]
    require(len(cases) == 23 and len(excluded) == 6, "development cohort changed")
    return cases


def controls(rows):
    totals, by_case = Counter(), []
    for case in cohort(rows):
        api = KubernetesTools(str(ROOT / "benchmark" / case))
        counts = Counter()
        for key in api.tool_cache:
            tool, _, payload = key.partition(":")
            if tool not in {"CheckServiceConnectivity", "GetResources", "GetAlerts", "GetErrorLogs"}:
                continue
            args = json.loads(payload)
            # Avoid multi-key selector fallbacks, named resources and output variants.
            if tool == "GetResources" and not (set(args) == {"resource_type", "namespace", "name"}
                                               and not args["name"] and args["namespace"] == "boutique"):
                continue
            original, origin = probe(api, tool, args)
            if origin == "no_lookup":
                require(original.startswith("Error: Unknown resource type"), "unclassified refusal")
                counts[tool + "/rejected_before_lookup/" + args["resource_type"]] += 1
                continue
            require(origin != "missing", "stored action not replayable")
            # Drop all lookup sources for this call only, preserving arguments.
            removed, absent = probe(api, tool, args, {})
            require(absent == "missing", "erasure")
            left, right = status(tool, args, original), status(tool, args, removed)
            match = "identical" if original == removed else (
                "case_only" if original.casefold() == removed.casefold() else "different")
            if tool == "CheckServiceConnectivity":
                if original == "Connection Failed":
                    origin = "recorded_short_failure"
                elif original.count("Connection Failed") == 3:
                    origin = "recorded_failure_report"
                else:
                    require("open" in original and "Connection Succeeded" in original, "unexpected TCP report")
                    origin = "recorded_open"
            counts["/".join((tool, origin, left, right, match))] += 1
        by_case.append(dict(case=case, counts=counts))
        totals.update(counts)
    return dict(totals=totals, cases=by_case)


# These tests use only the current public branch with the default v3 planner.
# Require exact agreement with the original decisions on the targeted real prefixes.
sys.path.insert(0, str(SNAP.parent))
import rca_layout
rca_layout.activate()
from tools.cloudops import build_tool_registry, create_k8s_tools
from cdea_integrated import advance
from cdea_quiet_placement import PlacementLedger
from cdea_candidate_sets import usable_refs
from cdea_state_summary import project, render


def replay(case, steps):
    path = str(ROOT / "benchmark" / case)
    reg = build_tool_registry(create_k8s_tools(path, system="boutique", fault_category=case.split("/")[1]))
    acq = SimpleNamespace(ledger=PlacementLedger("boutique"), records=[], registry=reg)
    history, notice = [], ""
    for n, (tool, args, raw, error) in enumerate(steps, 1):
        s = SimpleNamespace(step_id=n, action_type="internal" if tool == "SelectSymptom" else "tool",
                            action_name=tool, action_input=args, observation=raw, error=error, prompt=notice)
        if s.action_type == "tool":
            acq.ledger.append(s)
        history.append(s)
        notice = advance(acq, history, address=True)
    return acq, history, notice


def inspect_prefixes(rows):
    unknown, alerts = [], Counter()
    for row in rows:
        if row["arm"] != "native_cdea":
            continue
        api = KubernetesTools(str(ROOT / "benchmark" / row["case"]))
        for frame in row["gap"]:
            n = frame["step"]
            if n <= 0 or frame["receipt"] != "unknown":
                continue
            require(not row["automatic"], "automatic receipt would need interleaving")
            prefix = []
            for s in row["steps"][:n]:
                tool, args = s["action_name"], s["action_input"]
                raw = (probe(api, tool, args)[0] if s["action_type"] == "tool" else s["observation"])
                prefix.append((tool, args, raw, s["error"]))
            acq, history, notice = replay(row["case"], prefix)
            ledger = acq.ledger
            expected = row["advice"][:n]
            require(all(a["reason"] == b["reason"] and a["packet"] == b["packet"]
                        for a, b in zip(acq.records, expected, strict=True)), "prefix drift")
            require(ledger.entries[-1]["status"] == "unknown" and n not in usable_refs(ledger),
                    "expected unknown")
            # Unknown exits before any source formatting. Do not enable incompatible switches.
            view = project(ledger, history, acq.records[-1], row["steps"][n]["prompt"], None)
            require(view[0] == "unknown" and not render(*view), "summary behavior changed")
            unknown.append(dict(case=row["case"], repeat=row["round"], ref=n,
                                last_action_provenance=ledger.actions[-1].get("measurement_provenance"),
                                v3_reason=expected[-1]["reason"], notice_chars=len(notice),
                                summary_kind=view[0], summary_chars=len(render(*view))))
    trials = [(case, None) for case in cohort(rows)]
    trials.extend((r["case"], r) for r in rows if r["arm"] == "native_cdea"
                  and r["steps"][1]["action_name"] == "GetAlerts")
    for case, original in trials:
        api = KubernetesTools(str(ROOT / "benchmark" / case))
        which = "119" if original else "development"
        args = original["steps"][0]["action_input"] if original else dict(namespace="boutique", resource_type="pods")
        inv = probe(api, "GetResources", args)[0]
        seen = probe(api, "GetAlerts", {})[0]
        missing = probe(api, "GetAlerts", {}, {})[0]
        flags = []
        for value in [seen, missing]:
            acq, _, _ = replay(case, [("GetResources", args, inv, None), ("GetAlerts", {}, value, None)])
            packet = acq.records[-1]["packet"]
            if original and value == seen:
                require(packet == original["advice"][1]["packet"], "alert packet drift")
            flags.append(bool(packet and "coverage" in packet["goals"]))
        alerts[which + "/" + str(flags)] += 1
    require(len(unknown) == 4, "unknown count")
    return dict(unknown=unknown, alert_coverage_before_after_removal=alerts)


def synthetic(case):
    api = KubernetesTools(str(ROOT / "benchmark" / case))
    tcp = "CheckServiceConnectivity"
    target = dict(namespace="boutique", service_name="frontend", port=80)
    key = tcp + ":" + json.dumps(target, separators=(",", ":"))
    fail, hit = probe(api, tcp, target, {key: "Connection failed"})
    fallback, miss = probe(api, tcp, target, {})
    require(hit == "content" and miss == "missing" and fail == fallback, "identical text")
    first = (tcp, target, fail, None)
    # Synthetic scope controls. This checks candidate-set reference eligibility only.
    # No runtime rule here decides whether the two facts contradict each other.
    checks = {}
    for label, change in (("same_endpoint", {}), ("other_port", {"port": 81}),
                          ("other_namespace", {"namespace": "other"})):
        acq, _, _ = replay(case, [first, (tcp, target | change, "Connection Succeeded", None)])
        log = acq.ledger
        checks[label] = dict(status=[e["status"] for e in log.entries],
                             cohort_refs=sorted(usable_refs(log)), tracked=len(log.entries))
        require(not usable_refs(log) and len(log.entries) == 2, "cohort authority")
    # Independent resource witness vs. an empty/unrecorded listing.
    listing = dict(namespace="boutique", resource_type="pods")
    pod = dict(listing, name="example")
    detail = "Name: example\nNamespace: boutique\nStatus: Running\n"
    for label, change in (("same_scope_detail", {}), ("other_scope_detail", {"namespace": "other"})):
        text = detail.replace("boutique", change.get("namespace", "boutique"))
        acq, _, _ = replay(case, [("GetResources", listing, "No resources found in boutique namespace.", None),
                                  ("DescribeResource", pod | change, text, None)])
        log = acq.ledger
        checks[label] = dict(status=[e["status"] for e in log.entries],
                             cohort_refs=sorted(usable_refs(log)), tracked=len(log.entries),
                             detail_fact=bool(log.entries[-1]["facts"]))
    checks["timeout"] = {
        "structured_error": status(tcp, target, "Timeout", "Timeout"),
        "error_prefix": status(tcp, target, "Error: request timed out"),
        "bare_text": status(tcp, target, "Timeout"),
    }
    checks["identical_failure"] = {"recorded": status(tcp, target, fail),
                                   "missing": status(tcp, target, fallback)}
    require(checks["same_scope_detail"]["detail_fact"] and not checks["other_scope_detail"]["detail_fact"],
            "detail scope regression")
    require(checks["identical_failure"] == {"recorded": "unknown", "missing": "unknown"}, "source ambiguity")
    require(checks["timeout"] == {"structured_error": "error", "error_prefix": "error",
                                  "bare_text": "observed"}, "timeout classification changed")
    return checks


def main():
    rows = records()
    cases = sorted(set(cohort(rows)) | {r["case"] for r in rows})
    fixtures = {case: digest(ROOT / "benchmark" / case / "tool_cache.json") for case in cases}
    manifest = sha256(json.dumps(fixtures, sort_keys=True).encode()).hexdigest()
    require(manifest == "cd930e13690f1d0db07776409f27688be559c723ab2d041c7232595f91f26eac", "fixture drift")
    return dict(stage=123, frozen119="85fa2e34affb2f7282dd15527e784624a875a749",
                snapshot_manifest_sha256=manifest,
                actual=review(rows), paired_removal=controls(rows), prefix=inspect_prefixes(rows),
                synthetic=synthetic(cases[0]))


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, sort_keys=True, indent=2))
