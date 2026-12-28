"""Compare CDEA on fixed archived responses up to the first changed request.

Both counterfactual arms use today's CDEA. Historical baseline and CDEA tapes
are separate sources of actions. Stop before consuming a reply to a changed
request. Never report a counterfactual answer or send a model request.
"""
from contextlib import nullcontext, redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import route_paid_readback as archive
from cdea_manifest_route import discovery, discrepancy, ROLE
from cdea_route_inventory import direct_route_refs
from asrs_scheduling import observed_rows
from native_baseline import ROOT
from native_treatment import execute, NativeCDEA
from observation_helpers import resource_type, inventory
from cdea_link_context import link_context
from asrs_bounded import graded_decide
from asrs_snapshot import evaluate_snapshot_candidates

# Pinned, completed development runs. Identifiers are for audit sampling only.
SOURCES = {
    "49131087565": (archive.SEALED_SHA, archive.PLAN, ("53", "54")),
    "49169284055": ("81bd57ecf4790d2ca272cd7c11ef2a5150625f586d79b9414359820dd2c0d9f5",
                    "d38b0ac04ce5d991f406f51d1bc81613f6653231c5a10597052b312c14dd5314", ("25", "53")),
    "49310303067": ("68739c639065b2aa2da282be7427554420b21f8a5686faa992f15bb035826bf4",
                    "3f3e3820afeecf5e78163aa64dec899b01ff0a5d7916e343fe638f9cf7d33a82", ("22", "32")),
    "49314966577": ("e57b13e9ad51cb7e6da0f01412dcfe899f762011ab6f0e4e6d5533a5237859ac",
                    "9e1eca5650c97d06024a54f1500fda6590ada71bcb1b4503180b8c93bc5c240d", ("17", "18")),
}


class Boundary(BaseException):
    """Unwind before a different request can consume an archived response."""


def digest(prompt):
    return sha256(prompt.encode()).hexdigest()


def inventory_evidence(ledger, rows):
    """Only emit structural facts, never object names or original receipts."""
    selected = [(e, raw) for e, raw in rows if e["tool"] == "GetResources"
                and e["args"].get("namespace") == ledger.namespace
                and resource_type(e["args"]) == "pods" and not e["args"].get("label_selector")
                and not e["args"].get("name")]
    parsed = [inventory(raw) for _, raw in selected]
    return dict(count=len(parsed), distinct_tables=len({raw for _,raw in selected}),
                same_core=bool(parsed and parsed[0]) and all(t == parsed[0] for t in parsed),
                wide=sum(bool(e["args"].get("output_wide")) for e,_ in selected),
                labels=sum(bool(e["args"].get("show_labels")) for e,_ in selected),
                blocked=bool(ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")))


def inputs(ledger):
    """Explain the reachability of the new check without reading any future data."""
    rows = observed_rows(ledger)
    result = []
    for ref, manifest in ledger.facts("manifest"):
        name = manifest["name"]
        seen = [(e, resource_type(e["args"])) for e, _ in rows
                if e["args"].get("namespace") == ledger.namespace]
        result.append(dict(
            step=ref, inventory=inventory_evidence(ledger, rows), discrepancy=bool(discrepancy(ledger.raw(ref), ledger.namespace, name)),
            service_listing=bool(direct_route_refs(ledger, name, rows)),
            pod_listing=any(e["tool"] == "GetResources" and k == "pods"
                            and not e["args"].get("name") and not e["args"].get("label_selector")
                            for e, k in seen),
            detail=any(e["tool"] == "DescribeResource" and k in {"services", "service", "svc", "deployments"}
                       and e["args"].get("name") == name for e, k in seen),
            active=bool(ledger.state["H"]),
            service_detail=any(e["tool"] == "DescribeResource" and k in {"services", "service", "svc"}
                               and e["args"].get("name") == name for e,k in seen),
            deployment_detail=any(e["tool"] == "DescribeResource" and k == "deployments"
                                  and e["args"].get("name") == name for e,k in seen)))
    return result


def read_path(ledger):
    """Bounded categories only. Lowercase denotes an automatic tool call."""
    result = []
    for e in ledger.entries:
        k = resource_type(e["args"])
        kind = {"services":"S", "service":"S", "svc":"S", "pods":"P", "replicasets":"R",
                "deployments":"D", "endpoints":"E", "ep":"E"}.get(k, "?")
        code = {"GetResources":"L"+kind, "DescribeResource":"D"+kind, "GetAppYAML":"Y",
                "CheckServiceConnectivity":"C", "GetErrorLogs":"G", "GetAlerts":"A"}.get(e["tool"], "O")
        if e["step"] < 0:
            code = code.lower()
        if e["status"] != "observed" or e.get("error"):
            code += "!"
        result.append(code)
    return result


def probe(case, plan, replies, output, control=None):
    frames = []
    current = []
    original = NativeCDEA.__init__

    def capture(engine, *args, **kwargs):
        original(engine, *args, **kwargs)
        current.append(engine)

    def fixed(**wire):
        i = len(frames)
        prompt = wire["messages"][0]["content"]
        engine, = current
        ledger = engine.ledger
        reads = [r for r in engine.records if (r.get("selected_basis") or {}).get("role") == ROLE
                 or r.get("trigger") == "manifest_route_binding"]
        receipts = [r["read"]["receipt"] for r in reads if (r.get("read") or {}).get("receipt")]
        visible = []
        if receipts:
            marker = "## Recorded CDEA automatic observations\n"
            automatic = json.JSONDecoder().raw_decode(prompt.rsplit(marker, 1)[1])[0]
            for e in receipts:
                assert dict(ref=e["step"], tool=e["tool"], arguments=e["args"],
                            observation=ledger.raw(e["step"])) in automatic
                visible.append(e["step"])
        local = link_context(ledger)["findings"]
        # Probe only the snapshot gate for the currently supported mechanisms.
        # No historical draft, answer label or actual stop is assumed.
        gates = []
        for identity in local:
            cause, target = identity.split("@", 1)
            proposal = dict(root_cause=cause, fault_object=target)
            candidates = evaluate_snapshot_candidates(ledger, [proposal], ledger.component, ledger.rules,
                                                      observable=True)
            gates.append(graded_decide(candidates, proposed=identity, format_valid=True,
                                       observable=True)["decision"])
        frames.append(dict(gate_accepts=gates.count("accept"), sha=digest(prompt), size=len(prompt), observed=inputs(ledger), path=read_path(ledger),
                           trigger=bool(reads), visible=len(visible), mechanisms=len(local),
                           links=sum(bool(v["local_link"]) for v in local.values())))
        if control is not None and (i >= len(control) or control[i]["sha"] != frames[i]["sha"]):
            raise Boundary
        if i == len(replies):
            raise Boundary
        row = replies[i]
        return NS(id=row["response_id"], model=row["model"],
                  usage=NS(model_dump=lambda **_: row["usage"]),
                  choices=[NS(finish_reason=row["finish_reason"], message=NS(content=row["text"]))])

    sdk = NS(chat=NS(completions=NS(create=fixed)))
    policy = discovery if control is not None else lambda *_: None
    named = patch("cdea_manifest_route.finish_named", return_value=None) if control is None else nullcontext()
    with patch.object(NativeCDEA, "__init__", capture), patch("cdea_manifest_route.discovery", policy), named:
        try:
            execute(ROOT, case, output, cdea=True, asrs=False, settings=plan["settings"],
                    model=plan["model"], temperature=plan["temperature"], qwen=plan["qwen"], sdk=sdk,
                    shared_output_protocol=plan["shared_output_protocol"], stateful_cdea=True)
        except Boundary:
            pass
    assert frames
    return frames


def compare(case, plan, replies, tmp):
    control = probe(case, plan, replies, tmp/"control")
    test = probe(case, plan, replies, tmp/"test", control)
    first = next((i for i, (a,b) in enumerate(zip(control,test)) if a["sha"] != b["sha"]), None)
    if first is not None:
        assert first == len(test)-1 and test[first]["trigger"]
    else:
        assert control == test
    return dict(requests=len(test), recorded=len(replies),
                first_changed=None if first is None else first+1,
                extra_chars=test[-1]["size"]-control[len(test)-1]["size"],
                visible=test[-1]["visible"], mechanisms=test[-1]["mechanisms"],
                links=test[-1]["links"], gate_accepts=test[-1]["gate_accepts"], at_manifest=[m for i,f in enumerate(control[:len(test)])
                for m in f["observed"] if m["step"] == i],
                final_inputs=test[-1]["observed"], path=test[-1]["path"],
                control_mechanisms=control[len(test)-1]["mechanisms"], control_links=control[len(test)-1]["links"])


def main(folder):
    secret = os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE")
    for run, (sealed, plan_id, cases) in SOURCES.items():
        with TemporaryDirectory() as tmp, patch.object(archive, "SEALED_SHA", sealed):
            root = archive.unpack(folder/run/"replay-complete.gpg", Path(tmp), secret)
            plan = archive.read(root/"plan.json")
            assert plan["plan_id"] == plan_id
            for number in cases:
                case = "boutique/service/" + number
                for arm in archive.ARMS:
                    source = root/case/arm
                    replies = [json.loads(line) for line in (source/"model.jsonl").read_text().splitlines()]
                    assert replies and all(r["status"] == "received" and digest(r["prompt"]) == r["prompt_sha256"]
                                           for r in replies)
                    with TemporaryDirectory() as work, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                        row = compare(case, plan, replies, Path(work))
                    print("PREFIX_PROBE", json.dumps(dict(run=run, case=case, source=arm, **row)), flush=True)


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        where = [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("Probe stopped " + type(exc).__name__ + " " + str(where))
