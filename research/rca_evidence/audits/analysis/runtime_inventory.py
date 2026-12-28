"""Join ordinary Python imports with the saved offline call counts. Write CSV to stdout."""
import ast
from collections import defaultdict
import csv
import json
import re
import sys

from rca_layout import RESEARCH, RUNTIME, module_files

SCOPES = ("v3", "direct", "selective", "drafts", "joint_fixture")
ENTRIES = ("native_main_experiment", "native_treatment", "native_baseline", "run_agent")


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module


def closure(graph, start):
    seen = set()
    todo = [start]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(graph[name] - seen)
    return seen


def counts(files, profiles):
    if set(profiles) != set(SCOPES):
        raise ValueError("Missing or unexpected replay group")
    for scope, data in profiles.items():
        modules = data["modules"]
        owners = {key.split(":", 1)[0] for key in data["functions"]}
        if owners != set(modules) or owners - files.keys():
            raise ValueError(f"Unmatched module names in {scope}")
        if not modules or not all(0 < n <= data["runs"] for n in modules.values()):
            raise ValueError(f"Invalid module coverage in {scope}")
        for key, value in data["functions"].items():
            if not 0 < value <= modules[key.split(":", 1)[0]]:
                raise ValueError(f"Invalid coverage for {scope}/{key}")
    return [profiles[s]["modules"] for s in SCOPES]


def main():
    files = module_files()
    for helper in ("rca_layout", "test_suite"):
        del files[helper]
    profiles = json.loads((RESEARCH / "experiments/results/runtime_usage.json").read_bytes())
    hits = counts(files, profiles)
    graph = {}
    callers = defaultdict(set)
    duplicates = defaultdict(list)
    for name, path in files.items():
        tree = ast.parse(path.read_bytes(), filename=str(path))
        graph[name] = set(imports(tree)) & files.keys()
        for target in graph[name]:
            callers[target].add(name)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno - node.lineno >= 4:
                duplicates[ast.dump(node)].append((name, node.name))

    external = defaultdict(set)
    for path in RESEARCH.rglob("*.py"):
        if RUNTIME not in path.parents:
            for target in set(imports(ast.parse(path.read_bytes()))) & files.keys():
                external[target].add(path.stem)
    workflows = defaultdict(set)
    for path in (RESEARCH.parents[1] / ".github/workflows").glob("*.y*ml"):
        for token in set(re.findall(r"\b(\w+)\.py\b", path.read_text(encoding="utf-8"))) & files.keys():
            workflows[token].add(path.name)

    matching = defaultdict(set)
    for group in duplicates.values():
        if len({name for name, fn in group}) > 1:
            for name, fn in group:
                matching[name].add(fn)
    reachable = [closure(graph, entry) for entry in ENTRIES]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["runtime_path", "coverage", *("via_" + entry for entry in ENTRIES), *SCOPES,
                     "runtime_importers", "other_research_importers", "workflow_file_count", "matching_functions"])
    for name, path in files.items():
        static = [int(name in group) for group in reachable]
        observed = any(name in group for group in hits)
        category = ("both" if observed else "static_only") if any(static) else (
            "observed_only" if observed else "neither")
        writer.writerow([path.relative_to(RUNTIME).as_posix(), category, *static,
                         *(h.get(name, 0) for h in hits),
                         *(" ".join(sorted(index[name])) for index in (callers, external)),
                         len(workflows[name]), " ".join(sorted(matching[name]))])


if __name__ == "__main__":
    main()
