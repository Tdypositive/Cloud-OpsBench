"""Optional bounded second-stage handoff; never alter the frozen parent or original bridge."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from ..kc_v4_dev import native as parent
from ..kc_v4_dev.kubernetes import parse,question
from ..kc_v4_bridge import bridge as r1

VERSION="kc-v4-bridge-r2-duplicate-handoff-v1"
R1_BUNDLE="fbc7d53500ed45cafa67b55c3507ba5bc3e39ea41bc24be75a4194f3f8c7cd87"


def bundle():
    root=Path(__file__).resolve().parent
    return parent.pack_digest([(f,hashlib.sha256((root/f).read_bytes()).hexdigest()) for f in ("__init__.py","handoff.py")])


def physical(d,r):
    """Only the actual pinned native executor's declared keys pass to its registered callable."""
    if r.tool!="DescribeResource" or not d._registered():return None
    a=json.loads(r.args_json)
    wire={k:v for k,v in a.items() if k in d._describe_schema.model_fields}
    return question(d.registry,d.scope.namespace,r.tool,wire)


def source(d,spent):
    """A receipt, the exact next successful SDK exposure, and its subsequent native action.

    These five records come from the frozen r1 hook, parent executor and guarded SDK
    return. Neither echoed text nor an inventory mentioning a name is a delivery.
    """
    if len(d.history)<5 or len(d.receipts)<2:return None
    intent,issued,post,sent,chosen=d.history[-5:]
    if [e["event"] for e in (intent,issued,post,sent,chosen)]!=[
        "bridge_intent","receipt","bridge_post_return","sdk_return","receipt"]:return None
    original,repeated=d.receipts[-2:]
    if (original.origin!="automatic" or repeated.origin!="native" or original.ref in spent
        or issued["ref"]!=original.ref or chosen["ref"]!=repeated.ref or repeated.ref!=original.ref+1
        or intent["query"]!=original.query or intent["after_native"]+1!=original.ref
        or original.query is None or original.query.kind!="deployments"
        or post["reason"]!="selected" or post["next"] is None or post["next"].kind!="replicasets"
        or post["next"].namespace!=d.scope.namespace
        or type(sent["automatic_refs"]) is not tuple or original.ref not in sent["automatic_refs"]):return None
    # The native receipt may spell an alias or contain discarded arguments. Its actual
    # registered action and exact, independently parsed return must match the seen one.
    if (original.error or repeated.error or original.status!="supported_view" or original.detail is None
        or physical(d,original)!=original.query or physical(d,repeated)!=original.query
        or not isinstance(original.raw,str) or original.raw!=repeated.raw
        or parse(original.query,repeated.raw)!=original.detail):return None
    return original.ref,repeated.ref,post["next"]


class _Next:
    def __init__(self,base,enabled,registry):
        self.base,self.enabled=base,enabled;self.driver=None;self.spent=set()
        self.describe=registry.get("DescribeResource")
        self.fn=getattr(self.describe,"run_fn",None)

    def step(self):
        if not self.enabled:return
        d=self.driver
        if self.describe is not d.registry.get("DescribeResource") or getattr(self.describe,"run_fn",None) is not self.fn:return
        matched=source(d,self.spent)
        if matched is None:return
        ref,native,expected=matched
        self.spent.add(ref)  # this single native turn may qualify once or never
        first=d.intervene()
        if first.reason!="yield_no_new_native_receipt" or first.query:return
        p=d.plan()
        if (p.reason!="selected" or p.query!=expected or p.tied or not d.snapshot.candidates or d.snapshot.conflicts
            or not d._valid(expected) or expected in {physical(d,e) for e in d.receipts}):return
        d.history.append(dict(event="handoff_intent",seen_bridge_ref=ref,after_native=native,query=expected))
        if not d._remaining() or not d.can_deliver():
            d.history.append(dict(event="handoff_dispatch_limit",intended=expected));return
        d._send("automatic","DescribeResource",expected.wire())
        post=d.plan()  # compute, never dispatch, a second automatic edge
        d.history.append(dict(event="handoff_post_return",reason=post.reason,next=post.query))

    def build(self,state):
        prompt=self.base.build(state);self.step();return prompt


def assemble(native,*,context,registry,document,**kwargs):
    cfg=document.get("deferred_handoff");base=document.get("inventory_ablation")
    if (type(cfg) is not dict or set(cfg)!={"version","bundle","enabled"} or cfg["version"]!=VERSION
        or cfg["bundle"]!=bundle() or type(cfg["enabled"]) is not bool or type(base) is not dict
        or base.get("enabled") is not True or base.get("bundle")!=R1_BUNDLE):
        raise ValueError("unbound deferred handoff or prior bridge")
    hook=_Next(context,cfg["enabled"],registry)
    harness,driver=r1.assemble(native,context=hook,registry=registry,document=document,**kwargs)
    hook.driver=driver
    return harness,driver
