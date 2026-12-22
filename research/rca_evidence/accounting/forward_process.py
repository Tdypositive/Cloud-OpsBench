"""R1 prospective, optional process measurement. No I/O, model, scorer, filesystem or secrets.
Inputs: already verified current-run dictionaries only, via a trusted external one-run supervisor.
There is deliberately NO archive loader, shell/CLI entry point, mark-complete logic or logging.
Only summarize() is a public result. Never publish inputs, errors, intermediate keys or hashes.
"""
from hashlib import sha256
import json
from collections import Counter

ARM = ("native_baseline", "native_cdea")
STATUS = ("completed", "unstarted", "interrupted", "capped_before_send", "missing")
FAM = ("resource", "telemetry", "topology_connectivity", "source_config", "other")
FAMILY = dict.fromkeys(("DescribeResource", "GetResources", "GetPodStatus"), "resource")
FAMILY.update(dict.fromkeys(("GetAlerts","GetErrorLogs","GetRecentLogs","GetMetrics","CheckNodeServiceStatus"), "telemetry"))
FAMILY.update(dict.fromkeys(("GetServiceDependencies","CheckServiceConnectivity"), "topology_connectivity"))
FAMILY.update(dict.fromkeys(("GetSourceCode","ListCodeFiles","GetAppYAML","GetClusterConfiguration"), "source_config"))
MARK = "\n\n## Recorded CDEA automatic observations\n"
BINS = ("round_1_3", "round_4_8", "round_9_plus", "not_observed", "unavailable")
def bin_round(i): return BINS[0] if i<=3 else BINS[1] if i<=8 else BINS[2]
def H(s): return sha256(s.encode()).hexdigest()
def canon(x): return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",",":"),allow_nan=False)
def need(v):
    if not v: raise ValueError("process_audit_unavailable")
def count_int(n):return type(n) is int and n>=0
def unique_json(pairs):
    d={}
    for k,v in pairs:need(k not in d); d[k]=v
    return d
def descriptor(z):
    return (z["tool"],canon(z["arguments"]),H(z["observation"]))
def observable(row):
    return row.get("status")=="observed" and not row.get("error") and isinstance(row.get("observation"),str) and bool(row["observation"].strip())
def scope_row(a,b):
    return a["tool"]==b["tool"] and canon(a["arguments"])==canon(b["arguments"]) and a["observation"]==b["observation"]
def stats():
    return {"native_tool_executions":0, "automatic_tool_executions":0, "cdea_owned_automatic":0, "automatic_owner_unbound":0, "native_reuse_without_new_execution":0,
            "native_blocked_before_tool":0,"execution_by_family":dict.fromkeys(FAM,0),"verified_requests":0,
            "new_automatic_receipts_delivered":0,"first_auto_delivery":dict.fromkeys(BINS,0), "first_validator_linked_auto_delivery":dict.fromkeys(BINS,0),
            "first_delivery_response_action":dict.fromkeys(("tool","submit","internal_or_other"),0),
            "existing_validator_linkage":dict.fromkeys(("changing_auto_receipts","eligible_values_missing"),0),
            "same_response_receipt_citation":dict.fromkeys(("explicit_bound","no_explicit_bound","unknown"),0),
            "first_cited_auto_response_action":dict.fromkeys(("tool","submit","internal_or_other"),0)}
def _arm(blob,arm,plan,case,model):
    trace,execution,summary,req=map(blob.__getitem__,("trace","execution","result","requests"))
    need(execution["arm"]==arm and execution["plan_id"]==plan and execution["fixture"] is False and
         summary["case"]==case and summary["asrs"] is False and summary["cdea"] is (arm==ARM[1]) and trace["metadata"]["model_name"]==model)
    need(trace["case_id"]==case.rsplit("/",1)[-1] and execution["asrs"] is False and execution["cdea"] is summary["cdea"])
    steps=trace["steps"]; st=stats(); rows={}
    need(0<len(steps)==len(req)==summary["model_calls"]<=500)
    need([x["step_id"] for x in steps]==list(range(1,len(steps)+1)) and
         all(type(x["step_id"]) is int for x in steps))
    reads={x["step_id"]:x for x in steps if x["action_type"]=="tool"}
    blocked={i for i,z in reads.items() if z.get("error")=="Shared tool budget exhausted"} if arm==ARM[1] else set()
    st["native_reuse_without_new_execution"]=sum(z["action_type"]=="internal" and z.get("action_name")=="ReuseObservation" for z in steps)
    st["native_blocked_before_tool"]=len(blocked);st["native_tool_executions"]=len(reads)-len(blocked)
    for i,z in reads.items():
        if i in blocked:continue
        raw=z.get("observation")
        if not isinstance(raw,str): raw="" if raw is None else canon(raw)
        rows[i]=dict(tool=z["action_name"],arguments=z["action_input"],observation=raw,error=z.get("error"))
    captures=[];key_receipts=set();linked_evidence_available=False;sf=None
    if arm==ARM[1]:
        obs,led=blob["observations"],blob["ledger"];need(len(obs)==len(led) and len(obs)<=1000)
        need(all(type(z["step"]) is int and z["step"]!=0 for z in obs))
        need(len({z["step"] for z in obs})==len(obs) and {z["step"] for z in obs if z["step"]>0 and z["step"] not in blocked}==set(rows))
        for o,j in zip(obs,led,strict=True):
            k=o["step"];need(type(j["step"]) is int and (k,o["tool"],canon(o["arguments"]),o["status"],o.get("error"),H(o["observation"]))==
                (j["step"],j["tool"],canon(j["args"]),j["status"],j.get("error"),j["observation_sha256"]) and o["observation_sha256"]==j["observation_sha256"])
            if k in blocked:continue
            if k>0:need(scope_row(rows[k],o) and rows[k]["error"]==o.get("error"))
            rows[k]=o
        neg={k for k in rows if k<0};st["automatic_tool_executions"]=len(neg)
        owned=set()
        for a in blob["advice"]:
            if a.get("status")!="read":continue
            rec=a["read"];e=rec["receipt"];k=e["step"]
            need(k in neg-owned and e==led[[j["step"] for j in led].index(k)] and rec["status"]=="read" and rec["action"]=={"tool":e["tool"],"arguments":e["args"]})
            owned.add(k)
        st["cdea_owned_automatic"]=len(owned);st["automatic_owner_unbound"]=len(neg-owned)
        online=summary["online_evidence"];captures=online["frames"];need(len(steps)==len(captures) and captures[0]["prefix"]==0)
        acts=online["state"]["A"];need(online["state"]["E"]==[z["step"] for z in led] and len(acts)==len(led))
        for a,e in zip(acts,led,strict=True):
            r=e["step"];need((a["ref"],a["tool"],a["status"],a["sha256"])==(r,e["tool"],e["status"],e["observation_sha256"]))
            if r not in owned or not observable(rows[r]):continue
            # This is an existing validator's view, not independent truth. Missing effects are not negatives.
            if "effect" not in a or not isinstance(a["effect"].get("attributed"),list):
                st["existing_validator_linkage"]["eligible_values_missing"]+=1;continue
            if any(x.get("condition") in ("M","L","X") and x.get("after") in ("supported","refuted") and r in x.get("refs",[]) for x in a["effect"]["attributed"]):
                key_receipts.add(r)
        st["existing_validator_linkage"]["changing_auto_receipts"]=len(key_receipts)
        shadow=online.get("semantic_shadow",{})
        sf=shadow.get("frames")
        if sf is not None:need(len(sf)==len(steps))
    if arm==ARM[0]:need(st["native_reuse_without_new_execution"]==0)
    need(len(rows)==summary["tools"] and count_int(summary["tools"]) and sum((st["native_tool_executions"],st["automatic_tool_executions"]))==summary["tools"])
    for o in rows.values():st["execution_by_family"][FAMILY.get(o["tool"],"other")]+=1
    delivered={};cited={};old_prefix=0;uncertain_citations=set();observed_frames=0
    for i,(q,s) in enumerate(zip(req,steps,strict=True),1):
        p=q.get("prompt");need(type(q["round"]) is int and q["round"]==i and q["status"]=="received" and q["model"]==model and
            isinstance(p,str) and p==s.get("prompt") and q.get("prompt_sha256")==H(p))
        st["verified_requests"]+=1
        if not captures:continue
        prefix=captures[i-1]["prefix"];need(count_int(prefix) and old_prefix<=prefix<=len(led));old_prefix=prefix
        observed=led[:prefix];need(all(z["step"]<i for z in observed if z["step"]>0))
        prefix_neg=[z["step"] for z in observed if z["step"]<0]
        # A marker in arbitrary raw data is insufficient. Require the complete terminal block and the
        # exact prefix, not a substring or end-of-run receipts; decline if there are escaped/ambiguous markers.
        if prefix_neg:
            need(p.count(MARK)==1)
            arr=json.loads(p.split(MARK,1)[1],object_pairs_hook=unique_json)
            need(isinstance(arr,list) and all(type(o.get("ref")) is int for o in arr) and [o["ref"] for o in arr]==prefix_neg)
            for o in arr:
                need(set(o)=={"ref","tool","arguments","observation"} and scope_row(o,rows[o["ref"]]))
                if observable(rows[o["ref"]]) and o["ref"] not in delivered:
                    delivered[o["ref"]]=i
                    t=s["action_type"];st["first_delivery_response_action"][t if t in ("tool","submit") else "internal_or_other"]+=1
        else:need(MARK not in p)
        if not sf:continue
        fr=sf[i-1];need(fr["step"]==i and fr["prompt_sha256"]==q["prompt_sha256"])
        # True claim only for a frozen parser-admitted structured span with the same unique raw offsets,
        # tool, scope and return hash seen in this prompt; never inspect or output model reasoning.
        if not (fr.get("protocol_requested") is True and type(fr.get("offered_evidence_spans")) is int and fr["offered_evidence_spans"]>0 and fr.get("protocol_status") in ("submitted","explicit_empty")):
            uncertain_citations.update(set(delivered));continue
        for proposal in fr.get("proposals",[]):
            if proposal.get("status")!="citation_bound_semantics_unverified":continue
            for ci in proposal["citations"]:
                k=ci["ref"]
                if type(k) is not int or k not in prefix_neg:continue
                row=rows[k];start,end=ci["start"],ci["end"];raw=row["observation"];quote=ci["quote"]
                need(k in delivered and k in fr["visible_refs"] and type(start) is int and type(end) is int and
                     0<=start<end<=len(raw) and isinstance(quote,str) and bool(quote.strip()) and raw[start:end]==quote and
                     raw.find(quote)==start and raw.find(quote,start+1)==-1 and ci["observation_sha256"]==H(raw)
                     and ci["tool"]==row["tool"] and canon(ci["arguments"])==canon(row["arguments"]))
                token="ev_"+H(canon(["visible-evidence-span-v1",k,row["tool"],row["arguments"],H(raw),start,end,quote]))[:20]
                reply=q.get("text")
                if not isinstance(reply,str) or reply!=s.get("raw_model_output"):
                    uncertain_citations.add(k);continue
                menus=[v.split(": ",1)[1] for v in p.splitlines() if v.startswith("Visible evidence spans [ID, tool, excerpt]: ")]
                blocks=[v[len("Evidence-Proposals: "):] for v in reply.splitlines() if v.startswith("Evidence-Proposals: ")]
                if len(menus)!=1 or len(blocks)!=1:
                    uncertain_citations.add(k);continue
                menu=json.loads(menus[0],object_pairs_hook=unique_json);claims=json.loads(blocks[0],object_pairs_hook=unique_json)
                offered=sum(z==[token,row["tool"],quote] for z in menu)
                def matches(a):
                    want=[proposal.get(v) for v in ("object","mechanism","condition","direction")]
                    if isinstance(a,list):return a==want+[token,proposal.get("interpretation")]
                    return (isinstance(a,dict) and [a.get(v) for v in ("object","mechanism","condition","direction")]==want
                        and a.get("interpretation")==proposal.get("interpretation") and a.get("citations")==[{"span_id":token}])
                if offered!=1 or not isinstance(claims,list) or not any(matches(a) for a in claims):
                    uncertain_citations.add(k);continue
                if k not in cited:cited[k]=(i,s["action_type"])
        observed_frames+=1
    st["new_automatic_receipts_delivered"]=len(delivered)
    kd=[v for k,v in delivered.items() if k in key_receipts];st["first_validator_linked_auto_delivery"][bin_round(min(kd)) if kd else ("not_observed" if arm==ARM[1] and not st["existing_validator_linkage"]["eligible_values_missing"] else "unavailable")]=1
    st["first_auto_delivery"][bin_round(min(delivered.values())) if delivered else ("not_observed" if arm==ARM[1] else "unavailable")]=1
    cc=st["same_response_receipt_citation"]
    cc["explicit_bound"]=len(cited);left=set(delivered)-set(cited)
    cc["unknown"]=len(left) if observed_frames!=len(steps) else len(left & uncertain_citations)
    cc["no_explicit_bound"]=len(left)-cc["unknown"]
    for _,t in cited.values():st["first_cited_auto_response_action"][t if t in ("tool","submit") else "internal_or_other"]+=1
    # Exact returned evidence only, with its original args; not causal evidence and NOT a named user case.
    fingerprints={descriptor(r) for r in rows.values() if not r.get("error") and r.get("observation")}
    return st,fingerprints
def _plus(x,y):
    for k in x:
        if isinstance(x[k],dict):_plus(x[k],y[k])
        else:x[k]+=y[k]
def summarize(plan, planned, states, blobs, model):
    """Single known future batch, in memory. planned ordered cases; BOTH registered arms per case.
    states and blobs indexed by (case,arm); missing not complete. Source/run identity is attested
    outside this pure calculator; parsed input cannot grant authority or certify that identity.
    No untrusted strings, service identifiers, row-level detail or digests in the returned object.
    """
    if not (isinstance(planned,(list,tuple)) and 0<len(planned)<=64 and len(planned)==len(set(planned))
            and isinstance(plan,str) and len(plan)==64):raise ValueError("invalid planned shape")
    keys={(case,arm) for case in planned for arm in ARM}
    if not set(states)<=keys or not set(blobs)<=keys:raise ValueError("foreign arm")
    arms={a:{"status":dict.fromkeys(STATUS,0),"audit_complete":0,"audit_unavailable":0,"measurements":stats()} for a in ARM}
    pairs=dict(planned=len(planned),comparable=0,not_comparable=0,common_exact_reads=0,observed_only_original=0,observed_only_cdea=0)
    for case in planned:
        sets={}
        for arm in ARM:
            bucket=arms[arm];k=(case,arm);state=states.get(k,"missing");need(state in STATUS)
            bucket["status"][state]+=1
            if state!="completed":continue
            try:counts,seen=_arm(blobs[k],arm,plan,case,model)
            except (ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,AttributeError):
                bucket["audit_unavailable"]+=1;continue
            _plus(bucket["measurements"],counts);sets[arm]=seen;bucket["audit_complete"]+=1
        if len(sets)!=2:pairs["not_comparable"]+=1;continue
        orig,cdea=(sets[a] for a in ARM)
        pairs["comparable"]+=1;pairs["common_exact_reads"]+=len(orig&cdea)
        pairs["observed_only_original"]+=len(orig-cdea);pairs["observed_only_cdea"]+=len(cdea-orig)
    return {"schema":"r1_forward_process_v1","scope":"completed_auditable_only","planned_arms":len(keys),"arms":arms,"pairs":pairs}
