"""Trusted parent-side allowlist for R1 prospective process summaries, schema v1.
No I/O, no external imports. cases and (case,arm):state are TRUSTED parent context.
Only validate plain JSON containers from a size-limited duplicate-key-rejecting decoder.
No values or identifiers in failures. True on success; ValueError for every bad shape.
"""
_ARMS=("native_baseline","native_cdea")
_ST=("completed","unstarted","interrupted","capped_before_send","missing")
_FAM=("resource","telemetry","topology_connectivity","source_config","other")
_BIN=("round_1_3","round_4_8","round_9_plus","not_observed","unavailable")
_ACT=("tool","submit","internal_or_other")
_LK=("changing_auto_receipts","eligible_values_missing")
_CT=("explicit_bound","no_explicit_bound","unknown")
_FIELDS=("native_tool_executions","automatic_tool_executions","cdea_owned_automatic","automatic_owner_unbound",
 "native_reuse_without_new_execution","native_blocked_before_tool","verified_requests","new_automatic_receipts_delivered")
_SUB={"execution_by_family":_FAM,"first_auto_delivery":_BIN,"first_validator_linked_auto_delivery":_BIN,
 "first_delivery_response_action":_ACT,"existing_validator_linkage":_LK,"same_response_receipt_citation":_CT,
 "first_cited_auto_response_action":_ACT}
_PAIRS=("planned","comparable","not_comparable","common_exact_reads","observed_only_original","observed_only_cdea")
def fail():raise ValueError("process summary rejected")
def check(v):
    if not v:fail()
def exact(d,keys):check(type(d) is dict and all(type(k) is str for k in d) and set(d)==set(keys))
def num(x,limit):check(type(x) is int and 0<=x<=limit)
def numbers(d,keys,limit):
    exact(d,keys)
    for k in keys:num(d[k],limit)
def validate_public(out,cases,states):
    check(type(cases) in (tuple,list) and 0<len(cases)<=64 and all(type(c) is str and 0<len(c)<=256 for c in cases) and len(set(cases))==len(cases))
    n=len(cases);allowed={(c,a) for c in cases for a in _ARMS}
    check(type(states) is dict and all(type(k) is tuple and len(k)==2 and all(type(v) is str for v in k)
        and k in allowed and type(v) is str and v in _ST for k,v in states.items()))
    exact(out,("schema","scope","planned_arms","arms","pairs"))
    check(type(out["schema"]) is str and out["schema"]=="r1_forward_process_v1" and
          type(out["scope"]) is str and out["scope"]=="completed_auditable_only")
    num(out["planned_arms"],128);check(out["planned_arms"]==2*n);exact(out["arms"],_ARMS)
    valid=[];totalreads=[];completed=[]
    for arm in _ARMS:
        b=out["arms"][arm];exact(b,("status","audit_complete","audit_unavailable","measurements"))
        numbers(b["status"],_ST,n);exp={k:0 for k in _ST};comp=set()
        for c in cases:
            status=states.get((c,arm),"missing");exp[status]+=1
            if status=="completed":comp.add(c)
        check(b["status"]==exp);completed.append(comp)
        ok=b["audit_complete"];bad=b["audit_unavailable"];num(ok,len(comp));num(bad,len(comp));check(ok+bad==len(comp));valid.append(ok)
        m=b["measurements"];exact(m,set(_FIELDS)|set(_SUB))
        # Scope is the frozen two-arm scientific source: <=200 native tools AND <=200 model calls per arm.
        bound=200*ok
        for k in _FIELDS:num(m[k],bound)
        for k,keys in _SUB.items():numbers(m[k],keys,ok if k in ("first_auto_delivery","first_validator_linked_auto_delivery") else bound)
        nat,auto=m["native_tool_executions"],m["automatic_tool_executions"];req=m["verified_requests"]
        total=nat+auto;check(total<=bound and total==sum(m["execution_by_family"].values()));totalreads.append(total)
        check(ok<=req and nat+m["native_reuse_without_new_execution"]+m["native_blocked_before_tool"]<=req)
        owned=m["cdea_owned_automatic"];check(owned+m["automatic_owner_unbound"]==auto)
        lk=m["existing_validator_linkage"];check(sum(lk.values())<=owned)
        sent=m["new_automatic_receipts_delivered"];check(sent<=auto)
        ct=m["same_response_receipt_citation"];check(sum(ct.values())==sent)
        da=m["first_delivery_response_action"];ca=m["first_cited_auto_response_action"]
        check(sum(da.values())==sent and sum(ca.values())==ct["explicit_bound"])
        a=m["first_auto_delivery"];k=m["first_validator_linked_auto_delivery"];check(sum(a.values())==sum(k.values())==ok)
        if arm==_ARMS[0]:
            check(auto==m["native_reuse_without_new_execution"]==m["native_blocked_before_tool"]==0
                  and a["unavailable"]==k["unavailable"]==ok)
        else:
            check(a["unavailable"]==0 and k["unavailable"]<=lk["eligible_values_missing"])
        ah=ok-a["not_observed"]-a["unavailable"];kh=ok-k["not_observed"]-k["unavailable"]
        check(ah<=sent<=200*ah and kh<=lk["changing_auto_receipts"] and kh<=ah)
        # On a given case a delivered validator-linked receipt cannot precede the first delivery of ANY receipt.
        for stop in (1,2,3):check(sum(k[z] for z in _BIN[:stop])<=sum(a[z] for z in _BIN[:stop]))
        for hist in (a,k):check(req>=ok+3*hist["round_4_8"]+8*hist["round_9_plus"])
    p=out["pairs"];numbers(p,_PAIRS,200*n)
    check(p["planned"]==n and p["comparable"]+p["not_comparable"]==n)
    both=len(completed[0]&completed[1])
    min_on_both=[max(0,si-(len(ci)-both)) for si,ci in zip(valid,completed)]
    q=p["comparable"];check(max(0,sum(min_on_both)-both)<=q<=min(both,*valid))
    common=p["common_exact_reads"]
    check(common+p["observed_only_original"]<=min(200*q,totalreads[0]) and
          common+p["observed_only_cdea"]<=min(200*q,totalreads[1]))
    return True
