"""Read a uniquely named Pod from existing scoped Service and inventory facts."""
from dataclasses import replace
import re

from asrs_scheduling import observed_rows
from cdea_actions import Check, select_check, validated_arguments
from cdea_backend_routes import address, backend_routes
from cdea_candidate_sets import usable_refs
from observation_helpers import RESOURCE_NAME, resource_type

WIDE=["NAME","READY","STATUS","RESTARTS","AGE","IP","NODE"]
WIDE_EXTRA=["NOMINATED","NODE","READINESS","GATES"]
ROW=re.compile(r"^(\S+)\s+(\d+/\d+)\s+(\S+)\s+\d+(?:\s+\([^\r\n()]+\))?"
               r"\s+\S+\s+(\S+)\s+\S+(\s+\S+\s+\S+)?$")


def inventory_map(raw):
    """A complete Pod-wide table: reject unexpected columns or truncated rows."""
    lines=[x.strip() for x in raw.splitlines() if x.strip()]
    if not lines or lines[0].split() not in (WIDE,WIDE+WIDE_EXTRA):
        return None
    extra=lines[0].split()!=WIDE
    table={}
    for line in lines[1:]:
        m=ROW.fullmatch(line)
        if not m or bool(m[5])!=extra or not re.fullmatch(RESOURCE_NAME,m[1]) or m[1] in table:
            return None
        ip=address(m[4])
        if ip is None and m[4] not in ("<none>","<pending>"):
            return None
        table[m[1]]=(ip,m[3])
    return table


def endpoint_discovery_plan(ledger,registry):
    """From an exact address to one scoped follow-up, not a backend verdict."""
    observed=usable_refs(ledger)
    inventory=[]
    ns=ledger.namespace
    for e,raw in observed_rows(ledger):
        a=e["args"]
        if (e["step"] not in observed or e["tool"]!="GetResources"
                or resource_type(a)!="pods" or a.get("namespace")!=ns
                or a.get("name") or a.get("label_selector")
                or set(a)-{"resource_type","namespace","name","label_selector","show_labels","output_wide"}
                or a.get("show_labels")):
            continue
        result=inventory_map(raw)
        if result is not None:
            inventory.append((e["step"],result))
        elif a.get("output_wide") is True:
            # An explicit wide read whose bytes are ambiguous must not
            # be replaced by another view purporting to be authoritative.
            return None
    if not inventory or any(table!=inventory[0][1] for _,table in inventory):
        return None
    inventory_ref,table=inventory[0]
    paths={}
    for route in backend_routes(ledger,private_join=True).values():
        if route["captured_endpoint_count"]<2:
            continue
        for ip in route["unmatched_target_addresses"]:
            matches=[(pod,status) for pod,(addr,status) in table.items() if ip==addr]
            if len(matches)!=1 or matches[0][1]!="Running":
                continue
            pod=matches[0][0]
            args=dict(resource_type="pods",namespace=ns,name=pod)
            # The inventory names the Pod; the Service identifies why its
            # address matters. Keep both rather than using the Service alone.
            offer=dict(tool="DescribeResource",arguments=args,basis=inventory_ref,
                       supports="This exact Pod description can verify the captured Endpoint identity.",
                       challenges="Missing, conflicting or mismatched Pod details leave the endpoint unbound.")
            _,allowed=select_check([offer],ledger,registry)
            canonical=validated_arguments("DescribeResource",args,registry,ns)
            if not allowed or canonical is None:
                continue
            path=(route["service_ref"],ip,pod)
            # One address can be listed by different Services; do not
            # choose an interpretation or auto-walk several candidates.
            paths[path]=(canonical,tuple(sorted({route["service_ref"],inventory_ref})))
    if len(paths)!=1:
        return None
    args,refs=next(iter(paths.values()))
    c=Check("endpoint_backend_discovery","DescribeResource",args,evidence_refs=refs)
    group=frozenset({c.signature})
    return ("Verify an unmatched Service Endpoint using the uniquely addressed Pod.",
            [replace(c,read_groups=((group,group),))],list(refs))
