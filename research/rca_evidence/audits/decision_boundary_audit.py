"""Offline tripwires for literal identifiers. No label or model access."""
import ast
import json
import re

from generalization_audit import HERE, audit
from rca_layout import module_files

SOURCES = module_files(HERE)
import asrs_snapshot as snapshot
from asrs_code_defect import CAUSES
from asrs_component_effect import NODE_COMPONENTS

CORE={"advisor_plan","cdea","cdea_quality","asrs_decision"}
CATALOG=set(CAUSES)|set(NODE_COMPONENTS)
for name in ("SCHEDULING","SERVICE","STARTUP","RUNTIME","PERFORMANCE","CREATION"):
    CATALOG.update(getattr(snapshot,name+"_CAUSES"))


def literals(module, pattern):
    tree=ast.parse(SOURCES[module].read_text())
    docs={id(n.body[0].value) for n in ast.walk(tree)
          if isinstance(n,(ast.Module,ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0],ast.Expr) and isinstance(n.body[0].value,ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and id(node) not in docs:
            for match in pattern.finditer(node.value):
                yield (module,node.lineno,match.group().lower())


def words(items):
    return re.compile(r"(?<![a-z0-9_])(?:"+"|".join(map(re.escape,sorted(items)))+r")(?![a-z0-9_])",re.I)


def main():
    root=HERE.parents[2]/"benchmark"
    apps={p.name for p in root.glob("*/*/*/code/*") if p.is_dir()}
    systems={p.name for p in root.iterdir() if p.is_dir()}
    assert apps and systems
    results=audit()
    modules=set(results["scanned_modules"])
    assert CORE<=modules
    case_pattern=words(apps|systems)
    cause_pattern=words(CATALOG)
    identifiers=sorted({hit for m in modules for hit in literals(m,case_pattern)})
    domain=sorted({hit for m in modules for hit in literals(m,cause_pattern)})
    coupled=[hit for hit in domain if hit[0] in CORE]
    offline=sorted(modules & {"entry_source_probe","local_source_probe","delay_probe",
                              "local_source_audit","helper_probe","rpc_pair_audit"})
    print("TOTAL",json.dumps(dict(modules=len(modules),apps=len(apps),systems=len(systems),
        existing_findings=results["findings"],external=results["external_or_restored_dependencies"],
        catalog=len(CATALOG),domain_modules=sorted({m for m,_,_ in domain}),
        core=sorted(CORE),core_hits=coupled,identifiers=identifiers,offline_imports=offline)))
    assert results["passed"] and not (identifiers or coupled or offline)


if __name__=="__main__":
    main()
