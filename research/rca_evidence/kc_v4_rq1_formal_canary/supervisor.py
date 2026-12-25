"""Open only an in-memory fake ledger + offline transport in tests. There is NO live CLI."""
from collections import Counter
import io,json,os,queue,secrets,select,subprocess,sys,threading,time
from pathlib import Path
from contract import *
from episode import native_at,prepare,StopEpisode
from score_after import score_after

class Framed:
    def __init__(self,fp):self.fd=fp.fileno();self.buf=b""
    def read(self):
        deadline=time.monotonic()+20
        while b"\n" not in self.buf:
            left=deadline-time.monotonic();need(left>0 and select.select([self.fd],[],[],left)[0],"worker timeout")
            z=os.read(self.fd,65536);need(z,"unexpected worker EOF");self.buf+=z
            need(len(self.buf)<=1000000,"oversized worker frame")
        line,self.buf=self.buf.split(b"\n",1)
        value=unpack(line);need(canonical(value)==line+b"\n","noncanonical worker message");return value
    def ended(self):
        # Called only after this child has exited: reject trailing frames or partial bytes.
        return not self.buf and os.read(self.fd,1)==b""



class Mirror:
    """Runs trusted original native state machine one event ahead. NO separate physical read or model call."""
    def __init__(self,source,case,study,role):
        self.out=queue.Queue();self.back=queue.Queue()
        def exchange(event):
            self.out.put(event)
            reply=self.back.get(timeout=25)
            if isinstance(reply,StopEpisode):raise reply
            return reply
        native_at(source);self.run,self.real_tools=prepare(source,case,study,role,exchange)
        def start():
            try:self.run()
            except StopEpisode:pass
            except BaseException as e:self.out.put({"kind":"mirror_error","class":type(e).__name__})
        self.thread=threading.Thread(target=start,daemon=True);self.thread.start()
    def close(self):
        self.back.put(StopEpisode());self.thread.join(timeout=5);need(not self.thread.is_alive(),"unreaped reference")


class Supervisor:
    def __init__(self,source,case,home,study,outer,grant,store,guard_env,budget,sdk,*,anchor,entry):
        checked_closure(source)
        from test_branch_ledger import Mem
        need(type(store) is Mem,"this prototype accepts the invented Mem store only")
        from branch_guard import Guard
        from branch_ledger import batch_id,paths
        from research.rca_evidence.kc_v4_dev.native import diagnostic_packet
        from httpx import MockTransport
        self.source,self.case,self.home=source,case,home
        verify_plan(study,source,case)
        sid=dig(study);n=study["limits"]["models"];roles=tuple(study["order"])
        self.slots=[bind(study,r) for r in roles for _ in range(n)]
        import re
        need(type(outer.get("private_evaluation_commitment")) is str and re.fullmatch("[0-9a-f]{64}",outer["private_evaluation_commitment"]),"unbound evaluation population")
        from ingress import qualify
        qualified=qualify(entry[0],entry[1],guard_env,store,source,case)
        need(qualified["status"]=="approved-live" and qualified["anchor"]==anchor and canonical(grant)==canonical(qualified["grant"]) and canonical(outer)==canonical(qualified["outer"]),"supervisor requires original qualified canary entry")
        expected={"accounting":qualified["outer"]["accounting"],"private_evaluation_commitment":outer["private_evaluation_commitment"],"domain":PROFILE,"kind":"native","study":study,"arm_token_cap":study["limits"]["arm"],"on_clean_arm_cap":"seal-arm-continue-frozen-order",
            "plan_id":batch_id(guard_env["GITHUB_REF"].removeprefix("refs/heads/"),grant["auth_id"],sid)}
        need(canonical(outer)==canonical(expected) and grant["study_id"]==sid and
             grant["plan_document_sha256"]==dig(outer) and grant["source_commit"]==study["source"] and
             grant["plan"]==outer["plan_id"] and grant["slots"]==self.slots and grant["calls"]==len(self.slots)
             and grant["kind"]=="native" and grant["model"]==MODEL and grant["timeout"]==180 and
             grant["arm_token_cap"]==study["limits"]["arm"] and grant["batch_cap"]==study["limits"]["batch"]
             and grant["on_clean_arm_cap"]=="seal-arm-continue-frozen-order","unapproved whole-batch binding")
        need(str(sdk.base_url).rstrip("/")==ENDPOINT and type(sdk.timeout) in (int,float) and sdk.timeout==180 and type(sdk.max_retries) is int and sdk.max_retries==0 and sdk._client.follow_redirects is False and type(sdk._client._transport) is MockTransport,"offline MockTransport only")
        branch=guard_env["GITHUB_REF"].removeprefix("refs/heads/")
        record=store.read_config_at(branch,anchor,paths(branch)+"activation.json").get("authorized_plans",{}).get(outer["plan_id"])
        need(record["profile"]==PROFILE and record["approval_sha256"]==dig(grant) and record["source_commit"]==study["source"],"missing/changed registration")
        self.input_manifest=capture_manifest(case,study["capture"])
        cache=unpack((case/"tool_cache.json").read_bytes());self.listed={}
        for tag,reading in cache.items():
            if tag.startswith("ListCodeFiles:") and isinstance(reading,dict):
                app=unpack(tag.split(":",1)[1]).get("app_name")
                if app:self.listed[app]={f["path"] for f in reading.get("files",[]) if isinstance(f,dict) and f.get("path")}
        self.approved_source_text={k:(case/k).read_text(encoding="utf-8") for k in self.input_manifest["regular_files"] if k.startswith("code/")}
        need(capture_manifest(case,study["capture"])==self.input_manifest,"source drift while capturing")
        self.sdk,self.render=sdk,diagnostic_packet;self.study,self.outer=study,outer;self.bound=dig(grant);self.docpin=dig(outer)
        from ingress import consume_free
        consume_free(store,entry[1]["before"])
        self._score_started=False;self._scored=None
        self.active=None;self.active_pid=None;self.call_no=0;self.settled_count=0;self.guard=Guard(store,env=guard_env,head=anchor,plan=outer["plan_id"],approved_digest=self.bound,
            checked_out_source=study["source"],budget=budget,receipt_dir=home/"receipts",slot_for_index=self.slot_for_index)
        self.rows={r:self.row(r,"unstarted") for r in roles};self.procs=[];self.reaped={};self.events=[];self.closed=False;self.proposals=[];self.terminal_seal=None
    def row(self,role,status):return {"study":dig(self.study),"capture":self.study["capture"],"role":role,"slot":bind(self.study,role),"status":status}
    def slot_for_index(self,global_index):
        if global_index is not None:need(type(global_index) is int and global_index==self.settled_count,"global sequence drift")
        need(self.active in ROLES and self.active_pid in [p.pid for p in self.procs if p.poll() is None] and self.call_no<self.study["limits"]["models"],"no bound active worker")
        i=self.study["order"].index(self.active)*self.study["limits"]["models"]+self.call_no
        return i,bind(self.study,self.active)
    def _gate(self,proc,role,event,reference):
        need(proc.pid==self.active_pid and proc.poll() is None and role==self.active and
             dig(self.guard.a)==self.bound and dig(self.outer)==self.docpin and self.guard.a["plan_document_sha256"]==self.docpin,"changed active authority")
        need(canonical(event)==canonical(reference),"mismatched full independent reference")
    def _arm(self,role,*,fault=None):
        from branch_ledger import CleanArmStop
        verify_plan(self.study,self.source,self.case)  # includes per-arm closure + capture checks
        oldumask=os.umask(0o077)
        try:
            work=self.home/role;work.mkdir()
            proc=subprocess.Popen([sys.executable,"-I","-B",str(ROOT/"worker.py"),str(self.source),str(self.case)],cwd=work,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":str(work)},close_fds=True,bufsize=0)
        finally:os.umask(oldumask)
        self.procs.append(proc);self.active,self.active_pid,self.call_no=role,proc.pid,0
        self.rows[role]=self.row(role,"interrupted");sid=secrets.token_hex(16);reader=Framed(proc.stdout);mirror=None;seq=0
        def write(d):
            data=canonical(d);need(len(data)<=1000000,"reply exceeds IPC bound")
            # One private pipe; response bytes must all be transmitted before we may await ACK.
            while data:
                n=proc.stdin.write(data);need(n,"worker pipe closed");data=data[n:]
        def stop(kind):
            write({"session":sid,"seq":seq,"type":kind})
            need(canonical(reader.read())==canonical({"tag":"stopped","session":sid,"seq":seq,"type":kind}),"bad stop receipt")
        def reply(kind,value):
            write({"session":sid,"seq":seq,"type":kind,"value":value,"digest":dig(value)})
        try:
            write({"session":sid,"study":self.study,"role":role,"slot":bind(self.study,role),"capture":self.study["capture"]})
            ready=reader.read()
            if fault:ready=fault("ready",self,role,ready) or ready
            need(canonical(ready)==canonical({"tag":"ready","session":sid,"pid":proc.pid,"slot":bind(self.study,role),"capture":self.study["capture"],"kernel_denials":{"open":True,"socket":True}}),"worker identity or isolation")
            mirror=Mirror(self.source,self.case,self.study,role)
            while True:
                msg=reader.read()
                if fault:msg=fault("before_check",self,role,msg) or msg
                need(set(msg)=={"tag","session","seq","frame"} and msg["tag"]=="event" and type(msg["seq"]) is int and msg["seq"]==seq and msg["session"]==sid,"unbound/replayed worker event")
                actual=msg["frame"];ref=mirror.out.get(timeout=20);self._gate(proc,role,actual,ref)
                if ref["kind"]=="tool":
                    need(capture_manifest(self.case,self.study["capture"])==self.input_manifest,"input changed before physical read")
                    self.events.append((role,"physical_tool",ref["tool"]))  # count actual dispatch even if its return is rejected
                    value=mirror.real_tools.execute(ref["tool"],ref["args"])
                    need(capture_manifest(self.case,self.study["capture"])==self.input_manifest,"input changed during physical read")
                    if ref["tool"]=="GetSourceCode" and isinstance(ref["args"],dict):
                        a=ref["args"];k="code/"+str(a.get("app_name"))+"/"+str(a.get("file_path"))
                        app=a.get("app_name");fp=a.get("file_path")
                        if app in self.listed and fp in self.listed[app]:
                            if k in self.approved_source_text:expected=self.approved_source_text[k]
                            else:
                                need(k in self.input_manifest["absent"],"unregistered listed-absent source")
                                expected=f"Error: Source file '{fp}' for '{app}' is not found in this case."
                            need(value.get("success") is True and value.get("observation")==expected,"unapproved source return")
                    # Same returned bytes incl latency to both; never query the snapshot redundantly.
                    self.events.append((role,"verified_tool_return",ref["tool"]));reply("TOOL_RETURN",value);mirror.back.put(value)
                elif ref["kind"]=="sdk":
                    need(sha(raw_bytes(ref["raw"]))==ref["raw_order_sha"],"native payload ordering")
                    payload=self.render(ref["raw"],role);self.proposals.append((role,payload,ref["refs"]))
                    index,slot=self.slot_for_index(None);need(self.slots[index]==slot,"unauthorized slot")
                    response=self.guard(self.sdk.chat.completions.create,endpoint=ENDPOINT,timeout=180,payload=payload)
                    if isinstance(response,CleanArmStop):
                        need(response.slot==slot and slot in self.guard.retired_slots and response.head==self.guard.head and not self.guard.poisoned,"unproven clean stop")
                        self.events.append((role,"sealed_no_send",index));self.rows[role]=self.row(role,"capped_before_send");stop("SEALED_BEFORE_SEND");break
                    need(response.id and self.guard.i>0 and not self.guard.poisoned,"no confirmed reply")
                    self.call_no+=1;self.settled_count+=1;v=response.model_dump(mode="json");self.events.append((role,"settled_provider_frame",tuple(ref["refs"])))
                    if fault:fault("after_settled",self,role,msg)
                    reply("SETTLED_REPLY",v);ack=reader.read()
                    if fault:ack=fault("before_ack",self,role,ack) or ack
                    need(canonical(ack)==canonical({"tag":"ack","session":sid,"seq":seq,"digest":dig(v)}),"worker failed to acknowledge real response")
                    self.events.append((role,"worker_ack",tuple(ref["refs"])));mirror.back.put(v)
                elif ref["kind"]=="done":
                    need(ref["sdk"]==self.call_no and self.call_no>0 and type(ref["valid"]) is bool,"unbound completion")
                    reply("DONE",None);mirror.back.put(None)
                    self.rows[role]=self.row(role,"complete" if ref["reason"]=="submit" and ref["valid"] else "invalid_or_not_submitted")
                    self.rows[role].update(done=ref,trace_sha=dig(ref));break
                else:raise ValueError("unexpected event")
                seq+=1
            need(proc.wait(timeout=10)==0 and reader.ended(),"failed worker or trailing bytes after its final frame")
        except BaseException:
            if self.rows[role]["status"]!="capped_before_send":self.rows[role]=self.row(role,"interrupted")
            if proc.poll() is None:proc.kill()
            raise
        finally:
            proc.wait(timeout=10);proc.stdin.close();proc.stdout.close();self.reaped[role]=proc.pid
            if mirror:mirror.close()
            self.active=self.active_pid=None
    def run(self,*,fault=None):
        need(not self.closed and not self.procs,"batch may only run once")
        for role in self.study["order"]:
            try:self._arm(role,fault=fault)
            except Exception as e:
                self.events.append((role,"whole_batch_stop",type(e).__name__));break
        self.closed=True;self.terminal_seal=dig({"rows":self.rows,"pids":self.reaped,"study":self.study});return self
    def barrier(self):
        return self.closed and self.active is None and len(self.reaped)==len(self.procs) and all(p.poll() is not None for p in self.procs)
    def score(self,truth_loader):
        need(self.barrier() and self.docpin==dig(self.outer) and self.terminal_seal==dig({"rows":self.rows,"pids":self.reaped,"study":self.study}),"unsealed/modified terminal batch")
        verify_plan(self.study,self.source,self.case)  # no evaluator code or result on source/capture drift
        if self._scored is not None:return unpack(self._scored)
        need(not self._score_started,"evaluation not repeatable");self._score_started=True
        out=score_after(self.study,self.rows,barrier=self.barrier,truth_loader=truth_loader,source=self.source,commitment=self.outer["private_evaluation_commitment"])
        from contrasts import contrasts
        g={r:None if x["top1"] is None else x["top1"]["JRA"] for r,x in out["roles"].items()}
        out["contrasts"]=contrasts([(dig([self.study["case"],self.study["capture"]]),g)])
        self._scored=canonical(out);return unpack(self._scored)
