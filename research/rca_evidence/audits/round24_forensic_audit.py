"""Posthoc forensic replay; never executes recovered actions or accesses labels."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import re
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
from runtime.core import OutputParser
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from semantic_fact_proposals import MARKER
from semantic_fact_state import PROMPT_MARKER


def read(p):
    return json.loads(p.read_text())


def safe_symbol(x):
    return x if isinstance(x,str) and re.fullmatch(r"[A-Za-z0-9_./-]{1,100}",x) else "<withheld>"


def inspect_rejected(text):
    """Only analyze a sole terminal structured block. No runtime repair."""
    parser=OutputParser()
    original=parser.parse(text)
    if original["type"]!="invalid":
        return {"recovery":"original_parse_valid"}
    lines=text.strip().splitlines()
    hits=[i for i,l in enumerate(lines) if l.startswith(MARKER)]
    if len(hits)!=1 or hits[0]!=len(lines)-1:
        return {"recovery":"not_single_terminal_block"}
    try:
        payload=json.loads(lines[-1][len(MARKER):])
    except (ValueError,RecursionError):
        return {"recovery":"malformed_terminal_block"}
    if not isinstance(payload,list):
        return {"recovery":"not_array"}
    prefix="\n".join(lines[:-1])
    parsed=parser.parse(prefix)
    if parsed["type"]!="tool":
        return {"recovery":"prefix_invalid"}
    args=parsed["action_input"]
    # Emit only public identifier-like arguments; never print raw response,
    # log lines, free-text summaries or arbitrary parameter values.
    return dict(recovery="native_prefix_parses",action=safe_symbol(parsed["action_name"]),
                arg_keys=sorted(safe_symbol(k) for k in args),
                scopes={k:safe_symbol(v) for k,v in args.items()
                        if k in {"app_name","service_name","namespace","resource_type","name","node_name","symptom_id"}
                        and isinstance(v,str)},terminal_proposals=len(payload),
                action_executed=False)


def main(base):
    root=base/"runs"
    plan=read(root/"plan.json")
    totals=Counter()
    for a in plan["assignments"]:
        for arm in a["arms"]:
            path=root/a["case"]/arm
            trace=read(path/"trace.json")
            result=read(path/"result.json")
            online=result["online_evidence"]
            frames=online["semantic_shadow"]["frames"]
            obs=read(path/"observations.json")
            receipts={r["step"]:r for r in obs}
            journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
            invalid=[]
            proposals=[]
            seen_refs=set()
            seen_edges=set()
            prompt_bytes=[]
            for step,frame,j in zip(trace["steps"],frames,journal,strict=True):
                assert sha256(j["prompt"].encode()).hexdigest()==j["prompt_sha256"]
                prompt_bytes.append(len(j["prompt"].encode()))
                if step.get("action_type")=="invalid":
                    item=inspect_rejected(step.get("raw_model_output") or "")
                    item["step"]=step["step_id"]
                    invalid.append(item)
                    totals["invalid"]+=1
                    totals[item["recovery"]]+=1
                for p in frame["proposals"]:
                    cites=[]
                    new_refs=set()
                    for c in p["citations"]:
                        ref=c["ref"]
                        o=receipts[ref]
                        assert ref in frame["visible_refs"]
                        assert sha256(o["observation"].encode()).hexdigest()==c["observation_sha256"]
                        assert o["observation"][c["start"]:c["end"]]==c["quote"]
                        new_refs.add(ref)
                        # Only emit source identity and safe syntax-level flags.
                        quote=c["quote"]
                        flags=[]
                        for label,pattern in (
                            ("sleep_or_delay_syntax",r"(?i)\b(?:time\.Sleep|Thread\.sleep|asyncio\.sleep|sleep\s*\(|Task\.Delay|setTimeout)\b"),
                            ("loop_syntax",r"\b(?:for|while)\b"),
                            ("file_io_syntax",r"(?i)\b(?:os\.Open|os\.ReadFile|ioutil\.ReadFile|readFile|open\s*\()"),
                            ("tcp_retransmission_text",r"(?i)retrans"),
                            ("latency_text",r"(?i)latency|p95|p99"),
                            ("cpu_text",r"(?i)cpu|throttl"),
                        ):
                            if re.search(pattern,quote):
                                flags.append(label)
                        cites.append(dict(ref=ref,tool=o["tool"],flags=flags))
                    key=(p["candidate"],p["condition"],p["direction"])
                    proposals.append(dict(step=step["step_id"],object=safe_symbol(p["object"]),
                        mechanism=safe_symbol(p["mechanism"]),condition=p["condition"],direction=p["direction"],
                        cites=cites,new_edge=key not in seen_edges,new_receipt_refs=sorted(new_refs-seen_refs)))
                    seen_edges.add(key)
                    seen_refs.update(new_refs)
            totals["proposals"]+=len(proposals)
            totals["unique_edges"]+=len(seen_edges)
            totals["distinct_cited_receipts"]+=len(seen_refs)
            automatic={r["step"] for r in obs if r["step"]<0}
            totals["automatic_receipts"]+=len(automatic)
            totals["cited_automatic_receipts"]+=len(automatic&seen_refs)
            print(json.dumps(dict(case=a["case"],invalid_actions=invalid,proposals=proposals,
                  unique_edges=len(seen_edges),cited_automatic_receipts=sorted(automatic&seen_refs),
                  automatic_receipts=sorted(automatic),prompt_bytes=prompt_bytes,
                  final_predictions=result["predictions"],scope="citation_not_semantic_entailment")))
    print(json.dumps(dict(forensic_complete=True,totals=totals,provider_requests=0,
                          recovered_actions_executed=False,labels_accessed=False)))


if __name__=="__main__":
    main(Path(sys.argv[1]))
