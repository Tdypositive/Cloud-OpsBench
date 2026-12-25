"""Future source-only role projection. Only actual official prediction metrics, not trajectory metrics."""
import importlib.util,sys
from pathlib import Path
from contract import CASE,ROLES,bind,dig,need,check_loaded

def official(root):
    path=root/"agents/cloudops_skill_agent/evaluation.py";sys.path.insert(0,str(path.parent))
    sp=importlib.util.spec_from_file_location("_rq1_official_eval",path)
    e=importlib.util.module_from_spec(sp);sp.loader.exec_module(e);check_loaded(root);return e

def score_after(study,rows,*,barrier,truth_loader,source,commitment):
    # barrier is the supervisor-owned all-process completion callback, not a declaration from a worker.
    need(barrier() and set(rows)==set(ROLES),"all worker lifetimes must end before scoring")
    for role,r in rows.items():
        need(r.get("role")==role and r.get("slot")==bind(study,role) and r.get("study")==dig(study) and r.get("capture")==study["capture"],"unbound role/capture")
        if r["status"]=="complete":
            need(r.get("trace_sha")==dig(r["done"]) and r["done"]["reason"]=="submit" and r["done"]["valid"] is True,"unbound successful submit")
    from runtime.core import OutputParser
    e=official(source)  # neither scorer nor truth loader is consulted by a worker
    nonempty=lambda z:type(z) is str and bool(z.strip())
    results={};truth=None;loaded=False
    for role,r in rows.items():
        status=r["status"];metrics=None
        if status=="complete":
            payload,_=e.extract_final_answer_payload({"final_answer":r["done"]["answer"]})
            items=payload.get("top_3_predictions") if isinstance(payload,dict) else None
            if (isinstance(payload,dict) and OutputParser.validate_submit_payload(payload) is None
                and isinstance(items,list) and items and all(nonempty(items[0].get(k)) for k in ("fault_object","root_cause"))):
                if not loaded:
                    # One immutable truth for this pair/triple, never condition it on the arm.
                    from contract import canonical,unpack
                    record=unpack(canonical(truth_loader(CASE)));loaded=True
                    if (isinstance(record,dict) and record.get("case")==CASE and record.get("capture")==study["capture"] and dig(record)==commitment):
                        truth=record.get("truth")
                gt=truth
                if isinstance(gt,dict) and all(nonempty(gt.get(k)) for k in ("fault_object","root_cause")):
                    metrics=e.prediction_scores(items,gt)
                    need(set(metrics)=={"CA","FA","JRA"} and all(type(v) is float and v in (0.,1.) for v in metrics.values()),"bad official scores")
            if metrics is None:status="completed_unscored"
        results[role]={"status":status,"top1":metrics}
    return {"planned":len(ROLES),"complete":sum(r["status"]=="complete" for r in rows.values()),
            "scored":sum(r["top1"] is not None for r in results.values()),"roles":results,"process_metrics":None}
