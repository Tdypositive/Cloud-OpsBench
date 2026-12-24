"""After workers exit, disclose only outcome buckets for this newly approved native plan."""
import contextlib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path

ARMS={"native_baseline","native_cdea"}
BUCKETS={"correct_accept","wrong_accept","not_submitted","completed_unscored","interrupted","unstarted","capped_before_send"}
PAIRS={"both_correct","both_incorrect","corrected","regressed","incomplete_or_unscored"}

def planned(plan):
    keys=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]]
    if not keys or len(keys)!=len(set(keys)) or any(arm not in ARMS for _,arm in keys):raise ValueError("invalid plan")
    return keys

def states(plan,output):
    keys=planned(plan);out={};folder=Path(output)/"native-arm-status"
    for case,arm in keys:
        data=(json.dumps([plan["plan_id"],case,arm],sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()
        slot=hashlib.sha256(data).hexdigest()
        start=(folder/(slot+".started")).is_file();end=(folder/(slot+".complete")).is_file()
        capped=(folder/(slot+".capped-before-send")).is_file()
        if (end or capped) and not start or (end and capped):raise ValueError("unbound or contradictory arm state")
        out[case,arm]="capped_before_send" if capped else "completed" if end else "interrupted" if start else "unstarted"
    return out

def unavailable(plan,state):
    return {"status":"score-unavailable","planned_diagnoses":len(planned(plan)),"planned_pairs":sum(len(a["arms"])==2 for a in plan["assignments"]),
            "unstarted":sum(v=="unstarted" for v in state.values()),"interrupted":sum(v=="interrupted" for v in state.values()),"capped_before_send":sum(v=="capped_before_send" for v in state.values()),"completed_unscored":sum(v=="completed" for v in state.values())}

def aggregate(plan,result,state):
    keys=planned(plan);statuses={};grades={}
    for x in result["diagnostics"]["runs"]:
        k=(x["case"],x["arm"])
        if k not in keys or k in statuses:raise ValueError("unregistered diagnosis")
        statuses[k]=x["status"]
    for x in result["per_case_metrics"]:
        k=(x["case"],x["arm"]);v=x["metrics"]["JRA"]
        if k not in statuses or k in grades or type(v) not in (int,float) or v not in (0,1):raise ValueError("unexpected official JRA")
        grades[k]=int(v)
    arms={arm:{"planned":0,"official_scored":0,"official_correct":0,**{x:0 for x in sorted(BUCKETS)}} for arm in set(k[1] for k in keys)}
    if set(state)!=set(keys) or set(statuses)!={k for k in keys if state[k]=="completed"}:raise ValueError("inconsistent completed-arm provenance")
    for k in keys:
        arm=arms[k[1]];arm["planned"]+=1
        bucket=(state[k] if k not in statuses else "completed_unscored" if k not in grades else "not_submitted" if statuses[k]!="accept" else "correct_accept" if grades[k] else "wrong_accept")
        if k in grades:
            if grades[k] and bucket!="correct_accept":raise ValueError("positive official JRA for non-submission")
            arm["official_scored"]+=1;arm["official_correct"]+=grades[k]
        arm[bucket]+=1
    pairs={x:0 for x in sorted(PAIRS)}
    for row in plan["assignments"]:
        if set(row["arms"])!=ARMS:continue
        case=row["case"];a=(case,"native_baseline");b=(case,"native_cdea")
        if any(k not in grades for k in (a,b)):bucket="incomplete_or_unscored"
        else:bucket={(1,1):"both_correct",(0,0):"both_incorrect",(0,1):"corrected",(1,0):"regressed"}[grades[a],grades[b]]
        pairs[bucket]+=1
    return dict(status="summary-complete",planned_diagnoses=len(keys),planned_pairs=sum(pairs.values()),arms=arms,pairs=pairs)

def after_workers(code,output,plan,dependency_path=None,*,components=False):
    # Do not inherit provider/ledger/Actions tokens or leak any evaluator stdout, even on failure.
    output=Path(output).resolve();code=Path(code).resolve()
    state=states(plan,output);fallback=unavailable(plan,state)
    typed=components=="typed"
    mode="official_typed_top1" if typed else "official_top1"
    if components:
        chosen={a for _,a in planned(plan)} if typed else ARMS
        fallback[mode]={a:dict(CA=None,FA=None,JRA=None) for a in chosen}
    if not (output/"plan.json").is_file():return fallback
    try:
        if json.loads((output/"plan.json").read_bytes())!=plan:return fallback
        env={"PATH":os.environ["PATH"],"HOME":str(output),"PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1"}
        if dependency_path:env["PYTHONPATH"]=str(dependency_path)
        res=subprocess.run([sys.executable,"-P",str(Path(__file__).resolve()),str(code),str(output)]+(["--official-typed-top1"] if typed else ["--official-top1"] if components else []),env=env,capture_output=True,timeout=180)
        if res.returncode:return fallback
        x=json.loads(res.stdout)
        top=x.pop(mode,None) if components else None
        # Only allow fixed keys/counters across the scorer boundary. No case, label, free text, or trace.
        if set(x)!={"status","planned_diagnoses","planned_pairs","arms","pairs"} or x["status"]!="summary-complete" or set(x["pairs"])!=PAIRS:return fallback
        keys=planned(plan);arms={k[1] for k in keys}
        if set(x["arms"])!=arms or x["planned_diagnoses"]!=len(keys) or x["planned_pairs"]!=fallback["planned_pairs"]:return fallback
        def counts(d):return all(type(v) is int and 0<=v<=len(keys) for v in d.values())
        if not counts(x["pairs"]) or sum(x["pairs"].values())!=x["planned_pairs"]:return fallback
        for arm,d in x["arms"].items():
            if set(d)!=BUCKETS|{"planned","official_scored","official_correct"} or not counts(d):return fallback
            if d["planned"]!=sum(k[1]==arm for k in keys) or sum(d[k] for k in BUCKETS)!=d["planned"]:return fallback
            if d["official_scored"]!=d["planned"]-d["unstarted"]-d["capped_before_send"]-d["interrupted"]-d["completed_unscored"] or d["official_correct"]!=d["correct_accept"]:return fallback
        if components:
            try:
                if typed:from branch_top1_typed import validated
                else:from branch_top1_projection import validated
                bits=validated(top,x)
            except Exception:
                bits={arm:dict(CA=None,FA=None,JRA=m["official_correct"] if m["planned"]==m["official_scored"]==1 else None) for arm,m in x["arms"].items()}
            x[mode]=bits
        return x
    except (ValueError,OSError,TypeError,KeyError,subprocess.SubprocessError):return fallback

if __name__=="__main__":
    typed=sys.argv[3:]==["--official-typed-top1"]
    components=sys.argv[3:]==["--official-top1"] or typed
    if sys.argv[3:] and not components:raise ValueError("unrecognized option")
    code,output=map(Path,sys.argv[1:3]);sys.path.insert(0,str(code/"research/rca_evidence/runtime"))
    import socket
    def denied(*a,**k):raise PermissionError("offline evaluator")
    socket.socket.connect=denied;socket.socket.connect_ex=denied
    with open(os.devnull,"w") as quiet,contextlib.redirect_stdout(quiet),contextlib.redirect_stderr(quiet):
        import native_main_experiment as native
        plan=json.loads((output/"plan.json").read_bytes())
        st=states(plan,output)
        # Incomplete workers can leave partial files. Score only positively completed
        # current-run arms; keep every other arm explicitly in the original denominator.
        with tempfile.TemporaryDirectory(prefix="score-current-native-") as tmp:
            view=Path(tmp);(view/"plan.json").symlink_to(output/"plan.json")
            for (case,arm),status in st.items():
                if status!="completed":continue
                source=native.arm_path(output,case,arm);dest=native.arm_path(view,case,arm)
                if not source.resolve().is_relative_to(output.resolve()):raise ValueError("foreign trace")
                dest.parent.mkdir(parents=True,exist_ok=True);dest.symlink_to(source,target_is_directory=True)
            result=native.score(code,view);public=aggregate(plan,result,st)
            if components:
                # The same score run; never relay labels, details, drafts, or evaluator text.
                try:
                    sys.path.insert(0,str(Path(__file__).resolve().parent))
                    if typed:from branch_top1_typed import from_result
                    else:from branch_top1_projection import from_result
                    public["official_typed_top1" if typed else "official_top1"]=from_result(plan,result,public)
                except Exception:pass  # Preserve original verification/official JRA even if optional metrics fail.
    print(json.dumps(public,sort_keys=True))
