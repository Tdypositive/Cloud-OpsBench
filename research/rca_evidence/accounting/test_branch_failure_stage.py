"""Pure synthetic fault-stage contract. No real model, archive, data or network."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import branch_live_release as live
from branch_failure_stage import Stage,mark,observe_failure,remember_failure
from branch_ledger import (REPO,TARGET,SELECT,RESERVE,Denied,batch_id,digest,
                           paths,fold)
from branch_guard import Guard
from test_branch_ledger import (Mem,Endpoint,fakecut,approve,budget,payload,H,SRC)

CANARY="PRIVATE-EXCEPTION-FIXTURE-DONT-PRINT"
class Sink:
    def write(self, s):raise OSError(CANARY)
    def flush(self):raise OSError(CANARY)

def report(buffer):
    lines=buffer.getvalue().splitlines()
    if not lines:return None
    assert len(lines)==1 and CANARY not in lines[0]
    row=json.loads(lines[0]);assert set(row)=={"experiment_failure_stage"}
    value=row["experiment_failure_stage"]
    assert value["schema"]==1 and value["stage"] in {s.value for s in Stage}
    assert set(value) in ({"schema","stage"},{"schema","stage","settlement_initial_stage"})
    return value

class FakeSDK:
    base_url="synthetic";max_retries=0;_client=NS(follow_redirects=False)
    def __init__(self,events,enter_error=None,exit_error=None,provider_error=None):
        self.events=events;self.enter_error=enter_error;self.exit_error=exit_error
        self.provider_error=provider_error;self.chat=NS(completions=self); self.calls=0
    def __enter__(self):
        self.events.append("enter")
        if self.enter_error:raise self.enter_error
        return self
    def __exit__(self,*exc):
        self.events.append("exit")
        if self.exit_error:raise self.exit_error
    def create(self,**kw):
        self.events.append("sdk"); self.calls+=1
        if self.provider_error:raise self.provider_error
        return NS(id="fixture",model=budget.MODEL,usage={"charge":17},
                  model_dump_json=lambda:"{\"fixture\":true}",
                  model_dump=lambda **kw:{"fixture":True})

class ObserveTests(unittest.TestCase):
    def test_failure_sink_isolated_and_context_unwound(self):
        err=RuntimeError(CANARY)
        with patch("sys.stderr",Sink()):
            with self.assertRaises(RuntimeError) as got:
                with observe_failure(True):
                    mark(Stage.RETAIN);raise err
        self.assertIs(got.exception,err)
        log=io.StringIO()
        with contextlib.redirect_stderr(log):
            with self.assertRaises(RuntimeError) as got:
                with observe_failure(True):raise err
        self.assertIs(got.exception,err)
        self.assertEqual(report(log)["stage"],"unknown")
    def test_no_logging_success_or_disabled_even_with_first_failure_in_memory(self):
        err=RuntimeError(CANARY);log=io.StringIO()
        with contextlib.redirect_stderr(log):
            with observe_failure(True):
                mark(Stage.RELEASE_SETUP);remember_failure()
            with self.assertRaises(RuntimeError) as got:
                with observe_failure(False):
                    mark(Stage.PROVIDER_SDK);remember_failure();raise err
        self.assertIs(got.exception,err);self.assertIsNone(report(log))
    def test_mark_usage_exception_and_receipt_bound_distinct_no_retry(self):
        for bad,wanted in ((RuntimeError(CANARY),"provider_usage_validation"),(True,"receipt_identity_and_debit_validation")):
            with self.subTest(wanted=wanted),tempfile.TemporaryDirectory() as td:
                cut=fakecut();mem=Mem(cut);a=approve(TARGET);mem.approve(TARGET,a)
                env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,
                         GITHUB_RUN_ATTEMPT="1",GITHUB_RUN_ID="71",GITHUB_ACTOR_ID="150166460")
                sdk=Endpoint()
                def billed(_):
                    if isinstance(bad,Exception):raise bad
                    return bad
                fake=NS(MODEL=budget.MODEL,ENDPOINT=budget.ENDPOINT,
                        REQUEST_RESERVATION=RESERVE,billed_tokens=billed)
                g=Guard(mem,env=env,head=H,plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,
                        budget=fake,receipt_dir=td,slot_for_index=lambda i:a["slots"][i])
                log=io.StringIO()
                with contextlib.redirect_stderr(log):
                    with self.assertRaises(Exception):
                        with observe_failure(True):g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
                self.assertEqual(report(log)["stage"],wanted);self.assertEqual(sdk.calls,1)
                self.assertTrue(g.poisoned);self.assertEqual(fold(mem.docs[TARGET,mem.head[TARGET]],cut,TARGET,mem.op)["open_new"],RESERVE)
                self.assertFalse(list(Path(td).iterdir()))
    def test_reconciliation_ack_failure_does_not_claim_settled_or_resend(self):
        with tempfile.TemporaryDirectory() as td:
            cut=fakecut();mem=Mem(cut);a=approve(TARGET);mem.approve(TARGET,a)
            env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",
                     GITHUB_RUN_ID="75",GITHUB_ACTOR_ID="150166460")
            g=Guard(mem,env=env,head=H,plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,
                    budget=budget,receipt_dir=td,slot_for_index=lambda i:a["slots"][i])
            original_commit=mem.commit;original_read=mem.read_at;attempts=[]
            lost=[];err=OSError(CANARY)
            def commit(b,h,path,doc):
                if doc["events"][-1]["kind"]=="settle":
                    attempts.append("settle")
                    if len(attempts)==1:raise OSError(CANARY+"-first")
                    nh=original_commit(b,h,path,doc);lost.append(nh);return nh
                return original_commit(b,h,path,doc)
            def read(b,h,path):
                if lost and h==lost[-1]:raise err
                return original_read(b,h,path)
            mem.commit=commit;mem.read_at=read
            sdk=Endpoint();log=io.StringIO()
            with contextlib.redirect_stderr(log):
                with self.assertRaises(OSError) as got:
                    with observe_failure(True):g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
                self.assertIs(got.exception,err)
            self.assertEqual(report(log),dict(schema=1,stage="settlement_reconciliation_ack_readback",
                                                   settlement_initial_stage="settle_cas"))
            # The fixture backend committed, but the guard cannot establish
            # that before its bounded readback fails; no resend or retry.
            with self.assertRaises(Denied):g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
            self.assertEqual(sdk.calls,1);self.assertEqual(attempts,["settle","settle"]);self.assertTrue(g.poisoned)
            self.assertEqual([e["kind"] for e in mem.docs[TARGET,mem.head[TARGET]]["events"]],
                             ["claim","reserve","settle"])
    def test_normal_reconciliation_does_not_leave_stale_failure_annotation(self):
        with tempfile.TemporaryDirectory() as td:
            cut=fakecut();mem=Mem(cut);a=approve(TARGET);mem.approve(TARGET,a)
            env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",
                     GITHUB_RUN_ID="76",GITHUB_ACTOR_ID="150166460")
            g=Guard(mem,env=env,head=H,plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,
                    budget=budget,receipt_dir=td,slot_for_index=lambda i:a["slots"][i])
            sdk=Endpoint();sdk.pre_return=lambda:mem.move_other_file(TARGET)
            log=io.StringIO()
            with contextlib.redirect_stderr(log):
                with self.assertRaisesRegex(RuntimeError,"later"):
                    with observe_failure(True):
                        g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
                        self.assertEqual(sdk.calls,1)
                        mark(Stage.WORKER_DELIVERY);raise RuntimeError("later")
            self.assertEqual(report(log),dict(schema=1,stage="native_worker_reply_delivery"))
    def test_clean_cap_is_not_failure(self):
        with tempfile.TemporaryDirectory() as td:
            cut=fakecut();mem=Mem(cut);slot=digest("synthetic arm");a=approve(TARGET,slots=[slot,slot],kind="native",cap=2*RESERVE)
            a.update(arm_token_cap=RESERVE,on_clean_arm_cap="seal-arm-continue-frozen-order")
            mem.approve(TARGET,a)
            env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",
                     GITHUB_RUN_ID="72",GITHUB_ACTOR_ID="150166460")
            g=Guard(mem,env=env,head=H,plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,
                    budget=budget,receipt_dir=td,slot_for_index=lambda i:slot)
            sdk=Endpoint();log=io.StringIO()
            with contextlib.redirect_stderr(log),observe_failure(True):
                g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
                result=g(sdk.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
            from branch_ledger import CleanArmStop
            self.assertIsInstance(result,CleanArmStop);self.assertFalse(g.poisoned)
            self.assertEqual(sdk.calls,1);self.assertIsNone(report(log))

class ActualReleaseTests(unittest.TestCase):
    """Exercise real execute_release and fixed execute_guarded against a Mem ledger."""
    def scenario(self,branch=TARGET,mode="ok"):
        cut=fakecut();mem=Mem(cut);auth=digest("new authorization")
        slots=[digest(payload)];study=digest({"schema":1,"domain":"fixed","payload_sha256":slots})
        pid=batch_id(branch,auth,study);a=approve(branch,p=pid,slots=slots)
        a.update(study_id=study,auth_id=auth,encrypted_input_sha256="e"*64);mem.approve(branch,a)
        plan={"kind":"fixed","plan_id":pid,"study_id":study}
        env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+branch,GITHUB_RUN_ATTEMPT="1",
                 GITHUB_RUN_ID="73",GITHUB_ACTOR_ID="150166460",GITHUB_SHA=H)
        rel={"status":"approved-live","plan":pid,"approval":digest(a),"source_commit":SRC}
        error=RuntimeError(CANARY);events=[]
        sdk=FakeSDK(events,enter_error=error if mode=="enter" else None,exit_error=error if mode=="exit" else None,provider_error=error if mode=="provider" else None)
        # The fixture's SDK bound method points at the owning client, whose
        # nested transport settings match the actual guard qualification.
        sdk._client=NS(follow_redirects=False,max_retries=0,_client=NS(follow_redirects=False))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=root/"run";log=io.StringIO();cwd=Path.cwd()
            route=lambda _,path: deepcopy(a if path.endswith("approvals/"+pid+".json") else plan)
            git=lambda args,**kw: (SRC+"\n") if args[-1]=="HEAD" else b""
            with patch.dict(sys.modules,{"overnight_budget":budget}),patch.object(live,"preflight",return_value=rel), \
                 patch("branch_preflight.pinned",side_effect=route),patch.object(live.subprocess,"check_output",side_effect=git), \
                 patch.object(sys,"path",list(sys.path)),contextlib.redirect_stderr(log):
                args=dict(env=env,ev={"before":H},code=root,control=root,output=out,
                          store=mem,sdk_factory=lambda *_:sdk,input_loader=lambda *_:[deepcopy(payload)])
                if mode=="ok":result=live.execute_release(**args)
                else:
                    with self.assertRaises(RuntimeError) as got:live.execute_release(**args)
                    self.assertIs(got.exception,error)
            self.assertEqual(Path.cwd(),cwd)
            doc=mem.docs[branch,mem.head[branch]]
            return (report(log),sdk.calls,[x["kind"] for x in doc["events"]],
                    events,(out/"replies.jsonl").read_bytes() if (out/"replies.jsonl").is_file() else None)
    def test_real_fixed_success_and_foreign_unchanged(self):
        for branch in (TARGET,SELECT):
            self.assertEqual(self.scenario(branch), (None,1,["claim","reserve","settle"],["enter","sdk","exit"],b'{"fixture":true}\n'))
        item=self.scenario(SELECT,"provider")
        self.assertIsNone(item[0]);self.assertEqual(item[1:4],(1,["claim","reserve"],["enter","sdk","exit"]))
    def test_context_enter_and_exit_boundaries_are_not_provider_blame(self):
        self.assertEqual(self.scenario(TARGET,"enter")[:4],
                         (dict(schema=1,stage="sdk_context_enter"),0,[],["enter"]))
        self.assertEqual(self.scenario(TARGET,"provider")[:4],
                         (dict(schema=1,stage="provider_sdk_call_boundary"),1,["claim","reserve"],["enter","sdk","exit"]))
        self.assertEqual(self.scenario(TARGET,"exit")[:4],
                         (dict(schema=1,stage="sdk_context_exit"),1,["claim","reserve","settle"],["enter","sdk","exit"]))
    def test_first_primary_boundary_survives_observer_and_cleanup_failure(self):
        cut=fakecut();mem=Mem(cut);branch=TARGET;pid="b"*64
        a=dict(kind="native",source_commit=SRC,timeout=180)
        plan={"kind":"native","study":{},"registration_provenance":{"prospective_observer":"anonymous-existing-record-counters-v1"}}
        env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+branch,GITHUB_RUN_ATTEMPT="1",
                 GITHUB_RUN_ID="74",GITHUB_ACTOR_ID="150166460",GITHUB_SHA=H)
        rel={"status":"approved-live","plan":pid,"approval":digest(a),"source_commit":SRC}
        primary=RuntimeError(CANARY);cleanup=OSError(CANARY+"-cleanup")
        events=[];sdk=FakeSDK(events,exit_error=cleanup)
        def failing(**kw):
            events.append("execution");mark(Stage.PROVIDER_SDK);raise primary
        def observer(*a):events.append("observer");return {"status":"fixture"}
        def scoring(*a,**kw):events.append("scorer");raise cleanup
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=root/"out";out.mkdir();(out/"plan.json").write_text("{}")
            log=io.StringIO();oldcwd=Path.cwd()
            with patch.dict(sys.modules,{"overnight_budget":budget,"native_main_experiment":NS()}), \
                 patch.object(live,"preflight",return_value=rel), \
                 patch("branch_preflight.pinned",side_effect=lambda c,p:a if "approvals/" in p else plan), \
                 patch.object(live.subprocess,"check_output",side_effect=lambda a,**kw:(SRC+"\n") if a[-1]=="HEAD" else b""), \
                 patch.object(live,"execute_guarded",side_effect=failing), \
                 patch("branch_process_supervisor.fresh",return_value=None),patch("branch_process_supervisor.after",side_effect=observer), \
                 patch("branch_official_summary.after_workers",side_effect=scoring),patch.object(sys,"path",list(sys.path)), \
                 contextlib.redirect_stderr(log),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(OSError) as got:
                    live.execute_release(env=env,ev={"before":H},code=root,control=root,output=out,
                        store=mem,sdk_factory=lambda *_:sdk,input_loader=lambda *_:None)
                self.assertIs(got.exception,cleanup)  # same finally semantics, not a new wrapped exception
            self.assertEqual(Path.cwd(),oldcwd);self.assertEqual(events,["enter","execution","exit","observer","scorer"])
            self.assertEqual(report(log),dict(schema=1,stage="provider_sdk_call_boundary"));self.assertEqual(sdk.calls,0)

class NativeWorkerBoundaryTests(unittest.TestCase):
    """Actual execute_guarded native control path with synthetic IPC transport."""
    def run_native(self,mode):
        from branch_execution import execute_guarded,native_spec
        case="invented/synthetic/000";arm="native_baseline"
        study={"plan_id":digest("invented native study"),"automatic_retries":0,"model":"qwen3.8-flash",
               "arms":[arm],"assignments":[{"case":case,"arms":[arm]}],
               "settings":{"models":3},"provider_timeout_seconds":180,"code_revision":SRC}
        native=NS(verify_plan=lambda *a:None,arm_path=lambda root,c,a:Path(root)/"invented-worker")
        cap,seq,slots=native_spec(native,Path("no-actual-benchmark"),study)
        auth=digest("invented approval");pid=batch_id(TARGET,auth,study["plan_id"])
        a=approve(TARGET,p=pid,slots=slots,cap=3*RESERVE,kind="native")
        a.update(auth_id=auth,study_id=study["plan_id"],arm_token_cap=RESERVE,
                 on_clean_arm_cap="seal-arm-continue-frozen-order")
        cut=fakecut();mem=Mem(cut);mem.approve(TARGET,a)
        plan={"plan_id":pid,"study":study,"kind":"native","arm_token_cap":RESERVE,
              "on_clean_arm_cap":"seal-arm-continue-frozen-order"}
        env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",
                 GITHUB_RUN_ID="77",GITHUB_ACTOR_ID="150166460")
        sdk=FakeSDK([]);sdk._client=NS(follow_redirects=False,max_retries=0,_client=NS(follow_redirects=False))
        req=(json.dumps({"event":"request","endpoint":budget.ENDPOINT,"timeout":180,"payload":payload})+"\n").encode()
        primary=RuntimeError(CANARY);secondary=OSError(CANARY+"cleanup")
        class Writer(io.BytesIO):
            def write(self,*args):
                if mode=="delivery":raise primary
                return super().write(*args)
            def close(self):
                if mode=="delivery":raise secondary
                return super().close()
        class Worker:
            def __init__(self):
                self.stdin=Writer();self.stdout=io.BytesIO(b"malformed\n" if mode=="protocol" else req+req)
                self.killed=False
            def poll(self):return 0 if self.killed else None
            def kill(self):self.killed=True
            def wait(self,**kw):return 0
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=root/"run";log=io.StringIO()
            args=dict(store=mem,env=env,at=H,approved_digest=digest(a),code=root,
                      revision=SRC,plan=plan,output=out,budget=budget,sdk=sdk,native=native)
            def proc(*a,**kw):
                if mode=="start":raise primary
                return Worker()
            with patch("branch_execution.subprocess.Popen",side_effect=proc),contextlib.redirect_stderr(log):
                if mode=="cap":
                    with observe_failure(True):result=execute_guarded(**args)
                    self.assertEqual(result["capped_before_send"],1)
                else:
                    with self.assertRaises(Exception) as got:
                        with observe_failure(True):execute_guarded(**args)
                    if mode=="delivery":self.assertIs(got.exception,secondary)
                    elif mode=="start":self.assertIs(got.exception,primary)
            kinds=[x["kind"] for x in mem.docs[TARGET,mem.head[TARGET]]["events"]]
            return report(log),sdk.calls,kinds
    def test_worker_ipc_stage_and_cleanup_primary_preserved(self):
        for mode,stage,calls,kinds in (
            ("start","native_worker_start",0,["claim"]),
            ("protocol","native_worker_ipc_protocol",0,["claim"]),
            ("delivery","native_worker_reply_delivery",1,["claim","reserve","settle"])):
            with self.subTest(mode=mode):
                self.assertEqual(self.run_native(mode),(dict(schema=1,stage=stage),calls,kinds))
    def test_clean_native_cap_stage_is_not_public_failure(self):
        self.assertEqual(self.run_native("cap"),(None,1,["claim","reserve","settle"]))

class ObserverInoperativeTests(unittest.TestCase):
    class FaultyContext:
        def __init__(self,kind):
            from contextvars import ContextVar
            self.inner=ContextVar("synthetic broken observer",default=None);self.kind=kind
        def get(self):return self.inner.get()
        def set(self, value):
            if self.kind=="set":raise OSError(CANARY)
            if self.kind=="reset-and-clear" and value is None:raise OSError(CANARY)
            return self.inner.set(value)
        def reset(self, token):
            if self.kind.startswith("reset"):raise RuntimeError(CANARY)
            self.inner.reset(token)
    def test_failure_setup_and_restore_never_obstruct_body_or_mask_original_error(self):
        import branch_failure_stage as fs
        for fault in ("set","reset","reset-and-clear","new-state"):
            for enabled in (True,False):
                with self.subTest(fault=fault,enabled=enabled),contextlib.ExitStack() as stack:
                    box=self.FaultyContext(fault)
                    stack.enter_context(patch.object(fs,"_state",box))
                    if fault=="new-state":stack.enter_context(patch.object(fs,"_State",side_effect=OSError(CANARY)))
                    log=io.StringIO();stack.enter_context(contextlib.redirect_stderr(log))
                    original=ValueError("original fixture")
                    work=[]
                    with self.assertRaises(ValueError) as got:
                        with observe_failure(enabled):
                            work.append("body ran");mark(Stage.PROVIDER_SDK);raise original
                    self.assertIs(got.exception,original);self.assertEqual(work,["body ran"])
                    out=report(log)
                    if enabled and fault.startswith("reset"):self.assertEqual(out,dict(schema=1,stage="provider_sdk_call_boundary"))
                    else:self.assertIsNone(out)
                    current=box.get()
                    self.assertTrue(current is None or current.active is False)
                    # A subsequent inactive observer object cannot be annotated.
                    mark(Stage.RETAIN)
                    if current is not None:self.assertNotEqual(current.current,Stage.RETAIN)
    def test_actual_release_unchanged_when_observer_setup_or_reset_fails(self):
        import branch_failure_stage as fs
        original=ActualReleaseTests()
        for fault in ("set","reset","reset-and-clear","new-state"):
            box=self.FaultyContext(fault)
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(fs,"_state",box))
                if fault=="new-state":stack.enter_context(patch.object(fs,"_State",side_effect=OSError(CANARY)))
                ok=original.scenario(TARGET,"ok")
                self.assertEqual(ok,(None,1,["claim","reserve","settle"],["enter","sdk","exit"],b'{"fixture":true}\n'))
                failed=original.scenario(TARGET,"provider")
                self.assertEqual(failed[1:4],(1,["claim","reserve"],["enter","sdk","exit"]))
                if fault.startswith("reset"):self.assertEqual(failed[0],dict(schema=1,stage="provider_sdk_call_boundary"))
                else:self.assertIsNone(failed[0])
                foreign=original.scenario(SELECT,"provider")
                self.assertIsNone(foreign[0]);self.assertEqual(foreign[1:4],failed[1:4])
    def test_nested_failed_activation_cannot_mutate_outer_state(self):
        import branch_failure_stage as fs
        box=self.FaultyContext("ok")
        with patch.object(fs,"_state",box),observe_failure(True):
            mark(Stage.RETAIN);outer=box.get()
            box.kind="set"
            with observe_failure(True):
                mark(Stage.PROVIDER_SDK)
                self.assertFalse(outer.active)
            box.kind="ok"
            self.assertTrue(outer.active);self.assertIs(outer.current,Stage.RETAIN)
