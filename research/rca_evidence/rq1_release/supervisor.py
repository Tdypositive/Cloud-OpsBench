"""New restricted production controller; shares old native episode/IPC contracts, never changes the canary."""
from collections import Counter
import io,json,os,queue,secrets,select,subprocess,sys,threading,time
from pathlib import Path
from runtime_contract import *
from episode import native_at,prepare,StopEpisode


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
            reply=self.back.get(timeout=480)
            if isinstance(reply,StopEpisode):raise reply
            return reply
        native_at(source);self.run,self.real_tools=prepare(source,case,study,role,exchange)
        def start():
            try:self.run()
            except StopEpisode:pass
            except BaseException as e:self.out.put({"kind":"mirror_error","class":type(e).__name__})
        self.thread=threading.Thread(target=start,daemon=True)
    def close(self):
        self.back.put(StopEpisode())
        if self.thread.ident is not None:self.thread.join(timeout=5)
        need(not self.thread.is_alive(),"unreaped reference")


def seal_payload(home,plain,target,pw):
    require(type(pw)is str and pw and '\n' not in pw and Path(home).is_dir() and not Path(target).exists())
    subprocess.run(['/usr/bin/gpg','--batch','--quiet','--pinentry-mode','loopback','--passphrase-fd','0','--symmetric','--cipher-algo','AES256','--output',str(target),str(plain)],input=(pw+'\n').encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','HOME':str(home.parent),'GNUPGHOME':str(home),'LANG':'C'},check=True,timeout=45)
    require(target.is_file() and target.stat().st_size>0)
    target.chmod(0o400)
class ProductionSupervisor:
    def __init__(self,src,case,out,private,route,manifest,api,env,event,closure,store,sdk,budget):
        from finance import finance
        from branch_guard import Guard
        from research.rca_evidence.kc_v4_dev.native import diagnostic_packet,K_TEXT
        # Mandatory fresh re-qualification, after all private-data preparation and before the only claim.
        q=finance(api,event,env,'live',closure,src)
        require(q['status']=='approved-live' and q['free_run'] and private['public_id']==dig(q['study']))
        require(same({k:private[k] for k in q['study']},q['study']) and check_snapshot(case,private['private_snapshot']))
        require(route.case==CASE and route.capture==CAPTURE and route.inputs==INPUT and route.rule==RULE and sha(K_TEXT.encode())==K)
        require(str(sdk.base_url).rstrip('/')==budget.ENDPOINT==ENDPOINT and sdk.max_retries==0 and sdk._client.follow_redirects is False and sdk.timeout==180)
        self.source=src;self.case=case;self.home=out;self.study=private;self.outer=q['outer'];self.grant=q['grant'];self.bound=dig(q['grant']);self.docpin=dig(q['outer']);self.slots=list(q['grant']['slots'])
        self.render=diagnostic_packet;self.sdk=sdk;self.budget=budget;self.route=route;self.run_id=env['GITHUB_RUN_ID']
        self.active=None;self.active_pid=None;self.call_no=0;self.settled_count=0;self.closed=False
        self.rows={r:self.row(r,'unstarted') for r in ROLES};self.procs=[];self.reaped={};self.processes={};self.threads={};self.events=[];self.usage={r:{'calls':0,'sdk_total':0,'sdk_prompt':0,'sdk_completion':0,'guard_confirmed':0} for r in ROLES}
        self.listed={k:set(v) for k,v in manifest['listed'].items() if isinstance(v,list)};self.missing=set(manifest['absent'])
        self.approved_source_text={}
        for k,row in manifest['regular'].items():
            if k.startswith('code/'):
                try:self.approved_source_text[k]=(case/k).read_text('utf-8')
                except UnicodeDecodeError:
                    _,app,path=k.split('/',2);self.approved_source_text[k]=f"Error: Source file '{path}' for '{app}' is not valid UTF-8 text."
        (out/'receipts').mkdir(mode=0o700,exist_ok=False)
        require(not any(out.glob('terminal*')) and store.current_head(OWNER)==q['head'] and api.current()==q['head'])
        self.guard=Guard(store,env=env,head=q['head'],plan=q['outer']['plan_id'],approved_digest=self.bound,checked_out_source=q['study']['source'],budget=budget,receipt_dir=out/'receipts',slot_for_index=self.slot_for_index)
        self._score_called=False;self._pending=None;self._crossed=False;self.attempts={r:0 for r in ROLES}
    def http_attempt(self,req):
        # HTTPX request handoff, not proof server processed it. Original Guard has already
        # admitted this exact slot and persisted its one reserve; do not wrap its bound SDK method.
        require(self._pending is not None and self.active in ROLES and not self._crossed and self.guard.poisoned)
        require(self.active_pid in [p.pid for p in self.procs if p.poll() is None] and req.method=='POST' and str(req.url)==ENDPOINT+'/chat/completions')
        require(canonical(unpack(req.content))==self._pending)
        self._crossed=True;self.attempts[self.active]+=1
    def audit(self,role,kind,m):
        with (self.home/'private-trace.jsonl').open('ab') as f:f.write(canonical({'role':role,'kind':kind,'value':m}))
    def use(self,role,response):
        u=response.usage;v=self.usage[role];v['calls']+=1;v['guard_confirmed']+=self.budget.billed_tokens(u)
        for name,attr in [('sdk_total','total_tokens'),('sdk_prompt','prompt_tokens'),('sdk_completion','completion_tokens')]:
            if v[name] is not None:
                n=getattr(u,attr,None);v[name]=v[name]+n if type(n)is int and n>=0 else None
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
    def _arm(self,role):
        from branch_ledger import CleanArmStop
        need(verify_source(self.source,self.study["source_closure"]) and check_snapshot(self.case,self.study["private_snapshot"]),"changed source or input")
        oldumask=os.umask(0o077)
        try:
            work=self.home/role;work.mkdir()
            proc=subprocess.Popen([sys.executable,"-I","-B",str(ROOT/"worker.py"),str(self.source),str(self.case)],cwd=work,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":str(work)},close_fds=True,bufsize=0)
        finally:os.umask(oldumask)
        self.procs.append(proc);self.processes[role]=proc;self.threads[role]=None;self.active,self.active_pid,self.call_no=role,proc.pid,0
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
            lane=science_lane(self.study);write({"session":sid,"study":lane,"role":role,"slot":bind(self.study,role),"capture":self.study["capture"]})
            ready=reader.read()
            need(canonical(ready)==canonical({"tag":"ready","session":sid,"pid":proc.pid,"slot":bind(self.study,role),"capture":self.study["capture"],"kernel_denials":{"open":True,"socket":True}}),"worker identity or isolation")
            mirror=Mirror(self.source,self.case,lane,role);self.threads[role]=mirror.thread;mirror.thread.start()
            while True:
                msg=reader.read()
                need(set(msg)=={"tag","session","seq","frame"} and msg["tag"]=="event" and type(msg["seq"]) is int and msg["seq"]==seq and msg["session"]==sid,"unbound/replayed worker event")
                actual=msg["frame"];ref=mirror.out.get(timeout=20);self._gate(proc,role,actual,ref)
                if ref["kind"]=="tool":
                    need(check_snapshot(self.case,self.study["private_snapshot"]),"input changed before physical read")
                    self.events.append((role,"physical_tool",ref["tool"]))  # count actual dispatch even if its return is rejected
                    value=mirror.real_tools.execute(ref["tool"],ref["args"])
                    need(check_snapshot(self.case,self.study["private_snapshot"]),"input changed during physical read")
                    if ref["tool"]=="GetSourceCode" and isinstance(ref["args"],dict):
                        a=ref["args"];k="code/"+str(a.get("app_name"))+"/"+str(a.get("file_path"))
                        app=a.get("app_name");fp=a.get("file_path")
                        if app in self.listed and fp in self.listed[app]:
                            if k in self.approved_source_text:expected=self.approved_source_text[k]
                            else:
                                need(k in self.missing,"unregistered listed-absent source")
                                expected=f"Error: Source file '{fp}' for '{app}' is not found in this case."
                            need(value.get("success") is True and value.get("observation")==expected,"unapproved source return")
                    # Same returned bytes incl latency to both; never query the snapshot redundantly.
                    self.events.append((role,"verified_tool_return",ref["tool"]));reply("TOOL_RETURN",value);mirror.back.put(value)
                elif ref["kind"]=="sdk":
                    need(sha(raw_bytes(ref["raw"]))==ref["raw_order_sha"],"native payload ordering")
                    payload=self.render(ref["raw"],role);self.audit(role,"proposed-not-yet-sent",{"payload":payload,"refs":ref["refs"]})
                    index,slot=self.slot_for_index(None);need(self.slots[index]==slot,"unauthorized slot")
                    self._pending=canonical(payload);self._crossed=False
                    try:response=self.guard(self.sdk.chat.completions.create,endpoint=ENDPOINT,timeout=180,payload=payload)
                    finally:self._pending=None
                    require(self._crossed==(not isinstance(response,CleanArmStop)))
                    if isinstance(response,CleanArmStop):
                        need(response.slot==slot and slot in self.guard.retired_slots and response.head==self.guard.head and not self.guard.poisoned,"unproven clean stop")
                        self.events.append((role,"sealed_no_send",index));self.rows[role]=self.row(role,"capped_before_send");stop("SEALED_BEFORE_SEND");break
                    need(response.id and self.guard.i>0 and not self.guard.poisoned,"no confirmed reply")
                    self.call_no+=1;self.settled_count+=1;self.use(role,response);self.audit(role,"settled-reply",response.model_dump(mode="json"));v=response.model_dump(mode="json");self.events.append((role,"settled_provider_frame",tuple(ref["refs"])))
                    reply("SETTLED_REPLY",v);ack=reader.read()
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
    def run(self):
        need(not self.closed and not self.procs,"batch may only run once")
        for role in self.study["order"]:
            try:self._arm(role)
            except Exception as e:
                self.events.append((role,"whole_batch_stop",type(e).__name__));break
        self.closed=True;self.terminal_seal=dig({"rows":self.rows,"pids":self.reaped,"study":self.study});return self
    def barrier(self):
        return self.closed and self.active is None and len(self.reaped)==len(self.procs) and all(p.poll() is not None for p in self.procs) and set(self.processes)==set(self.threads) and all(t is None or not t.is_alive() for t in self.threads.values())
    def seal_and_score(self,pw,api,gpg_home):
        # The first label body read is made only by DelayedScorer after the terminal custody record exists.
        from delayed_source import DelayedScorer
        from types import SimpleNamespace
        from runtime.core import OutputParser
        import importlib.util
        require(not self._score_called and self.barrier());self._score_called=True
        rows={}
        for r,x in self.rows.items():
            v={'status':x['status']}
            if x['status']=='complete':
                d=x['done'];require(x['trace_sha']==dig(d) and d['valid'] is True and d['reason']=='submit')
                v.update(stop='submit',native_submit_accepted=True,answer=d['answer'])
            rows[r]=v
        a=SimpleNamespace(closed=self.closed,order=list(ROLES),case=CASE,capture=CAPTURE,input_manifest=INPUT,source_rule=RULE,rows=rows,procs=self.processes,mirrors=self.threads,reaped=self.reaped,batch=self.outer['plan_id'],run=self.run_id)
        a.mirror_ends={r:("never-created" if t is None else "reaped") for r,t in a.mirrors.items()};desc=[a.batch,a.run,a.source_rule,a.case,a.capture,a.input_manifest,a.order,a.rows,a.reaped,a.mirror_ends];a.seal=dig(desc)
        inventory={}
        for path in self.home.rglob('*'):
            require(not path.is_symlink())
            if path.is_dir():continue
            require(path.is_file() and len(inventory)<1205)
            h=__import__('hashlib').sha256()
            with path.open('rb') as fh:
                for chunk in iter(lambda:fh.read(262144),b''):h.update(chunk)
            inventory[path.relative_to(self.home).as_posix()]=[path.stat().st_size,h.hexdigest()];path.chmod(0o400)
        p=self.home/'terminal.json' 
        with p.open('xb') as f:f.write(canonical({'terminal':desc,'commitment':a.seal,'usage':self.usage,'events':self.events,'pretruth_diagnostic_inventory':inventory}));f.flush();os.fsync(f.fileno())
        p.chmod(0o400)
        sealed=self.home/'terminal.gpg';require(not sealed.exists() and type(pw)is str and pw and '\n' not in pw)
        seal_payload(gpg_home,p,sealed,pw)
        require(sealed.is_file() and sealed.stat().st_size>0 and a.seal==dig(desc))
        epath=self.source/'agents/cloudops_skill_agent/evaluation.py'
        ev=importlib.util.spec_from_file_location('evaluation',epath);e=importlib.util.module_from_spec(ev);ev.loader.exec_module(e);check_loaded(self.source)
        grant=DelayedScorer(self.route,expected_batch=a.batch,expected_run=a.run)
        grades=grant.score(a,e,OutputParser,api.blob)
        from contrasts import contrasts
        metrics=contrasts([(CASE,{r:grades[r]['JRA'] if grades[r] is not None else None for r in ROLES})])
        observed={r:{'native_physical_and_auto_tools':sum(e[:2]==(r,'physical_tool') for e in self.events),'settled_frames':sum(e[:2]==(r,'settled_provider_frame') for e in self.events),'worker_ACKs':sum(e[:2]==(r,'worker_ack') for e in self.events),'provider_frames_with_verified_automatic_receipt':sum(e[:2]==(r,'settled_provider_frame') and bool(e[2]) for e in self.events)} for r in ROLES}
        # Explicit process observations only, not model adoption or causal evidence. No private data in summary.
        return {'scope':'single-nonblind-development-triple','planned':3,'contrasts_JRA':metrics,'observations':observed,'roles':{r:{'status':rows[r]['status'],'top1':grades[r],'usage':self.usage[r]} for r in ROLES},'attempted_http':dict(self.attempts),'settled_provider_receipts':sum(v['calls'] for v in self.usage.values()),'attempts_without_confirmed_billing':{r:self.attempts[r]-self.usage[r]['calls'] for r in ROLES},'scoreable':sum(v is not None for v in grades.values()),'common_scored_triple':all(v is not None for v in grades.values()),'paired':{'KC-A0':grades['KC-parent'] is not None and grades['A0'] is not None,'KC-K0':grades['KC-parent'] is not None and grades['K0'] is not None,'K0-A0':grades['K0'] is not None and grades['A0'] is not None}}
