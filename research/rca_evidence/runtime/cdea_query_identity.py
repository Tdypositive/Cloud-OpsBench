"""Versioned CDEA comparison identity for the registered native query contract.

W remains the exact tool/args/receipt. Q is a separate comparison key; R is
Q plus exact observed bytes' hash. No sender receives normalized Q arguments.
Nothing in this module accepts a diagnosis or rewrites a receipt.
"""
import json
import hashlib

from pydantic import ValidationError

VERSION = "native_registered_query_v1"
# Finite grammar of the pinned original snapshot.normalize_resource_type.
# The native-contract regression verifies this table against the real provider
# tools, not against examples or a guessed Kubernetes grammar.
_GROUPS = {
    "pods": ("pod", "pods", "po"),
    "services": ("service", "services", "svc"),
    "deployments": ("deployment", "deployments", "deploy"),
    "statefulsets": ("statefulset", "statefulsets", "sts"),
    "daemonsets": ("daemonset", "daemonsets", "ds"),
    "configmaps": ("configmap", "configmaps", "cm"),
    "secrets": ("secret", "secrets"),
    "persistentvolumeclaims": ("persistentvolumeclaim", "persistentvolumeclaims", "pvc"),
    "replicasets": ("replicaset", "replicasets", "rs"),
    "ingresses": ("ingress", "ingresses", "ing"),
    "networkpolicies": ("networkpolicy", "networkpolicies", "netpol"),
    "serviceaccounts": ("serviceaccount", "serviceaccounts", "sa"),
    "jobs": ("job", "jobs"),
    "endpoints": ("endpoint", "endpoints", "ep"),
    "persistentvolumes": ("persistentvolume", "persistentvolumes", "pv"),
    "namespaces": ("namespace", "namespaces", "ns"),
    "nodes": ("node", "nodes", "no"),
    "storageclasses": ("storageclass", "storageclasses", "sc"),
    "events": ("event", "events"),
    "resourcequota": ("resourcequota", "resourcequotas"),
}
ALIASES={alias:kind for kind,aliases in _GROUPS.items() for alias in aliases}
CLUSTER=frozenset({"nodes","persistentvolumes","storageclasses","namespaces"})
SELECTORS=frozenset({"pods","services","deployments","persistentvolumeclaims"})
YAML=frozenset({"deployments","statefulsets","services","configmaps","secrets","ingresses","networkpolicies","serviceaccounts"})
_FIELDS={
    "GetResourcesInput":frozenset({"resource_type","namespace","name","show_labels","output_wide","label_selector"}),
    "GetResourcesV2Input":frozenset({"resource_type","namespace","name","show_labels","output_wide","output_yaml"}),
    "DescribeResourceInput":frozenset({"resource_type","namespace","name"}),
}

def _json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)

def canonical_kind(value):
    return ALIASES.get(value.lower()) if isinstance(value,str) else None

class SemanticQueryContract:
    def __init__(self, registry, namespace, *, incident, capture, version=VERSION):
        if (version!=VERSION or not isinstance(registry,dict) or
                not all(isinstance(x,str) and x for x in (namespace,incident,capture))):
            raise ValueError("Unqualified CDEA query contract")
        self.version,self.registry,self.namespace=version,registry,namespace
        self.incident,self.capture=incident,capture
        self._schemas={}
        for tool,registered in registry.items():
            schema=registered.args_schema
            if schema is None:
                self._schemas[tool]=(None,"no-arguments")
            else:
                descriptor=schema.model_json_schema()
                tag=schema.__name__+":"+hashlib.sha256(_json(descriptor).encode()).hexdigest()
                self._schemas[tool]=(schema,tag)

    def _qualified(self, tool, raw):
        if (not isinstance(tool,str) or tool not in self._schemas or not isinstance(raw,dict)
                or self.registry[tool].args_schema is not self._schemas[tool][0]
                or raw.get("namespace",self.namespace) not in (None,self.namespace)):
            return None
        schema,tag=self._schemas[tool]
        if schema is None:
            return ({},tag) if not raw else None
        if raw.keys()-schema.model_fields.keys():
            return None
        try:
            values=schema.model_validate(raw,strict=True).model_dump(exclude_none=True)
        except (ValidationError,TypeError,ValueError):
            return None
        if tool in ("GetResources","DescribeResource"):
            variant=schema.__name__
            if (variant not in _FIELDS or set(schema.model_fields)!=_FIELDS[variant]
                    or (tool=="DescribeResource")!=(variant=="DescribeResourceInput")):
                return None
            kind=canonical_kind(values.get("resource_type"))
            if kind is None or (kind not in CLUSTER and raw.get("namespace")!=self.namespace):
                return None
            if tool=="DescribeResource":
                if kind=="namespaces" or not values.get("name"):
                    return None
                # Existing verified native node Describe equivalence only.
                if kind=="nodes" and not schema.model_fields["namespace"].is_required():
                    values.pop("namespace",None)
            else:
                flags=(values.get("show_labels"),values.get("output_wide"),values.get("output_yaml"))
                if sum(v is True for v in flags)>1:
                    return None
                if values.get("output_yaml") and kind not in YAML:
                    return None
                selector=values.get("label_selector")
                # Native validation trims solely to validate grammar; Q retains
                # the original selector spelling, including empty/whitespace.
                if isinstance(selector,str) and selector.strip():
                    if kind not in SELECTORS or selector.count("=")!=1 or not all(s.strip() for s in selector.split("=")):
                        return None
            values["resource_type"]=kind
        return values,tag

    def query(self, tool, args):
        qualified=self._qualified(tool,args)
        if qualified is None:
            return None
        values,tag=qualified
        try:
            return self.version,self.incident,self.capture,self.namespace,tool,tag,_json(values)
        except (ValueError,TypeError):
            return None

    def kind(self, tool, args):
        q=self._qualified(tool,args)
        return q[0].get("resource_type") if q and tool in {"GetResources","DescribeResource"} else None


    def legacy_node_empty_namespace(self,tool,args):
        """The frozen named-node Describe typed reader accepts explicit empty ns.

        Preserve this narrow, real-native old observation contract without
        granting a new Q, widening automatic admission, or normalizing other
        resource types or foreign namespaces. The original wire stays intact.
        """
        return (tool=="DescribeResource" and isinstance(args,dict)
                and args.get("resource_type") in ("node","nodes")
                and args.get("namespace")=="" and self._qualified(tool,args|{"namespace":None}) is not None)

    def operation_scope(self, tool, args):
        """Only fully migrated typed query views may suppress a fresh read.

        Q is available for all registered native aliases. Other views keep
        their existing operational identity until their active consumers
        have been audited; canonical spelling must remain a recovery path.
        """
        if tool != "GetResources" or not isinstance(args,dict):
            return False
        kind=canonical_kind(args.get("resource_type"))
        if any(args.get(k) is not None and args.get(k) is not False
               for k in ("show_labels","output_wide","output_yaml")) or args.get("label_selector") is not None:
            return False
        return ((kind=="secrets" and args.get("name") is None)
                or (kind=="endpoints" and isinstance(args.get("name"),str) and bool(args["name"])))

    def active_query(self, tool, args):
        return self.query(tool,args) if self.operation_scope(tool,args) else None

    def active_receipt(self, entry):
        return self.receipt(entry) if self.operation_scope(entry.get("tool"),entry.get("args")) else None

    def audit(self, entries):
        rows=[]
        for e in entries:
            q=self.query(e.get("tool"),e.get("args"))
            r=self.receipt(e)
            rows.append(dict(ref=e["step"],query=q,receipt=r,
                operational_semantics=("semantic" if self.active_query(e["tool"],e["args"]) is not None
                    else "legacy_node_empty_namespace_typed_only" if self.legacy_node_empty_namespace(e["tool"],e["args"])
                    else "unqualified" if q is None else "legacy_pending_consumer")))
        # The raw receipt journal always retains all references. This sidecar
        # makes the equivalence class and conflicting byte variants explicit;
        # it does not infer any predicate-level diagnostic conflict or truth.
        witnesses={}
        for e in entries:
            r=self.active_receipt(e)
            if r is not None:
                witnesses.setdefault(r,[]).append(e["step"])
        return dict(version=self.version,rows=rows,
                    active_witnesses=[dict(receipt=r,refs=refs) for r,refs in witnesses.items()])

    def receipt(self, entry):
        if entry.get("status")!="observed" or entry.get("error"):
            return None
        q=self.query(entry.get("tool"),entry.get("args"))
        digest=entry.get("observation_sha256")
        return (q,digest) if q is not None and isinstance(digest,str) else None

    def attempts(self, entries):
        return {q for e in entries if (q:=self.query(e.get("tool"),e.get("args"))) is not None}

    def witness_groups(self, entries):
        groups={}
        for e in entries:
            if (r:=self.receipt(e)) is not None:
                groups.setdefault(r,[]).append(e["step"])
        return groups

def contract_of(ledger, registry=None):
    c=getattr(ledger,"query_contract",None)
    if c is not None and registry is not None and c.registry is not registry:
        raise ValueError("CDEA query registry differs from bound incident")
    return c

def scoped_kind(ledger, tool, args, kinds):
    """Use strict semantic kinds only for explicitly migrated typed readers."""
    from observation_helpers import resource_type
    old=resource_type(args)
    c=contract_of(ledger)
    if c is not None and canonical_kind(args.get("resource_type")) in kinds:
        return c.kind(tool,args)
    return old

def comparison_key(ledger, tool, args, registry):
    """Only comparison, never a substitute for validated_arguments on send."""
    c=contract_of(ledger,registry)
    if c is not None and tool in {"GetResources","DescribeResource"}:
        q=c.query(tool,args)
        if q is None or c.operation_scope(tool,args):
            return q
    from cdea_actions import validated_arguments
    from observation_helpers import action_key
    wire=validated_arguments(tool,args,registry,ledger.namespace)
    return action_key(tool,wire) if wire is not None else None

def attempted_keys(ledger, registry):
    return {q for e in ledger.entries if (q:=comparison_key(ledger,e["tool"],e["args"],registry)) is not None}

def query_allowed(ledger,tool,args,registry,*,attempted=None):
    key=comparison_key(ledger,tool,args,registry)
    return key is not None and key not in (attempted_keys(ledger,registry) if attempted is None else attempted)


def operational_receipt(entry,registry,namespace,contract=None,*,raw_legacy=False):
    if entry.get("status")!="observed" or entry.get("error"):
        return None
    if contract is not None and entry.get("tool") in {"GetResources","DescribeResource"}:
        tool,args=entry.get("tool"),entry.get("args")
        q=contract.query(tool,args)
        legacy_typed=raw_legacy and contract.legacy_node_empty_namespace(tool,args)
        if (q is None and not legacy_typed) or contract.operation_scope(tool,args):
            return contract.active_receipt(entry)
    from observation_helpers import action_key
    if raw_legacy:
        return action_key(entry["tool"],entry["args"]),entry["observation_sha256"]
    from cdea_actions import validated_arguments
    args=validated_arguments(entry["tool"],entry["args"],registry,namespace)
    return (action_key(entry["tool"],args),entry["observation_sha256"]) if args is not None else None

def resource_query_qualified(ledger,tool,args):
    """Keep invalid real wires in history; do not use as typed observations."""
    c=contract_of(ledger)
    return (c is None or tool not in {"GetResources","DescribeResource"} or c.query(tool,args) is not None
            or c.legacy_node_empty_namespace(tool,args))
