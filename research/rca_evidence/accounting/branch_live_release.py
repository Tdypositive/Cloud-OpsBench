"""Entrypoint for the checked-in v2 live job; no retries. Do not invoke without a new approved marker."""
import argparse,hashlib,json,os,subprocess,sys
from pathlib import Path
from branch_preflight import preflight
from branch_ledger import REPO,TARGET,binding,paths,need,digest,oid
from github_branch_store import GitHubStore
from branch_execution import execute_guarded
from branch_failure_stage import Stage,mark,remember_failure,observe_failure


def execute_release(*,env,ev,code,control,output,store,sdk_factory,input_loader,dependency_path=None):
    cwd=Path.cwd();os.chdir(control)
    try:
        rel=preflight(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"],env["GITHUB_ACTOR_ID"],env["GITHUB_SHA"],ev)
        need(rel["status"]=="approved-live","live authorization required")
        # Pinned files come from the verified marker's parent, not a caller-supplied path.
        from branch_preflight import pinned
        b=binding(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"]);home=paths(b);pid=rel["plan"];base=ev["before"]
        a=pinned(base,home+"approvals/"+pid+".json");plan=pinned(base,home+"plans/"+pid+".json")
        revision=subprocess.check_output(["git","-C",str(code),"rev-parse","HEAD"],text=True).strip()
        need(revision==rel["source_commit"] and subprocess.check_output(["git","-C",str(code),"status","--porcelain","--untracked-files=no"])==b"","unverified source checkout")
        sys.path.insert(0,str(code/"research/rca_evidence/runtime"));import overnight_budget as budget
        native=None;payloads=None
        if a["kind"]=="native":import native_main_experiment as native
        else:payloads=input_loader(base,home+"inputs/"+pid+".gpg",a["encrypted_input_sha256"])
        # Optional, frozen outer manifest only. Never change scientific selection or credentials.
        observer=None;audit_root=None;tag=(plan.get("registration_provenance") or {}).get("prospective_observer")
        eligible=a["kind"]=="native" and b==TARGET
        scope_requested=eligible and tag=="anonymous-current-scope-contrast-v2"
        yield_requested=eligible and tag=="anonymous-optional-prerequisite-v1"
        whole_requested=False
        if eligible and tag=="anonymous-whole-incident-paired-v1":
            try:
                from whole_public import enabled
                whole_requested=enabled(plan)
            except Exception:pass
        typed_role=None
        if eligible and tag=="anonymous-typed-source-paired-or-arm-v1" and env.get("GITHUB_RUN_ATTEMPT")=="1" and a["source_commit"]==revision:
            try:
                from typed_source_public import registration
                typed_role=registration(plan,revision)
            except Exception:pass
        observe_requested=eligible and (tag=="anonymous-existing-record-counters-v1" or scope_requested or yield_requested or whole_requested or typed_role is not None)
        if observe_requested:
            try:
                import branch_process_supervisor as observer
                audit_root=observer.fresh(output)
            except Exception:pass
        with observe_failure(b==TARGET):
            try:
                mark(Stage.SDK_ENTER)
                with sdk_factory(budget,a["timeout"]) as sdk:
                    try:
                        result=execute_guarded(store=store,env=env,at=env["GITHUB_SHA"],approved_digest=rel["approval"],code=code,revision=revision,plan=plan,output=output,budget=budget,sdk=sdk,native=native,payloads=payloads,dependency_path=dependency_path)
                    except Exception:
                        remember_failure()
                        raise
                    mark(Stage.SDK_EXIT)
            except Exception:
                remember_failure()
                raise
            finally:
                mark(Stage.POST_WORKER)
                # Workers and sending SDK are closed. Score this new run only, including
                # incomplete batches. Never give its result to a diagnosis or expose raw traces.
                if observe_requested:  # worker and SDK contexts exited; no later model calls from this release
                    try:
                        measured=observer.after(audit_root,plan,output)
                    except Exception:
                        if typed_role is not None:
                            from typed_source_public import missing
                            measured={"typed_source":missing(typed_role)}
                        else:measured={"status":"audit-unavailable","planned_pairs":1,"planned_arms":2}
                    try:print(json.dumps({"native_process_summary":measured},sort_keys=True),flush=True)
                    except Exception:pass
                if a["kind"]=="native" and (Path(output)/"plan.json").is_file():
                    from branch_official_summary import after_workers
                    stats=(after_workers(code,output,plan["study"],dependency_path,components="typed") if typed_role is not None else
                           after_workers(code,output,plan["study"],dependency_path,components=True) if scope_requested or yield_requested or whole_requested
                           else after_workers(code,output,plan["study"],dependency_path))
                    print(json.dumps({"native_official_summary":stats},sort_keys=True),flush=True)
            if a["kind"]=="native":need(stats["status"]=="summary-complete","official score unavailable; preserve new archive and planned denominator")
            return result
    finally:os.chdir(cwd)


if __name__=="__main__":
    from openai import OpenAI
    import httpx
    args=argparse.ArgumentParser();args.add_argument("control",type=Path);args.add_argument("code",type=Path);args.add_argument("output",type=Path)
    p=args.parse_args();control=p.control.resolve();code=p.code.resolve();out=p.output.resolve()
    env=dict(os.environ);ev=json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    token=os.environ.pop("V2_LEDGER_TOKEN");key=os.environ.pop("V2_MODEL_KEY");password=os.environ.pop("V2_ARCHIVE_PASSWORD")
    for k in ["V2_LEDGER_TOKEN","V2_MODEL_KEY","V2_ARCHIVE_PASSWORD"]:env.pop(k,None)
    need(token and key and password,"live result handling or dispatch credentials missing")
    owner=binding(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"]);store=GitHubStore(owner,token)
    def input_loader(commit,path,expected):
        raw=subprocess.check_output(["git","-C",str(control),"show",commit+":"+path])
        need(hashlib.sha256(raw).hexdigest()==expected,"unregistered or altered encrypted input")
        enc=out/"registered-input.gpg";enc.parent.mkdir(parents=True,exist_ok=True);enc.write_bytes(raw)
        # Only accept the typed, registered NEW v2 payload array, never any historical archives.
        data=subprocess.run(["gpg","--batch","--quiet","--pinentry-mode","loopback","--passphrase-fd","0","--decrypt",str(enc)],input=password.encode()+b"\n",stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout
        obj=json.loads(data);need(obj["schema"]=="new-v2-fixed-input" and obj["owner"]==owner,"foreign input container");return obj["payloads"]
    def sdk_factory(budget,timeout):
        return OpenAI(api_key=key,base_url=budget.ENDPOINT,max_retries=0,timeout=timeout,http_client=httpx.Client(follow_redirects=False,trust_env=False,timeout=timeout))
    try:
        summary=execute_release(env=env,ev=ev,control=control,code=code,output=out,store=store,sdk_factory=sdk_factory,input_loader=input_loader)
    except Exception as exc:
        # Provider errors may quote request data. Preserve only a bounded, public reason.
        safe=("individual diagnosis reservation limit","batch or branch cap","official score unavailable; preserve new archive and planned denominator")
        cause=next((reason for reason in safe if str(exc)==reason),None)
        print("Native/fixed experiment stopped: "+(cause or "dispatch, accounting, archive or protocol failure; no automatic retry"),file=sys.stderr)
        sys.exit(1)
    print(json.dumps(summary,sort_keys=True))
