"""A single prospective acquisition switch, subordinate to the fixed KC-v4-dev parent."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re

from ..kc_v4_dev import native as parent
from ..kc_v4_dev.kubernetes import ALIASES, name
from ..kc_v4_dev.planner import Query

PARENT_BUNDLE = "ac2ac7c5916b17f75a46cb388e02d2a000f361a83699c2501d13230f908e6825"
VERSION = "kc-v4-registered-inventory-ablation-v1"
UINT = r"(?:0|[1-9][0-9]{0,8})"
AGE = (r"(?:[0-9]{1,6}[smhdy]|[0-9]{1,6}m[0-5]?[0-9]s|[0-9]{1,6}h[0-5]?[0-9]m|"
       r"[0-9]{1,6}d(?:[0-9]|1[0-9]|2[0-3])h|[0-9]{1,6}y(?:[0-9]|[1-9][0-9]|[12][0-9]{2}|3[0-5][0-9]|36[0-4])d)")
COMMON = frozenset({"resource_type","namespace","name","show_labels","output_wide"})
HEADER = "NAME READY UP-TO-DATE AVAILABLE AGE".split()


def inventory(raw):
    """Conservative projection. An out-of-range/surge row is outside scope, not evidence of a fault."""
    if not isinstance(raw,str):return None
    lines=[line.split() for line in raw.splitlines() if line.strip()]
    if not lines or lines[0]!=HEADER:return None
    rows={}
    for fields in lines[1:]:
        if len(fields)!=5:return None
        obj,ready,updated,available,age=fields
        if (not name(obj) or obj in rows or not re.fullmatch(UINT+"/"+UINT,ready)
            or not all(re.fullmatch(UINT,z) for z in (updated,available)) or not re.fullmatch(AGE,age)):return None
        r,d=map(int,ready.split("/"));u,a=int(updated),int(available)
        if max(r,u,a)>d or a>r:return None
        rows[obj]=(r,d,u,a)
    return rows


def view(args,ns,schema):
    """Bind to one of the two actual native registries, not just a plausible argument dict."""
    if not schema or type(args) is not dict:return None
    fields=frozenset(schema.model_fields)
    if fields not in (COMMON|{"label_selector"},COMMON|{"output_yaml"}) or not args.keys()<=fields:return None
    if args.get("namespace")!=ns or not isinstance(args.get("resource_type"),str) or ALIASES.get(args["resource_type"].lower())!="deployments":return None
    try:schema.model_validate(args,strict=True)
    except (TypeError,ValueError):return None
    if any(args.get(k,False) is not False for k in ("show_labels","output_wide","output_yaml")):return None
    nm=args.get("name") or None;sl=args.get("label_selector")
    if nm is not None and not name(nm):return None
    if sl is not None and (type(sl) is not str or sl.count("=")!=1 or not all(s.strip() for s in sl.split("="))):return None
    return ("narrow" if nm or sl is not None else "full",nm)


def veto_view(args,ns,schema):
    # The pinned ToolExecutor filters unknown keys; the snapshot tests the
    # truthiness of display flags and strips an optional v1 selector. Only
    # normalize for *prior contradictory views*. The newest positive is strict.
    a={k:z for k,z in args.items() if k in schema.model_fields}
    for k in ("show_labels","output_wide","output_yaml"):
        if k in a and not a[k]:a[k]=False
    if "label_selector" in a:
        sel=a["label_selector"] or ""
        if not isinstance(sel,str):return None
        a["label_selector"]=sel.strip() or None
    return view(a,ns,schema)


def deficit(row):
    r,d,u,a=row
    return (r,u,a)!=(d,d,d)


def unique_target(full,narrow):
    if not full or any(t is None or t!=full[-1] for t in full):return None
    t=full[-1]
    candidates=[n for n,row in t.items() if deficit(row)]
    if len(candidates)!=1:return None
    n=candidates[0];r,d,u,a=t[n]
    if not (d>0 and r==u==a==0):return None
    for named,tab in narrow:
        # Ignored/absent rows do not certify a healthy or anomalous workload.
        if tab is None or named is not None and set(tab)!={named}:continue
        if n in tab and tab[n]!=t[n]:return None
        if any(other!=n and deficit(row) for other,row in tab.items()):return None
    return n


def bundle():
    basedir=Path(__file__).resolve().parent
    return parent.pack_digest([(f,hashlib.sha256((basedir/f).read_bytes()).hexdigest()) for f in ("__init__.py","bridge.py")])


class _Hook:
    """Parent context owns the projection; both conditions use exactly the same Native Driver."""
    def __init__(self,base,registry,enabled):
        self.base=base;self.registry=registry;self.enabled=enabled
        self.get=registry.get("GetResources");self.schema=getattr(self.get,"args_schema",None)
        self.run_fn=getattr(self.get,"run_fn",None)
        self.describe_fn=getattr(registry.get("DescribeResource"),"run_fn",None)
        self.driver=None;self.seen=0

    def step(self):
        d=self.driver
        if not self.enabled:return
        # Consume the ordinary parent's chance first. In the outer context its second
        # intervene() on the same ticket is a pure no-op. A dispatch limit is NOT a yield.
        first=d.intervene()
        if first.query or not d.receipts:return
        latest=d.receipts[-1]
        if latest.origin!="native" or latest.ref==self.seen:return
        self.seen=latest.ref
        if latest.tool!="GetResources" or not d._registered() or getattr(d._describe,"run_fn",None) is not self.describe_fn:return
        if (self.registry.get("GetResources") is not self.get or self.schema is None
            or getattr(self.get,"args_schema",None) is not self.schema or getattr(self.get,"run_fn",None) is not self.run_fn):return
        ns=d.scope.namespace
        if view(json.loads(latest.args_json),ns,self.schema)!=("full",None):return
        p=d.plan();s=d.snapshot
        if p.reason!="yield_no_material_read" or p.query or s.candidates or s.conflicts or s.goals or s.reads:return
        full=[];narrow=[]
        for e in d.receipts:
            if e.tool!="GetResources":continue
            # ToolExecutor really drops keys outside model_fields. Reconstruct only
            # its allowlisted wire for conservative contradiction/failed-full vetoes.
            # Never use this relaxation to qualify the triggering native call above.
            a=json.loads(e.args_json)
            v=veto_view(a,ns,self.schema)
            if v is None:continue
            mode,named=v;table=inventory(e.raw) if not e.error else None
            if mode=="full":full.append(table)
            else:narrow.append((named,table))
        target=unique_target(full,narrow)
        if target is None:return
        q=Query("deployments",ns,target)
        if not d._valid(q):return
        # Even a failed/unsupported native Describe is an attempt. Original model
        # args may contain ignored keys; do not promote its return to a parent fact.
        for e in d.receipts:
            if e.tool!="DescribeResource":continue
            a=json.loads(e.args_json)
            actual={k:z for k,z in a.items() if k in d._describe_schema.model_fields}
            if parent.question(self.registry,ns,e.tool,actual)==q:return
        d.history.append({"event":"bridge_intent","parent":p.reason,"after_native":latest.ref,"query":q})
        if not d._remaining() or not d.can_deliver():
            d.history.append({"event":"bridge_dispatch_limit","intended":q});return
        d._send("automatic","DescribeResource",q.wire())  # same native executor, receipt and tool ceiling
        post=d.plan()  # actual replan: never dispatch a second edge on this inventory
        d.history.append({"event":"bridge_post_return","reason":post.reason,"next":post.query})

    def build(self,state):
        prompt=self.base.build(state)
        self.step()
        return prompt


def assemble(native,*,context,document,registry,**kwargs):
    """Scoped opt-in diagnostic interface. Never creates an approval, network client or account.

    The distinct complete plan digest is bound by the parent's real Guard and per-send
    slot. An OFF control is also explicitly registered in this interface; the treatment
    bit is read solely from the document, not a separate unbound runtime flag.
    """
    cfg=document.get("inventory_ablation")
    if (document.get("bundle")!=PARENT_BUNDLE or document.get("role")!="KC-parent" or type(cfg) is not dict or set(cfg)!={"version","bundle","enabled"}
        or cfg["version"]!=VERSION or cfg["bundle"]!=bundle() or type(cfg["enabled"]) is not bool):
        raise ValueError("unbound inventory ablation or role")
    hook=_Hook(context,registry,cfg["enabled"])
    harness,driver=parent.assemble(native,context=hook,document=document,registry=registry,**kwargs)
    hook.driver=driver
    return harness,driver
