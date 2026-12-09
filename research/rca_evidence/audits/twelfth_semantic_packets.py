"""Compare actual round-12 semantic inputs and output qualification offline.

Ignore receipt numbering only for content-equivalence comparisons; preserve
packet hashes and validate exact original prompt and reply first. No provider
requests, no extra tool reads, no modification of frozen results. No source,
log, rationale or raw prompt text is exported.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def digest(x):
    return sha256(json.dumps(x,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def main(frozen,runs,structural,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    from code_semantic_review import review_prompt as code_prompt
    from performance_semantic_review import review_prompt as perf_prompt
    from semantic_response_normalization import normalize_code_response,normalize_response
    rows=[]
    for run in read(structural)["rows"]:
        path=runs/run["case"]/run["arm"]
        for line in (path/"model.jsonl").read_text().splitlines():
            req=json.loads(line)
            if req.get("request_kind")!="performance_semantic_shadow":
                continue
            packet=json.loads(req["prompt"].rsplit("\n",1)[1])
            code=packet["schema"] in {"code_comparison_v2","code_source_hypothesis_v1"}
            assert code or packet["schema"]==2
            assert req["prompt"]==(code_prompt(packet) if code else perf_prompt(packet))
            assert req["packet_id"]==packet["packet_id"]
            assert sha256(req["prompt"].encode()).hexdigest()==req["prompt_sha256"]
            try:
                response=json.loads(req["text"])
            except (ValueError,TypeError):
                response=None
            checked=(normalize_code_response if code else normalize_response)(packet,response) if req.get("finish_reason")=="stop" else None
            sources=sorted((s["path"],s["source_sha256"] if code else sha256(s["text"].encode()).hexdigest()) for s in packet["sources"])
            effects=packet.get("effects",[])
            effect_keys=sorted(digest({k:v for k,v in e.items() if k not in {"ref","id"}}) for e in effects)
            row={"case":run["case"],"arm":run["arm"],"request_round":req["round"],
                 "schema":packet["schema"],"source_count":len(sources),"source_content_digest":digest(sources),
                 "effect_count":len(effects),"eligible_effects":sum(e.get("effect_eligible") is True for e in effects),
                 "effect_content_digest":digest(effect_keys),"effect_kinds":[{"source":e.get("source"),
                     "kind":e.get("effect_kind","unspecified"),"eligible":e.get("effect_eligible"),
                     "typed_compatibility":bool(e.get("compatible_code_causes"))} for e in effects],
                 "normalized_valid":checked is not None,
                 "verdict":checked.get("comparative_verdict") if checked else None,
                 "selected_cause":checked.get("selected_cause") if checked else None,
                 "normalization_edits":checked.get("normalization_edits",[]) if checked else [],
                 "final_draft_correct":run["terminal"].get("draft_correct"),
                 "file_status_counts":{}}
            if checked and isinstance(response,dict):
                from collections import Counter
                row["file_status_counts"]=dict(Counter(f["status"] for f in response.get("files",[])))
            rows.append(row)
            print(json.dumps({"twelfth_semantic_packet":row},sort_keys=True))
    pairs=[]
    for case in sorted({r["case"] for r in rows}):
        a=[r for r in rows if r["case"]==case and r["arm"]=="native_asrs"]
        b=[r for r in rows if r["case"]==case and r["arm"]=="native_cdea_asrs"]
        if not a or not b:
            continue
        x,y=a[-1],b[-1]
        p={"case":case,"same_schema":x["schema"]==y["schema"],
           "same_displayed_source_content":x["source_content_digest"]==y["source_content_digest"],
           "same_code_effect_content":x["effect_content_digest"]==y["effect_content_digest"] if x["schema"]==y["schema"]=="code_comparison_v2" else None,
           "asrs_verdict":x["verdict"],"combined_verdict":y["verdict"],
           "asrs_effects":x["eligible_effects"],"combined_effects":y["eligible_effects"],
           "scope":"packet_content_comparison_not_causal_attribution"}
        pairs.append(p)
        print(json.dumps({"twelfth_semantic_pair":p},sort_keys=True))
    out.write_text(json.dumps({"rows":rows,"pairs":pairs,"new_model_requests":0,
        "semantic_correctness_established":False},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","runs","structural","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
