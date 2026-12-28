"""Consolidate native probe coverage and audit current strict X construction.

The source audit recognizes only the current explicitly reviewed construction
forms; it must be updated if a genuine new coverage verifier is implemented.
It is not a general static proof about arbitrary future Python code.
"""
import argparse
import ast
from collections import Counter
from pathlib import Path

from run_development import read, write

HERE = Path(__file__).resolve().parent
VALIDATORS = ("asrs_snapshot.py", "asrs_scheduling.py", "asrs_workload.py",
              "asrs_runtime_faults.py", "asrs_performance.py", "asrs_component_effect.py")


def x_construction_audit(source_root=HERE):
    rows = []
    from rca_layout import module_files
    sources = module_files(source_root)
    for name in VALIDATORS:
        tree = ast.parse(sources[Path(name).stem].read_text(encoding="utf-8"), filename=name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign) or not any(isinstance(t, ast.Name) and t.id == "x"
                                                            for t in node.targets):
                continue
            value = node.value
            if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name):
                raise ValueError("Unreviewed X construction: " + name)
            if value.func.id == "Finding" and not value.args and not value.keywords:
                kind = "empty_unknown_finding"
            elif (value.func.id == "exclusion" and len(value.args) == 2
                  and not value.keywords and not any(isinstance(a, ast.Starred) for a in value.args)):
                kind = "rival_only_without_coverage_refs"
            else:
                raise ValueError("Unreviewed X construction: " + name + ":" + str(node.lineno))
            rows.append({"file":name, "line":node.lineno, "construction":kind})
    if not rows or {r["file"] for r in rows} != set(VALIDATORS):
        raise ValueError("Incomplete audited validator set")
    return {"scope":"reviewed_explicit_x_assignment_forms_not_general_static_proof",
            "constructors": sorted(rows, key=lambda r:(r["file"],r["line"])),
            "explicit_positive_coverage_constructor_found":False}


def consolidate(directory):
    audit = read(directory / "benchmark-evidence-audit.json")
    probes = {"admission": audit["creation_probe"]}
    for category in ("scheduling", "service", "startup", "infrastructure", "runtime", "performance"):
        probes[category] = read(directory / f"benchmark-{category}-probe.json")
    summary, identities, x = {}, set(), Counter()
    for category, probe in probes.items():
        if probe["scope"] != "oracle_native_read_opportunity_not_agent_performance" or probe["live_model_requests"]:
            raise ValueError("Not a label-blind native opportunity audit")
        rows = probe["case_rows"]
        cases = {row["case"] for row in rows}
        if len(cases) != len(rows) or identities & cases or len(rows) != probe["cases"]:
            raise ValueError("Duplicate or inconsistent native case inventory")
        if any(case.split("/")[:2] != ["boutique",category] for case in cases):
            raise ValueError("Wrong fault family")
        identities |= cases
        bml = [c for row in rows for c in row["candidates"]
               if all(c["conditions"][k] == "supported" for k in "BML")]
        fully = sum(c["conditions"]["X"] == "supported" for c in bml)
        opportunities = sum(bool(row["local_ablation_opportunities"]) for row in rows)
        if len(bml) != probe["bml_supported"] or fully != probe["fully_qualified"] or opportunities != probe["cases_with_unique_local_ablation_opportunity"]:
            raise ValueError("Native case rows disagree with summary")
        x.update(c["conditions"]["X"] for c in bml)
        graded = [g for row in rows for g in row["graded_local_opportunities"]]
        statuses = Counter(g["terminal_status"] for g in graded)
        if len(graded) != len(bml) or dict(statuses) != probe["graded_candidate_terminal_statuses"]:
            raise ValueError("Graded adjudication rows disagree with BML opportunity census")
        if any(g["terminal_status"] == "resolved_bounded_local" and
               (g.get("bounded_certificate") or {}).get("X_local") != "supported" for g in graded):
            raise ValueError("Unqualified local confirmation in native opportunity audit")
        matrix = Counter(r["state"] for g in graded for r in g.get("rival_matrix", []))
        summary[category] = {"cases":len(cases), "local_bml_unique_case_opportunities":opportunities,
                             "bml_supported_candidates":len(bml), "fully_qualified_candidates":fully,
                             "graded_terminal_statuses":dict(statuses),
                             "candidates_with_contributing_constraints":sum(bool(g.get("contributing_constraints")) for g in graded),
                             "rival_matrix_states":dict(matrix)}
    inventory = {row["case"] for row in audit["cases"]}
    if not identities <= inventory:
        raise ValueError("Native probe case missing from source inventory")
    unprobed = Counter("/".join(c.split("/")[:2]) for c in inventory-identities)
    return {"scope":"source_and_oracle_native_opportunities_not_diagnostic_accuracy",
            "all_source_inventory_cases":len(inventory), "source_read_errors":len(audit["read_errors"]),
            "oracle_native_probe_cases":len(identities), "unprobed_source_inventory_by_group":dict(unprobed),
            "by_category":summary, "local_bml_unique_case_opportunities":sum(r["local_bml_unique_case_opportunities"] for r in summary.values()),
            "graded_terminal_statuses":dict(sum((Counter(r["graded_terminal_statuses"]) for r in summary.values()), Counter())),
            "candidates_with_contributing_constraints":sum(r["candidates_with_contributing_constraints"] for r in summary.values()),
            "rival_matrix_states":dict(sum((Counter(r["rival_matrix_states"]) for r in summary.values()), Counter())),
            "bml_supported_candidates_by_x":dict(x),
            "fully_qualified_candidates":sum(r["fully_qualified_candidates"] for r in summary.values()),
            "unmapped_requirements":audit["unmapped_requirements"], "strict_x_source_audit":x_construction_audit(),
            "formal_holdout_established":False, "live_model_requests":0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = consolidate(args.directory)
    write(args.out,result)
    print(__import__("json").dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    main()
