"""Exhaustive public finite alphabet. No free text or model-provided values."""
USE="Optional prerequisite only, not evidence or a cause ranking. You may choose another native action."
V={"display":("unknown","no_qualifying_yield","eligibility_unknown","shown"),"choice":("not_applicable","unbound","different_non_tool","terminal_submit","different_native","exact_native"),"receipt":("not_applicable","unavailable","returned"),"scope":("not_applicable","unverified","verified","different_or_unverified"),"next_sdk":("not_applicable","no_next_request","not_verified","full"),"baseline":("unknown","not_comparable","obtained_without_matched_basis","obtained_after_matched_basis","obtained_before_matched_basis","not_obtained_with_matched_basis","no_matched_basis_or_template")}
ARMS=("native_baseline","native_cdea")
def empty_usage():return dict(calls=None,coverage=[0,0,0],P=None,C=None,T=None,R=None,K=None)
def blank():return {**{k:v[0] for k,v in V.items()},"verdict_axes":None,"other_candidate_changed":None,"sdk_usage":{a:empty_usage() for a in ARMS}}
def validate(x):
    def need(y):
        if not y:raise ValueError()
    need(type(x)is dict and set(x)==set(V)|{"verdict_axes","other_candidate_changed","sdk_usage"})
    for k,v in V.items():need(type(x[k])is str and x[k] in v)
    aa=x["verdict_axes"];need(aa is None or type(aa)is list and len(aa)==4 and all(type(k)is int and k in (0,1) for k in aa))
    need((x["display"]=="shown")==(x["choice"]!="not_applicable") and (x["choice"] in ("exact_native","different_native"))==(x["receipt"]!="not_applicable") and (x["receipt"]=="returned")==(x["scope"]!="not_applicable") and (x["receipt"]=="returned")==(x["next_sdk"]!="not_applicable"))
    need(not (x["display"]!="shown" and x["baseline"] not in ("unknown","not_comparable")))
    need(x["other_candidate_changed"] is None if aa is None else type(x["other_candidate_changed"]) is bool)
    need(aa is None or (x["scope"]=="verified" or x["choice"]=="different_native") and x["next_sdk"] in ("not_verified","full"))
    need(type(x["sdk_usage"])is dict and set(x["sdk_usage"])==set(ARMS))
    for u in x["sdk_usage"].values():
        need(type(u)is dict and set(u)==set(empty_usage()))
        n=u["calls"];cov=u["coverage"];need(type(cov)is list and len(cov)==3 and all(type(v)is int and 0<=v<=200 for v in cov))
        if n is None:
            need(cov==[0,0,0] and all(u[k] is None for k in "PCTRK"));continue
        need(type(n)is int and 1<=n<=200 and cov[1]<=cov[0]<=n and cov[2]<=cov[0])
        for k,i in zip("PCTRK",(0,0,0,1,2)):
            v=u[k];need(v is None if cov[i]!=n else type(v)is int and 0<=v<=n*2147483647)
        need(u["T"] is None or u["P"]+u["C"]==u["T"])
        need(u["R"] is None or u["R"]<=u["C"]);need(u["K"] is None or u["K"]<=u["P"])
    return True

