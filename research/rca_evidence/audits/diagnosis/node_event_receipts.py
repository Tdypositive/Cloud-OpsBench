"""Trace-local W/Q/R audit adapted from dot 713bb1c. No action suppression."""
from collections import Counter
from hashlib import sha256
import json

from archive_review_pairs import read
from native_baseline import ROOT
from observation_helpers import action_key

FIELDS = {
    "GetResourcesInput": {"resource_type", "namespace", "name", "show_labels", "output_wide", "label_selector"},
    "GetResourcesV2Input": {"resource_type", "namespace", "name", "show_labels", "output_wide", "output_yaml"},
    "DescribeResourceInput": {"resource_type", "namespace", "name"},
}


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def query(registry, namespace, tool, raw):
    # The harness has loaded the pinned native tool modules. Restrict the
    # comparison to two reviewed tool families and this trace's own registry.
    from tools.snapshot import (normalize_resource_type, CLUSTER_SCOPED_RESOURCE_TYPES,
                                YAML_SNAPSHOT_RESOURCES, LABEL_SELECTOR_SUPPORTED_TYPES)
    if (tool not in ("GetResources", "DescribeResource") or tool not in registry
            or not namespace or not isinstance(raw, dict) or raw.get("namespace") not in (None, namespace)):
        return None
    schema = registry[tool].args_schema
    if (not schema or set(schema.model_fields) != FIELDS.get(schema.__name__)
            or (tool == "DescribeResource") != (schema.__name__ == "DescribeResourceInput")
            or raw.keys() - schema.model_fields.keys()):
        return None
    try:
        args = schema.model_validate(raw, strict=True).model_dump(exclude_none=True)
    except (ValueError, TypeError):
        return None
    kind = normalize_resource_type(args.get("resource_type"))
    if not kind or (kind not in CLUSTER_SCOPED_RESOURCE_TYPES and raw.get("namespace") != namespace):
        return None
    if tool == "DescribeResource":
        if kind == "namespaces" or not args.get("name", "").strip():
            return None
        if kind == "nodes" and not schema.model_fields["namespace"].is_required():
            args.pop("namespace", None)
    else:
        if sum(args.get(k) is True for k in ("show_labels", "output_wide", "output_yaml")) > 1:
            return None
        if args.get("output_yaml") and kind not in YAML_SNAPSHOT_RESOURCES:
            return None
        selector = args.get("label_selector", "")
        if selector.strip() and (kind not in LABEL_SELECTOR_SUPPORTED_TYPES or selector.count("=") != 1
                                 or not all(s.strip() for s in selector.split("="))):
            return None
    args["resource_type"] = kind
    return namespace, tool, schema.__name__, encode(args)


def classify(registry, namespace, observations, actions):
    counts = Counter(traces=1)
    history = {}
    for row, action in zip(observations, actions, strict=True):
        tool, raw, text = row["tool"], row["arguments"], row["observation"]
        digest = sha256(text.encode()).hexdigest()
        assert (row["step"], tool, row["status"], digest) == (
            action["ref"], action["tool"], action["status"], action["sha256"])
        assert digest == row["observation_sha256"]
        origin = action["origin"]
        counts[origin] += 1
        counts[row["status"]] += 1
        if tool not in ("GetResources", "DescribeResource"):
            continue
        counts["in_scope"] += 1
        q = query(registry, namespace, tool, raw)
        if q is None:
            counts["unqualified"] += 1
            continue
        if row["status"] != "observed" or row.get("error") or not text.strip():
            counts["unusable"] += 1
            continue
        counts["eligible"] += 1
        counts["eligible_" + origin] += 1
        wire, legacy = (tool, encode(raw)), action_key(tool, raw)
        # All history is local to this invocation. Conflict poisons reuse for
        # the rest of this trace, even if a later digest reappears.
        previous = history.setdefault(q, {})
        if previous and (digest not in previous or len(previous) > 1):
            counts["conflict_or_ambiguous"] += 1
        elif previous:
            counts["same_receipt"] += 1
            counts["repeat_" + origin] += 1
            wires, keys, origins = previous[digest]
            counts["same_wire" if wire in wires else "different_wire"] += 1
            counts["legacy_match" if legacy in keys else "beyond_legacy"] += 1
            if origin not in origins:
                counts["cross_origin"] += 1
        wires, keys, origins = previous.setdefault(digest, (set(), set(), set()))
        wires.add(wire)
        keys.add(legacy)
        origins.add(origin)
    counts["distinct_queries"] = len(history)
    counts["traces_with_repeat"] = int(counts["same_receipt"] > 0)
    return counts


def audit(case, path):
    from tools.cloudops import build_tool_registry, create_k8s_tools
    system, category, _ = case.split("/")
    registry = build_tool_registry(create_k8s_tools(str(ROOT / "benchmark" / case),
                                                   system=system, fault_category=category))
    namespace = read(path / "trace.json")["metadata"]["namespace"]
    actions = read(path / "result.json")["online_evidence"]["state"]["A"]
    return classify(registry, namespace, read(path / "observations.json"), actions)


def delivery(path, prompts):
    """Count distinct first deliveries and redisplays, not independent evidence."""
    from cdea_event_delivery import TRIGGER, event_view, render
    from shared_output_protocol import AUTO_MARKER
    evidence = read(path / "result.json")["online_evidence"]
    ledger = read(path / "ledger.json")
    texts = {row["step"]: row["observation"] for row in read(path / "observations.json")}
    excerpts = {r["read"]["receipt"]["step"] for r in read(path / "advice.json")
                if r.get("trigger") == TRIGGER and (r.get("read") or {}).get("receipt")}
    outcomes = {a["ref"]: a["effect"]["outcome"] for a in evidence["state"]["A"]
                if a["origin"] == "cdea"}
    counts = Counter()
    seen = set()
    for frame, prompt in zip(evidence["frames"], prompts, strict=True):
        projection = frame["projection"]
        if projection:
            assert prompt.count(projection) == 1
            counts["projection_bytes"] += len(projection.encode())
        rows, views = [], []
        for entry in ledger[:frame["prefix"]]:
            ref = entry["step"]
            if ref >= 0:
                continue
            view = event_view(entry, texts[ref]) if ref in excerpts else None
            if view:
                views.append(view)
                row = view
            else:
                row = dict(ref=ref, tool=entry["tool"], arguments=entry["args"], observation=texts[ref])
                rows.append(row)
            size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
            phase = "again" if ref in seen else "first"
            counts[phase] += 1
            counts[phase + "_row_bytes"] += size
            counts[outcomes[ref] + "_row_bytes"] += size
            if ref not in seen:
                counts[outcomes[ref]] += 1
                counts["excerpt" if view else "full"] += 1
                seen.add(ref)
        if views:
            block = render(views)
            assert prompt.count(block) == 1
            counts["event_bytes"] += len(block.encode())
        if rows:
            block = AUTO_MARKER + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
            assert prompt.endswith(block)
            counts["automatic_bytes"] += len(block.encode())
        else:
            assert AUTO_MARKER not in prompt
    assert seen <= outcomes.keys()
    counts["undelivered"] += len(outcomes) - len(seen)
    return counts
