"""Native integration without archive restoration or a live sender.

Build one Driver per diagnostic/capture. Use its tools for the native harness
and its context wrapper for the native ContextBuilder. The caller owns model
credentials, external accounting, plan identity, and the final bound SDK method.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from .planner import Decision, choose
from .kubernetes import DNS, Receipt, examine, parse, question

POLICY = "kc-v4-dev-parent-v1"
K_VERSION = "neutral-captured-controller-facts-v1"
K_TEXT = ("In a standard Deployment table READY displays ready and desired replica counts, "
          "UP-TO-DATE and AVAILABLE are separate counts, and AGE is time since creation. "
          "Controller names or selectors alone do not establish object incarnation. "
          "A Deployment may display its current ReplicaSet; a ReplicaSet may display a "
          "controller and local creation events. A creation-failure condition reports a controller-side "
          "creation problem; an event may explicitly name an unavailable service account or a "
          "quota refusal and its requested, used, and hard amounts. Service-account references and quota resource "
          "names have namespace scope. A named quota has separate resource dimensions; an "
          "increment exceeds a hard limit only when the existing usage plus the requested "
          "increment exceeds that limit in comparable units. A displayed event and a current "
          "configuration describe different observations. Neither by itself establishes "
          "the cause or time of an end-user incident; absent evidence is not a negative finding.")
AUTO = "\n\n## Captured automatic tool observations (KC-v4-dev)\n"
def compact(x):
    return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def diagnostic_packet(raw,role):
    """Opt-in local raw/A0 or shared-K diagnostic packet; no role authorization implied."""
    if role not in ("A0","K0","KC-parent"):raise ValueError("unsupported diagnostic role")
    if type(raw) is not dict or set(raw)!={"model","messages","temperature","max_tokens"}:
        raise ValueError("unsupported diagnostic SDK envelope")
    if raw["model"]!="qwen3.8-flash" or type(raw["temperature"]) is not float or raw["temperature"]!=0.0 or type(raw["max_tokens"]) is not int or raw["max_tokens"]!=4096:
        raise ValueError("unexpected fixed diagnostic settings")
    messages=raw["messages"]
    if type(messages)is not list or len(messages)!=1 or set(messages[0])!={"role","content"} or messages[0]["role"]!="user" or type(messages[0]["content"])is not str:
        raise ValueError("unsupported original message shape")
    # Preserve original position/order/bytes of the user prompt; no K text in an evidence block.
    return {**raw,"messages":([] if role=="A0" else [{"role":"system","content":K_TEXT}])+[dict(messages[0])]}


@dataclass(frozen=True)
class Scope:
    incident:str
    capture:str
    namespace:str


class Driver:
    """One request-scoped ledger/planner and shared original native tool executor.

    tool_limit is an external send bound only. State and choose() never receive it.
    No process/file/network/clock calls. In particular, no interception of Submit.
    """
    def __init__(self,scope,registry,executor,*,role="KC-parent",tool_limit=None,can_deliver=lambda:True):
        if not isinstance(scope,Scope) or not all(isinstance(x,str) and x for x in (scope.incident,scope.capture)) or not DNS.fullmatch(scope.namespace):
            raise ValueError("unbound scope")
        if role not in ("A0","K0","KC-parent"):raise ValueError("unsupported treatment")
        if tool_limit is not None and (type(tool_limit)is not int or tool_limit<0):raise ValueError("bad safety ceiling")
        if getattr(executor,"tool_registry",None) is not registry:
            raise ValueError("executor is not bound to this exact registered tool set")
        self._scope,self.registry,self.executor,self.role=scope,registry,executor,role
        self._describe=registry.get("DescribeResource")
        self._describe_schema=getattr(self._describe,"args_schema",None)
        self.tool_limit,self.charged,self.can_deliver=tool_limit,0,can_deliver
        self.last_projection=None
        self.receipts=[];self.history=[];self.native_ticket=0;self.used_ticket=0
        self.latest_gain=False;self.fingerprints=set()
        self.snapshot=self._build() if self.role=="KC-parent" else None

    @property
    def scope(self):
        return self._scope

    def _registered(self):
        return (self.registry.get("DescribeResource") is self._describe and
                getattr(self._describe,"args_schema",None) is self._describe_schema)

    def _valid(self,q):
        return self._registered() and question(self.registry,self.scope.namespace,"DescribeResource",q.wire())==q

    def _build(self):
        return examine(self.receipts,self.scope.namespace,self._valid)

    def _remaining(self):
        return self.tool_limit is None or self.charged<self.tool_limit

    def _record(self,origin,tool,args,response):
        q=question(self.registry,self.scope.namespace,tool,args) if self._registered() else None
        raw=response.get("observation");error=response.get("error")
        if response.get("success") is not True and not error:error="native execution not confirmed"
        detail=parse(q,raw) if q and not error else None
        status="error" if error else "supported_view" if detail else "unparsed_or_unavailable" if q else "outside_parent_view"
        ref=len(self.receipts)+1
        row=Receipt(ref,origin,tool,compact(args),q,raw if isinstance(raw,str) else None,
                    str(error) if error else None,detail,status)
        prev=self.snapshot;self.receipts.append(row);self.snapshot=self._build();now=self.snapshot
        # Compare observational facts, not nominal predicted outputs. Track invalidated
        # facts as well; a contradictory later return can withdraw earlier support.
        changed=[(h,a,v[0]) for h,states in now.candidates.items() for a,v in states.items()
                 if v[0]!="unknown" and ref in v[1]
                 and prev.candidates.get(h,{}).get(a,("unknown",()))[0]!=v[0]]
        self.history.append({"event":"receipt","ref":ref,"origin":origin,"status":status,
                "new_candidates":tuple(sorted(now.candidates.keys()-prev.candidates.keys())),
                "added_facts":tuple(sorted(now.facts.keys()-prev.facts.keys())),
                "withdrawn_facts":tuple(sorted(prev.facts.keys()-now.facts.keys())),
                "changes":tuple(sorted(changed)),"new_conflict":bool(now.conflicts.keys()-prev.conflicts.keys())})
        fingerprint=(q if q else (tool,compact(args)),row.detail or row.raw,row.error)
        novel=fingerprint not in self.fingerprints;self.fingerprints.add(fingerprint)
        if origin=="native":
            self.native_ticket=ref if novel and detail else 0
            self.latest_gain=any(a in ("M","L") and v=="supported" for _,a,v in changed)
        return row

    def _send(self,origin,tool,args):
        if not self._remaining():
            return {"success":False,"observation":None,"error":"External tool ceiling exhausted","latency":None}
        self.charged+=1
        response=self.executor.execute(tool,args)
        if not isinstance(response,dict):raise ValueError("native tool response required")
        if self.role=="KC-parent":self._record(origin,tool,args,response)
        return response

    def execute(self,action_name,action_input):
        """Native ToolExecutor protocol; all allowed original tool names pass through."""
        return self._send("native",action_name,action_input)

    def plan(self):
        if self.role!="KC-parent":return Decision("yield_untreated")
        if self.latest_gain and not self.snapshot.conflicts:return Decision("yield_native_material_progress")
        trusted={e.ref for e in self.receipts if e.status=="supported_view"}
        return choose(self.snapshot,attempted={e.query for e in self.receipts if e.query},observed=trusted)

    def intervene(self):
        """At most one acquisition per new native receipt; never a speculative chain."""
        if not self.native_ticket or self.native_ticket==self.used_ticket:
            return Decision("yield_no_new_native_receipt")
        self.used_ticket=self.native_ticket
        decision=self.plan()
        self.history.append({"event":"decision","after_native":self.native_ticket,"reason":decision.reason,
                             "query":decision.query,"score":decision.score,"basis":decision.basis})
        if decision.query:
            if not self._remaining() or not self.can_deliver():
                self.history.append({"event":"execution_limit","intended":decision.query})
                return decision
            q=decision.query
            if not self._valid(q) or q in {e.query for e in self.receipts}:raise RuntimeError("stale admitted query")
            self._send("automatic","DescribeResource",q.wire())
            post=self.plan()  # re-evaluate actual returned evidence; not a second send
            self.history.append({"event":"post_return_frontier","reason":post.reason,"next":post.query})
        return decision

    def context(self,base):
        if self.role!="KC-parent":return base
        driver=self
        class NativeContext:
            def build(self,state):
                prompt=base.build(state)
                driver.intervene()
                rows=[{"ref":r.ref,"tool":r.tool,"arguments":json.loads(r.args_json),
                       "status":r.status,"observation":r.raw,"error":r.error}
                      for r in driver.receipts if r.origin=="automatic"]
                start=len(prompt)
                tail=AUTO+compact(rows) if rows else ""
                prompt+=tail
                driver.last_projection=(pack_digest(prompt),start,tail,tuple(r["ref"] for r in rows))
                return prompt
        return NativeContext()

def pack_digest(obj):
    import hashlib
    return hashlib.sha256((json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()).hexdigest()

def bundle_digest():
    """Only four explicitly shipped Python files; never restore, scan a case, or inspect credentials."""
    import hashlib
    from pathlib import Path
    root=Path(__file__).resolve().parent
    return pack_digest([(f,hashlib.sha256((root/f).read_bytes()).hexdigest())
                        for f in ("__init__.py","planner.py","kubernetes.py","native.py")])

def assemble(native, *, scope, registry, context, runner, skills, logger, document, guard,
             sdk_method, endpoint, approved_digest, checked_source, tool_limit=None):
    """Wire the original harness, NOT a release launcher.

    Caller supplies authoritative case/capture + registry, initialized authorized
    execution guard, genuine bound SDK method and original native components.
    No key, store, environment variable or network client is created here.
    """
    import copy
    import hashlib
    from types import SimpleNamespace
    doc=json.loads(compact(document));role=doc.get("role")
    if role not in ("A0","K0","KC-parent"):raise ValueError("unsupported role")
    expected_k=None if role=="A0" else hashlib.sha256(K_TEXT.encode()).hexdigest()
    if (doc.get("policy")!=POLICY or doc.get("bundle")!=bundle_digest() or doc.get("knowledge")!=expected_k
        or doc.get("case")!=scope.incident or doc.get("capture")!=scope.capture or doc.get("namespace")!=scope.namespace
        or doc.get("phase")!="native_diagnostic" or doc.get("source")!=guard.a.get("source_commit")
        or pack_digest(doc.get("limits"))!=pack_digest({"tools":tool_limit,"models":guard.a.get("calls")})
        or pack_digest(doc.get("model_settings"))!=pack_digest({"model":"qwen3.8-flash","temperature":0.0,"max_tokens":4096,"timeout":180,"retries":0})):
        raise ValueError("scope, source, funding or policy mismatch")
    client=getattr(getattr(sdk_method,"__self__",None),"_client",None)
    if (client is None or str(getattr(client,"base_url","")).rstrip("/")!=endpoint.rstrip("/")
        or getattr(client,"max_retries",None)!=0 or getattr(getattr(client,"_client",None),"follow_redirects",None) is not False
        or endpoint!=guard.budget.ENDPOINT):
        raise ValueError("unbound guarded transport")
    pinned=pack_digest(doc)
    if (pack_digest(guard.a)!=approved_digest or guard.a.get("source_commit")!=checked_source
        or guard.a.get("plan_document_sha256")!=pinned or guard.a.get("plan")!=guard.p):
        raise ValueError("guard not bound to the science document")
    slot=pack_digest([guard.a["study_id"],scope.incident,role])
    drv=Driver(scope,registry,native.ToolExecutor(registry),role=role,tool_limit=tool_limit,
               can_deliver=lambda:not guard.poisoned and guard.i<len(guard.a["slots"]))
    def send(**original):
        if (pack_digest(guard.a)!=approved_digest or guard.a.get("source_commit")!=checked_source
            or guard.a.get("plan_document_sha256")!=pinned or guard.a.get("plan")!=guard.p):
            raise ValueError("active grant changed")
        if guard.poisoned or type(guard.i) is not int or not 0<=guard.i<len(guard.a["slots"]):
            raise ValueError("guard stopped or exhausted")
        ix=guard.slot_for_index(guard.i)
        if (type(ix) not in (tuple,list) or len(ix)!=2 or type(ix[0]) is not int or ix[1]!=slot
            or not 0<=ix[0]<len(guard.a["slots"]) or guard.a["slots"][ix[0]]!=slot):
            raise ValueError("unbound active role or slot")
        final=diagnostic_packet(original,role)
        origin=final["messages"][-1]["content"];frame=drv.last_projection
        qualified=bool(frame and pack_digest(origin)==frame[0] and origin[frame[1]:]==frame[2])
        response=guard(sdk_method,endpoint=endpoint,timeout=180,payload=final)
        drv.history.append({"event":"sdk_return","packet_sha256":pack_digest(final),
                            "automatic_refs":(() if role!="KC-parent" else frame[3] if qualified else None)})
        return response
    proxy=copy.copy(runner)
    proxy.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=send)))
    harness=native.CloudOpsHarness(drv.context(context),proxy,native.OutputParser(),drv,logger,skills)
    return harness,drv
