"""Audit Cloud-OpsBench paths offline using the installed snapshot tools and scorer."""

import argparse
import contextlib
import io
import json
import os
import re
import sys
from collections import Counter, deque
from itertools import product
from pathlib import Path


DEFAULT_SOURCE = Path("D:/RCA/data/Cloud-OpsBench")
DEFAULT_OUTPUT = Path(__file__).parent
ERROR_PREFIX = re.compile(
    r"^\s*(?:error\b|an unexpected error\b|traceback\b|invalid (?:tool|arguments)\b)",
    re.IGNORECASE,
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def evidence_sets(formula):
    if isinstance(formula, str):
        return {frozenset((formula,))}
    if isinstance(formula, list):
        formula = {"all": formula}
    if "milestone" in formula:
        return evidence_sets(formula["milestone"])
    if "any" in formula:
        return set().union(*(evidence_sets(child) for child in formula["any"]))
    if "all" in formula:
        return {
            frozenset().union(*parts)
            for parts in product(*(evidence_sets(child) for child in formula["all"]))
        }
    raise ValueError(formula)


def explicit_failure(value):
    if value is None or value == "" or value == [] or value == {}:
        return True
    return isinstance(value, str) and (
        not value.strip() or bool(ERROR_PREFIX.match(value))
    )


def listed_paths(step):
    if step.tool_call.tool_name != "ListCodeFiles":
        return set()
    try:
        data = json.loads(step.observation) if isinstance(step.observation, str) else step.observation
    except (TypeError, json.JSONDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    app = step.tool_call.arguments.get("app_name")
    return {(app, item["path"]) for item in data.get("files", []) if "path" in item}


def required_path(step):
    if step.tool_call.tool_name == "GetSourceCode":
        args = step.tool_call.arguments
        return (args.get("app_name"), args.get("file_path"))
    return None


def arg_signature(name, args):
    return name, json.dumps(args, sort_keys=True, ensure_ascii=False)


def score_trace(steps, annotation, evaluate):
    first_ecr = None
    first_ordered = None
    first_filtered_ordered = None
    after_closure_lost = False
    prefix = []
    filtered = []
    paths = set()
    details = []
    for i, step in enumerate(steps, 1):
        failed = explicit_failure(step.observation)
        needed = required_path(step)
        path_unknown = needed is not None and needed not in paths
        prefix.append(step)
        if not failed and not path_unknown:
            filtered.append(step)
            paths.update(listed_paths(step))
        raw = evaluate(annotation, prefix)
        strict = evaluate(annotation, filtered)
        ready = raw.process_complete and raw.evidence_order_coverage == 1
        strict_ready = strict.process_complete and strict.evidence_order_coverage == 1
        if raw.process_complete and first_ecr is None:
            first_ecr = i
        if ready and first_ordered is None:
            first_ordered = i
        if strict_ready and first_filtered_ordered is None:
            first_filtered_ordered = i
        if first_ordered is not None and not ready:
            after_closure_lost = True
        details.append({
            "step": i,
            "tool": step.tool_call.tool_name,
            "arguments": dict(step.tool_call.arguments),
            "explicit_error_or_empty": failed,
            "source_path_not_previously_listed": path_unknown,
            "mc": raw.milestone_coverage,
            "ecr": raw.process_complete,
            "eoc": raw.evidence_order_coverage,
            "first_hits": {
                mid: hit.step_index + 1 for mid, hit in raw.established.items()
                if hit.step_index == i - 1
            },
        })
    result = evaluate(annotation, steps)
    kept = evaluate(annotation, filtered)
    return {
        "tool_calls": len(steps),
        "final_mc": result.milestone_coverage,
        "final_ecr": result.process_complete,
        "final_eoc": result.evidence_order_coverage,
        "final_filtered_ecr": kept.process_complete,
        "final_filtered_eoc": kept.evidence_order_coverage,
        "first_ecr": first_ecr,
        "first_ecr_with_full_order": first_ordered,
        "first_filtered_ecr_with_full_order": first_filtered_ordered,
        "lost_ecr_with_full_order_after_first": after_closure_lost,
        "missing_milestones": sorted(result.missing),
        "steps": details,
    }


def arguments_for(use):
    keys = tuple(use.arguments)
    options = [v if isinstance(v, list) else [v] for v in use.arguments.values()]
    for values in product(*options):
        yield dict(zip(keys, values))


def candidate_specs(reference, uses):
    for path in reference:
        for step in path:
            yield step.tool_call.tool_name, dict(step.tool_call.arguments)
    for use in uses:
        for args in arguments_for(use):
            yield use.tool_name, args
            if use.tool_name == "GetResources" and "name" not in args:
                yield use.tool_name, args | {"name": ""}


def invoke(registry, name, args, ToolCall, TrajectoryStep):
    tool = registry.get(name)
    if tool is None:
        return None
    schema = tool.args_schema
    if schema is not None and set(args).difference(schema.model_fields):
        return None
    try:
        arguments = schema.model_validate(args).model_dump(exclude_unset=True) if schema else args
        with contextlib.redirect_stdout(io.StringIO()):
            observation = tool._run(**arguments)
    except (ValueError, TypeError, KeyError, OSError):
        return None
    if explicit_failure(observation):
        return None
    return TrajectoryStep(ToolCall(name, arguments), observation)


def build_candidates(specs, registry, annotation, officials, candidates, attempted, stats):
    evaluate, ToolCall, TrajectoryStep = officials
    for name, args in specs:
        key = arg_signature(name, args)
        if key in attempted:
            continue
        attempted.add(key)
        step = invoke(registry, name, args, ToolCall, TrajectoryStep)
        if step is None:
            stats["unsupported_invalid_or_empty"] += 1
            continue
        hits = frozenset(evaluate(annotation, [step]).established)
        revealed = frozenset(listed_paths(step))
        required = required_path(step)
        if not hits and not revealed:
            stats["valid_no_milestone_hit"] += 1
            continue
        # Equivalent actions have identical effects under the evaluator and file-list prerequisites.
        signature = hits, revealed, required
        if signature not in candidates:
            candidates[signature] = step


def additional_specs(snapshot, uses, ToolCall, tool_matches):
    for key in read_json(snapshot / "tool_cache.json"):
        name, marker, rest = key.partition(":")
        if not marker or name not in uses or not rest.lstrip().startswith("{"):
            continue
        try:
            args = json.loads(rest)
        except json.JSONDecodeError:
            continue
        call = ToolCall(name, args)
        if any(tool_matches(call, use) for use in uses[name]):
            yield name, args


def replay_path(candidates, alternatives, requirements):
    """Find a shortest path in the generated pool under label and ordering rules."""
    required_files = {need for _, _, need in candidates if need is not None}
    transitions = [
        (hits, revealed & required_files, need, step)
        for (hits, revealed, need), step in candidates.items()
    ]
    initial = (frozenset(), frozenset(), frozenset())
    queue = deque([(initial, ())])
    seen = {initial}

    while queue:
        (raw, ordered, discovered), previous = queue.popleft()
        for hits, files, need, step in transitions:
            if need is not None and need not in discovered:
                continue
            new_raw = raw | hits
            new_ordered = ordered
            while True:
                next_ordered = new_ordered | {
                    mid for mid in hits if requirements.get(mid, frozenset()) <= new_ordered
                }
                if next_ordered == new_ordered:
                    break
                new_ordered = next_ordered
            state = new_raw, new_ordered, discovered | files
            if state in seen:
                continue
            seen.add(state)
            route = (*previous, step)
            if any(branch <= new_ordered for branch in alternatives) and all(
                requirements.get(mid, frozenset()) <= new_raw for mid in new_raw
            ):
                return route
            queue.append((state, route))
    return ()


def case_report(source, key, metadata, api):
    load_annotation, load_reference, evaluate, create_tools, ToolCall, TrajectoryStep, tool_matches = api
    system, category, _ = key.split("/")
    snapshot = source / "benchmark" / key
    annotation = load_annotation(source / "process-label", key)
    raw_formula = annotation.completion_formula or list(annotation.milestone_ids)
    branches = evidence_sets(raw_formula)
    requirements = {
        mid: frozenset(a for a, b in annotation.dependency_edges if b == mid)
        for mid in annotation.milestone_ids
    }
    refs = {
        path.stem: load_reference(path)
        for path in sorted((source / "golden-trajectory" / key).glob("path*.json"))
    }
    assert set(refs) == {"path1", "path2"}, key
    reference_audit = {name: score_trace(s, annotation, evaluate) for name, s in refs.items()}
    with contextlib.redirect_stdout(io.StringIO()):
        registry = {
            tool.name: tool
            for tool in create_tools(
                str(snapshot), "train-ticket" if system == "trainticket" else system,
                fault_category=category,
            )
        }
    uses = [use for m in annotation.milestones for use in m.admissible_tool_uses]
    assert not any(m.admissible_evidence_groups for m in annotation.milestones), key
    candidates = {}
    attempted = set()
    stats = Counter()
    officials = evaluate, ToolCall, TrajectoryStep
    build_candidates(candidate_specs(refs.values(), uses), registry, annotation, officials, candidates, attempted, stats)
    route = replay_path(candidates, branches, requirements)
    cache_expanded = not route
    if cache_expanded:
        index = {name: [use for use in uses if use.tool_name == name] for name in {u.tool_name for u in uses}}
        extra = additional_specs(snapshot, index, ToolCall, tool_matches)
        build_candidates(extra, registry, annotation, officials, candidates, attempted, stats)
        route = replay_path(candidates, branches, requirements)
    replay = None
    all_hits = frozenset().union(*(sig[0] for sig in candidates))
    remaining = min((b - all_hits for b in branches), key=lambda x: (len(x), sorted(x)))
    if route:
        res = evaluate(annotation, route)
        assert res.process_complete and res.evidence_order_coverage == 1, key
        replay = score_trace(route, annotation, evaluate)
        assert replay["first_filtered_ecr_with_full_order"] is not None, key
    return {
        "case": key,
        "namespace": metadata.get("namespace"),
        "query": metadata.get("query"),
        "result": metadata["result"],
        "milestones": [{
            "id": m.milestone_id, "role": m.role,
            "alternatives": [{
                "tool": u.tool_name, "arguments": dict(u.arguments),
                "response_patterns": len(u.evidence_patterns),
            } for u in m.admissible_tool_uses],
        } for m in annotation.milestones],
        "completion_formula": raw_formula,
        "dependency_edges": list(annotation.dependency_edges),
        "references": reference_audit,
        "snapshot_path": replay,
        "candidate_search": {
            "attempted": len(attempted),
            "distinct_scoring_effects": len(candidates),
            "expanded_cache_keys": cache_expanded,
            "milestones_reachable_individually": sorted(all_hits),
            "missing_milestones_on_closest_branch": sorted(remaining),
            **stats,
        },
    }


def format_path(record):
    if record is None:
        return "当前候选池未能重建"
    return " → ".join(
        step["tool"] + "(" + ", ".join(
            str(k) + "=" + json.dumps(v, ensure_ascii=False)
            for k, v in step["arguments"].items()
        ) + ")" + (" [" + ", ".join(step["first_hits"]) + "]" if step["first_hits"] else "")
        for step in record["steps"]
    ).replace("|", "&#124;").replace("\n", " ")


def write_catalogue(source, output, records):
    with (output / "CASE_PATHS.md").open("w", encoding="utf-8") as file:
        file.write(
            "# Cloud-OpsBench 逐案检查路径\n\n"
            "根因对象和类型来自基准标注。快照路径由当前工具实际回放，并通过官方完成条件和顺序覆盖。"
            "它使用离线已知的参数和标签，展示怎样取得相应观测。语义上的故障归因仍需要核验。"
            "重建未完成时，下面给出当前候选池的缺口。所有参考步骤、首次到达分数和标签条件见 case_paths.jsonl。\n\n"
        )
        group = None
        for row in records:
            cause = row["result"]["root_cause"]
            if cause != group:
                group = cause
                file.write(f"\n## {group}\n\n| 案例与标注 | 根因对象 | 快照检查路径与首次命中里程碑 | 参考路径最终 ECR / EOC |\n|---|---|---|---|\n")
            key = row["case"]
            label = source / "process-label" / key / "milestone.json"
            cache = source / "benchmark" / key / "tool_cache.json"
            refdir = source / "golden-trajectory" / key
            path = format_path(row["snapshot_path"])
            if row["snapshot_path"] is None:
                missing = row["candidate_search"]["missing_milestones_on_closest_branch"]
                path += " · 缺口 " + (", ".join(missing) or "顺序或参数发现条件")
            refs = " · ".join(
                f"[{name}]({(refdir / (name + '.json')).as_posix()}) "
                f"{int(item['final_ecr'])} / {item['final_eoc']:.2f}"
                for name, item in row["references"].items()
            )
            file.write(
                f"| [{key}]({label.as_posix()}) · [快照]({cache.as_posix()}) | "
                f"{row['result']['fault_object']} | {path} | {refs} |\n"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    if output == source or output.is_relative_to(source):
        parser.error("Choose an output directory outside the benchmark data.")
    sys.path.insert(0, str(source / "agents" / "cloudops_skill_agent"))
    from evaluation import load_process_annotation
    from evaluation_utils.evaluator import evaluate_trajectory
    from evaluation_utils.io import load_golden_trajectory
    from evaluation_utils.matcher import tool_use_matches
    from evaluation_utils.schema import ToolCall, TrajectoryStep
    from tools.cloudops import create_k8s_tools

    api = (load_process_annotation, load_golden_trajectory, evaluate_trajectory,
           create_k8s_tools, ToolCall, TrajectoryStep, tool_use_matches)
    paths = sorted((source / "benchmark").glob("*/*/*/metadata.json"))
    all_cases = {p.parent.relative_to(source / "benchmark").as_posix() for p in paths}
    all_labels = {
        p.parent.relative_to(source / "process-label").as_posix()
        for p in (source / "process-label").glob("*/*/*/milestone.json")
    }
    assert all_cases == all_labels and all_cases
    output.mkdir(parents=True, exist_ok=True)
    records = []
    temporary = output / "case_paths.jsonl.tmp"
    with temporary.open("w", encoding="utf-8") as file:
        for i, p in enumerate(paths[:args.limit], 1):
            key = p.parent.relative_to(source / "benchmark").as_posix()
            row = case_report(source, key, read_json(p), api)
            records.append(row)
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            if i % 25 == 0:
                print(f"{i} cases; reconstructed {sum(r['snapshot_path'] is not None for r in records)}", flush=True)
    os.replace(temporary, output / "case_paths.jsonl")
    records.sort(key=lambda row: (row["result"]["root_cause"], row["case"]))
    write_catalogue(source, output, records)
    print(f"{len(records)} cases; reconstructed {sum(r['snapshot_path'] is not None for r in records)}")


if __name__ == "__main__":
    main()
