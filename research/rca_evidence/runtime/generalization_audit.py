"""Conservative static tripwires for current diagnostic code.

Scan executable literals and imports of the reviewed current local graph.
This does not prove noninterference: restored/official modules, dynamic
imports, computed strings, I/O in external libraries and prompts require
separate runtime tests. Report boundaries rather than claim completeness.
"""
import argparse
import ast
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOTS = ("cdea", "cdea_actions", "cdea_advisor", "advisor_plan", "asrs",
         "asrs_bounded", "asrs_snapshot", "asrs_scheduling", "asrs_workload",
         "asrs_runtime_faults", "asrs_component_effect", "asrs_quota_context",
         "asrs_competition_plan", "asrs_performance", "snapshot_read_plan",
         "evidence_ledger", "diagnostic_progress", "native_cdea_acquisition",
         "native_semantic_acquisition", "comparison_opportunities")
FORBIDDEN_FIELDS = {"case_id", "case_name", "fault_category", "ground_truth", "groundtruth",
                    "process_label", "process-label", "tool_cache", "tool_cache.json"}
FORBIDDEN_MODULES = {"evaluation", "evaluation_utils", "benchmark_evidence_audit",
                     "benchmark_advisor_probe", "benchmark_plan_probe", "benchmark_scheduling_probe",
                     "run_development", "native_reference", "fixed_prefix_review", "smoke_test"}
CONCRETE_EXAMPLE = re.compile(r"(?i)(?:\b(?:boutique|trainticket|train-ticket)/[a-z_]+/\d+\b"
                              r"|(?:^|/)(?:process-label|benchmark)/"
                              r"|\bcheckoutservice-8445f8b6cb-ddpmg\b"
                              r"|\badservice-d68dfc56-lbl9p\b"
                              r"|^(?:checkoutservice|adservice|worker-01|boutique|trainticket)$)")


def inspect_source(text, name):
    tree = ast.parse(text, filename=name)
    docstrings = {id(body[0].value) for node in ast.walk(tree)
                  if isinstance(node,(ast.Module,ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef))
                  and (body := node.body) and isinstance(body[0],ast.Expr)
                  and isinstance(body[0].value,ast.Constant) and isinstance(body[0].value.value,str)}
    findings, imports = [], set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node,ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and id(node) not in docstrings:
            if node.value.lower() in FORBIDDEN_FIELDS or CONCRETE_EXAMPLE.search(node.value):
                findings.append({"file":name,"line":node.lineno,"kind":"case_or_label_literal","value":node.value})
        if isinstance(node,(ast.Name,ast.Attribute)) and (node.id if isinstance(node,ast.Name) else node.attr) in FORBIDDEN_FIELDS:
            findings.append({"file":name,"line":node.lineno,"kind":"case_or_label_identifier",
                             "value":node.id if isinstance(node,ast.Name) else node.attr})
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in {"__import__","eval","exec"}:
            findings.append({"file":name,"line":node.lineno,"kind":"dynamic_execution_boundary","value":node.func.id})
    for imported in sorted(imports):
        if imported in FORBIDDEN_MODULES or imported.startswith(("test_","benchmark_")):
            findings.append({"file":name,"kind":"non_diagnostic_import","value":imported})
    return findings,imports


def audit(source_root=HERE, roots=ROOTS):
    seen, external, findings = set(), set(), []
    from rca_layout import module_files
    sources = module_files(source_root)
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        path = sources.get(name)
        if path is None:
            external.add(name)
            continue
        seen.add(name)
        found, imports = inspect_source(path.read_text(encoding="utf-8"),path.name)
        findings.extend(found)
        pending.extend(sorted(imports-seen))
    return {"scope":"current_local_static_import_graph_tripwires_not_complete_leakage_proof",
            "scanned_modules":sorted(seen),"module_count":len(seen),
            "external_or_restored_dependencies":sorted(external-set(sys.stdlib_module_names)),
            "findings":findings,"passed":not findings,
            "limitations":["archived_and_official_code_not_scanned_by_this_graph",
                           "computed_identifiers_and_prompt_content_not_proven_safe",
                           "known_lexical_ties_and_domain_conventions_not_case_lookup"],
            "live_model_requests":0}


RESTORED_DIRECT = ("claim_integration","claim_review","creation_failure","numbered_review",
                   "predicates","quota_scope","shared_gap_loop")


def audit_restored(modules):
    """Inspect actual loaded bytes of direct restored dependencies.

    Report hits for manual review; a historical standalone entry point is
    not necessarily an active diagnostic rule. Do not inspect saved results.
    """
    rows, missing = [], []
    for name in RESTORED_DIRECT:
        source = getattr(modules.get(name),"__file__",None)
        if not source or not Path(source).is_file():
            missing.append(name)
            continue
        path = Path(source).resolve()
        findings,_ = inspect_source(path.read_text(encoding="utf-8"),name+".py")
        rows.append({"module":name,"findings":findings,
                     "restored_workspace":any(parent.name.startswith("rca-v31-runtime-")
                                              for parent in path.parents)})
    return {"scope":"actual_loaded_direct_restored_sources_tripwire_not_all_transitive_code",
            "modules":rows,"missing":missing,"findings":sum(len(r["findings"]) for r in rows),
            "live_model_requests":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    result=audit()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))
    if not result["passed"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
