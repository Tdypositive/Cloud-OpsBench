"""Count receipt-bound effects in one authorized completed run; no model or score calls."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path,PurePosixPath
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

PLAN="1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec"
FROZEN="090682ed711677a07c7eb65609395ad97ef978e8"
SEALED_SHA="34f33f0be0cf7c7149598807982d3b1e9e478682641815883e47eb2f2cdd0092"
ARMS=("native_baseline","native_cdea")
CASES=("boutique/service/53","boutique/service/54")


def read(path):
    return json.loads(path.read_bytes())


def unpack(sealed,tmp,secret):
    assert sha256(sealed.read_bytes()).hexdigest()==SEALED_SHA
    assert len(secret)>=16 and "\n" not in secret and "\r" not in secret
    archive=tmp/"trace.tar.gz"
    subprocess.run(["gpg","--homedir",str(tmp),"--batch","--no-tty","--pinentry-mode","loopback",
        "--passphrase-fd","0","--output",str(archive),"--decrypt",str(sealed)],
        input=(secret+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=50)
    dest=tmp/"verified"
    dest.mkdir()
    with tarfile.open(archive,"r:gz") as tar:
        members=tar.getmembers()
        assert len({m.name for m in members})==len(members)
        assert len(members)<100 and sum(m.size for m in members)<100_000_000
        for m in members:
            path=PurePosixPath(m.name)
            assert m.isfile() and not path.is_absolute() and ".." not in path.parts
            out=dest/path
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as f:
                f.write(tar.extractfile(m).read())
    manifest=read(dest/"archive-manifest.json")
    measured={p.relative_to(dest).as_posix():sha256(p.read_bytes()).hexdigest()
              for p in dest.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert measured==manifest["sha256"]
    assert manifest["complete_arms"]==manifest["planned_arms"]==4 and not manifest["missing"]
    return dest


def safe(value):
    return value if isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9_]{1,70}",value) else None


def typ(args):
    category=args.get("resource_type")
    return {"pod":"pods","deployment":"deployments","replicaset":"replicasets","service":"services",
            "node":"nodes","svc":"services"}.get(category,safe(category))


def signature(tool,args):
    # Compare exact arguments internally. Do not expose names or raw text.
    return tool,json.dumps(args|{"resource_type":typ(args)} if "resource_type" in args else args,sort_keys=True)


def paths(trace,kind):
    return [dict(tool=safe(row["action_name"]),kind=typ(row.get("action_input") or {}),
                 errored=bool(row.get("error")))
            for row in trace["steps"] if row["action_type"]==kind]


def for_case(root,case):
    replays={arm:root/case/arm for arm in ARMS}
    trace={arm:read(path/"trace.json") for arm,path in replays.items()}
    results={arm:read(path/"result.json") for arm,path in replays.items()}
    assert all(result["status"]=="accept" for result in results.values())
    assert all(data["stop_reason"]=="submit" for data in trace.values())
    cdea=replays["native_cdea"]
    ledger=read(cdea/"ledger.json")
    payload=read(cdea/"observations.json")
    for e,o in zip(ledger,payload,strict=True):
        assert e["step"]==o["step"] and e["tool"]==o["tool"] and e["args"]==o["arguments"]
        assert sha256((o["observation"] or "").encode()).hexdigest()==e["observation_sha256"]
    state=results["native_cdea"]["online_evidence"]
    indexed={a["ref"]:a for a in state["state"]["A"]}
    use={ref for frame in state["semantic_use"] for ref in frame["cited_cdea_refs"]}
    base_checks={signature(s["action_name"],s.get("action_input") or {})
                 for s in trace["native_baseline"]["steps"] if s["action_type"]=="tool"}
    emitted={a["read"]["receipt"]["step"]:a for a in read(cdea/"advice.json")
             if (a.get("read") or {}).get("receipt")}
    evidence_uses={}
    receipt_order={e["step"]:i for i,e in enumerate(ledger)}
    for new_ref,a in indexed.items():
        for change in a["effect"]["attributed"]:
            for witness in set(change["refs"]):
                if (witness!=new_ref and witness in receipt_order and
                        receipt_order[witness]<receipt_order[new_ref]):
                    evidence_uses.setdefault(witness,set()).add((new_ref,change["condition"]))
    automatic=[]
    for e in ledger:
        if e["step"]>=0:
            continue
        record=emitted[e["step"]]
        assert record["read"]["receipt"]==e
        s=indexed[e["step"]]
        effect=s["effect"]
        after=record.get("actual_diagnostic_effect",{})
        changes=[dict(axis=x["condition"],before=safe(x["before"]),after=safe(x["after"]),
                      refs=x["refs"]) for x in effect["attributed"]]
        automatic.append(dict(receipt=e["step"],tool=safe(e["tool"]),kind=typ(e["args"]),
            observed=e["status"]=="observed" and not e["error"],trigger=safe(record.get("trigger")),
            picked_role=safe((record.get("selected_basis") or {}).get("role")),
            paired_baseline_also_read=signature(e["tool"],e["args"]) in base_checks,
            effect=safe(effect["outcome"]),condition_changes=changes,
            credited_kinds=[safe(x) for x in s["contribution"]["kinds"]],
            needed_by_other_receipts=len(s["contribution"].get("dependent_refs",[])),
            witnessed_later=[dict(later_ref=ref,axis=axis)
                             for ref,axis in sorted(evidence_uses.get(e["step"],()))],
            declared_ml_with_actual_effect=sum(x["condition"] in ("M","L")
                                               for x in after.get("declared_candidate_matches",[])),
            structured_citation=e["step"] in use))
    return dict(case=case,
        native_paths={arm:paths(trace[arm],"tool") for arm in ARMS},
        internal_actions={arm:paths(trace[arm],"internal") for arm in ARMS},
        same_top1=results["native_baseline"]["predictions"][0]==results["native_cdea"]["predictions"][0],
        automatic_reads=automatic,
        model_calls={arm:results[arm]["model_calls"] for arm in ARMS})


def replay_service(root, plan, cases=CASES):
    """Check actual projected prompts with frozen replies, without scoring."""
    from types import SimpleNamespace as NS
    from cdea_placement_continuation_replay import native_sig, sig, ROOT, execute, privacy_guard
    privacy_guard(blind=True)
    summary=[]
    for case in cases:
        original=root/case/"native_cdea"
        responses=[json.loads(line) for line in (original/"model.jsonl").read_text().splitlines()]
        assert all(r["status"]=="received" and sha256(r["prompt"].encode()).hexdigest()==r["prompt_sha256"]
                   for r in responses)
        old=read(original/"result.json")
        trace=read(original/"trace.json")
        old_ledger=read(original/"ledger.json")
        new_prompts=[]
        def recorded(**params):
            r=responses[len(new_prompts)]
            new_prompts.append(params["messages"][0]["content"])
            assert params["model"]==plan["model"] and params["temperature"]==plan["temperature"]
            assert params["max_tokens"]==plan["settings"]["diagnostic_tokens"]
            return NS(id=r["response_id"],model=r["model"],
                choices=[NS(finish_reason=r["finish_reason"],message=NS(content=r["text"]))],
                usage=NS(model_dump=lambda **kw:r["usage"]))
        sdk=NS(chat=NS(completions=NS(create=recorded)))
        dst=root.parent/"replayed"/case/"native_cdea"
        result=execute(ROOT,case,dst,cdea=True,asrs=False,settings=plan["settings"],
              model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
              shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
        out=read(dst/"ledger.json")
        decisions=read(dst/"advice.json")
        assert len(new_prompts)==len(responses)==result["model_calls"]==old["model_calls"]
        assert result["status"]==old["status"] and result["predictions"]==old["predictions"]
        assert [native_sig(s) for s in read(dst/"trace.json")["steps"]]==[native_sig(s) for s in trace["steps"]]
        assert not read(dst/"reviews.json")
        before=[e for e in old_ledger if e["step"]<0]
        after=[e for e in out if e["step"]<0]
        assert [sig(e) for e in after]==[sig(e) for e in before[:len(after)]]
        assert [sig(e) for e in out if e["step"]>0]==[sig(e) for e in old_ledger if e["step"]>0]
        if before:
            assert len(after)>=3  # retain the complete archived binding chain
        frames=result["online_evidence"]["frames"]
        assert all(f["projection"] in p for f,p in zip(frames,new_prompts,strict=True))
        archived_reads=for_case(root,case)["automatic_reads"]
        basis={(d.get("read") or {}).get("receipt",{}).get("step"):safe(d.get("discovery_basis"))
               for d in decisions if (d.get("read") or {}).get("receipt")}
        details=[]
        for e in after:
            prefix=out[:out.index(e)]
            last=prefix[-1]
            name=e["args"].get("name")
            details.append(dict(discovery_basis=basis.get(e['step']),kind=typ(e["args"]),last_kind=typ(last["args"]),
                latest_named=bool(name and name==last["args"].get("name")),
                related_kinds=[typ(r["args"]) for r in prefix if name and r["args"].get("name")==name],
                triggered_after_binding=any(c["axis"]=="B" for r in archived_reads
                    if r["receipt"] in {x["step"] for x in prefix} for c in r["condition_changes"]),
                terminal_cohorts=sum(g["kind"]=="bound_local" for g in
                    result["online_evidence"]["state"]["candidate_sets"]["sets"])))
        roles=[dict(ref=hint["ref"],roles=[safe(r) for r in hint["roles"]],
                    basis=safe(record.get("discovery_basis")))
               for record in decisions for hint in record.get("discovery_log_roles",[])]
        summary.append(dict(case=case,details=details,log_roles=roles,
            prompt_bytes_before=sum(len(r["prompt"].encode()) for r in responses),
            prompt_bytes_after=sum(len(p.encode()) for p in new_prompts),original_auto=len(before),replayed_auto=len(after),
            deferred=sum(d["status"]=="deferred_uncorroborated_service_discovery" for d in decisions),
            template_rounds=[i for i,f in enumerate(frames,1) if '"selector_template_contrast"' in f["projection"]],
            projected_focus=sum('"local_evidence_focus"' in f["projection"] for f in frames),
            fixed_replies=len(responses),native_path_preserved=True))
    return summary


def main(sealed):
    secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE","")
    with TemporaryDirectory(prefix="route-readback-") as tmp:
        root=unpack(sealed,Path(tmp),secret)
        plan=read(root/"plan.json")
        assert plan["plan_id"]==PLAN and plan["code_revision"]==FROZEN
        assert sorted(x["case"] for x in plan["assignments"])==list(CASES)
        rows=[for_case(root,case) for case in CASES]
        assert [len(row["automatic_reads"]) for row in rows]==[4,0]
        if "--offline-replay" in sys.argv:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                summary=replay_service(root,plan)
            print("ROUTE_REPLAY "+json.dumps(summary),flush=True)
        print("ROUTE_READBACK "+json.dumps(dict(cases=rows,provider_calls=0,labels_read=0,
            scope="receipt_contribution_not_causal_effect_on_jra")),flush=True)

if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name,frame.lineno)
        sys.exit("Route readback integrity error: "+type(exc).__name__)
