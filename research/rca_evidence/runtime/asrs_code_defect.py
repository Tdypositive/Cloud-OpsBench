"""Code-defect observation coverage, not a causal verifier.

A draft code hypothesis must never fall through to a node-service validator.
Reuse the captured source scope and exact app binding. A listed file is
not a verified deployed execution, and no keyword or missing log proves
a defect. M/L/X stay unknown until a source-grounded comparative verifier
has been validated. This module only creates evidence acquisition goals.
"""
from asrs_decision import Candidate,Finding
from asrs_scheduling import observed_rows,same_read,check
from observation_helpers import resource_type
from evidence_ledger import deployment_manifest
from performance_code_scope import ledger_source_scope,listed_paths,semantic_source_checks
import re

CAUSES=frozenset({"code_missing_parameter","code_busy_loop","code_excessive_file_reads",
    "code_wrong_return","code_excessive_file_writes","code_wrong_argument_order",
    "code_artificial_delay","code_memory_leak"})


def app_binding(ledger,app):
    namespace=ledger.namespace
    def manifest(e):
        return e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app
    def description(e):
        args=e["args"]
        return (e["tool"]=="DescribeResource" and resource_type(args)=="deployments"
                and args.get("namespace")==namespace and args.get("name")==app)
    def field(raw,key):
        values=re.findall(r"(?m)^"+re.escape(key)+r":[ \t]*([^\r\n]*)$",raw)
        return values[0].strip() if len(values)==1 else None
    observed=observed_rows(ledger)
    manifests=[(e["step"],raw) for e,raw in observed if manifest(e)]
    descriptions=[(e["step"],raw) for e,raw in observed if description(e)]
    conflicts={ref for group in (manifests,descriptions)
               if len({raw for _,raw in group})>1 for ref,_ in group}
    if conflicts:
        return Finding(source_conflicts=frozenset(conflicts)),[]
    mr,raw=same_read(manifests)
    dr,desc=same_read(descriptions)
    refs=set()
    if namespace and raw and deployment_manifest(raw,namespace,app) is not None:
        refs.add(mr)
    if (namespace and isinstance(desc,str) and field(desc,"Name")==app
            and field(desc,"Namespace")==namespace and field(desc,"Selector")
            and re.fullmatch(r"\d+ desired \| \d+ updated \| \d+ total \| \d+ available \| \d+ unavailable",
                             field(desc,"Replicas") or "")):
        refs.add(dr)
    return Finding(frozenset(refs)),[manifest,description]


def code_conditions(ledger,proposal,*,observable=False):
    cause,target=proposal["root_cause"],proposal["fault_object"]
    b=m=l=x=Finding()
    info={"validator":"snapshot_code_defect_context","link_scope":"displayed_source_not_deployed_execution",
          "coverage":"unverified","next_checks":[],
          "native_condition_limits":{"M":"no_validated_native_path","L":"no_validated_native_path"},
          "coverage_limits":["deployed_code_identity_unverified","affected_execution_path_unverified",
                             "material_alternative_mechanisms_unverified"]}
    if observable and cause in CAUSES and target.startswith("app/") and target[4:]:
        app=target[4:]
        b,predicates=app_binding(ledger,app)
        scope=ledger_source_scope(ledger,app)
        info["code_source_scope"]=scope
        # Listing identity anchors acquisition, not deployed object binding.
        if scope["status"] in {"conflicting_listing","conflicting_source"}:
            # Conflicting source is a mechanism-input conflict, not proof
            # that the application identity itself is conflicting.
            refs={e["step"] for e in ledger.entries if e["status"]=="observed"
                  and e["tool"] in {"ListCodeFiles","GetSourceCode"} and e["args"].get("app_name")==app}
            if refs:
                m=Finding(source_conflicts=frozenset(refs))
        if b.verdict=="supported" and m.verdict=="unknown":
            info["semantic_source_checks"]=semantic_source_checks(ledger,app,min(b.positive))
            info["code_review_readiness"]=("displayed_sources_available_not_causal_proof"
                if scope["status"]=="all_listed_sources_observed" else "displayed_source_scope_incomplete")
            # After completing displayed source, obtain a scoped positive
            # runtime effect if one has not been observed. These are
            # semantic-review inputs, never native M/L evidence.
            if scope["status"]=="all_listed_sources_observed":
                from code_semantic_review import effect_context
                effect=effect_context(ledger,app)
                info["code_effect_context_status"]=effect["status"]
                if effect["status"]=="no_positive_scoped_effect":
                    options=[("GetAlerts",{}),("GetErrorLogs",{"namespace":ledger.namespace,"service_name":app}),
                             ("GetRecentLogs",{"namespace":ledger.namespace,"service_name":app})]
                    offers=[check(tool,args,min(b.positive),
                        "A scoped runtime anomaly may support comparison with the displayed mechanism.",
                        "The observation may leave effect attribution unresolved.")
                        for tool,args in options if not any(e["tool"]==tool and
                            (tool=="GetAlerts" or (e["args"].get("service_name")==app and
                              e["args"].get("namespace")==ledger.namespace)) for e in ledger.entries)]
                    if offers:
                        info.update(next_checks=offers,advisor_read_alternatives=[[o] for o in offers])
        elif b.verdict=="unknown" and m.verdict=="unknown" and scope["listing_refs"]:
            basis=scope["listing_refs"][-1]
            offers=[]
            if predicates and not any(predicates[0](e) for e in ledger.entries):
                offers.append(check("GetAppYAML",{"app_name":app},basis,
                    "An exact Deployment manifest binds the listed application.",
                    "The returned manifest does not establish application identity."))
            if predicates and ledger.namespace and not any(predicates[1](e) for e in ledger.entries):
                offers.append(check("DescribeResource",{"namespace":ledger.namespace,
                    "resource_type":"deployments","name":app},basis,
                    "An exact scoped Deployment description binds the listed application.",
                    "The returned description does not establish application identity."))
            if offers:
                info.update(next_checks=offers,next_check_obligations=["B"],
                            advisor_read_alternatives=[[offer] for offer in offers])
    return Candidate(cause+"@"+target,"snapshot",b,m,l,x),info


def listed_source_inquiries(ledger):
    """A model-selected exact source inventory is a scoped acquisition goal.

    No candidate identities or B/M/L/X credit are created. This permits
    CDEA to complete already initiated source investigation before Submit,
    including when no diagnostic validator has generated a hypothesis yet.
    """
    apps={e["args"].get("app_name") for e,raw in observed_rows(ledger)
          if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))}
    batches=[]
    for app in sorted(apps):
        scope=ledger_source_scope(ledger,app)
        if scope["status"] not in {"partial_listed_sources_observed","listed_no_verified_source"}:
            continue
        offers=semantic_source_checks(ledger,app,scope["listing_refs"][-1])
        if offers:
            batches.append(offers)
    return batches
