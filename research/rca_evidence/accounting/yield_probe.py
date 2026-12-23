"""New opt-in only. Closed-worker, no-I/O, no model, no answer labels; result is anonymous."""
import json, re
import forward_process as f
from scope_contrast import frame, manifest_target, manifest, noun
from yield_public import blank, validate, USE, empty_usage

STATE="\n\n## CDEA evidence update\n"
END="Action Input: <the strict JSON object specified in Final Diagnosis Output Requirement>\n"
def need(v):
    if not v: raise ValueError()
def same(a,b): return f.canon(a)==f.canon(b)
def returned(step):
    return (step["action_name"],step["action_input"],step.get("observation"),step.get("error"))
def chosen(s,text):
    # Positive pointer to one unambiguous action/argument pair; a repeated or formatted block stays unknown.
    ls=text.splitlines()
    acts=[v for v in ls if v.startswith("Action: ")]
    argv=[v for v in ls if v.startswith("Action Input: ")]
    if len(acts)!=1 or len(argv)!=1:return False
    try:return acts[0][8:]==s["action_name"] and same(json.loads(argv[0][14:],object_pairs_hook=f.unique_json),s["action_input"])
    except (ValueError,TypeError):return False
def bound(blob,arm,plan,case,model):
    f._arm(blob,arm,plan,case,model)
    st=blob["trace"]["steps"];qs=blob["requests"];c=arm==f.ARM[1]
    need(0<len(qs)<=200)
    ids=set()
    rows={s["step_id"]:returned(s) for s in st if s["action_type"]=="tool"}
    for q,s in zip(qs,st,strict=True):
        rid=q["response_id"];txt=q["text"];need(type(rid)is str and 0<len(rid)<=512 and rid not in ids and type(txt)is str and
            (txt if c else txt.strip())==s["raw_model_output"]);ids.add(rid)
    return st,qs,rows
def number(x):return type(x)is int and x>=0
def parsed(row,q):
    block=row["projection"];pr=q["prompt"];need(pr.count(END)==1)
    tail=pr.split(END)[1]
    if not block:
        need(row["prefix"]==0 and row["mode"]=="initial" and row["synthesis_handoff"] is False and STATE not in pr);return {}
    need(type(block)is str and block.startswith(STATE) and pr.count(STATE)==1 and tail.count(block)==1)
    txt=block[len(STATE):];x,n=json.JSONDecoder(object_pairs_hook=f.unique_json).raw_decode(txt)
    need(type(x)is dict and x["mode"]==row["mode"])
    if "optional_prerequisite" in x:
        need(n==len(txt) and tail.startswith(block) and txt==json.dumps(x,separators=(",",":"),allow_nan=False))
    return x
def tup(o):return (o["tool"],o["arguments"],o["observation"],o.get("error") or (o["status"]!="observed"))
def section_field(raw,k):
    vals=re.findall(r'(?m)^'+k+r':[ \t]*([^\s]+)[ \t]*$',raw);need(len(vals)==1 and noun(vals[0]));return vals[0]
def depanchor(row):
    t,a,raw,err=row
    if (err or t!="DescribeResource" or str(a.get("resource_type")).lower() not in ("deploy","deployment","deployments")
        or not isinstance(raw,str) or len(raw)>524288):return None
    try:
        ns,app=section_field(raw,"Namespace"),section_field(raw,"Name")
        if a.get("namespace")==ns and a.get("name")==app:return ns,app
    except (ValueError,TypeError):pass
def clean_template(row,key):
    t,a,raw,err=row;route=manifest_target(t,a)
    if not route or route[0]!=key[1] or (route[1] is not None and route[1]!=key[0]):return False
    if err:return None
    m=manifest(raw,key[1]);return None if not m else m[:2]==key
def run(c,case,plan,model,data=None):
    st,qs,rows=data if data is not None else bound(c,f.ARM[1],plan,case,model);on=c["result"]["online_evidence"]
    fs=on["frames"];ds=on["interventions"];es=on["state"]["A"];obs=c["observations"]
    need(len(fs)==len(ds)==len(qs));d=blank();offers=[];broad=0;last=0
    for i,(q,fr,iv) in enumerate(zip(qs,fs,ds,strict=True),1):
        x=parsed(fr,q);pre=fr["prefix"]
        need(type(iv["request_step"]) is int and iv["request_step"]==i and iv["mode"] in ("yield","ordinary") and type(iv["reason"])is str and (iv["mode"]!="yield" or type(iv["tier"])is str))
        broad_gate=(fr["mode"]=="monitor" and fr["synthesis_handoff"] is False and iv["mode"]=="yield" and iv.get("tier")=="observation" and iv.get("reason")=="new_bound_object_finding")
        broad+=broad_gate
        if "optional_prerequisite" not in x:last=pre;continue
        o=x["optional_prerequisite"];need(broad_gate and iv["tool_calls_before"]==iv["tool_calls_after"] and number(iv["tool_calls_before"]) and
            set(o)=={"tool","arguments","candidate","unresolved","prerequisite","basis_ref","use"} and o["use"]==USE and o["unresolved"] in ("M","L")
            and type(o["candidate"])is str and type(o["prerequisite"])is str and len(o["prerequisite"])>0 and type(o["tool"])is str and type(o["arguments"])is dict)
        k=o["basis_ref"];need(type(k)is int and k==i-1 and k in rows and [j["step"] for j in obs[last:pre]]==[k] and not rows[k][3]
             and any(w.get("candidate")==o["candidate"] and w.get("condition")=="B" and w.get("verdict")=="supported" and w.get("ref")==k for w in iv["witnesses"]))
        auto={e["step"]:tup(e) for e in obs[:pre] if e["step"]<0}
        vis,_=frame(q["prompt"],rows,auto,i);need(k in vis)
        offers.append((i,o,k));last=pre
    d["display"]="shown" if offers else "eligibility_unknown" if broad else "no_qualifying_yield"
    if not offers:
        if not (c["result"].get("status")=="accept" and c["trace"].get("stop_reason")=="submit" and st[-1]["action_type"]=="submit" and st[-1]["action_name"]=="Submit" and not st[-1].get("error")):d["display"]="unknown"
        return d,None
    i,o,k=offers[0];s=st[i-1];key=depanchor(rows[k]);route=manifest_target(o["tool"],o["arguments"])
    # Narrow, predeclared scientific endpoint: matching named Deployment template in the independently attested namespace.
    target=(key,rows[k]) if key and route and route[0]==key[1] and route[1] in (None,key[0]) and o["candidate"].partition("@")[2]=="app/"+key[1] else None
    if not chosen(s,qs[i-1]["text"]):d["choice"]="unbound";return d,target
    if s["action_type"]!="tool":
        d["choice"]="terminal_submit" if (s["action_type"]=="submit" and i==len(qs) and s.get("error") is None and c["trace"].get("stop_reason")=="submit" and c["result"].get("status")=="accept") else "different_non_tool"
        return d,target
    exact=(s["action_name"],f.canon(s["action_input"]))==(o["tool"],f.canon(o["arguments"]))
    d["choice"]="exact_native" if exact else "different_native"
    rec=next((e for e in obs if e["step"]==i),None)
    if not rec or not f.observable(rec):d["receipt"]="unavailable";return d,target
    d["receipt"]="returned"
    d["scope"]="verified" if target and clean_template(rows[i],key) is True else "unverified" if exact else "different_or_unverified"
    if i==len(qs):d["next_sdk"]="no_next_request";return d,target
    pre=fs[i]["prefix"];auto={e["step"]:tup(e) for e in obs[:pre] if e["step"]<0}
    need(any(e["step"]==i for e in obs[:pre]))
    vis,_=frame(qs[i]["prompt"],rows,auto,i+1);d["next_sdk"]="full" if i in vis else "not_verified"
    # Existing validator's update *for this actual native receipt*, never a difference of
    # whole-frame or terminal vectors. Allow prior co-supports; never count a concurrent
    # subsequent automatic return or an edge without this native receipt. No causal claim.
    ix=next(j for j,e in enumerate(obs) if e["step"]==i)
    prior={e["step"] for e in obs[:ix+1]};a=es[ix];need(a["ref"]==i and a["origin"]=="native")
    edges=a.get("effect",{}).get("attributed")
    if not isinstance(edges,list) or (exact and d["scope"]!="verified"):return d,target
    axes=set();other=False
    for e in edges:
        cond,bef,aft=e["condition"],e["before"],e["after"];refs=e.get("refs")
        need(cond in ("B","M","L","X") and bef in ("unknown","supported","refuted","conflict") and aft in ("unknown","supported","refuted","conflict") and type(refs)is list and all(type(r)is int for r in refs) and type(e["candidate"])is str)
        if bef==aft or i not in refs:continue
        if not set(refs)<=prior:return d,target
        if e["candidate"]==o["candidate"]:axes.add(cond)
        else:other=True
    d["verdict_axes"]=[int(k in axes) for k in "BMLX"];d["other_candidate_changed"]=other
    return d,target
def original(b,target,case,plan,model,data=None):
    st,qs,rows=data if data is not None else bound(b,f.ARM[0],plan,case,model)
    if target is None:return "not_comparable"
    key,trigger=target;w=[];hits=[];other=False
    for n,row in rows.items():
        anchor=depanchor(row)==key and row[2]==trigger[2]
        material=clean_template(row,key);possible=(material is not False)
        if not anchor and not possible:continue
        if not chosen(st[n-1],qs[n-1]["text"]):other=True;continue
        if anchor:w.append(n)
        if material is True:hits.append(n)
        elif possible:other=True
    if hits:
        if not w:return "obtained_without_matched_basis"
        return "obtained_after_matched_basis" if any(a<h for a in w for h in hits) else "obtained_before_matched_basis"
    return "unknown" if other else ("not_obtained_with_matched_basis" if w else "no_matched_basis_or_template")
def totals(data):
    st,qs,_=data;z=empty_usage();z["calls"]=len(qs);sums=[0]*5;cov=z["coverage"]
    valid=lambda n:type(n)is int and 0<=n<=2147483647
    for row,step in zip(qs,st,strict=True):
        u=row.get("usage");u=u if type(u)is dict else {}
        p,c,t=(u.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
        if not all(map(valid,(p,c,t))) or p+c!=t:continue
        if any(step.get(k) is not None and (not valid(step[k]) or step[k]!=v) for k,v in (("input_tokens",p),("output_tokens",c))):continue
        cov[0]+=1;sums[0]+=p;sums[1]+=c;sums[2]+=t
        for j,(k,h,mx) in enumerate((("completion_tokens_details","reasoning_tokens",c),("prompt_tokens_details","cached_tokens",p)),1):
            sub=u.get(k);v=sub.get(h) if type(sub)is dict else None
            if valid(v) and v<=mx:cov[j]+=1;sums[j+2]+=v
    for k,i,j in zip("PCTRK",(0,0,0,1,2),range(5)):
        if cov[i]==len(qs):z[k]=sums[j]
    return z
def summarize(plan,case,states,blobs,model):
    a,b=f.ARM;d=blank();target=None;known={};u={arm:empty_usage() for arm in f.ARM}
    for arm in f.ARM:
        if states.get((case,arm))!="completed":continue
        try:known[arm]=bound(blobs[case,arm],arm,plan,case,model);u[arm]=totals(known[arm])
        except Exception:pass
    if b in known:
        try:d,target=run(blobs[case,b],case,plan,model,known[b])
        except Exception:pass
    if a in known:
        try:d["baseline"]=original(blobs[case,a],target,case,plan,model,known[a])
        except Exception:pass
    d["sdk_usage"]=u;validate(d);return d
