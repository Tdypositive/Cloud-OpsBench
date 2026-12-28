"""Replay archived Qwen responses through both packaged entry points without an API key."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack
from types import FunctionType, SimpleNamespace
from unittest.mock import patch

from adapters import DUAL, REPO, STUDY, engine
from asrs import snapshot_hooks
from ledger import restore, sha
from run_agent import dispatch_incident


SNAPSHOT = f"{STUDY}/{DUAL}/v3.1工作负载清单在线验收/results/workload-inventory-live-20261207-r2/live/model.jsonl"
INCIDENT = f"{STUDY}/{DUAL}/v3.1配额报障在线验收/results/quota-incident-directional-20261207"
RECEIPT = f"{STUDY}/{DUAL}/v3.1证据身份复用在线预实验/results/receipt-identity-20261207"


def replay(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    consumed = []

    def completion(**kwargs):
        row = rows[len(consumed)]
        if row["prompt_sha256"] != sha(kwargs["messages"][0]["content"].encode()):
            raise ValueError(f"Archived prompt differs at request {len(consumed) + 1}")
        consumed.append(row)
        content = row["text"]
        usage = None if row["usage"] is None else SimpleNamespace(model_dump=lambda **_kwargs: row["usage"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                                                        finish_reason=row["finish_reason"])],
                               usage=usage, model=row["model"], id=row["response_id"])

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))), consumed, len(rows)


def scripted_snapshot_check():
    """A controlled fixture using observed native case-41 query identities."""
    namespace = "boutique"
    draft = {"key_evidence_summary": "Controlled integration fixture over recorded quota rejection.",
             "top_3_predictions": [
                 {"rank": 1, "fault_object": "namespace/boutique", "root_cause": "namespace_pod_quota_exceeded"},
                 {"rank": 2, "fault_object": "app/recommendationservice", "root_cause": "kubernetes_object_creation_failure"},
                 {"rank": 3, "fault_object": "namespace/boutique", "root_cause": "namespace_cpu_quota_exceeded"}]}
    actions = iter([
        ("GetResources", {"resource_type": "deployments", "namespace": namespace}),
        ("DescribeResource", {"resource_type": "deployment", "name": "recommendationservice", "namespace": namespace}),
        ("DescribeResource", {"resource_type": "replicaset", "name": "recommendationservice-7bf5b7d9b8", "namespace": namespace}),
        ("Submit", draft),
    ])
    consumed = []

    def completion(**kwargs):
        if kwargs.get("response_format"):
            context = json.loads(kwargs["messages"][0]["content"].rsplit("\n", 1)[-1])
            ids = [span["id"] for observation in context["observations"]
                   if observation["status"] == "observed" and observation["tool"] == "DescribeResource"
                   for span in observation["spans"]
                   if "exceeded quota:" in span["text"] and "pods=" in span["text"]]
            if not ids:
                # This is an honest fixture verdict, not fabricated support.
                content = json.dumps({"candidate_id": "C1", "verdict": "unknown", "evidence_ids": []})
            else:
                content = json.dumps({"candidate_id": "C1", "verdict": "supported", "evidence_ids": ids[:3]})
        else:
            action, args = next(actions)
            content = f"Thought: Fixed snapshot acquisition fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
        consumed.append(content)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
                               usage=None, model="local-snapshot-fixture", id="local-fixture")

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))), consumed


def scripted_service_certificate_check():
    """Fixed known native service/25 identities; no model or label access."""
    ns = "boutique"
    app = "checkoutservice"
    draft = {"key_evidence_summary":"Scoped captured route predicate fixture.",
             "top_3_predictions":[{"rank":i, "fault_object":"app/"+app, "root_cause":cause}
                for i,cause in enumerate(("service_protocol_mismatch", "service_selector_mismatch",
                                          "service_port_mapping_mismatch"), 1)]}
    actions = iter([("DescribeResource", {"resource_type":kind, "name":name, "namespace":ns})
                    for kind,name in (("pods","checkoutservice-8445f8b6cb-ddpmg"),
                                      ("replicasets","checkoutservice-8445f8b6cb"),
                                      ("deployments",app), ("services",app))] + [("Submit", draft)])
    consumed = []
    def completion(**kwargs):
        if kwargs.get("response_format"):
            context = json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
            ids = [span["id"] for observation in context["observations"]
                   if observation["status"] == "observed" and observation["tool"] == "DescribeResource"
                   for span in observation["spans"] if "5050/UDP" in span["text"] or "5050/TCP" in span["text"]]
            content = json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown",
                                  "evidence_ids":ids[:3]})
        else:
            action,args = next(actions)
            content = f"Thought: Fixed native local route fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
        consumed.append(content)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                               usage=None,model="local-service-fixture",id="local-fixture")
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))), consumed


def scripted_component_effect_check():
    """Fixed observed identities from infrastructure/1, no live model."""
    draft = {"key_evidence_summary":"Scoped captured component and Pod effect fixture.",
             "top_3_predictions":[{"rank":i,"fault_object":"node/worker-01","root_cause":cause}
                 for i,cause in enumerate(("containerd_unavailable","kubelet_unavailable",
                                           "kube_proxy_unavailable"),1)]}
    actions = iter([
        ("CheckNodeServiceStatus",{"node_name":"worker-01","service_name":"containerd"}),
        ("DescribeResource",{"resource_type":"nodes","name":"worker-01"}),
        ("DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"adservice-d68dfc56-lbl9p"}),
        ("Submit",draft)])
    consumed = []
    def completion(**kwargs):
        if kwargs.get("response_format"):
            context = json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
            ids = [span["id"] for observation in context["observations"]
                   if observation["status"] == "observed"
                   for span in observation["spans"] if any(
                       term in span["text"] for term in ("inactive (dead)","container runtime is down",
                                                         "FailedCreatePodSandBox"))]
            content = json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown",
                                  "evidence_ids":ids[:3]})
        else:
            action,args = next(actions)
            content = f"Thought: Fixed observed component effect fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
        consumed.append(content)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                               usage=None,model="local-component-fixture",id="local-fixture")
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))), consumed


def scripted_alias_check(bundle, *, omit_admission=False):
    namespace = bundle["report"]["namespace"]
    inputs = [
        ("ReadReport", {}),
        ("GetRequestAudit", {"request_id": bundle["report"]["request_id"], "namespace": namespace}),
        ("ReadObservedBackend", {}),
        ("ReadHistoricalDenial", {}),
        ("GetAdmissionAudit", {"name": bundle["admission"]["attempt_id"], "namespace": namespace}),
    ]
    draft = {"key_evidence_summary": "Fixed fixture for equivalent admission reads.", "top_3_predictions": [
        {"rank": rank, "fault_object": namespace, "root_cause": cause} for rank, cause in enumerate((
            "namespace_pod_quota_exceeded", "lab_current_quota_attribution_refuted", "lab_current_quota_attribution_unverified"), 1)]}
    if omit_admission:
        inputs = inputs[:3]
    actions = iter([*inputs, ("Submit", draft)])

    def completion(**kwargs):
        if kwargs.get("response_format"):
            content = json.dumps({"candidate_id": "C1", "verdict": "supported", "evidence_ids": ["E3.0" if omit_admission else "E4.0"]})
        else:
            action, args = next(actions)
            content = f"Thought: Test the documented receipt path.\nAction: {action}\nAction Input: {json.dumps(args)}"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
                               usage=None, model="local-release-fixture", id="local-fixture")

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))



def verify_advisor_parity(directory):
    """Compare complete advice prompts and records with the actual archived classes."""
    from dataclasses import dataclass
    import sys
    from types import ModuleType
    from pydantic import BaseModel
    import cdea_advisor as current

    root = f"{STUDY}/CDEA嵌入Agent/"
    names = ("advisor", "scoped_advisor", "evidence_aware_advisor")
    destination = directory / "advisor-parity"
    restore(destination, include=lambda p: p.as_posix() in {root + name + ".py" for name in names})
    old = {}
    with patch.dict(sys.modules):
        for name in names:
            source = destination / root / (name + ".py")
            module = ModuleType(name)
            module.__file__ = str(source)
            sys.modules[name] = old[name] = module
            exec(compile(source.read_bytes(), str(source), "exec"), module.__dict__)

    class ListArgs(BaseModel):
        namespace: str
        resource_type: str

    class DescribeArgs(ListArgs):
        name: str

    @dataclass
    class State:
        metadata: dict
        history: list
        current_step: int

    registry = {"GetResources": SimpleNamespace(args_schema=ListArgs),
                "DescribeResource": SimpleNamespace(args_schema=DescribeArgs)}
    base = SimpleNamespace(build=lambda _: "frozen base")
    tools = SimpleNamespace(calls=1)
    args = {"namespace": "demo", "resource_type": "pods"}
    describe = args | {"name": "pod-a"}

    def step(index, tool, arguments, raw, error=None):
        return SimpleNamespace(step_id=index, action_type="tool", action_name=tool,
                               action_input=arguments, observation=raw, error=error)

    first = step(1, "GetResources", args, "NAME READY STATUS RESTARTS AGE\npod-a 0/1 Pending 0 1m")
    failed = step(2, "DescribeResource", describe, "", "TimeoutError")
    changed = step(3, "GetResources", args, "NAME READY STATUS RESTARTS AGE\npod-a 0/1 Running 1 2m")
    controller = step(4, "DescribeResource", {"namespace": "demo", "resource_type": "deployments", "name": "app"},
                      "Name: app\nNamespace: demo\nNewReplicaSet: app-abc\nReplicaFailure True FailedCreate")
    scheduling = step(5, "DescribeResource", describe,
                      "Name: pod-a\nNamespace: demo\nControlled By: ReplicaSet/app-abc\n"
                      "Warning FailedScheduling 2m default-scheduler 0/3 nodes are available: "
                      "1 node(s) had taint, 2 node(s) didn't match affinity.")
    sequences = [[first], [first], [first, failed], [first, failed, changed],
                 [first, failed, changed, controller], [first, failed, changed, controller, scheduling]]
    for name, cls in zip(names, (current.CDEAAdvisor, current.ScopedAdvisor, current.EvidenceAwareAdvisor), strict=True):
        previous = getattr(old[name], cls.__name__)(base, registry, tools)
        migrated = cls(base, registry, tools)
        for index, history in enumerate(sequences, 1):
            state = State({"namespace": "demo"}, history, index)
            if previous.build(state) != migrated.build(state) or previous.records != migrated.records:
                raise ValueError("CDEA advisor prompt/record differs: " + cls.__name__)

    retries = current.retryable_attempts([first, failed, changed], "demo")
    if retries != {current.action_key("DescribeResource", describe): 1}:
        raise ValueError("CDEA did not permit the scoped evidence-changed retry")
    if current.retryable_attempts([first, failed], "demo"):
        raise ValueError("CDEA permitted a retry without changed observations")
    if current.retryable_attempts([first, step(2, "DescribeResource", describe, "", "cache miss timeout"), changed], "demo"):
        raise ValueError("CDEA treated missing snapshot data as a retryable failure")


def verify_snapshot_conditions(runtime):
    """Exercise real archived observation adapters against controlled observations."""
    from asrs_snapshot import evaluate_snapshot
    from evidence_ledger import EvidenceLedger

    rules = runtime.component.load_rules()
    namespace = "demo"
    deploy = ("Name: app\nNamespace: demo\nReplicas: 1 desired | 0 updated | 0 total | 0 available\n"
              "NewReplicaSet: app-rs (0/1 replicas created)\nReplicaFailure True FailedCreate\n")
    replica = ("Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n"
               "Replicas: 0 current / 1 desired\n")

    def append(ledger, kind, name, raw):
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_name="DescribeResource",
                      action_input={"namespace": namespace, "resource_type": kind, "name": name},
                      observation=raw, error=None))

    def denial(dimension, value):
        return (f'Warning FailedCreate Error creating: pods "app-rs-p1" is forbidden: exceeded quota: demo, '
                f'requested: {dimension}={value}, used: {dimension}={value}, limited: {dimension}={value}\n')

    def evaluate(ledger, cause, target="namespace/demo"):
        candidate, details = evaluate_snapshot(ledger, {"root_cause": cause, "fault_object": target},
                                               runtime.component, rules)
        return {k: v.value for k, v in candidate.conditions.items()}, details

    cases = (("pod", "pods", "1"), ("cpu", "requests.cpu", "100m"),
             ("memory", "requests.memory", "1Gi"))
    for short, dimension, value in cases:
        cause = "namespace_" + short + "_quota_exceeded"
        ledger = EvidenceLedger(namespace)
        append(ledger, "deployment", "app", deploy)
        verdicts, details = evaluate(ledger, cause)
        if any(v != "unknown" for v in verdicts.values()) or len(details["next_checks"]) != 1:
            raise ValueError("Missing ReplicaSet must remain a scoped evidence gap")
        append(ledger, "replicaset", "app-rs", replica + denial(dimension, value))
        verdicts, details = evaluate(ledger, cause)
        if verdicts != dict(B="supported", M="supported", L="supported", X="unknown"):
            raise ValueError("Snapshot quota validator failed: " + short + str(verdicts))
        if any(v != "unknown" for v in evaluate(ledger, cause, "namespace/other")[0].values()):
            raise ValueError("Snapshot accepted a different namespace")
        if short == "pod":
            mixed = EvidenceLedger(namespace)
            append(mixed, "deployment", "app", deploy)
            append(mixed, "replicaset", "app-rs", replica + denial(dimension, value)
                   + denial("requests.cpu", "100m"))
            if evaluate(mixed, cause)[0]["X"] != "refuted":
                raise ValueError("Observed CPU rival did not block unique Pod quota attribution")
            append(ledger, "replicaset", "app-rs", replica + denial("requests.cpu", "100m"))
            if evaluate(ledger, cause)[0]["M"] != "conflict":
                raise ValueError("Conflicting ReplicaSet reads were not preserved")

    # Independently vary namespace/controller identities, replica counts,
    # resource quantities, units, and read order. A displayed "exceeded"
    # message whose quantities do not actually exceed hard must not prove M.
    metamorphic_checks = 0
    for ns, app, desired, short, dim, request, used, hard, repaired_hard in (
            ("tenant-green","orders-v9",3,"pod","pods","2","4","5","6"),
            ("stage-west","inventory-api",2,"cpu","requests.cpu","750m","1","1500m","2"),
            ("team-12","billing-worker",5,"memory","requests.memory","2Gi","3Gi","4Gi","5Gi")):
        rs = app+"-rev7"
        deployment=(f"Name: {app}\nNamespace: {ns}\nReplicas: {desired} desired | 0 updated | 0 total | 0 available\n"
                    f"NewReplicaSet: {rs} (0/{desired} replicas created)\nReplicaFailure True FailedCreate\n")
        replica_base=(f"Name: {rs}\nNamespace: {ns}\nControlled By: Deployment/{app}\n"
                      f"Replicas: 0 current / {desired} desired\n")
        cause="namespace_"+short+"_quota_exceeded"
        for limit, expected in ((hard,"supported"),(repaired_hard,"unknown")):
            event=(f'Warning FailedCreate Error creating: pods "{rs}-p" is forbidden: exceeded quota: tenant-cap, '
                   f'requested: {dim}={request}, used: {dim}={used}, limited: {dim}={limit}\n')
            reads=[("deployment",app,deployment),("replicaset",rs,replica_base+event)]
            for order in (reads,list(reversed(reads))):
                ledger=EvidenceLedger(ns)
                for kind,name,raw in order:
                    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name="DescribeResource",
                        action_input={"namespace":ns,"resource_type":kind,"name":name},observation=raw,error=None))
                verdicts,_=evaluate(ledger,cause,"namespace/"+ns)
                if (verdicts["B"]!="supported" or verdicts["M"]!=expected or verdicts["L"]!=expected
                        or verdicts["X"]=="supported"):
                    raise ValueError("Quota metamorphic quantity/identity test failed: "+str(verdicts))
                metamorphic_checks += 1
    print(json.dumps({"quota_metamorphic_checks":metamorphic_checks,"scope":"synthetic_runtime_validator_not_accuracy",
                      "live_model_requests":0}))

    # The exact error pattern is present in the benchmark. A recovered
    # account or a newer quota rejection does not erase its earlier mechanism.
    account_cause = "missing_service_account"
    cpu_cause = "namespace_cpu_quota_exceeded"
    account_target = "app/app"
    deploy_account = deploy + "  Service Account: demo-sa\n"
    replica_account = replica + "  Service Account: demo-sa\n"
    denied = ('Warning FailedCreate 103s replicaset-controller Error creating: pods "app-rs-" '
              'is forbidden: error looking up service account demo/demo-sa: serviceaccount "demo-sa" not found\n')
    cpu = denial("requests.cpu", "100m").replace("Warning FailedCreate ", "Warning FailedCreate 20s replicaset-controller ")
    ledger = EvidenceLedger(namespace)
    append(ledger, "deployment", "app", deploy_account)
    append(ledger, "replicaset", "app-rs", replica_account + denied)
    if evaluate(ledger, account_cause, account_target)[0] != dict(B="supported", M="supported", L="supported", X="unknown"):
        raise ValueError("Bound ServiceAccount denial was not independently recognized")
    if any(v != "unknown" for v in evaluate(ledger, account_cause, "app/other")[0].values()):
        raise ValueError("Account denial was assigned to an unrelated application")
    append(ledger, "serviceaccount", "demo-sa", "Name: demo-sa\nNamespace: demo\n")
    verdicts, details = evaluate(ledger, account_cause, account_target)
    if verdicts["M"] != "supported" or verdicts["L"] != "unknown" or verdicts["X"] != "unknown":
        raise ValueError("Current account presence was conflated with historical proof")
    if details["current_context"]["configured_account_present_refs"] != [3]:
        raise ValueError("Current account presence lost its evidence reference")
    witness = details.get("capture_counterwitness", {})
    if witness.get("refs") != [1, 2, 3] or witness.get("limit") != "not_attempt_bound" or details.get("competition_next_checks"):
        raise ValueError("Account capture counterwitness was not bounded to its source observations")

    mixed = EvidenceLedger(namespace)
    append(mixed, "deployment", "app", deploy_account)
    append(mixed, "replicaset", "app-rs", replica_account + denied + cpu)
    av, account_details = evaluate(mixed, account_cause, account_target)
    offers = account_details.get("competition_next_checks", [])
    if (len(offers) != 2 or offers[0]["arguments"]["name"] != "demo-sa"
            or offers[0]["basis"] != 2 or account_details.get("next_checks")):
        raise ValueError("Bound account rival capture offers were not independently anchored")
    cv, details = evaluate(mixed, cpu_cause)
    if (av["M"] != "supported" or av["L"] != "unknown" or cv["L"] != "supported" or cv["X"] != "unknown"
            or not details["recorded_rejections"][0]["definitely_older_than_an_observed_rejection"]):
        raise ValueError("Earlier account rejection was confused with newer quota rejection")
    from asrs_bounded import graded_decide
    def grade_creation(ledger):
        rows = [evaluate_snapshot(ledger, {"root_cause": cause, "fault_object": target}, runtime.component, rules)
                for cause, target in ((cpu_cause, "namespace/demo"), (account_cause, account_target))]
        return graded_decide(rows, proposed=cpu_cause+"@namespace/demo", format_valid=True,
                             remaining_tools=0, remaining_models=0)
    if grade_creation(mixed)["terminal_status"] != "stalled":
        raise ValueError("Older account event without current recovery was dismissed")
    append(mixed, "serviceaccount", "demo-sa", "Name: demo-sa\nNamespace: demo\n")
    graded = grade_creation(mixed)
    if (graded["terminal_status"] != "provisionally_resolved" or graded["decision"] != "abstain"
            or not graded["historical_competitors"] or graded["bounded_certificate"] is not None):
        raise ValueError("Verified older account rejection and current existence not distinguished")
    overlapping = EvidenceLedger(namespace)
    append(overlapping, "deployment", "app", deploy_account)
    append(overlapping, "replicaset", "app-rs", replica_account + denied.replace("103s", "20s") + cpu)
    append(overlapping, "serviceaccount", "demo-sa", "Name: demo-sa\nNamespace: demo\n")
    if grade_creation(overlapping)["historical_competitors"]:
        raise ValueError("Overlapping displayed ages were treated as a verified sequence")
    unresolved = EvidenceLedger(namespace)
    append(unresolved, "deployment", "app", deploy_account)
    append(unresolved, "replicaset", "app-rs", replica_account + cpu +
           "Warning FailedCreate 1s replicaset-controller unclassified error\n")
    if evaluate(unresolved, cpu_cause)[0]["L"] != "unknown":
        raise ValueError("Unclassified newer event did not block a stale current linkage")

    if rules:
        cause, rule = next(iter(rules.items()))
        ledger = EvidenceLedger(namespace)
        raw = (f"Service: {rule.component}\nNode: node-a\nStatus: {rule.component}.service\n"
               "   Active: inactive (dead)\n")
        ledger.append(SimpleNamespace(step_id=1, action_name="CheckNodeServiceStatus",
                      action_input={"node_name": "node-a", "service_name": rule.component},
                      observation=raw, error=None))
        verdicts, _ = evaluate(ledger, cause, "node/node-a")
        if verdicts != dict(B="supported", M="unknown", L="unknown", X="unknown"):
            raise ValueError("Local stopped component was incorrectly treated as a function outage")

    verdicts, details = evaluate(EvidenceLedger(namespace), "unsupported_fixture")
    if details["validator"] != "uncovered" or any(v != "unknown" for v in verdicts.values()):
        raise ValueError("An uncovered mechanism cannot be certified")


def main(data_root):
    with TemporaryDirectory(prefix="rca-v31-smoke-") as directory, engine(data_root) as runtime, ExitStack() as stack:
        import cdea
        import cdea_actions
        import cdea_control
        import observation_helpers as observations
        import claim_review
        import controller
        import runtime_v31
        import shared_gap_loop
        import unified_runtime
        import sys
        from rca_layout import RESEARCH
        with patch.object(sys, "path", [str(RESEARCH / "tests/runtime"), *sys.path]):
            from test_cdea_actions import ActionGateTests
        if any(module.select is not cdea.select for module in (runtime_v31, shared_gap_loop, unified_runtime)):
            raise ValueError("Runtime selector binding differs from CDEA")
        if any(module.select_check is not cdea_actions.select_check for module in
               (runtime_v31, shared_gap_loop, unified_runtime)):
            raise ValueError("Runtime action gate binding differs from shared CDEA action gate")
        for raw in ("", "NAME READY STATUS RESTARTS AGE\npod-a 0/1 Pending 0 2m",
                    "NAME READY STATUS RESTARTS AGE\npod-a ?/1 Pending 0 2m"):
            if observations.inventory(raw) != cdea_control._frozen_inventory(raw):
                raise ValueError("Inventory parser differs from the frozen implementation")
        raw = ("Name: pod-a\nNamespace: demo\nControlled By: ReplicaSet/app-a\n"
               "Warning FailedScheduling no eligible nodes")
        for args in ((raw, "demo", "pod-a", "app-a", 1), (raw, "other", "pod-a", "app-a", 1)):
            if observations.scoped_warnings(*args) != cdea_control._frozen_scoped_warnings(*args):
                raise ValueError("Warning parser differs from the frozen implementation")
        args = ("pod", "DescribeResource", {"namespace": "demo", "name": "pod-a"})
        if cdea_actions.Check(*args).signature != controller._frozen_Check(*args).signature:
            raise ValueError("Candidate identity changed during migration")
        # Reconstitute the historical function's global bindings for independent parity.
        frozen_globals = dict(claim_review.__dict__)
        frozen_globals["validated_arguments"] = claim_review._frozen_validated_arguments
        frozen_select = FunctionType(claim_review._frozen_select_check.__code__, frozen_globals)
        fixture = ActionGateTests()
        fixture.setUp()
        for proposed in ([fixture.check("pod-b"), fixture.check()],
                         [fixture.check("pod"), fixture.check(basis=99), fixture.check()],
                         [fixture.check(), fixture.check(arguments=fixture.check()["arguments"] | {"resource_type": "pods"})]):
            if frozen_select(proposed, fixture.ledger, fixture.registry) != cdea_actions.select_check(
                    proposed, fixture.ledger, fixture.registry):
                raise ValueError("Shared action gate differs from the frozen compatibility policy")
        if controller.choose is not cdea.choose or controller.Action is not cdea.Action:
            raise ValueError("Old controller is not bound to the common selector")
        moves = [cdea.Action("discover", frozenset({"identity"})),
                 cdea.Action("read", frozenset({"fact"}), frozenset({"identity"})),
                 cdea.Action("verify", frozenset({"proof"}), frozenset({"fact"}))]
        goals = [("supports", {"proof"})]
        if controller._frozen_choose(set(), goals, moves, set(), 2, "cdea") != "discover":
            raise ValueError("Frozen selector comparison fixture changed")
        if controller.choose(set(), goals, moves, set(), 2, "cdea") is not None:
            raise ValueError("Unified selector proposed a plan outside the budget")
        if controller.choose(set(), goals, moves, set(), 3, "cdea") != "discover":
            raise ValueError("Unified selector failed a feasible dependency chain")
        # Exercise the actual legacy caller, rather than only comparing standalone functions.
        investigation = controller.SelectorInvestigation("demo", "app")
        investigation.facts = {
            "selector": {"value": {"app": "app"}},
            "deployment": {"value": {"replica": "app-rs"}},
            "replica": {"value": {"name": "app-rs"}},
            "pod_candidates": {"value": ["app-rs-pod"]},
        }
        check = investigation.focus(set(), 1)
        if check is None or check.tool != "DescribeResource" or check.arguments.get("name") != "app-rs-pod":
            raise ValueError("Old selector investigation failed through the common selector")
        controller_selector = stack.enter_context(patch.object(controller, "choose", wraps=controller.choose))
        import model_runtime
        if (runtime.model_module is not model_runtime
                or runtime.model_class is not model_runtime.BudgetModel
                or runtime.kernel.core.BudgetModel is not model_runtime.BudgetModel):
            raise ValueError("Runtime did not bind both diagnostic routes to the extracted model")
        import observation_helpers as helpers
        import run_pilot as frozen
        from audit_cold_start import field as frozen_field, label_map as frozen_label_map, rows as frozen_rows
        from evidence_semantics import response_status as frozen_status
        comparisons = (
            (helpers.field, frozen_field, [("Name: one\nNamespace: demo", "Name"), ("", "Name")]),
            (helpers.label_map, frozen_label_map, [("a=b,c=d",), ("bad",), ("",), ("a=b=c",)]),
            (helpers.rows, frozen_rows, [("NAME STATUS\np Running", ["NAME", "STATUS"]),
                                         ("OTHER STATUS\np Running", ["NAME", "STATUS"])]),
            (helpers.named, frozen.named, [("Name: p\nNamespace: demo", "demo", "p"),
                                           ("Name: p\nNamespace: other", "demo", "p")]),
            (helpers.response_status, frozen_status,
             [(raw,) for raw in (None, [], {}, "", "No resources found", "Connection failed",
                                  "Error from server (NotFound)", "Error: denied", "p Running", {"items": []})]),
        )
        for migrated, historical, cases in comparisons:
            for arguments in cases:
                if migrated(*arguments) != historical(*arguments):
                    raise ValueError("Observation parser differs from frozen implementation: " + migrated.__name__)
        import evidence_ledger
        from ledger import evidence_ledger as make_ledger
        if runtime.kernel.core.EvidenceLedger is not evidence_ledger.EvidenceLedger:
            raise ValueError("Snapshot route did not bind the extracted evidence ledger")
        journal = make_ledger(runtime.kernel.core, "boutique")
        if type(journal) is not evidence_ledger.EvidenceLedger:
            raise ValueError("Incident route did not bind the extracted evidence ledger")
        step = SimpleNamespace(step_id=1, action_name="GetResources",
                               action_input={"namespace": "boutique", "resource_type": "pods"},
                               observation="fixture error", error="fixture error")
        journal.append(step)
        if (journal.raw(1) != step.observation or journal.entries[0]["status"] != "error"
                or journal.entries[0]["observation_sha256"] != sha(step.observation.encode())
                or journal.entries[0]["facts"] or len(journal.attempted) != 1):
            raise ValueError("Extracted evidence ledger error-observation contract failed")
        import cdea_advisor
        if (not issubclass(runtime_v31.BudgetAdvisor, cdea_advisor.EvidenceAwareAdvisor)
                or not issubclass(unified_runtime.UnifiedAdvisor, cdea_advisor.EvidenceAwareAdvisor)):
            raise ValueError("Diagnostic advisor does not use the consolidated implementation")
        path = Path(directory)
        verify_advisor_parity(path)
        verify_snapshot_conditions(runtime)
        restore(path, prefixes=(SNAPSHOT, INCIDENT + "/r01/model.jsonl", INCIDENT + "/tool_views.json",
                                RECEIPT + "/tool_views.json", RECEIPT + "/already_read/on/model.jsonl"))
        import quota_online
        r = runtime.kernel.r
        sdk, consumed, expected = replay(path / SNAPSHOT)
        snap = runtime.kernel.dispatch("boutique/admission/41", path / "snapshot", r.Settings(), sdk, snapshot_hooks(runtime), quota_online.QuotaContext)
        if len(consumed) != expected or snap["status"] != "accept" or snap["predictions"][0]["root_cause"] != "namespace_pod_quota_exceeded":
            raise ValueError(f"Snapshot contract failed: {len(consumed)}/{expected} archived responses and {snap['status']}")
        sdk, consumed, expected = replay(path / SNAPSHOT)
        strict_snapshot = runtime.kernel.dispatch("boutique/admission/41", path / "strict-snapshot",
                          r.Settings(), sdk, snapshot_hooks(runtime, strict=True), quota_online.QuotaContext)
        snapshot_reviews = json.loads((path / "strict-snapshot/reviews.json").read_text(encoding="utf-8"))
        strict_event = snapshot_reviews[-1]
        strict_lead = strict_event["asrs_conditions"][0]
        if (len(consumed) != expected or strict_snapshot["status"] != "abstain" or strict_snapshot["predictions"]
                or strict_event.get("asrs_error") or strict_event["asrs_decision"]["decision"] != "abstain"
                or strict_lead["validator"] != "snapshot_quota"
                or strict_lead["conditions"]["X"]["verdict"] != "unknown"):
            raise ValueError("Strict benchmark snapshot accepted without validated competitor coverage")
        sdk, consumed, expected = replay(path / SNAPSHOT)
        bml_snapshot = runtime.kernel.dispatch("boutique/admission/41", path / "bml-snapshot",
                         r.Settings(), sdk, snapshot_hooks(runtime, bml_ablation=True), quota_online.QuotaContext)
        bml_reviews = json.loads((path / "bml-snapshot/reviews.json").read_text(encoding="utf-8"))
        local_event = bml_reviews[-1]
        local_gate = local_event["asrs_decision"]
        local_conditions = local_gate["conditions"][local_gate["proposed"]]
        if (len(consumed) != expected or local_gate["acceptance_policy"] != "bml_ablation"
                or local_gate.get("qualification") != "local_attribution_not_exhaustive_exclusion"
                or bml_snapshot["status"] != "accept" or local_conditions["X"] != "unknown"
                or local_event["verification"] != "local_bml_ablation"):
            raise ValueError("BML ablation did not reproduce its separate local attribution contract")
        # New graded stopping must preserve provisional non-submission
        # through the actual runtime, not just the pure decision helper.
        # Three tool calls deliberately leave no remaining follow-up budget.
        from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation, CANARY
        def isolated_dispatch(case, destination, settings, sdk):
            with metadata_canary(Path(data_root).resolve() / "benchmark" / case) as isolation:
                sdk.chat.completions.create = guarded_completion(sdk.chat.completions.create, isolation)
                result = runtime.kernel.dispatch(case, destination, settings, sdk,
                                  snapshot_hooks(runtime, graded_bounded=True), quota_online.QuotaContext)
            for name in ("trace.json","reviews.json","ledger.json","result.json"):
                if CANARY in (destination / name).read_text(encoding="utf-8"):
                    raise ValueError("Answer canary leaked into persisted diagnostic output")
            print(json.dumps({"diagnostic_isolation_fixture":dict(verify_isolation(isolation),case=case)}))
            return result
        # Exercise the actual native GetAlerts wrapper and the observation
        # string conversion used by ToolExecutor. No hidden label or metric
        # series is consumed, and no causal verdict is promoted.
        from tools.cloudops import build_tool_registry, create_k8s_tools
        from asrs_performance import alert_rows
        performance_case=Path(data_root).resolve()/"benchmark/boutique/performance/1"
        with metadata_canary(performance_case) as source_isolation:
            registry=build_tool_registry(create_k8s_tools(str(performance_case),system="boutique",fault_category="performance"))
            raw=registry["GetAlerts"]._run()
            parsed=alert_rows(str(raw))
        if not isinstance(raw,dict) or not parsed or not any("cpu_throttling_summary" in row["categories"] for row in parsed):
            raise ValueError("Native performance alert representation failed")
        if source_isolation["label_read_attempts"]:
            raise ValueError("Performance source fixture accessed evaluation labels")
        print(json.dumps({"native_performance_alert_parse":{"native_dict":True,"aggregate_rows":len(parsed),
            "causal_conditions_promoted":0,"live_model_requests":0}}))
        # Controlled no-submit path: the fixed model returns two identical
        # requests followed by a truncated invalid action. This validates
        # attribution telemetry, not a claim that CDEA caused live loops.
        from pre_submit_audit import from_run as audit_progress
        for strategy in ("direct_fill","cdea"):
            progress_calls=[]
            def progress_completion(**kwargs):
                if kwargs.get("response_format"):
                    raise AssertionError("No draft should reach review")
                progress_calls.append(1)
                content=("Thought: Controlled repeat.\nAction: GetResources\nAction Input: "
                         +json.dumps({"resource_type":"deployments","namespace":"boutique"}))
                finish="stop"
                if len(progress_calls)==3:
                    content="Thought: Incomplete diagnostic response."
                    finish="length"
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                    finish_reason=finish)],usage=None,model="local-progress",id="local-fixture")
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=progress_completion)))
            progress_path=path/("progress-"+strategy)
            exhausted=isolated_dispatch("boutique/admission/41",progress_path,
                       r.Settings(tools=3,models=3,acquisition=strategy),sdk)
            progress=audit_progress(progress_path)
            counts=progress["pre_submit_counts"]
            if (exhausted["model_calls"]!=3 or exhausted["status"]=="accept"
                    or progress["first_submit_attempt_seen"]
                    or counts.get("tool_steps")!=1
                    or counts.get("new_observed_receipts")!=1
                    or counts.get("repeated_tool_identity",0)!=0
                    or counts.get("invalid_or_non_tool_steps")!=2
                    or progress["longest_without_new_observed_receipt"]!=2
                    or progress["whole_run_finish_reasons"]!={"stop":2,"length":1}):
                raise ValueError("Native pre-submit audit failed: "+json.dumps(progress))
            print(json.dumps({"native_pre_submit_progress":{"strategy":strategy,"status":exhausted["status"],
                "model_calls":exhausted["model_calls"],"progress":progress,"live_model_requests":0}}))
        sdk, graded_calls = scripted_snapshot_check()
        graded = isolated_dispatch("boutique/admission/41",path / "graded-snapshot",r.Settings(tools=3),sdk)
        graded_events = json.loads((path / "graded-snapshot/reviews.json").read_text(encoding="utf-8"))
        graded_event = graded_events[-1]
        graded_gate = graded_event.get("asrs_decision", {})
        if (graded["status"] != "abstain" or graded["predictions"] or len(graded_calls) != 5
                or graded_gate.get("terminal_status") != "provisionally_resolved"
                or graded_gate.get("conditions", {}).get(graded_gate.get("proposed"), {}).get("X") != "unknown"
                or not graded_event.get("provisional_prediction")
                or graded_event.get("asrs_error")):
            raise ValueError("Graded provisional actual hook fixture failed: " + json.dumps(graded_event))
        print(json.dumps({"graded_provisional_hook_fixture":{"native_status":graded["status"],
                         "terminal_status":graded_gate["terminal_status"],"model_calls":len(graded_calls),
                         "tool_calls":graded["tools"],"live_model_requests":0}}))
        # An independently unqualified lead with exhausted tool budget
        # must not consume a numbered model review. Keep the same native
        # fixture observations, but reverse the candidate order.
        sdk, stalled_calls = scripted_snapshot_check()
        original_completion = sdk.chat.completions.create
        def stalled_completion(**kwargs):
            if kwargs.get("response_format"):
                raise AssertionError("Stalled evidence must not trigger model review")
            reply = original_completion(**kwargs)
            message = reply.choices[0].message
            if "\nAction: Submit\n" in message.content:
                prefix, raw = message.content.split("\nAction Input: ", 1)
                draft = json.loads(raw)
                rows = draft["top_3_predictions"]
                draft["top_3_predictions"] = [dict(row, rank=i)
                    for i, row in enumerate(reversed(rows), 1)]
                message.content = prefix + "\nAction Input: " + json.dumps(draft)
            return reply
        sdk.chat.completions.create = stalled_completion
        stalled = isolated_dispatch("boutique/admission/41",path / "evidence-first-stalled",
                                   r.Settings(tools=3),sdk)
        stalled_event = json.loads((path / "evidence-first-stalled/reviews.json").read_text(encoding="utf-8"))[-1]
        if (stalled["status"] != "abstain" or stalled["predictions"]
                or len(stalled_calls) != 4
                or stalled_event.get("review_phase") != "skipped_independent_gate_stalled"
                or [t["action"] for t in stalled_event.get("stop_transitions",[])] != ["abstain"]
                or stalled_event.get("review_attempts") or stalled_event.get("asrs_error")
                or stalled_event.get("asrs_decision",{}).get("terminal_status") != "stalled"):
            raise ValueError("Evidence-first stalled hook fixture failed: " + json.dumps(stalled_event))
        print(json.dumps({"evidence_first_stalled_fixture": {
            "native_status":stalled["status"], "model_calls":len(stalled_calls),
            "numbered_reviews":0, "live_model_requests":0}}))
        # Submit before the active ReplicaSet is read. The planner must
        # take the missing read, defer review, then review a fresh draft.
        sdk, _ = scripted_snapshot_check()
        original_completion = sdk.chat.completions.create
        issued = []
        saved_submit = None
        def deferred_completion(**kwargs):
            nonlocal saved_submit
            if kwargs.get("response_format"):
                if issued != ["diagnostic", "diagnostic", "diagnostic", "diagnostic"]:
                    raise AssertionError("Review was not deferred until the fresh draft")
                issued.append("review")
                return original_completion(**kwargs)
            issued.append("diagnostic")
            if len(issued) <= 2:
                return original_completion(**kwargs)
            if len(issued) == 3:
                original_completion(**kwargs)  # skip scripted direct ReplicaSet read
                saved_submit = original_completion(**kwargs)
                return saved_submit
            if len(issued) == 4 and saved_submit is not None:
                return saved_submit
            raise AssertionError("Unexpected evidence-first diagnostic request")
        sdk.chat.completions.create = deferred_completion
        deferred = isolated_dispatch("boutique/admission/41",path / "evidence-first-deferred",
                                    r.Settings(tools=3),sdk)
        deferred_events = json.loads((path / "evidence-first-deferred/reviews.json").read_text(encoding="utf-8"))
        if (deferred["status"] != "abstain" or deferred["predictions"] or issued.count("review") != 1
                or len(deferred_events) != 2
                or deferred_events[0].get("review_phase") != "deferred_new_observations"
                or deferred_events[0].get("review_attempts")
                or not deferred_events[0].get("strict_followups")
                or deferred_events[-1].get("review_phase") != "qualified_stable_evidence"
                or not deferred_events[-1].get("provisional_prediction")
                or [t["action"] for t in deferred_events[0].get("stop_transitions",[])] != ["read","redraft"]
                or [t["action"] for t in deferred_events[-1].get("stop_transitions",[])] != ["review","provisional"]):
            raise ValueError("Evidence-first fresh review fixture failed: " + json.dumps(deferred_events))
        print(json.dumps({"evidence_first_deferred_fixture": {
            "native_status":deferred["status"], "model_calls":len(issued),
            "numbered_reviews":1, "live_model_requests":0}}))
        sdk, service_calls = scripted_service_certificate_check()
        route = isolated_dispatch("boutique/service/25",path / "graded-route",r.Settings(tools=4),sdk)
        route_events = json.loads((path / "graded-route/reviews.json").read_text(encoding="utf-8"))
        route_event = route_events[-1]
        route_gate = route_event.get("asrs_decision", {})
        if (route["status"] != "accept" or len(service_calls) != 6
                or route_gate.get("terminal_status") != "resolved_bounded_local"
                or route_gate.get("conditions", {}).get(route_gate.get("proposed"), {}).get("X") != "unknown"
                or (route_gate.get("bounded_certificate") or {}).get("X_local") != "supported"
                or route_event.get("asrs_error")):
            raise ValueError("Graded route native hook fixture failed: " + json.dumps(route_event))
        print(json.dumps({"graded_local_accept_hook_fixture":{"native_status":route["status"],
                         "terminal_status":route_gate["terminal_status"],"model_calls":len(service_calls),
                         "tool_calls":route["tools"],"live_model_requests":0}}))
        # Native startup case, fixed responses. The positive result must
        # traverse the actual hook and numbered review, not just the gate.
        from independent_evidence import capturing_hook, save_observations
        from fixed_prefix_review import restore_prefix, compare_prefix
        from asrs_workload import DNS, IMAGE, PULL_SECRET
        for observable_policy, review_verdict in ((False,"supported"), (True,"supported"), (True,"unknown")):
            ns, app, rs_name = "boutique", "adservice", "adservice-7b5ff9bbd7"
            pred = [{"rank":i,"fault_object":"app/"+app,"root_cause":cause}
                    for i,cause in enumerate((DNS,IMAGE,PULL_SECRET),1)]
            submit = {"key_evidence_summary":"Native waiting-container DNS observation fixture.",
                      "top_3_predictions":pred}
            scripted = iter([("DescribeResource", {"resource_type":kind,"namespace":ns,"name":name})
                            for kind,name in (("pods",rs_name+"-r2s5r"),("replicasets",rs_name),("deployments",app))]
                            + [("Submit",submit)])
            calls = []
            def startup_completion(**kwargs):
                if kwargs.get("response_format"):
                    calls.append("review")
                    context=json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
                    ids=[span["id"] for row in context["observations"] if row["status"]=="observed"
                         for span in row["spans"] if "no such host" in span["text"] or "ErrImagePull" in span["text"]]
                    if not ids:
                        raise AssertionError("Native startup evidence missing from review")
                    content=json.dumps({"candidate_id":"C1","verdict":review_verdict,
                                        "evidence_ids":ids[:3] if review_verdict=="supported" else []})
                else:
                    calls.append("diagnostic")
                    action,args=next(scripted)
                    content=f"Thought: Native startup observation fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                    finish_reason="stop")],usage=None,model="local-startup-fixture",id="local-fixture")
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=startup_completion)))
            destination=path/f"observable-startup-{observable_policy}-{review_verdict}"
            factory,captured=capturing_hook(snapshot_hooks(runtime, observable=observable_policy,
                graded_bounded=not observable_policy))
            with metadata_canary(Path(data_root).resolve()/"benchmark/boutique/startup/1") as isolation:
                sdk.chat.completions.create=guarded_completion(sdk.chat.completions.create,isolation)
                native_result=runtime.kernel.dispatch("boutique/startup/1",destination,
                    r.Settings(tools=3,models=10),sdk,factory,quota_online.QuotaContext)
            verify_isolation(isolation)
            save_observations(destination,captured)
            event=json.loads((destination/"reviews.json").read_text(encoding="utf-8"))[-1]
            gate=event.get("asrs_decision",{})
            should_accept=observable_policy and review_verdict=="supported"
            if ((native_result["status"]=="accept") != should_accept or bool(native_result["predictions"]) != should_accept
                    or calls.count("review")!=1 or event.get("asrs_error")
                    or gate.get("conditions",{}).get(DNS+"@app/"+app,{}).get("X")!="unknown"):
                raise ValueError("Native observable startup acceptance/review guard failed")
            if should_accept and gate.get("terminal_status")!="resolved_observable_local":
                raise ValueError("Native observable startup did not use the new qualification path")
            ledger=restore_prefix(destination,ns)
            compared=compare_prefix(ledger,pred,runtime,runtime.component.load_rules())
            if (compared["graded_bounded"]["decision"]!="abstain"
                    or compared["observable_sufficient"]["decision"]!="accept"):
                raise ValueError("Native same-prefix qualification comparison failed")
            print(json.dumps({"observable_startup_native_fixture":{"observable":observable_policy,
                "review":review_verdict,"status":native_result["status"],"model_calls":len(calls),
                "raw_prefix_reproduced":True,"live_model_requests":0}}))
        # Withhold the first Pod/ReplicaSet reads from the existing native
        # route fixture. Verify the graded runtime tries actual inventory
        # discovery, and never treats a name match as proof of ownership.
        sdk, _ = scripted_service_certificate_check()
        original_completion = sdk.chat.completions.create
        discovery_calls = []
        discovery_draft = None
        def discovery_completion(**kwargs):
            nonlocal discovery_draft
            if kwargs.get("response_format"):
                discovery_calls.append("review")
                return original_completion(**kwargs)
            discovery_calls.append("diagnostic")
            if discovery_draft is not None:
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=discovery_draft),
                    finish_reason="stop")],usage=None,model="local-binding-discovery",id="local-binding-discovery")
            if len(discovery_calls) == 1:
                original_completion(**kwargs)
                original_completion(**kwargs)
            response = original_completion(**kwargs)
            text = response.choices[0].message.content
            if "\nAction: Submit\n" in text:
                discovery_draft = text
            return response
        sdk.chat.completions.create = discovery_completion
        discovery = isolated_dispatch("boutique/service/25",path / "graded-binding-discovery",
                                      r.Settings(tools=6),sdk)
        discovery_events = json.loads((path / "graded-binding-discovery/reviews.json").read_text(encoding="utf-8"))
        attempts = [row for event in discovery_events for row in event.get("strict_followups",[])]
        if (not attempts or attempts[0]["action"]["tool"] != "GetResources"
                or attempts[0]["action"]["arguments"]["resource_type"] != "pods"
                or any(event.get("asrs_error") for event in discovery_events)):
            raise ValueError("Grounded Pod identity discovery not exercised")
        discovery_gate = discovery_events[-1].get("asrs_decision",{})
        if discovery["status"] == "accept":
            if (not discovery_gate.get("bounded_certificate")
                    or discovery_gate["conditions"][discovery_gate["proposed"]]["B"] != "supported"):
                raise ValueError("Unbound discovered Pod was accepted")
        elif discovery["status"] != "abstain":
            raise ValueError("Unexpected native identity discovery outcome")
        print(json.dumps({"native_workload_binding_discovery_capability":{
            "native_status":discovery["status"],"automatic_attempts":len(attempts),
            "numbered_reviews":discovery_calls.count("review"),
            "terminal_status":discovery_gate.get("terminal_status"),"live_model_requests":0}}))
        # Replay an already exposed native probe fault. All observations,
        # including positive same-Pod connectivity, come from native tools.
        probe_app = "checkoutservice"
        probe_ns = "boutique"
        probe_draft = {"key_evidence_summary":"Controlled captured liveness probe configuration fixture.",
            "top_3_predictions":[{"rank":i,"fault_object":"app/"+probe_app,"root_cause":cause}
                for i,cause in enumerate(("liveness_probe_incorrect_port",
                    "liveness_probe_incorrect_protocol","liveness_probe_incorrect_timing"),1)]}
        probe_actions = iter([("DescribeResource",{"resource_type":kind,"name":name,"namespace":probe_ns})
            for kind,name in (("pods","checkoutservice-7ff8466b8f-stklt"),
                              ("replicasets","checkoutservice-7ff8466b8f"),
                              ("deployments",probe_app))])
        probe_calls = []
        def probe_completion(**kwargs):
            if kwargs.get("response_format"):
                context = json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
                ids = [span["id"] for observation in context["observations"]
                       if observation["status"] == "observed"
                       for span in observation["spans"] if any(
                           term in span["text"] for term in ("Liveness probe failed:",
                               "failed liveness probe","Connection Succeeded"))]
                content = json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown",
                                      "evidence_ids":ids[:3]})
                probe_calls.append("review")
            else:
                action,args = next(probe_actions,("Submit",probe_draft))
                content = f"Thought: Fixed native probe fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
                probe_calls.append("diagnostic")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                                   usage=None,model="local-probe-certificate-fixture",id="local-fixture")
        probe_sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=probe_completion)))
        probe = isolated_dispatch("boutique/runtime/10",path / "graded-probe-certificate",
                                  r.Settings(tools=4),probe_sdk)
        probe_events = json.loads((path / "graded-probe-certificate/reviews.json").read_text(encoding="utf-8"))
        probe_gate = probe_events[-1]["asrs_decision"]
        probe_reads = [row for event in probe_events for row in event.get("strict_followups",[])]
        print(json.dumps({"native_probe_receipt_contract":{
            "automatic_ids":[row.get("receipt",{}).get("step") for row in probe_reads],
            "coverage_ids":(probe_gate.get("bounded_certificate") or {}).get("coverage_refs",[])}}))
        if (probe["status"] != "accept" or len(probe_reads) != 1
                or probe_reads[0]["action"]["tool"] != "CheckServiceConnectivity"
                or probe_calls.count("review") != 1
                or (probe_gate.get("bounded_certificate") or {}).get("domain") != "captured_liveness_peer_configuration_predicates"
                or probe_gate["conditions"][probe_gate["proposed"]]["X"] != "unknown"):
            raise ValueError("Native probe certificate fixture failed: "+json.dumps(probe_gate))
        print(json.dumps({"native_liveness_certificate_capability":{
            "native_status":probe["status"],"automatic_attempts":len(probe_reads),
            "numbered_reviews":probe_calls.count("review"),
            "terminal_status":probe_gate["terminal_status"],"live_model_requests":0}}))
        # Native all-node absolute capacity evidence, including a partial cordon.
        capacity_app = "frontend"
        capacity_ns = "boutique"
        capacity_draft = {"key_evidence_summary":"Controlled captured node allocatable capacity fixture.",
            "top_3_predictions":[{"rank":i,"fault_object":"app/"+capacity_app,"root_cause":cause}
                for i,cause in enumerate(("cpu_capacity_mismatch",
                    "node_cordon_mismatch","node_selector_mismatch"),1)]}
        capacity_actions = iter([("DescribeResource",{"resource_type":kind,"name":name,"namespace":capacity_ns})
            for kind,name in (("pods","frontend-6ffb85fd4-fc6tb"),
                              ("replicasets","frontend-6ffb85fd4"))]
            + [("GetClusterConfiguration",{})])
        capacity_calls = []
        def capacity_completion(**kwargs):
            if kwargs.get("response_format"):
                context = json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
                ids = [span["id"] for observation in context["observations"]
                       if observation["status"] == "observed"
                       for span in observation["spans"] if "Insufficient cpu" in span["text"]]
                content = json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown",
                                      "evidence_ids":ids[:3]})
                capacity_calls.append("review")
            else:
                action,args = next(capacity_actions,("Submit",capacity_draft))
                content = f"Thought: Fixed native capacity fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
                capacity_calls.append("diagnostic")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                                   usage=None,model="local-capacity-certificate-fixture",id="local-fixture")
        capacity_sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=capacity_completion)))
        capacity = isolated_dispatch("boutique/scheduling/20",path / "graded-absolute-capacity",
                                     r.Settings(tools=3),capacity_sdk)
        capacity_events = json.loads((path / "graded-absolute-capacity/reviews.json").read_text(encoding="utf-8"))
        capacity_gate = capacity_events[-1]["asrs_decision"]
        cert = capacity_gate.get("bounded_certificate") or {}
        if (capacity["status"] != "accept" or capacity_calls.count("review") != 1
                or cert.get("domain") != "captured_absolute_capacity_and_placement_predicates"
                or len(cert.get("lead_blocked_nodes",[])) != 4
                or capacity_gate["conditions"][capacity_gate["proposed"]]["X"] != "unknown"):
            raise ValueError("Native capacity certificate fixture failed: "+json.dumps(capacity_gate))
        print(json.dumps({"native_absolute_capacity_capability":{
            "native_status":capacity["status"],"nodes":len(cert["lead_blocked_nodes"]),
            "numbered_reviews":capacity_calls.count("review"),
            "terminal_status":capacity_gate["terminal_status"],"live_model_requests":0}}))
        # Native current quota corroboration with a retained older account
        # rejection. Read the actual named account, quota list and detail.
        creation_ns = "boutique"
        creation_app = "adservice"
        creation_draft = {"key_evidence_summary":"Controlled native current quota rejection fixture.",
            "top_3_predictions":[
                {"rank":1,"fault_object":"namespace/"+creation_ns,"root_cause":"namespace_cpu_quota_exceeded"},
                {"rank":2,"fault_object":"app/"+creation_app,"root_cause":"missing_service_account"},
                {"rank":3,"fault_object":"namespace/"+creation_ns,"root_cause":"namespace_memory_quota_exceeded"}]}
        # Exercise the production Advisor with real native observations,
        # without a draft or any model calls. The existing local certificate
        # constructor determines which next read is legal.
        from evidence_ledger import EvidenceLedger
        from advisor_plan import candidate_choices
        from asrs_snapshot import evaluate_snapshot_candidates
        from asrs_bounded import graded_decide
        from cdea import advice_decision
        source_path=Path(data_root).resolve()/"benchmark/boutique/admission/12"
        with metadata_canary(source_path) as advisor_isolation:
            registry=build_tool_registry(create_k8s_tools(str(source_path),system="boutique",fault_category="admission"))
            ledger=EvidenceLedger(creation_ns)
            def record_advisor_read(tool,args):
                raw=str(registry[tool]._run(**args))
                ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
                    action_name=tool,action_input=args,observation=raw,error=None))
            for kind,name in (("deployments",creation_app),("replicasets","adservice-b7d6498c7")):
                record_advisor_read("DescribeResource",{"resource_type":kind,"name":name,"namespace":creation_ns})
            rules=runtime.component.load_rules()
            planned=[]
            joint_count=0
            for _ in range(4):
                evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,rules)
                offer=candidate_choices(evaluated,ledger,registry,50-len(ledger.entries))
                if offer is None:
                    break
                question,checks,_=offer
                plan=advice_decision(question,checks,50-len(ledger.entries))
                if plan["selected"] is None:
                    break
                if plan.get("joint_priority",{}).get("status")=="evaluated":
                    joint_count+=1
                choice=next(c for c in checks if c.signature==plan["selected"])
                planned.append(choice.tool)
                record_advisor_read(choice.tool,choice.arguments)
            evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,rules)
            qualified=[c.identity for c,_ in evaluated if all(c.conditions[k]=="supported" for k in "BML")
                and graded_decide(evaluated,proposed=c.identity,format_valid=True,remaining_tools=0,
                    remaining_models=0)["decision"]=="accept"]
            if len(planned)!=3 or joint_count!=1 or len(qualified)!=1 or advisor_isolation["label_read_attempts"]:
                raise ValueError("Native pre-submit certificate opportunity failed")
            print(json.dumps({"native_advisor_certificate_recovery":{"followup_reads":len(planned),
                "joint_evaluations":joint_count,"qualified_candidates":len(qualified),
                "actual_model_requests":0,"scope":"native_fixture_not_accuracy"}}))
        creation_actions = iter([("DescribeResource",{"resource_type":kind,"name":name,"namespace":creation_ns})
            for kind,name in (("deployments",creation_app),("replicasets","adservice-b7d6498c7"))])
        creation_calls = []
        def creation_completion(**kwargs):
            if kwargs.get("response_format"):
                context = json.loads(kwargs["messages"][0]["content"].rsplit("\n",1)[-1])
                ids = [span["id"] for observation in context["observations"]
                       if observation["status"] == "observed"
                       for span in observation["spans"] if "exceeded quota:" in span["text"] and "requests.cpu" in span["text"]]
                content = json.dumps({"candidate_id":"C1","verdict":"supported" if ids else "unknown",
                                      "evidence_ids":ids[:3]})
                creation_calls.append("review")
            else:
                action,args = next(creation_actions,("Submit",creation_draft))
                content = f"Thought: Fixed native quota corroboration fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
                creation_calls.append("diagnostic")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                                   usage=None,model="local-creation-certificate-fixture",id="local-fixture")
        creation_sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=creation_completion)))
        creation_result = isolated_dispatch("boutique/admission/12",path / "graded-creation-certificate",
                                     r.Settings(tools=7),creation_sdk)
        creation_events = json.loads((path / "graded-creation-certificate/reviews.json").read_text(encoding="utf-8"))
        creation_gate = creation_events[-1]["asrs_decision"]
        creation_cert = creation_gate.get("bounded_certificate") or {}
        creation_reads = [row for event in creation_events for row in event.get("strict_followups",[])]
        if (creation_result["status"] != "accept" or creation_calls.count("review") != 1
                or creation_cert.get("domain") != "captured_quota_rejection_and_account_state"
                or not creation_cert.get("historical_account_events")
                or len(creation_gate.get("historical_competitors",[])) != 1
                or creation_gate["conditions"][creation_gate["proposed"]]["X"] != "unknown"):
            raise ValueError("Native creation certificate fixture failed: "+json.dumps(creation_gate))
        print(json.dumps({"native_creation_certificate_capability":{
            "native_status":creation_result["status"],"automatic_attempts":len(creation_reads),
            "historical_competitors_retained":len(creation_gate["historical_competitors"]),
            "numbered_reviews":creation_calls.count("review"),
            "terminal_status":creation_gate["terminal_status"],"live_model_requests":0}}))
        # A format-valid but wrong first-ranked hypothesis must not hide an
        # independently qualified local alternative in the same evidence.
        # The agent still has to generate the corrected draft and review.
        sdk, _ = scripted_service_certificate_check()
        original_completion = sdk.chat.completions.create
        repair_calls = []
        corrected = None
        def repair_completion(**kwargs):
            nonlocal corrected
            if kwargs.get("response_format"):
                repair_calls.append("review")
                return original_completion(**kwargs)
            repair_calls.append("diagnostic")
            if len(repair_calls) == 6 and corrected is not None:
                prompt = kwargs["messages"][0]["content"]
                if "Independent evidence qualifies a different candidate" not in prompt:
                    raise AssertionError("Repair feedback did not reach diagnostic model")
                if "service_protocol_mismatch" not in prompt:
                    raise AssertionError("Qualified alternative absent from repair prompt")
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=corrected),
                    finish_reason="stop")],usage=None,model="local-repair-fixture",id="local-repair-fixture")
            response = original_completion(**kwargs)
            message = response.choices[0].message
            if "\nAction: Submit\n" in message.content:
                corrected = message.content
                prefix, raw = corrected.split("\nAction Input: ",1)
                draft = json.loads(raw)
                rows = draft["top_3_predictions"]
                draft["top_3_predictions"] = [dict(row, rank=i) for i,row in enumerate(reversed(rows),1)]
                message.content = prefix + "\nAction Input: " + json.dumps(draft)
            return response
        sdk.chat.completions.create = repair_completion
        repaired = isolated_dispatch("boutique/service/25",path / "evidence-first-repair",r.Settings(tools=4),sdk)
        repair_events = json.loads((path / "evidence-first-repair/reviews.json").read_text(encoding="utf-8"))
        if (repaired["status"] != "accept" or len(repair_events) != 2 or repair_calls.count("review") != 1
                or repair_events[0].get("review_phase") != "deferred_qualified_alternative"
                or [t["action"] for t in repair_events[0].get("stop_transitions",[])] != ["repair"]
                or [t["action"] for t in repair_events[-1].get("stop_transitions",[])] != ["review","accept"]
                or repair_events[0].get("review_attempts")
                or repair_events[-1].get("asrs_decision",{}).get("terminal_status") != "resolved_bounded_local"):
            raise ValueError("Evidence-qualified alternative repair fixture failed: " + json.dumps(repair_events))
        print(json.dumps({"qualified_alternative_repair_fixture":{
            "native_status":repaired["status"],"model_calls":len(repair_calls),"numbered_reviews":1,
            "live_model_requests":0}}))
        # The lead is a valid but unsupported performance hypothesis.
        # Only an alternative has a reachable read; after its actual
        # service observation a new draft and fresh review are required.
        sdk, _ = scripted_service_certificate_check()
        original_completion = sdk.chat.completions.create
        multi_calls = []
        multi_draft = None
        def multi_completion(**kwargs):
            nonlocal multi_draft
            if kwargs.get("response_format"):
                multi_calls.append("review")
                return original_completion(**kwargs)
            multi_calls.append("diagnostic")
            if multi_draft is not None:
                if "Independent evidence qualifies a different candidate" not in kwargs["messages"][0]["content"]:
                    raise AssertionError("Alternative recovery feedback missing")
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=multi_draft),
                    finish_reason="stop")],usage=None,model="local-multi-candidate",id="local-fixture")
            if len(multi_calls) == 4:
                original_completion(**kwargs)  # withhold direct Service read
            response = original_completion(**kwargs)
            message = response.choices[0].message
            if "\nAction: Submit\n" in message.content:
                multi_draft = message.content
                prefix, raw = multi_draft.split("\nAction Input: ",1)
                draft = json.loads(raw)
                rows = draft["top_3_predictions"]
                draft["top_3_predictions"] = [
                    {"rank":1,"fault_object":rows[0]["fault_object"],"root_cause":"pod_cpu_overload"},
                    dict(rows[0],rank=2),dict(rows[1],rank=3)]
                message.content = prefix+"\nAction Input: "+json.dumps(draft)
            return response
        sdk.chat.completions.create = multi_completion
        multi = isolated_dispatch("boutique/service/25",path / "multi-candidate-recovery",
                                  r.Settings(tools=4),sdk)
        multi_events = json.loads((path / "multi-candidate-recovery/reviews.json").read_text(encoding="utf-8"))
        multi_reads = [row for e in multi_events for row in e.get("strict_followups",[])]
        if (multi["status"] != "accept" or len(multi_events)!=2 or len(multi_reads)!=1
                or multi_reads[0]["action"]["tool"]!="DescribeResource"
                or multi_reads[0]["action"]["arguments"]["resource_type"]!="services"
                or multi_events[0]["runtime_plans"][0].get("planning_mode")!="alternative_recovery"
                or multi_events[0].get("review_phase")!="deferred_qualified_alternative"
                or [t["action"] for t in multi_events[0].get("stop_transitions",[])] != ["read","repair"]
                or [t["action"] for t in multi_events[-1].get("stop_transitions",[])] != ["review","accept"]
                or multi_events[0].get("review_attempts") or multi_calls.count("review")!=1
                or multi_events[-1]["asrs_decision"].get("terminal_status")!="resolved_bounded_local"):
            raise ValueError("Multi-candidate recovery native fixture failed: "+json.dumps(multi_events))
        print(json.dumps({"native_multi_candidate_recovery":{
            "native_status":multi["status"],"automatic_attempts":len(multi_reads),
            "numbered_reviews":multi_calls.count("review"),"live_model_requests":0}}))
        # Measure same-pool decisions in actual native frozen replays.
        # No claim that the alternative ranking would produce the same
        # subsequent evidence or that any nominal test proved a root cause.
        from acquisition_trace import decision_counts
        native_events=[route_event,*probe_events,*capacity_events,*creation_events,
                       *multi_events,stalled_event,*deferred_events]
        native_plans=[p for event in native_events for p in event.get("runtime_plans",[])]
        native_counts=decision_counts(native_plans)
        print(json.dumps({"native_cdea_joint_same_pool":{
            "event_count":len(native_events),"comparison_counts":native_counts,
            "scope":"exposed_native_fixture_prefixes_not_live_accuracy","live_model_requests":0}}))
        # Identical private, already validated evidence prefixes, no tools or labels.
        # Qualification alone is not final native acceptance or accuracy.
        from asrs_fixed_prefix import compare_prefix
        prefixes = [route_event,probe_events[-1],capacity_events[-1],creation_events[-1],
                    multi_events[-1],stalled_event,deferred_events[-1]]
        comparison = [compare_prefix(event) for event in prefixes]
        for row in comparison[:5]:
            if (row["strict_qualified"] or not row["bounded_qualified"]
                    or row["unified_next_action"]!="review" or row["global_x"]!="unknown"):
                raise ValueError("Fixed prefix qualification comparison failed")
        if any(row["bounded_qualified"] for row in comparison[5:]):
            raise ValueError("Unqualified prefix passed bounded qualification")
        print(json.dumps({"fixed_prefix_qualification_fixture":{
            "prefixes":len(comparison),"strict_qualified":sum(row["strict_qualified"] for row in comparison),
            "bml_qualified":sum(row["bml_qualified"] for row in comparison),
            "bounded_qualified":sum(row["bounded_qualified"] for row in comparison),
            "final_accept_without_review":sum(row["unified_next_action"]=="accept" for row in comparison),
            "scope":"selected_fixed_prefix_fixtures_not_accuracy","live_model_requests":0}}))
        # A Service detail alone can seed the original backend binding
        # validator. This fixed exposed prefix is not live diagnosis.
        from cdea_workload_discovery import workload_discovery
        service_case=Path(data_root).resolve()/"benchmark/boutique/service/25"
        with metadata_canary(service_case) as service_discovery_isolation:
            registry=build_tool_registry(create_k8s_tools(str(service_case),system="boutique",fault_category="service"))
            ledger=EvidenceLedger("boutique")
            def workload_read(tool,args):
                ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
                    action_name=tool,action_input=args,observation=str(registry[tool]._run(**args)),error=None))
            workload_read("DescribeResource",{"resource_type":"services","namespace":"boutique","name":"checkoutservice"})
            n=0
            for _ in range(10):
                evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,runtime.component.load_rules())
                qualified=[c.identity for c,_ in evaluated if graded_decide(evaluated,proposed=c.identity,
                    format_valid=True,remaining_tools=0,remaining_models=0)["decision"]=="accept"]
                if qualified:
                    break
                offer=candidate_choices(evaluated,ledger,registry,50-len(ledger.entries))
                if offer is None:
                    break
                question,checks,_=offer
                plan=advice_decision(question,checks,50-len(ledger.entries))
                if plan["selected"] is None:
                    break
                choice=next(c for c in checks if c.signature==plan["selected"])
                workload_read(choice.tool,choice.arguments)
                n+=1
            if len(qualified)!=1 or n!=4 or service_discovery_isolation["label_read_attempts"]:
                raise ValueError("Native service-first discovery failed")
            print(json.dumps({"native_service_first_workload_discovery":{"followup_reads":n,
                "qualified_candidates":len(qualified),"live_model_requests":0}}))
        # Aggregate alerts can locate a possible workload in the observed
        # namespace, but never certify per-Pod performance causality.
        with metadata_canary(performance_case) as performance_discovery_isolation:
            registry=build_tool_registry(create_k8s_tools(str(performance_case),system="boutique",fault_category="performance"))
            ledger=EvidenceLedger("boutique")
            workload_read("GetAlerts",{})
            workload_read("GetResources",{"resource_type":"deployments","namespace":"boutique"})
            n=0
            for _ in range(10):
                offers=workload_discovery(ledger,registry,50-len(ledger.entries))
                if not offers:
                    break
                choice,_=offers[0]
                workload_read(choice.tool,choice.arguments)
                n+=1
            from asrs_performance import performance_conditions
            evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,runtime.component.load_rules())
            performance_rows=[c for c,d in evaluated if d.get("validator")=="snapshot_performance_context"]
            if (n!=4 or not performance_rows or any(v!="unknown" for c in performance_rows for v in c.conditions.values())
                    or performance_discovery_isolation["label_read_attempts"]):
                raise ValueError("Native aggregate context discovery failed")
            print(json.dumps({"native_performance_workload_discovery":{"followup_reads":n,
                "performance_candidates":len(performance_rows),"causal_conditions_promoted":0,"live_model_requests":0}}))
        # Native pre-submit component certificate opportunity. The fixed
        # seed reproduces the exposed component replay, not an autonomous
        # diagnosis or independent generalization sample.
        component_case=Path(data_root).resolve()/"benchmark/boutique/infrastructure/1"
        with metadata_canary(component_case) as component_isolation:
            registry=build_tool_registry(create_k8s_tools(str(component_case),system="boutique",fault_category="infrastructure"))
            ledger=EvidenceLedger("boutique")
            for tool,args in (("CheckNodeServiceStatus",{"node_name":"worker-01","service_name":"containerd"}),
                              ("DescribeResource",{"resource_type":"nodes","name":"worker-01"}),
                              ("DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"adservice-d68dfc56-lbl9p"})):
                ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
                    action_name=tool,action_input=args,observation=str(registry[tool]._run(**args)),error=None))
            evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,runtime.component.load_rules())
            question,checks,_=candidate_choices(evaluated,ledger,registry,47)
            plan=advice_decision(question,checks,47)
            choice=next(c for c in checks if c.signature==plan["selected"])
            if choice.tool!="CheckNodeServiceStatus" or choice.arguments!={"node_name":"worker-01","service_name":"kubelet"}:
                raise ValueError("Native Advisor component peer identity failed")
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
                action_name=choice.tool,action_input=choice.arguments,
                observation=str(registry[choice.tool]._run(**choice.arguments)),error=None))
            evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,runtime.component.load_rules())
            qualified=[c.identity for c,_ in evaluated if graded_decide(evaluated,proposed=c.identity,
                         format_valid=True,remaining_tools=0,remaining_models=0)["decision"]=="accept"]
            if len(qualified)!=1 or component_isolation["label_read_attempts"] or plan["verified_slots"]:
                raise ValueError("Native Advisor component certificate qualification failed")
            print(json.dumps({"native_advisor_component_certificate":{"followup_reads":1,
                "qualified_candidates":len(qualified),"live_model_requests":0,"scope":"exposed_native_fixture_not_accuracy"}}))
        # Start from a single scoped Pod effect, not a known stopped
        # component. Execute only the current Advisor-selected wire.
        for strategy in ("cdea","direct_fill"):
            with metadata_canary(component_case) as discovery_isolation:
                registry=build_tool_registry(create_k8s_tools(str(component_case),system="boutique",fault_category="infrastructure"))
                ledger=EvidenceLedger("boutique")
                args={"resource_type":"pods","namespace":"boutique","name":"adservice-d68dfc56-lbl9p"}
                ledger.append(SimpleNamespace(step_id=1,action_type="tool",action_name="DescribeResource",
                    action_input=args,observation=str(registry["DescribeResource"]._run(**args)),error=None))
                discovery_reads=[]
                for _ in range(12):
                    evaluated=evaluate_snapshot_candidates(ledger,[],runtime.component,runtime.component.load_rules())
                    qualified=[c.identity for c,_ in evaluated if graded_decide(evaluated,proposed=c.identity,
                        format_valid=True,remaining_tools=0,remaining_models=0)["decision"]=="accept"]
                    if qualified:
                        break
                    offer=candidate_choices(evaluated,ledger,registry,50-len(ledger.entries))
                    if offer is None:
                        break
                    question,checks,_=offer
                    plan=advice_decision(question,checks,50-len(ledger.entries),strategy)
                    if plan["selected"] is None:
                        break
                    choice=next(c for c in checks if c.signature==plan["selected"])
                    discovery_reads.append(choice.tool)
                    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",
                        action_name=choice.tool,action_input=choice.arguments,
                        observation=str(registry[choice.tool]._run(**choice.arguments)),error=None))
                if (len(qualified)!=1 or discovery_reads.count("CheckNodeServiceStatus")!=2
                        or discovery_isolation["label_read_attempts"]):
                    raise ValueError("Native Pod-first component discovery failed")
                print(json.dumps({"native_pod_first_component_discovery":{"strategy":strategy,
                    "followup_reads":len(discovery_reads),"qualified_candidates":len(qualified),
                    "live_model_requests":0,"scope":"exposed_native_fixture_not_accuracy"}}))
        sdk, component_calls = scripted_component_effect_check()
        component_result = isolated_dispatch("boutique/infrastructure/1",path / "graded-component",r.Settings(tools=3),sdk)
        component_events = json.loads((path / "graded-component/reviews.json").read_text(encoding="utf-8"))
        component_event = component_events[-1]
        component_gate = component_event.get("asrs_decision", {})
        if (component_result["status"] != "abstain" or component_result["predictions"]
                or len(component_calls) != 5
                or component_gate.get("terminal_status") != "provisionally_resolved"
                or component_gate.get("conditions", {}).get(component_gate.get("proposed")) !=
                    dict(B="supported", M="supported", L="supported", X="unknown")
                or not component_event.get("provisional_prediction")
                or component_event.get("asrs_error")):
            raise ValueError("Component effect actual hook fixture failed: " + json.dumps(component_event))
        print(json.dumps({"graded_component_effect_hook_fixture":{
            "native_status":component_result["status"],"terminal_status":component_gate["terminal_status"],
            "model_calls":len(component_calls),"tool_calls":component_result["tools"],"live_model_requests":0}}))
        # Capability check on the already-exposed native component fixture.
        # Use actual benchmark tool responses, never synthesize rival states.
        sdk, _ = scripted_component_effect_check()
        original_completion = sdk.chat.completions.create
        capability_calls = []
        component_draft = None
        def component_capability_completion(**kwargs):
            nonlocal component_draft
            if kwargs.get("response_format"):
                capability_calls.append("review")
                return original_completion(**kwargs)
            capability_calls.append("diagnostic")
            if component_draft is not None:
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=component_draft),
                    finish_reason="stop")],usage=None,model="local-component-capability",id="local-component-capability")
            response = original_completion(**kwargs)
            text = response.choices[0].message.content
            if "\nAction: Submit\n" in text:
                component_draft = text
            return response
        sdk.chat.completions.create = component_capability_completion
        capability = isolated_dispatch("boutique/infrastructure/1",path / "component-native-certificate",
                                      r.Settings(tools=6),sdk)
        capability_events = json.loads((path / "component-native-certificate/reviews.json").read_text(encoding="utf-8"))
        cap = capability_events[-1]["asrs_decision"]
        lead = next(row for row in capability_events[-1]["asrs_conditions"] if row["candidate"] == cap["proposed"])
        discrimination = lead.get("component_discrimination",{})
        auto_reads = [row for event in capability_events for row in event.get("strict_followups",[])]
        if not auto_reads or len(auto_reads)>3 or any(event.get("asrs_error") for event in capability_events):
            raise ValueError("Native component certificate acquisition was not exercised")
        if capability["status"] == "accept":
            cert = cap.get("bounded_certificate") or {}
            peer = discrimination.get("operation_peer")
            if (not cert or discrimination.get("adverse")
                    or peer not in cert.get("rival_counterwitnesses", {})
                    or peer not in discrimination.get("running_witnesses", {})):
                raise ValueError("Native component accepted without direct peer affirmative witness")
        elif capability["status"] != "abstain" or cap.get("bounded_certificate"):
            raise ValueError("Native component capability audit unexpectedly changed acceptance semantics")
        print(json.dumps({"native_component_certificate_capability":{
            "native_status":capability["status"],"automatic_attempts":len(auto_reads),
            "positive_running_witnesses":len(discrimination.get("running_witnesses",{})),
            "missing_rival_states":len(discrimination.get("missing",[])),
            "blocked_rival_states":len(discrimination.get("blocked",[])),
            "certificate_domain":(cap.get("bounded_certificate") or {}).get("domain"),
            "terminal_status":cap["terminal_status"],"live_model_requests":0}}))
        # Keep exact historical replays above. Test both acquisition arms
        # with a separate identical scripted diagnostic sequence and review
        # references derived from each actual numbered evidence packet.
        fixture_results = {}
        for strategy, folder in (("cdea", "cdea-controlled"), ("direct_fill", "direct-snapshot")):
            sdk, fixture_calls = scripted_snapshot_check()
            fixture = runtime.kernel.dispatch("boutique/admission/41", path / folder,
                          r.Settings(acquisition=strategy), sdk, snapshot_hooks(runtime, bml_ablation=True),
                          quota_online.QuotaContext)
            events = json.loads((path / folder / "reviews.json").read_text(encoding="utf-8"))
            if not events or fixture["status"] != "accept" or len(fixture_calls) != 5:
                raise ValueError("Controlled snapshot fixture failed: " + json.dumps({
                    "strategy": strategy, "status": fixture["status"], "calls": len(fixture_calls),
                    "last_event": {k: events[-1].get(k) for k in ("reason", "asrs_error", "asrs_decision", "runtime_plan", "review_attempts")} if events else None}))
            event = events[-1]
            if (fixture["settings"]["acquisition"] != strategy
                    or event["asrs_decision"]["acceptance_policy"] != "bml_ablation"
                    or event["runtime_plan"]["strategy"] != strategy):
                raise ValueError("Controlled acquisition fixture did not bind its selected policy")
            advice = json.loads((path / folder / "advice.json").read_text(encoding="utf-8"))
            decisions = [row["decision"] for row in advice if row.get("decision")]
            if not decisions or any(row.get("strategy") != strategy for row in decisions):
                raise ValueError("BudgetAdvisor did not use the configured acquisition strategy")
            fixture_results[strategy] = {"status": fixture["status"], "tools": fixture["tools"],
                                         "model_calls": fixture["model_calls"], "advisor_decisions": len(decisions)}
        # Verify the opt-in model through the actual archived BudgetAdvisor
        # dispatch, not just the independently callable base Advisor.
        from advisor_plan import validator_advice
        validator_results = {}
        with validator_advice(runtime.component, runtime.component.load_rules()):
            for strategy in ("cdea", "direct_fill"):
                folder = path / ("validator-advisor-" + strategy)
                sdk, fixture_calls = scripted_snapshot_check()
                result = runtime.kernel.dispatch("boutique/admission/41", folder,
                    r.Settings(acquisition=strategy), sdk, snapshot_hooks(runtime, bml_ablation=True),
                    quota_online.QuotaContext)
                advice = json.loads((folder / "advice.json").read_text(encoding="utf-8"))
                plans = [row["decision"] for row in advice if row.get("decision")]
                typed = [p for p in plans if p.get("read_goal_scope") ==
                         "current_observed_validator_batch_not_verified_condition"]
                if (result["status"] != "accept" or len(fixture_calls) != 5 or not typed
                        or any(p["strategy"] != strategy for p in plans)
                        or any(p["verified_slots"] for p in typed)):
                    raise ValueError("Validator Advisor did not reach the actual dispatch: " +
                        json.dumps({"strategy": strategy, "status": result["status"],
                                    "model_calls": len(fixture_calls), "typed_plans": len(typed)}))
                validator_results[strategy] = {"typed_plans": len(typed), "plans": len(plans),
                                               "status": result["status"], "tools": result["tools"],
                                               "model_calls": result["model_calls"]}
        print(json.dumps({"validator_advisor_dispatch_fixture": validator_results,
                          "scope": "scripted_model_native_tools_not_live_performance"}))
        from run_development import make_plan, write, report as development_report, score as development_score, arm_path, revision
        from shutil import copytree
        development = path / "development-replay"
        case = "boutique/admission/41"
        plan = make_plan(Path(data_root).resolve(), [case], model="frozen-replay", temperature=0.6,
                         qwen=True, tools=20, models=30, diagnostic_tokens=550, review_tokens=550,
                         seed=20261208, code_revision=revision(REPO), include_cdea_ablation=True)
        write(development / "plan.json", plan)
        for arm, folder in (("historical", "snapshot"), ("strict", "strict-snapshot"),
                            ("bml_ablation", "cdea-controlled"), ("bml_direct_fill", "direct-snapshot")):
            target = arm_path(development, case, arm)
            target.parent.mkdir(parents=True, exist_ok=True)
            copytree(path / folder, target)
        paired = development_report(development)
        scores = development_score(Path(data_root).resolve(), development)
        official = scores["metrics_on_common_cases"]
        if (paired["complete_all_arm_cases"] != 1 or paired["acquisition_comparison"]["paired_cases"] != 1
                or scores["acquisition_paired_cases"] != 1 or scores["cdea_minus_direct_fill_official_metrics"]["JRA"] != 0
                or paired["arms"]["strict"]["x_only_abstentions"] != 1
                or paired["paired_transitions"]["strict"]["status_pairs"] != {"accept->abstain": 1}
                or paired["paired_transitions"]["bml_ablation"]["status_pairs"] != {"accept->accept": 1}
                or scores["common_scored_cases"] != 1 or official["strict"]["JRA"] != 0
                or official["historical"]["JRA"] != official["bml_ablation"]["JRA"]):
            raise ValueError("Four-arm replay or official scoring contract failed")
        # End-to-end new experiment orchestration with a fresh scripted model
        # per arm. Execute actual dispatch, native tools, raw ledger capture,
        # reporting and official scoring; never contact a provider.
        from contextlib import nullcontext
        from run_development import FACTORIAL_ARMS, run_plan
        from independent_evidence import export as export_review, assess as assess_review
        from native_reference import (load_native, native_case_config, native_trace_path,
                                      reference_plan, score_reference)
        factor = path / "factorial-fixture"
        factor_plan = make_plan(Path(data_root).resolve(), [case], model="scripted-fixture-not-live",
            temperature=0.6, qwen=False, tools=20, models=30, diagnostic_tokens=550, review_tokens=550,
            seed=20261208, code_revision=revision(REPO), factorial=True, validator_advisor=True)
        original_dispatch = runtime.kernel.dispatch
        fixture_model_calls = {}
        def controlled_dispatch(case, folder, settings, ignored_sdk, hook, context):
            sdk, consumed = scripted_snapshot_check()
            result = original_dispatch(case, folder, settings, sdk, hook, context)
            fixture_model_calls[folder.name] = len(consumed)
            return result
        with patch("adapters.engine", return_value=nullcontext(runtime)), \
             patch("adapters.model_configuration", return_value=("https://fixture.invalid/v1", "not-a-real-key")), \
             patch("adapters.model_client", return_value=nullcontext(None)), \
             patch.object(runtime.kernel, "dispatch", side_effect=controlled_dispatch):
            run_plan(Path(data_root).resolve(), factor_plan, factor, None,
                     acknowledge_strict_coverage_limit=True)
            if json.loads((factor / "run_errors.json").read_text(encoding="utf-8")):
                raise ValueError("Factorial execution fixture has failed arms: " +
                                 (factor / "run_errors.json").read_text(encoding="utf-8"))
            # Resume has no right to repeat any completed arm.
            run_plan(Path(data_root).resolve(), factor_plan, factor, None, resume=True,
                     acknowledge_strict_coverage_limit=True)
        factor_report = development_report(factor)
        factor_scores = development_score(Path(data_root).resolve(), factor)
        if (factor_report["complete_all_arm_cases"] != 1
                or factor_scores["common_scored_cases"] != 1
                or len(factor_scores["factorial_metrics"]) != 5
                or set(fixture_model_calls) != set(FACTORIAL_ARMS)):
            raise ValueError("Factorial execution/report/scoring fixture incomplete")
        for arm in FACTORIAL_ARMS:
            expected_status = "abstain" if arm.endswith("_strict") else "accept"
            if factor_report["arms"][arm]["status_counts"] != {expected_status: 1}:
                raise ValueError("Unexpected factorial arm status " + arm)
            if fixture_model_calls[arm] != (5 if arm.endswith("_strict") else 4):
                raise ValueError("Autonomous stopping did not isolate the review factor")
        # The revised graded matrix must also run and score through the
        # same experiment runner; provisional outputs remain native abstentions.
        from run_development import GRADED_ARMS
        graded_factor = path / "graded-factorial-fixture"
        graded_plan = make_plan(Path(data_root).resolve(), [case], model="scripted-fixture-not-live",
            temperature=0.6, qwen=False, tools=3, models=30, diagnostic_tokens=550, review_tokens=550,
            seed=20261208, code_revision=revision(REPO), graded_factorial=True, validator_advisor=True)
        with patch("adapters.engine", return_value=nullcontext(runtime)), \
             patch("adapters.model_configuration", return_value=("https://fixture.invalid/v1", "not-a-real-key")), \
             patch("adapters.model_client", return_value=nullcontext(None)), \
             patch.object(runtime.kernel, "dispatch", side_effect=controlled_dispatch):
            run_plan(Path(data_root).resolve(), graded_plan, graded_factor, None)
        graded_report = development_report(graded_factor)
        # Export the label-free decision telemetry before official scoring.
        from asrs_runtime_audit import audit as audit_asrs_runtime
        telemetry = audit_asrs_runtime(graded_factor)
        if (telemetry["planned_runs"] != 4 or telemetry["result_count"] != 4
                or telemetry["review_file_count"] != 4):
            raise ValueError("Runtime telemetry lost frozen pipeline runs")
        for row in telemetry["runs"]:
            if row["arm"].endswith("_graded"):
                last = row["last_review"]
                if (not last or last["gate"]["terminal"] != "provisionally_resolved"
                        or last["gate"]["lead_conditions"]["X"] != "unknown"
                        or not last["provisional_prediction_present"]):
                    raise ValueError("Runtime telemetry lost provisional stop distinctions")
        print(json.dumps({"runtime_audit_fixture": {
            "runs":telemetry["planned_runs"], "reviews":telemetry["review_file_count"],
            "graded_termination_verified":2, "live_model_requests":0}}))
        graded_scores = development_score(Path(data_root).resolve(), graded_factor)
        if graded_scores.get("runtime_decision_audit") != telemetry:
            raise ValueError("Official score artifact did not retain safe pre-scoring telemetry")
        if (graded_report["complete_all_arm_cases"] != 1 or graded_scores["common_scored_cases"] != 1
                or len(graded_scores["factorial_metrics"]) != 5):
            raise ValueError("Graded factorial matrix did not complete")
        for arm in GRADED_ARMS[2:]:
            extra = graded_scores["supplementary_provisional_scores"]["arms"][arm]
            withheld = graded_scores["supplementary_terminal_draft_scores"]["arms"][arm]
            if (withheld["counts"]["scored"] != 1 or withheld["counts"]["abstain_correct"] != 1
                    or withheld["correct_draft_rejection_rate"] != 1):
                raise ValueError("Withheld terminal draft was not scored separately")
            if (graded_report["arms"][arm]["status_counts"] != {"abstain":1}
                    or extra["counts"]["scored_provisional"] != 1
                    or graded_scores["metrics_on_common_cases"][arm]["JRA"] != 0):
                raise ValueError("Provisional lead was not scored separately from native acceptance")
        print(json.dumps({"graded_factorial_pipeline_fixture":{
            "arms":{a:graded_report["arms"][a]["status_counts"] for a in GRADED_ARMS},
            "supplementary_provisional_scores":graded_scores["supplementary_provisional_scores"],
            "official_scored_cases":graded_scores["common_scored_cases"],"live_model_requests":0}}))
        # Six-arm end-to-end fixture: exercise the actual dispatch and
        # scoring paths, and independently observe the selector mode in
        # calls made by the frozen runtime. No provider network calls.
        from run_development import RANKED_ARMS, RANKED_CONTRASTS, ranking
        import cdea
        ranked_dir=path/"ranked-factorial-fixture"
        ranked_plan=make_plan(Path(data_root).resolve(), [case], model="scripted-fixture-not-live",
            temperature=0.6, qwen=False, tools=100, models=200, diagnostic_tokens=550, review_tokens=550,
            seed=20261208, code_revision=revision(REPO), ranked_factorial=True, validator_advisor=True)
        selector_counts={}
        dispatch_counts={}
        active_arm=[None]
        original_select=cdea.select
        def monitored_select(*args,**kwargs):
            arm=active_arm[0]
            if arm is None or cdea.current_ranking()!=ranking(arm):
                raise ValueError("Ranking context not isolated inside native selector")
            selector_counts[arm]=selector_counts.get(arm,0)+1
            return original_select(*args,**kwargs)
        def ranked_dispatch(case,folder,settings,ignored_sdk,hook,context):
            arm=folder.name
            if cdea.current_ranking()!=ranking(arm):
                raise ValueError("Wrong ranking mode at dispatch")
            active_arm[0]=arm
            dispatch_counts[arm]=dispatch_counts.get(arm,0)+1
            try:
                return controlled_dispatch(case,folder,settings,ignored_sdk,hook,context)
            finally:
                active_arm[0]=None
        with patch("adapters.engine",return_value=nullcontext(runtime)), \
             patch("adapters.model_configuration",return_value=("https://fixture.invalid/v1","not-a-real-key")), \
             patch("adapters.model_client",return_value=nullcontext(None)), \
             patch.object(runtime.kernel,"dispatch",side_effect=ranked_dispatch), \
             patch.object(cdea,"select",side_effect=monitored_select), \
             patch("snapshot_read_plan.select",side_effect=monitored_select):
            run_plan(Path(data_root).resolve(),ranked_plan,ranked_dir,None)
            run_plan(Path(data_root).resolve(),ranked_plan,ranked_dir,None,resume=True)
        if (cdea.current_ranking()!="quality" or dispatch_counts!=dict.fromkeys(RANKED_ARMS,1)
                or set(selector_counts)!=set(RANKED_ARMS)
                or json.loads((ranked_dir/"run_errors.json").read_text())):
            raise ValueError("Six-arm runtime isolation fixture incomplete")
        ranked_report=development_report(ranked_dir)
        ranked_telemetry=audit_asrs_runtime(ranked_dir)
        ranked_scores=development_score(Path(data_root).resolve(),ranked_dir)
        if (ranked_report["complete_all_arm_cases"]!=1 or ranked_scores["common_scored_cases"]!=1
                or ranked_telemetry["result_count"]!=6
                or ranked_scores["runtime_decision_audit"]!=ranked_telemetry
                or len(ranked_scores["factorial_metrics"])!=len(RANKED_CONTRASTS)
                or set(ranked_scores["supplementary_terminal_draft_scores"]["arms"])!=
                    {a for a in RANKED_ARMS if a.endswith("_graded")}):
            raise ValueError("Six-arm audit or official scoring fixture incomplete")
        print(json.dumps({"ranked_factorial_pipeline_fixture":{
            "completed_arms":len(dispatch_counts),"selector_calls":selector_counts,
            "ranking_modes":{a:ranking(a) for a in RANKED_ARMS},
            "official_scored_cases":ranked_scores["common_scored_cases"],
            "scored_arms":len(ranked_scores["per_case_official_metrics"]),
            "paired_contrasts":len(ranked_scores["factorial_metrics"]),
            "resume_reissued_arms":0,"live_model_requests":0,
            "scope":"scripted_fixture_not_live_accuracy"}}))
        # A separate native replay deliberately emits two malformed action
        # outputs, then resumes the exact controlled fixture. This validates
        # the actual request path, not an accuracy or paid-model claim.
        from diagnostic_progress import progress_mode, MARKER
        sdk, _ = scripted_snapshot_check()
        underlying_completion = sdk.chat.completions.create
        diagnostic_prompts = []
        def progress_completion(**kwargs):
            if not kwargs.get("response_format"):
                prompt=kwargs["messages"][0]["content"]
                diagnostic_prompts.append(prompt)
                if len(diagnostic_prompts)<=2:
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="invalid fixture output"),finish_reason="stop")],
                                           usage=None,id="progress-fixture",model="local-snapshot-fixture")
            return underlying_completion(**kwargs)
        sdk.chat.completions.create=progress_completion
        progress_folder=path/"progress-recovery-fixture"
        with progress_mode("guidance"):
            progress_result=runtime.kernel.dispatch(case,progress_folder,r.Settings(acquisition="direct_fill"),
                       sdk,snapshot_hooks(runtime,autonomous=True),quota_online.QuotaContext)
        journal=[json.loads(line) for line in (progress_folder/"model.jsonl").read_text(encoding="utf-8").splitlines()]
        recovery_events=[row["progress_recovery"] for row in journal if "progress_recovery" in row]
        if (len(diagnostic_prompts)<3 or MARKER in diagnostic_prompts[0] or MARKER in diagnostic_prompts[1]
                or MARKER not in diagnostic_prompts[2] or not recovery_events
                or progress_result["status"]!="accept"):
            raise ValueError("Native progress recovery fixture did not reach the real diagnostic request: "+json.dumps({
                "status":progress_result["status"],"diagnostic_calls":len(diagnostic_prompts),"recovery_events":recovery_events}))
        print(json.dumps({"native_progress_recovery_fixture":{"status":progress_result["status"],
                          "diagnostic_calls":len(diagnostic_prompts),"recovery_events":recovery_events,
                          "live_model_requests":0}}))
        # Exercise the actual BudgetAdvisor-to-model bridge. Two malformed
        # outputs after real observed reads activate the recovery planner.
        sdk,_=scripted_snapshot_check()
        underlying_completion=sdk.chat.completions.create
        planned_prompts=[]
        def planned_completion(**kwargs):
            if not kwargs.get("response_format"):
                prompt=kwargs["messages"][0]["content"]
                planned_prompts.append(prompt)
                if len(planned_prompts) in (3,4):
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="invalid fixture output"),finish_reason="stop")],
                                           usage=None,id="planned-progress-fixture",model="local-snapshot-fixture")
            return underlying_completion(**kwargs)
        sdk.chat.completions.create=planned_completion
        planned_folder=path/"planned-progress-fixture"
        with validator_advice(runtime.component,runtime.component.load_rules()), progress_mode("planned_guidance"):
            planned_result=runtime.kernel.dispatch(case,planned_folder,r.Settings(acquisition="cdea"),
                        sdk,snapshot_hooks(runtime,autonomous=True),quota_online.QuotaContext)
        planned_journal=[json.loads(line) for line in (planned_folder/"model.jsonl").read_text(encoding="utf-8").splitlines()]
        planned_events=[row["progress_recovery"] for row in planned_journal if "progress_recovery" in row]
        if (planned_result["status"]!="accept" or len(planned_prompts)<5 or MARKER not in planned_prompts[4]
                or not planned_events or not any(event.get("planner_status")=="selected" for event in planned_events)
                or "Current independently admitted CDEA read" not in planned_prompts[4]):
            raise ValueError("Actual Advisor recovery bridge failed: "+json.dumps({"status":planned_result["status"],"events":planned_events}))
        print(json.dumps({"native_planned_progress_fixture":{"status":planned_result["status"],
                         "diagnostic_calls":len(planned_prompts),"recovery_events":planned_events,
                         "live_model_requests":0}}))
        # Reproduce a valid internal selection loop in the original harness.
        # Unlike a repeated tool request, this never executes a native tool.
        sdk,_=scripted_snapshot_check()
        underlying_completion=sdk.chat.completions.create
        internal_prompts=[]
        def internal_completion(**kwargs):
            if not kwargs.get("response_format"):
                prompt=kwargs["messages"][0]["content"]
                internal_prompts.append(prompt)
                if len(internal_prompts) in (3,4):
                    action="Thought: Controlled internal selection fixture.\nAction: SelectSymptom\nAction Input: "+json.dumps({"symptom_id":"kubernetes_object_creation_failure"})
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=action),finish_reason="stop")],
                        usage=None,id="internal-fixture",model="local-snapshot-fixture")
            return underlying_completion(**kwargs)
        sdk.chat.completions.create=internal_completion
        internal_folder=path/"internal-cycle-recovery-fixture"
        with validator_advice(runtime.component,runtime.component.load_rules()), progress_mode("planned_guidance"):
            internal_result=runtime.kernel.dispatch(case,internal_folder,r.Settings(acquisition="cdea"),
                        sdk,snapshot_hooks(runtime,autonomous=True),quota_online.QuotaContext)
        internal_journal=[json.loads(line) for line in (internal_folder/"model.jsonl").read_text(encoding="utf-8").splitlines()]
        internal_events=[row["progress_recovery"] for row in internal_journal if "progress_recovery" in row]
        internal_trace=json.loads((internal_folder/"trace.json").read_text(encoding="utf-8"))
        selections=[row for row in internal_trace["steps"] if row.get("action_name")=="SelectSymptom"]
        if (internal_result["status"]!="accept" or len(selections)!=2
                or any(row.get("action_type")!="internal" or row.get("error") for row in selections)
                or len(internal_prompts)<5 or MARKER not in internal_prompts[4]
                or not any(event.get("reason")=="repeated_internal_action_without_new_receipt"
                           and event.get("planner_status")=="selected" for event in internal_events)):
            raise ValueError("Native internal selection recovery did not reach a feasible evidence offer")
        print(json.dumps({"native_internal_cycle_recovery":{"status":internal_result["status"],
            "internal_actions":len(selections),"recovery_events":internal_events,"live_model_requests":0}}))
        from fixed_prefix_review import audit as prefix_audit
        with patch("adapters.engine", return_value=nullcontext(runtime)):
            prefix = prefix_audit(Path(data_root).resolve(), factor, factor_scores)
        if (len(prefix["rows"]) != 2 or prefix["missing"]
                or any(row["strict"]["decision"] != "abstain" or row["local_bml_ablation"]["decision"] != "accept"
                       for row in prefix["rows"])):
            raise ValueError("Identical autonomous prefix review fixture failed: " + json.dumps(prefix))
        review_dir = path / "factorial-review"
        exported = export_review(factor, review_dir)
        packets = json.loads((review_dir / "review_packets.json").read_text(encoding="utf-8"))["packets"]
        if exported["exported"] != 4 or exported["missing"] or any(
                "arm" in p or "status" in p or not p["observations"] for p in packets):
            raise ValueError("Independent review packet was missing raw evidence or exposed policy metadata")
        # Test the rating ingestion interface with explicitly unknown fixture
        # verdicts, not actual independent human judgments.
        ratings = {"reviews": [{"review_id": p["review_id"], "conditions": dict.fromkeys("BMLX", "unknown"),
                                "references": [], "rationale": "Fixture only; no independent judgment."} for p in packets]}
        assessed = assess_review(review_dir, ratings, factor_scores)
        if assessed["reviewed_packets"] != 4:
            raise ValueError("Independent review ingestion fixture failed")
        native_dir = path / "official-native-fixture"
        native_dir.mkdir()
        write(native_dir / "plan.json", factor_plan)
        write(native_dir / "reference_protocol.json", reference_plan(factor_plan))
        native = load_native(Path(data_root).resolve())
        skills = native.SymptomDagRegistry.load(Path(data_root).resolve() /
                    "agents/cloudops_skill_agent/harness/skills/boutique", expected_system="boutique")
        sdk, native_calls = scripted_snapshot_check()
        class ScriptedNativeModel:
            def generate(self, prompt):
                response = sdk.chat.completions.create(messages=[{"role": "user", "content": prompt}])
                return {"text": response.choices[0].message.content}
        native.run_case(native_case_config(Path(data_root).resolve(), factor_plan, native_dir, case),
                        Path(data_root).resolve() / "benchmark" / case, ScriptedNativeModel(), skills)
        native_scores = score_reference(Path(data_root).resolve(), native_dir)
        if (len(native_calls) != 4 or len(native_scores["rows"]) != 1
                or native_scores["rows"][0]["stop_reason"] != "submit"):
            raise ValueError("Original native harness reference fixture failed")
        print(json.dumps({"factorial_pipeline_fixture": {
            "arms": {a: factor_report["arms"][a]["status_counts"] for a in FACTORIAL_ARMS},
            "scripted_model_calls": fixture_model_calls, "official_scored_cases": factor_scores["common_scored_cases"],
            "independent_review_packets": exported["exported"], "native_reference_scored_cases": len(native_scores["rows"]),
            "same_autonomous_prefix_gate_checks": len(prefix["rows"]),
            "resume_reissued_arms": 0, "scope": "scripted_fixture_not_live_accuracy", "live_model_requests": 0}}))
        inputs = json.loads((path / INCIDENT / "tool_views.json").read_text(encoding="utf-8"))["r01"]
        sdk, consumed, expected = replay(path / INCIDENT / "r01/model.jsonl")
        result = dispatch_incident(runtime, inputs, path / "incident", r.Settings(goal=r.INCIDENT_GOAL), sdk, legacy=True)
        if len(consumed) != expected or result["status"] != "accept" or result["predictions"][0]["root_cause"] != "namespace_pod_quota_exceeded":
            raise ValueError(f"Incident contract failed: {len(consumed)}/{expected} archived responses and {result['status']}")
        current = json.loads((path / RECEIPT / "tool_views.json").read_text(encoding="utf-8"))["blocked"]
        sdk, consumed, expected = replay(path / RECEIPT / "already_read/on/model.jsonl")
        with patch.object(runtime.receipt_pilot, "OUT", path / "receipt-replay"):
            receipt = runtime.receipt_pilot.run("already_read", "on", current, r.Settings(goal=r.INCIDENT_GOAL), sdk)
        if len(consumed) != expected or receipt["status"] != "accept" or receipt["tools"] != 4:
            raise ValueError("Archived receipt-identity run did not reproduce")
        alias = dispatch_incident(runtime, current, path / "alias", r.Settings(goal=r.INCIDENT_GOAL), scripted_alias_check(current))
        reuses = json.loads((path / "alias/receipt_reuse.json").read_text(encoding="utf-8"))
        if alias["status"] != "accept" or alias["tools"] != 4 or len(reuses) != 1:
            raise ValueError("Published entry did not reuse an equivalent admission receipt")
        strict = dispatch_incident(runtime, current, path / "strict", r.Settings(goal=r.INCIDENT_GOAL),
                                   scripted_alias_check(current), strict=True)
        strict_reviews = json.loads((path / "strict/reviews.json").read_text(encoding="utf-8"))
        gate = strict_reviews[-1]["asrs_decision"]
        conditions = strict_reviews[-1]["asrs_conditions"]["conditions"]
        if (strict["status"] != "abstain" or strict["predictions"] or strict["tools"] != 4
                or gate["decision"] != "abstain" or conditions["X"]["verdict"] != "unknown"
                or any(conditions[k]["verdict"] != "supported" for k in "BML")
                or strict_reviews[-1]["runtime_plan"]["selected_action"] is not None):
            raise ValueError("Strict ASRS accepted or continued without qualified rival evidence")
        follow = dispatch_incident(runtime, current, path / "strict-followup", r.Settings(goal=r.INCIDENT_GOAL),
                                   scripted_alias_check(current, omit_admission=True), strict=True)
        events = json.loads((path / "strict-followup/reviews.json").read_text(encoding="utf-8"))
        reads = events[-1]["strict_followups"]
        queries = json.loads((path / "strict-followup/queries.json").read_text(encoding="utf-8"))
        journal = json.loads((path / "strict-followup/ledger.json").read_text(encoding="utf-8"))
        if (follow["status"] != "abstain" or follow["predictions"] or follow["tools"] != 4
                or len(queries) != 4 or len(reads) != 1 or reads[0]["status"] != "read"
                or reads[0]["action"]["tool"] != "GetAdmissionAudit"
                or reads[0]["receipt"] not in journal
                or reads[0]["receipt"]["observation_sha256"] != queries[-1]["observation_sha256"]
                or reads[0]["decision_before"]["decision"] != "continue"
                or any(events[-1]["asrs_conditions"]["conditions"][k]["verdict"] != "supported" for k in "BML")
                or events[-1]["asrs_conditions"]["conditions"]["X"]["verdict"] != "unknown"
                or events[-1]["asrs_decision"]["decision"] != "abstain"):
            raise ValueError("Strict automatic follow-up did not record, charge and reassess the admitted read")
        print(json.dumps({"development_frozen_pair": {"complete_cases": paired["complete_all_arm_cases"],
                                                       "acquisition_comparison": paired["acquisition_comparison"],
                                                       "controlled_acquisition_fixture": fixture_results,
                                                       "fixture_design": "historical_strict_exact_replays_and_controlled_acquisition_pair",
                                                       "statuses": {k: v["status_counts"] for k, v in paired["arms"].items()},
                                                       "official_metrics": official,
                                                       "scope": "one_development_fixed_response_fixture_not_live_accuracy"},
                          "bml_ablation_snapshot": {"status": bml_snapshot["status"],
                                                       "conditions": local_conditions,
                                                       "qualification": local_gate["qualification"]},
                          "strict_snapshot": {"status": strict_snapshot["status"],
                                                "conditions": strict_event["asrs_decision"]["conditions"],
                                                "tools": strict_snapshot["tools"]},
                          "strict_followup": {"status": follow["status"], "tools": follow["tools"],
                                                "automatic_reads": len(reads),
                                                "conditions": events[-1]["asrs_decision"]["conditions"]},
                          "strict_incident": {"status": strict["status"], "conditions": gate["conditions"],
                                             "tools": strict["tools"], "model_calls": strict["model_calls"]},
                          "snapshot": {"status": snap["status"], "archived_responses": snap["model_calls"]},
                          "incident": {"status": result["status"], "archived_responses": result["model_calls"]},
                          "receipt_identity": {"status": receipt["status"], "archived_responses": receipt["model_calls"],
                                               "published_entry_alias_reuses": len(reuses)}, "controller_cdea_choose_calls": controller_selector.call_count, "live_model_requests": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=REPO)
    main(parser.parse_args().data_root)
