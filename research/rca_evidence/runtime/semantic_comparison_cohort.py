"""Frozen, label-blind performance comparison inputs and supplementary evaluation.

prepare performs native snapshot reads only. No provider calls. Keep the
output private: packets contain source text. Case mappings are never part
of review prompts. score is a separate, post-response phase; it compares
only the CPU attribution with the existing official prediction scorer.
A non-CPU label is NOT automatically proof of a code mechanism.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace
from hashlib import sha256

from adapters import REPO, engine
from benchmark_evidence_audit import case_paths
from diagnostic_isolation_probe import metadata_canary, CANARY
from performance_source_audit import read, source_status
from performance_code_scope import listed_paths
from performance_semantic_review import digest, prepare_packet, review_prompt, validate_response
from asrs_performance import alert_rows, performance_conditions
from evidence_ledger import EvidenceLedger


def write(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, sort_keys=True)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(root, output):
    output.mkdir(parents=True, exist_ok=False)
    (output/"packets").mkdir()
    items, counts = [], Counter()
    with engine(root):
        from tools.snapshot import KubernetesTools
        for path, case in case_paths(root, "boutique"):
            counts["scanned_cases"] += 1
            with metadata_canary(path.parent) as isolation:
                native = KubernetesTools(str(path.parent), system="boutique", namespace="boutique")
                alerts, err = read(native,"GetAlerts")
                rows = alert_rows(str(alerts)) if not err else None
                targets = sorted({r["target"] for r in rows or []
                                  if r.get("cpu_signal",{}).get("latency_increases")})
                for target in targets:
                    counts["eligible_targets"] += 1
                    app = target.removeprefix("app/")
                    ledger = EvidenceLedger("boutique")
                    def append(tool,args,value,error=None):
                        status=source_status(value,error)
                        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,
                            action_name=tool,action_input=args,observation=str(value) if value is not None else "",
                            error=None if status=="observed" else "unverified_cohort_return"))
                    def acquire(tool, **args):
                        value,error=read(native,tool,**args)
                        append(tool,args,value,error)
                        return value,error
                    append("GetAlerts",{},alerts,err)
                    acquire("GetAppYAML",app_name=app)
                    listing,error=acquire("ListCodeFiles",app_name=app)
                    paths=listed_paths(str(listing),app) if not error else None
                    for name in paths or ():
                        acquire("GetSourceCode",app_name=app,file_path=name)
                    # Optional native context mirrors the runtime's already
                    # observed evidence. No hidden files or evaluation labels.
                    acquire("GetErrorLogs",namespace="boutique",service_name=app)
                    acquire("GetRecentLogs",namespace="boutique",service_name=app,lines=50)
                    acquire("GetServiceDependencies",service_name=app)
                    candidate,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload",
                        "fault_object":target},observable=True)
                    prepared=prepare_packet(ledger,candidate,info)
                    counts[prepared["status"]]+=1
                    packet=prepared["packet"]
                    item={"case":case,"target":target,"status":prepared["status"],
                          "native_reads":len(ledger.entries)}
                    item_id=digest({"case":case,"target":target})
                    item["item_id"]=item_id
                    if packet is not None:
                        prompt=review_prompt(packet)
                        if CANARY in prompt:
                            raise ValueError("Answer canary leaked into review input")
                        item.update(packet_id=packet["packet_id"],source_count=len(packet["sources"]),
                            prompt_sha256=sha256(prompt.encode()).hexdigest())
                        counts["source_files"]+=len(packet["sources"])
                        for source in {x["source"] for x in packet["optional_context"]["observations"]}:
                            counts["optional_context_"+source]+=1
                        write(output/"packets"/(item_id+".json"),packet)
                    items.append(item)
                if isolation["label_read_attempts"]:
                    raise ValueError("Preparation accessed evaluation labels")
    manifest={"schema":1,"scope":"native_observation_cohort_not_agent_trajectory",
              "items":items,"counts":dict(counts)}
    manifest["manifest_id"]=digest(manifest)
    write(output/"manifest.json",manifest)
    return {"scope":manifest["scope"],"manifest_id":manifest["manifest_id"],
            "counts":dict(counts),"live_model_requests":0}


def verified_manifest(output):
    manifest=load(output/"manifest.json")
    if manifest["manifest_id"]!=digest({k:v for k,v in manifest.items() if k!="manifest_id"}):
        raise ValueError("Manifest integrity mismatch")
    seen=set()
    for item in manifest["items"]:
        key=item["item_id"]
        if key!=digest({"case":item["case"],"target":item["target"]}) or key in seen:
            raise ValueError("Invalid or duplicate item")
        seen.add(key)
        if item["status"]=="ready_for_semantic_review":
            packet=load(output/"packets"/(key+".json"))
            if (packet["packet_id"]!=item["packet_id"] or
                    packet["packet_id"]!=digest({k:v for k,v in packet.items() if k!="packet_id"}) or
                    sha256(review_prompt(packet).encode()).hexdigest()!=item["prompt_sha256"] or
                    packet["app"]!="".join(item["target"].split("app/",1)[1:])):
                raise ValueError("Packet integrity or scope mismatch")
    return manifest


def assess_responses(output, responses):
    """Validate frozen packets against an explicit response bundle, no labels."""
    manifest=verified_manifest(output)
    if responses.get("manifest_id")!=manifest["manifest_id"] or not isinstance(responses.get("responses"),dict):
        raise ValueError("Response bundle is not bound to this manifest")
    provided=responses["responses"]
    ready={i["item_id"] for i in manifest["items"] if i["status"]=="ready_for_semantic_review"}
    if set(provided)-ready:
        raise ValueError("Unknown or unready response item")
    rows=[]
    for item in manifest["items"]:
        if item["item_id"] not in ready:
            rows.append((item,"input_unready"))
            continue
        if item["item_id"] not in provided:
            rows.append((item,"missing_response"))
            continue
        packet=load(output/"packets"/(item["item_id"]+".json"))
        checked=validate_response(packet,provided[item["item_id"]])
        rows.append((item,checked["comparative_verdict"] if checked else "invalid_response"))
    return rows


def summarize(rows, cpu_correct):
    counts=Counter()
    for item, verdict in rows:
        truth=cpu_correct(item)
        group="cpu_correct" if truth is True else "cpu_incorrect" if truth is False else "unscored"
        counts[(group,verdict)]+=1
    groups={}
    for (group,verdict),n in sorted(counts.items()):
        groups.setdefault(group,{})[verdict]=n
    def rate(group):
        values=groups.get(group,{})
        total=sum(values.values())
        positive=values.get("resource_pressure_more_supported",0)
        valid=sum(values.get(v,0) for v in ("resource_pressure_more_supported","code_mechanism_indicated","undetermined"))
        return {"planned":total,"valid_responses":valid,"resource_supported":positive,
                "support_rate_valid_only":positive/valid if valid else None,
                "observed_support_fraction_planned":positive/total if total else None}
    return {"groups":groups,"correct_cpu":rate("cpu_correct"),"incorrect_cpu":rate("cpu_incorrect"),
            "scope":"supplementary_comparison_not_native_acceptance_or_official_agent_accuracy"}


def score(root, output, responses_path):
    # Validate response integrity before opening evaluation labels. This is
    # separate from preparation and model inference, not an online feature.
    raw=responses_path.read_bytes()
    rows=assess_responses(output,json.loads(raw))
    import sys
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores, load_ground_truth
    def correct(item):
        _,category,name=item["case"].split("/")
        labels=root/"process-label/boutique"/category
        if not (labels/name/"milestone.json").is_file():
            return None
        metrics=prediction_scores([{"root_cause":"pod_cpu_overload","fault_object":item["target"]}],
                                  load_ground_truth(labels,name))
        return metrics["JRA"]==1
    result=summarize(rows,correct)
    result["response_bundle_sha256"]=sha256(raw).hexdigest()
    result["live_model_requests"]=0
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("prepare","score"))
    parser.add_argument("--data-root",type=Path,default=REPO)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--responses",type=Path)
    args=parser.parse_args()
    if args.mode=="score" and args.responses is None:
        parser.error("score requires --responses")
    result=prepare(args.data_root,args.output) if args.mode=="prepare" else score(args.data_root,args.output,args.responses)
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
