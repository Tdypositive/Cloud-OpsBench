"""Exercise actual CDEA and ASRS packet builders without making a model call."""
from cpu_source_pairs import (ROOT, json, observe, Counter, defaultdict, build_tool_registry,
                              create_k8s_tools, redirect_stdout, StringIO, listed_paths, response_status)
from tools.cloudops import BOUTIQUE_CODE_SERVICES
from source_polling import polling_context
from asrs_code_defect import code_conditions
from cdea_source_effect_contrast import contrast_updates
import code_semantic_review as code
import performance_semantic_review as cpu


def inspect(ledger, candidate, info, target):
    refs = [e["step"] for e in ledger.entries]
    recent = [dict(ref=r) for r in refs]
    delivered = set()
    update = contrast_updates(ledger,refs,recent,delivered)
    assert not contrast_updates(ledger,refs,recent,delivered)["rows"]
    proposal = dict(root_cause="code_busy_loop",fault_object=target)
    c,i = code_conditions(ledger,proposal,observable=True)
    packets = dict(cpu=cpu.prepare_packet(ledger,candidate,info)["packet"],
                   code=code.prepare_packet(ledger,c,i)["packet"])
    result = Counter()
    for k,packet in packets.items():
        if not packet:
            continue
        result[k+"_packet"] += 1
        if "clock_polling_review" in packet:
            assert "clock_polling_review" in (cpu if k=="cpu" else code).review_prompt(packet)
            result[k+"_hint"] += 1
    assert len(ledger.entries)==len(refs)
    result["cdea_hint"] += any("clock_polling_review" in row for row in update["rows"])
    return result


def inventory(directory):
    registry = build_tool_registry(create_k8s_tools(
        str(directory),system="boutique",fault_category=directory.parent.name))
    def read(tool, **kw):
        try:
            with redirect_stdout(StringIO()):
                raw = registry[tool]._run(**kw)
            return raw if isinstance(raw,str) and response_status(raw)=="observed" else ""
        except (ValueError,TypeError,KeyError,OSError):
            return ""
    complete, hits = set(), set()
    for app in BOUTIQUE_CODE_SERVICES:
        paths = listed_paths(read("ListCodeFiles",app_name=app),app)
        if not paths:
            continue
        files = [dict(path=p,ref=n,text=read("GetSourceCode",app_name=app,file_path=p))
                 for n,p in enumerate(paths,1)]
        if not all(f["text"] for f in files):
            continue
        complete.add("app/"+app)
        if polling_context(files):
            hits.add("app/"+app)
    return complete,hits


def main():
    frozen = {}
    for family in ("performance","codedefect"):
        for cache in sorted((ROOT/"benchmark/boutique"/family).glob("*/tool_cache.json")):
            results = {}
            def save(ledger,candidate,info,target):
                results[target] = inspect(ledger,candidate,info,target)
            list(observe(cache.parent,inspect=save))
            frozen[family,cache.parent.name] = (results,*inventory(cache.parent))
    counts = defaultdict(Counter)
    for (family,key),(results,complete,hits) in frozen.items():
        label = json.loads((ROOT/"process-label/boutique"/family/key/"milestone.json").read_text())["result"]
        target = label["fault_object"]
        k = label["root_cause"]
        stats = counts[k if k in ("code_busy_loop","pod_cpu_overload") else "other"]
        stats["cases"] += 1
        stats["target_source_complete"] += target in complete
        stats["target_hint"] += target in hits
        stats["outside_target_hint"] += len(hits-{target})
        stats["any_hint"] += bool(hits)
        stats["cpu_alert_target"] += target in results
        stats.update(results.get(target,{}))
    print("TOTAL",json.dumps(counts,sort_keys=True))
    assert len(frozen)==127


if __name__ == "__main__":
    main()
