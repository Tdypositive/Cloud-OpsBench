"""Accounting-only branch journal v2. No model, credentials, or HTTP transport here."""
import copy
import hashlib
import json
import re
from branch_failure_stage import Stage,mark,transition_stage,reconciliation_started,reconciliation_finished

REPO = "Tdypositive/Cloud-OpsBench"
TARGET = "research/rca-evidence-validation-2026-12-14"
SELECT = "research/rca-selective-intervention-2026-12-17"
OWN = {TARGET: "validation", SELECT: "selective"}
CAP = {TARGET: 30_000_000, SELECT: None}
LEGACY = ".github/rca-pilot-ledger/continuous-20261214-1953.json"
DIR = ".github/rca-accounting/v2"
RESERVE = 1_385_024


class Denied(ValueError):
    pass

class _ArmQuotaOnly(Denied):
    """Internal fold error. Never treat an arbitrary exception as permission to continue."""

class CleanArmStop:
    """Produced only after checking a proposed reserve; no commit or HTTP has occurred."""
    __slots__=("head","plan","slot","index")
    def __init__(self,head,event):
        self.head=head;self.plan=event["plan"];self.slot=event["slot"];self.index=event["index"]


def need(ok, message):
    if not ok:
        raise Denied(message)


def canonical(obj):
    return (json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"))+"\n").encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def oid(x, n):
    return isinstance(x, str) and re.fullmatch("[0-9a-f]{"+str(n)+"}",x) is not None


def nat(x):
    return type(x) is int and x >= 0


def binding(repo, ref, attempt):
    need(repo == REPO and ref in ["refs/heads/"+a for a in OWN] and str(attempt) == "1", "unapproved repository, ref, or attempt")
    return ref[len("refs/heads/"):]


def paths(branch):
    need(branch in OWN, "unknown branch")
    return DIR+"/"+OWN[branch]+"/"


def legacy(cutover):
    """Reviewed digest binds summaries to the single frozen old blob; never re-open it here."""
    need(cutover.get("repo") == REPO and cutover.get("branch")==TARGET and cutover.get("path")==LEGACY, "wrong historical source")
    need(oid(cutover["commit"],40) and oid(cutover["blob"],40), "unbound historical source")
    out={b:{"debit":0,"open":0} for b in [TARGET,SELECT,"unknown"]}
    seen_plans=set(); rows=0
    for i,x in enumerate(cutover["batches"]):
        need(x["index"]==i and nat(x["rows"]) and nat(x["settled_debit"]) and nat(x["open_count"]) and nat(x["open_debit"]),"invalid historical projection")
        need(x["open_count"]<=x["rows"] and x["open_debit"]==x["open_count"]*RESERVE, "invalid prior reservation")
        need((x["settled_debit"]==0) if x["rows"]==x["open_count"] else (0<x["settled_debit"]<=(x["rows"]-x["open_count"])*RESERVE),"invalid prior confirmed occupancy")
        owner=x["owner"]; need(owner in out, "invalid historical attribution")
        plan=x["plan"]; need(oid(plan,64), "unidentified historical plan; release blocked")
        if owner!="unknown":
            need(isinstance(x["run"],str) and x["run"].isdigit() and oid(x["workflow_commit"],40) and oid(x["binding_record"],64),"unproved run/plan attribution")
        # An old plan may recur across real old rows. Keep all debits; block the plan once.
        seen_plans.add(plan); rows+=x["rows"];out[owner]["debit"]+=x["settled_debit"]+x["open_debit"];out[owner]["open"]+=x["open_debit"]
    need(rows==cutover["row_count"] and sum(v["debit"] for v in out.values())==cutover["conservative_total"] and sum(v["open"] for v in out.values())==cutover["open_total"],"legacy completeness mismatch")
    return out,seen_plans


def verified_cap_bound(cutover,proof):
    if proof is None:return None
    totals,_=legacy(cutover)
    need(proof["cutoff_blob"]==cutover["blob"] and proof["opening_sha256"]==digest(cutover) and oid(proof["review_record"],64) and nat(proof["upper"]) and proof["upper"]>=totals[TARGET]["debit"]+totals["unknown"]["debit"],"unverified target historical upper bound")
    return proof["upper"]


# This is an explicit owner accounting election, not a provider invoice or historical
# transport proof. Pin the reviewed public record so changing the opening, amount or
# decision in a mutable activation cannot silently change the meaning of prior claims.
OWNER_LEDGER_ELECTION = {
    "schema": 1,
    "mode": "owner-elected-conservative-experiment-ledger",
    "repository": "Tdypositive/Cloud-OpsBench",
    "owner": "research/rca-evidence-validation-2026-12-14",
    "opening_sha256": "a0093d317edf71c639b76921ee12e55938ce2c1784e7556c88246b6d76593419",
    "opening_debit": 5683894,
    "cumulative_limit": 30000000,
    "decision_receipt_sha256": "b23c286f339c1cebaaf679accfdd28278af92014cde21d5f757fe729866d2e7f"
}

def validation_basis(cutover, proof, election):
    if election is None:
        bound=verified_cap_bound(cutover,proof)
        need(bound is not None,"validation historical cap basis unavailable")
        return "verified-historical-upper",bound
    need(proof is None and digest(election)==digest(OWNER_LEDGER_ELECTION),"unrecognized or ambiguous ledger election")
    need(election["opening_sha256"]==digest(cutover) and election["cumulative_limit"]==CAP[TARGET],"wrong elected opening or limit")
    totals,_=legacy(cutover)
    debit=totals[TARGET]["debit"]+totals["unknown"]["debit"]
    need(debit==election["opening_debit"],"elected opening debit mismatch")
    return election["mode"],debit


def empty(branch, cutover, trusted_digest):
    need(digest(cutover)==trusted_digest and branch in OWN,"unapproved opening")
    legacy(cutover)
    return {"schema":2,"repo":REPO,"owner":branch,"opening":trusted_digest,"events":[]}


def approval(a,branch,plan):
    need(a["owner"]==branch and a["repo"]==REPO and a["plan"]==plan and oid(plan,64),"wrong approval or plan")
    need(oid(a["source_commit"],40) and oid(a["auth_id"],64),"unbound authorization")
    need(nat(a["calls"]) and a["calls"]>0 and nat(a["batch_cap"]) and a["batch_cap"]>0 and a["reserve"]==RESERVE,"invalid batch scope")
    slots=a["slots"]; need(isinstance(slots,list) and len(slots)==a["calls"] and all(oid(x,64) for x in slots),"frozen billable requests or arm slots required")
    need(a["kind"] in ("fixed","native") and a["model"]=="qwen3.8-flash" and type(a["timeout"]) is int and 0<a["timeout"]<=300,"invalid release scope")
    if a["kind"]=="fixed": need(len(set(slots))==len(slots),"duplicate frozen request")
    if "arm_token_cap" in a:
        need(a["kind"]=="native" and nat(a["arm_token_cap"]) and RESERVE<=a["arm_token_cap"]<=a["batch_cap"],"invalid per-diagnosis reservation cap")
    if "on_clean_arm_cap" in a:
        need(branch==TARGET and a["kind"]=="native" and "arm_token_cap" in a and a["on_clean_arm_cap"]=="seal-arm-continue-frozen-order","invalid clean arm stop policy")
    need(oid(a["study_id"],64),"missing study identity")
    return digest(a)


def batch_id(branch,authorization,study):
    return digest({"schema":2,"domain":"billable-batch","owner":branch,"authorization":authorization,"study":study})


def fold(doc,cutover,branch,opening):
    need(doc.get("schema")==2 and doc.get("repo")==REPO and doc.get("owner")==branch and doc.get("opening")==opening and digest(cutover)==opening,"changed or foreign opening")
    totals,old=legacy(cutover); used={}; plans={}; owners={}; held={}; seen_receipts=set(); authids=set(); request_ids=set()
    historic=totals[branch]["debit"]+(totals["unknown"]["debit"] if branch==TARGET else 0)
    active_basis=None; arm_debits={}
    for e in doc["events"]:
        kind=e["kind"];p=e["plan"];r=e["run"]
        need(oid(p,64) and p not in old and isinstance(r,str) and r.isdigit(),"historical or malformed plan/run")
        if kind=="claim":
            a=e["approval"]; approval(a,branch,p);need(a["study_id"] not in old,"retired legacy study/plan")
            if branch==TARGET:
                basis=validation_basis(cutover,e.get("cap_qualification"),e.get("accounting_election"))
                need(active_basis is None or basis==active_basis,"changed prior validation accounting basis")
                if e.get("accounting_election") is not None and a["kind"]=="native":
                    need("arm_token_cap" in a,"missing per-diagnosis cap under the elected validation budget")
                active_basis=basis;historic=basis[1]
            else:need(e.get("accounting_election") is None,"foreign branch accounting election")
            need(p not in plans and r not in owners and a["auth_id"] not in authids,"approval, plan or run replay")
            plans[p]=a; owners[r]=p;authids.add(a["auth_id"]);used[p]=0;continue
        need(p in plans and owners.get(r)==p, "unclaimed plan or wrong run")
        a=plans[p]; idx=e["index"]; need(nat(idx) and idx<a["calls"],"request outside approved set")
        key=(p,idx);arm_key=(p,a["slots"][idx])
        if kind=="reserve":
            need(key not in held and oid(e["request"],64) and (p,e["request"]) not in request_ids and e["slot"]==a["slots"][idx],"duplicate or unbound request")
            if a["kind"]=="fixed":need(e["request"]==e["slot"],"wrong fixed payload")
            request_ids.add((p,e["request"]))
            need(branch!=TARGET or active_basis is not None,"no registered validation accounting basis")
            used[p]+=a["reserve"]
            need(used[p]<=a["batch_cap"] and (CAP[branch] is None or historic+sum(used.values())<=CAP[branch]),"batch or branch cap")
            if "arm_token_cap" in a:
                # Slot = H(scientific plan, case, arm), repeated for that worker's calls.
                # Accumulate settlements AND unresolved reservations; never pool diagnoses.
                arm_debits[arm_key]=arm_debits.get(arm_key,0)+a["reserve"]
                if arm_debits[arm_key]>a["arm_token_cap"]:raise _ArmQuotaOnly("individual diagnosis reservation limit")
            held[key]=[e["request"],False]
        elif kind=="settle":
            need(key in held and held[key]==[e["request"],False],"missing/mismatched hold or second settlement")
            billed=e["debit"];receipt=e["receipt"]
            need(type(billed) is int and 0<billed<=a["reserve"] and oid(receipt,64) and receipt not in seen_receipts,"invalid or duplicate receipt")
            held[key][1]=True;seen_receipts.add(receipt);used[p]+=billed-a["reserve"]
            if "arm_token_cap" in a:arm_debits[arm_key]+=billed-a["reserve"]
        else:raise Denied("unknown journal event")
    return {"new_debit":sum(used.values()),"legacy_owned":totals[branch]["debit"],"legacy_unknown":totals["unknown"]["debit"],"conservative_cap_occupancy":historic+sum(used.values()),"historical_bound_certified":branch!=TARGET or (active_basis is not None and active_basis[0]=="verified-historical-upper"),"validation_accounting_mode":active_basis[0] if active_basis is not None else None,"open_new":sum(not x[1] for x in held.values())*RESERVE}


def transition(store, branch, expected, e, cutover, opening, *, clean_stop=False):
    """store.read_at is pinned to the exact commit; store.commit is ref-level CAS, not blob CAS."""
    transition_stage(e,0)
    path=paths(branch)+"journal.json"; previous=store.read_at(branch,expected,path)
    prior=fold(previous,cutover,branch,opening) # malformed history is always fatal
    if e["kind"]=="claim":
        if branch==TARGET:
            act=store.read_config_at(branch,expected,paths(branch)+"activation.json")
            need(act.get("validation_cap_qualification")==e.get("cap_qualification") and act.get("validation_accounting_policy")==e.get("accounting_election"),"unregistered validation accounting basis")
        need(store.read_config_at(branch,expected,paths(branch)+"approvals/"+e["plan"]+".json")==e["approval"],"unapproved batch")
    after=copy.deepcopy(previous);after["events"].append(e)
    try:fold(after,cutover,branch,opening)
    except _ArmQuotaOnly:
        if not clean_stop or e["kind"]!="reserve":raise
        mark(Stage.RESERVE_CLEAN_CAP_CHECK)
        claim=[x for x in previous["events"] if x["plan"]==e["plan"] and x["kind"]=="claim"]
        need(branch==TARGET and len(claim)==1 and claim[0]["approval"].get("on_clean_arm_cap")=="seal-arm-continue-frozen-order","arm continuation not granted")
        need(prior["open_new"]==0 and store.current_head(branch)==expected,"uncertain journal; cannot close arm")
        return CleanArmStop(expected,e) # before store.commit, never a transport/settlement error
    transition_stage(e,1)
    new=store.commit(branch,expected,path,after)
    transition_stage(e,2)
    need(oid(new,40) and store.read_at(branch,new,path)==after,"unconfirmed write; never dispatch or retry")
    return new


def guarded_once(store, *, branch, expected, plan, run, index, slot, request_id, cutover, opening, actual, check, retain, clean_stop=False):
    """Send at most once; a later settle-only reconciliation may use a retained verified receipt."""
    common={"run":run,"plan":plan,"index":index,"request":request_id}
    h=transition(store,branch,expected,{"kind":"reserve","slot":slot,**common},cutover,opening,clean_stop=clean_stop)
    if isinstance(h,CleanArmStop):return h,None
    mark(Stage.PROVIDER_SDK)
    reply=actual()
    receipt,debit=check(reply)
    mark(Stage.RECEIPT_BOUNDS)
    need(oid(receipt,64) and type(debit) is int and 0<debit<=RESERVE,"invalid receipt; hold remains")
    event={"kind":"settle",**common,"debit":debit,"receipt":receipt}
    # Save only a small non-secret receipt record BEFORE the CAS. No response/prompt content.
    mark(Stage.RETAIN)
    retain(branch,h,event)
    try:h=transition(store,branch,h,event,cutover,opening)
    except Exception:
        # The provider reply was verified and retained above. At most one ledger-only
        # read/reconciliation; never call actual() during recovery.
        receipt_record={"branch":branch,"reservation_commit":h,"confirmed":event,"opening":opening}
        reconciliation_started()
        tail=store.current_head(branch)
        h=settle_only(store,branch=branch,expected=tail,record=receipt_record,cutover=cutover,opening=opening,verify_record=lambda r:r==receipt_record)
        # Repair only the verified receipt, never re-send. The opt-in experiment
        # closes on *any* ambiguous/racing CAS, even if settlement is now known.
        if clean_stop:
            mark(Stage.RECONCILED_CLOSE)
            raise Denied("settlement needed reconciliation; close batch") from None
        reconciliation_finished()
    return h,reply

def settle_only(store,*,branch,expected,record,cutover,opening,verify_record):
    """One conditional settlement, never a provider call. Runtime must independently verify receipt provenance."""
    mark(Stage.RECOVERY_VALIDATE)
    need(record["branch"]==branch and record["opening"]==opening and oid(record["reservation_commit"],40),"foreign receipt journal")
    event=record["confirmed"];need(event["kind"]=="settle" and verify_record(record) is True,"not a verified retained receipt")
    path=paths(branch)+"journal.json";reserve_doc=store.read_at(branch,record["reservation_commit"],path);fold(reserve_doc,cutover,branch,opening)
    last=reserve_doc["events"][-1];keys=("run","plan","index","request")
    need(last["kind"]=="reserve" and all(last[k]==event[k] for k in keys),"receipt not anchored to prior hold")
    cur=store.read_at(branch,expected,path);fold(cur,cutover,branch,opening)
    need(cur["events"][:len(reserve_doc["events"])]==reserve_doc["events"],"historical hold changed")
    if event in cur["events"][len(reserve_doc["events"]):]:return expected
    return transition(store,branch,expected,event,cutover,opening)
