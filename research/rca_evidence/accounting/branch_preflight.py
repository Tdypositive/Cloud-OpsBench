"""Run by the marker-triggered, read-only workflow. This entry point never dispatches or writes."""
import json
import os
from pathlib import Path
import subprocess
from branch_ledger import TARGET, validation_basis, batch_id, REPO, binding, paths, oid, approval, digest, fold, legacy, need


def git(*args):
    return subprocess.check_output(["git",*args],stderr=subprocess.DEVNULL)

def pinned(commit,path):
    return json.loads(git("show",commit+":"+path))

def preflight(repo,ref,attempt,actor,head,event):
    branch=binding(repo,ref,attempt);need(str(actor)=="150166460","wrong release actor")
    base=event.get("before"); need(oid(base,40) and oid(head,40) and event.get("after")==head and event.get("ref")==ref and event.get("forced") is False and event.get("deleted") is False,"invalid push")
    need(git("rev-parse",head+"^@").decode().splitlines()==[base],"not a one-commit fast-forward")
    home=paths(branch); touched=git("diff","--no-renames","--name-only",base,head).decode().splitlines()
    need(touched in ([home+"preflight-request.json"],[home+"live-request.json"]),"marker-only release required")
    marker=touched[0];mode="live" if marker==home+"live-request.json" else "offline"
    req=pinned(head,marker)
    if isinstance(req,dict) and req.get("mode")=="accounting-readback":
        need(mode=="offline" and req=={"schema":2,"owner":branch,"mode":"accounting-readback","parent":base},"readback must have only the four allowed fields on its own preflight marker")
        act=pinned(base,home+"activation.json");opening=pinned(base,home+"opening.json");journal=pinned(base,home+"journal.json")
        need(act["branch"]==branch and act["mode"]=="active" and act["limits"]=={"cumulative":(30_000_000 if branch==TARGET else None)} and oid(act["peer_genesis_commit"],40) and act["legacy_writer_retired"] is True,"unvalidated branch accounting")
        fold(journal,opening,branch,act["opening_sha256"])
        return {"status":"accounting-readback-only","source_commit":base,"plan":"","approval":"","owner":branch,"cutover":act["opening_sha256"],"cumulative_cap":act["limits"]["cumulative"],"registered_plans":len(act["authorized_plans"]),"journal_events":len(journal["events"]),"provider_calls":0,"writes":0}
    need(set(req)=={"schema","owner","mode","parent","plan","approval_sha256"} and req["schema"]==2 and req["mode"]==mode and req["parent"]==base and req["owner"]==branch and oid(req["plan"],64),"unapproved request envelope")
    manifest=pinned(base,home+"activation.json");cut=pinned(base,home+"opening.json");journal=pinned(base,home+"journal.json")
    need(manifest["mode"]=="active" and manifest["branch"]==branch and manifest["limits"]=={"cumulative":(30000000 if home.endswith("/validation/") else None)},"inactive or wrong activation")
    result=fold(journal,cut,branch,manifest["opening_sha256"])
    old=legacy(cut)[1];need(req["plan"] not in old and not any(e["kind"]=="claim" and e["plan"]==req["plan"] for e in journal["events"]),"historical/claimed plan")
    a=pinned(base,home+"approvals/"+req["plan"]+".json")
    need(approval(a,branch,req["plan"])==req["approval_sha256"],"unapproved budget binding")
    # For the target native dry run, execute the exact live checks without approving dispatch.
    if mode=="live" or (branch==TARGET and a["kind"]=="native" and "arm_token_cap" in a):
        need(oid(manifest["peer_genesis_commit"],40) and manifest["legacy_writer_retired"] is True,"two-branch cutover not approved")
        need(git("merge-base","--is-ancestor",a["source_commit"],base)==b"","source outside branch ancestry")
        election=manifest.get("validation_accounting_policy")
        if branch==TARGET:
            cap_mode,opening_debit=validation_basis(cut,manifest.get("validation_cap_qualification"),election)
            need(result["validation_accounting_mode"] in (None,cap_mode) and opening_debit+result["new_debit"]+a["reserve"]<=30_000_000,"remaining branch headroom inadequate or accounting basis changed")
        else:need(election is None,"foreign branch accounting election")
        need(a["study_id"] not in old and req["plan"]==batch_id(branch,a["auth_id"],a["study_id"]),"legacy study or unbound batch identity")
        record=manifest["authorized_plans"][req["plan"]]
        need(record["approval_sha256"]==req["approval_sha256"] and record["auth_id"]==a["auth_id"] and record["authority"] in ("specific-owner-grant","existing-standing-scope") and oid(record["reviewed_authority_ref"],64),"no prior reviewed authority for live release")
        need(branch!= "research/rca-selective-intervention-2026-12-17" or record["authority"]=="specific-owner-grant","selective requires a specific batch grant")
        need(record["calls"]==a["calls"] and record["batch_cap"]==a["batch_cap"] and record["source_commit"]==a["source_commit"],"approved batch scope differs from immutable registration")
        plan=pinned(base,home+"plans/"+req["plan"]+".json")
        need(plan["plan_id"]==req["plan"] and digest(plan)==a["plan_document_sha256"],"unexpected frozen plan document")
        need(a.get("on_clean_arm_cap")==record.get("on_clean_arm_cap")==plan.get("on_clean_arm_cap"),"unregistered arm continuation policy")
        if branch==TARGET and election is not None and a["kind"]=="native":
            need("arm_token_cap" in a and record.get("arm_token_cap")==a["arm_token_cap"]==plan.get("arm_token_cap"),"unbound per-diagnosis release limit")
        if a["kind"]=="fixed":need(oid(a["encrypted_input_sha256"],64),"no registered new encrypted input package")
        need(a["output_handling"]=="encrypted-new-run-only","no approved result handling")
    return {"status":("approved-live" if mode=="live" else "offline-preflight"),"source_commit":a["source_commit"],"approval":req["approval_sha256"],"owner":branch,"cutover":manifest["opening_sha256"],"plan":req["plan"],"provider_calls":0,"writes":0,"new_request_reservation":a["reserve"],"batch_cap":a["batch_cap"],"cap_occupancy_bound":result["conservative_cap_occupancy"]}

if __name__=="__main__":
    env=os.environ; ev=json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    result=preflight(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"],env["GITHUB_ACTOR_ID"],env["GITHUB_SHA"],ev)
    print(json.dumps(result,sort_keys=True))
    if "GITHUB_OUTPUT" in env:
        with open(env["GITHUB_OUTPUT"],"a",encoding="utf8") as f:
            for key in ("status","source_commit","plan","approval"):f.write(key+"="+result[key]+"\n")
