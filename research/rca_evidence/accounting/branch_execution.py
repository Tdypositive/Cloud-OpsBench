"""Callable live entry for a *new*, scoped, explicitly released plan, not any legacy launcher.
Installation or import sends nothing. Fixed and native paths both call the same guarded SDK.
"""
import json,os,subprocess,sys
from pathlib import Path
from branch_ledger import CleanArmStop, batch_id, digest, need, oid, paths
from branch_guard import Guard
from branch_failure_stage import Stage,mark,remember_failure


def native_spec(n,code,plan):
    # Native plan fingerprints verify the unmodified official agents, data and research code.
    n.verify_plan(code,plan)
    need(plan["automatic_retries"]==0 and plan["model"]=="qwen3.8-flash" and set(plan["arms"])<= {"native_baseline","native_cdea"},"unsupported native model/arm; semantic calls require a separately reviewed route")
    ceiling=plan["settings"]["models"];need(type(ceiling) is int and ceiling>0,"invalid model bound")
    sequence=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]]
    need(len(sequence)==len(set(sequence)),"duplicate case/arm allocation")
    slots=[digest([plan["plan_id"],case,arm]) for case,arm in sequence for _ in range(ceiling)]
    return ceiling,sequence,slots


def execute_guarded(*,store,env,at,approved_digest,code,revision,plan,output,budget,sdk,native=None,payloads=None,dependency_path=None):
    mark(Stage.RELEASE_SETUP)
    from branch_ledger import binding
    b=binding(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"])
    a=store.read_config_at(b,at,paths(b)+"approvals/"+plan["plan_id"]+".json")
    need(digest(a)==approved_digest and a["source_commit"]==revision,"frozen approval/source mismatch")
    # The sole allowed sending SDK has a pinned provider endpoint, no retries or redirects.
    need(str(sdk.base_url).rstrip("/")==budget.ENDPOINT.rstrip("/") and sdk.max_retries==0 and sdk._client.follow_redirects is False,"unrecognized provider transport")
    output=Path(output).resolve();code=Path(code).resolve();receipt=output/"receipts";receipt.mkdir(parents=True,exist_ok=False,mode=0o700)
    need(plan["kind"]==a["kind"] and plan["plan_id"]==batch_id(b,a["auth_id"],a["study_id"]),"wrong branch, study or batch authorization identity")
    count=0;arm_offset=0;active_slot=None;arm_calls=0
    if a["kind"]=="native":
        need(native is not None and payloads is None,"native entry only")
        scientific=plan["study"];need(scientific["plan_id"]==a["study_id"],"different native study")
        need(a.get("on_clean_arm_cap")==plan.get("on_clean_arm_cap"),"arm continuation policy differs from frozen plan")
        need(a.get("arm_token_cap")==plan.get("arm_token_cap"),"per-diagnosis limit differs from approved native plan")
        ceiling,sequence,slots=native_spec(native,code,scientific)
        need(slots==a["slots"] and scientific["code_revision"]==revision and scientific["provider_timeout_seconds"]==a["timeout"],"native plan differs from approved arm schedule")
    else:
        need(native is None and isinstance(payloads,list) and [digest(x) for x in payloads]==a["slots"] and digest({"schema":1,"domain":"fixed","payload_sha256":a["slots"]})==a["study_id"]==plan["study_id"],"fixed request list does not match exact approved payloads")
    def select(i):
        if a["kind"]=="fixed":return (i,a["slots"][i])
        need(active_slot is not None and arm_calls<ceiling,"native arm budget")
        return (arm_offset+arm_calls,active_slot)
    g=Guard(store,env=env,head=at,plan=plan["plan_id"],approved_digest=approved_digest,checked_out_source=revision,budget=budget,receipt_dir=receipt,slot_for_index=select)
    if a["kind"]=="fixed":
        mark(Stage.FIXED_REPLY)
        with (output/"replies.jsonl").open("x") as out:
            for payload in payloads:
                resp=g(sdk.chat.completions.create,endpoint=budget.ENDPOINT,timeout=a["timeout"],payload=payload)
                mark(Stage.FIXED_REPLY)
                out.write(resp.model_dump_json()+"\n");out.flush();count+=1
    else:
        mark(Stage.RELEASE_SETUP)
        file=output/"plan.json" # unchanged native report/score requires this name
        with file.open("x",encoding="utf-8") as f:json.dump(scientific,f)
        status_dir=output/"native-arm-status";status_dir.mkdir(mode=0o700)
        for arm_no,(case,arm) in enumerate(sequence):
            mark(Stage.WORKER_START)
            arm_offset=arm_no*ceiling;arm_calls=0;active_slot=digest([scientific["plan_id"],case,arm]);path=native.arm_path(output,case,arm)
            arm_home=output/("arm-home-"+str(arm_no));arm_home.mkdir(mode=0o700)
            procenv={"PATH":os.environ["PATH"],"HOME":str(arm_home),"PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1","RCA_CAPTURE_MODEL_PROMPTS":"1","RCA_API_KEY":"no-live-key-in-worker"}
            if dependency_path:procenv["PYTHONPATH"]=str(dependency_path)
            args=[sys.executable,"-P",str(Path(__file__).with_name("branch_native_worker.py")),str(code),str(file),case,arm,str(path),budget.ENDPOINT]
            done=False;clean_censor=False
            with (output/("worker-"+str(arm_no)+".txt")).open("xb") as log:
                (status_dir/(active_slot+".started")).touch(exist_ok=False)
                proc=subprocess.Popen(args,env=procenv,cwd=arm_home,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log)
                try:
                    while True:
                        mark(Stage.WORKER_PROTOCOL)
                        line=proc.stdout.readline(64*1024*1024)
                        if not line:break
                        need(line.endswith(b"\n") and not done,"invalid IPC framing")
                        m=json.loads(line)
                        if m["event"]=="request":
                            resp=g(sdk.chat.completions.create,endpoint=m["endpoint"],timeout=m["timeout"],payload=m["payload"])
                            if isinstance(resp,CleanArmStop):
                                mark(Stage.WORKER_CENSOR)
                                need(resp.slot==active_slot and resp.slot in g.retired_slots and not g.poisoned and g.head==resp.head,"unproved before-send censor")
                                clean_censor=True;break
                            mark(Stage.WORKER_DELIVERY)
                            arm_calls+=1;count+=1;proc.stdin.write((json.dumps({"response":resp.model_dump(mode="json")})+"\n").encode());proc.stdin.flush()
                        else:
                            need(m["event"]=="done" and m["valid"] is True and m["calls"]==arm_calls and arm_calls>0 and not g.poisoned,"native receipt reconciliation failed");done=True
                    mark(Stage.WORKER_COMPLETION)
                    if not clean_censor:
                        need(proc.wait(timeout=30)==0 and done,"native worker did not finish")
                        (status_dir/(active_slot+".complete")).touch(exist_ok=False)
                except Exception:
                    remember_failure()
                    raise
                finally:
                    mark(Stage.WORKER_CLEANUP)
                    if proc.poll() is None:proc.kill()
                    proc.wait();proc.stdin.close();proc.stdout.close()
            if clean_censor:
                mark(Stage.WORKER_CENSOR)
                need(store.current_head(b)==g.head,"branch changed after before-send censor")
                (status_dir/(active_slot+".capped-before-send")).touch(exist_ok=False)
    return {"owner":b,"plan":plan["plan_id"],"requests":count,"ledger_commit":g.head,"capped_before_send":len(g.retired_slots)}
