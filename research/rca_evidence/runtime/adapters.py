"""Load archived implementation sources and configure an OpenAI-compatible model endpoint."""

from contextlib import contextmanager
import importlib
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from rca_layout import activate

activate()

from ledger import restore


HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
REPO = RESEARCH.parents[1]
STUDY = "预实验_v2.2_2026-11-30"
DUAL = "双轨冻结与基线预实验"


def _replace_once(source, before, after):
    """Migrate only a known adapter fragment in the disposable workspace."""
    if source.count(before) != 1:
        raise RuntimeError("Unexpected frozen advisor/dispatch fragment")
    return source.replace(before, after)


@contextmanager
def engine(data_root):
    data_root = Path(data_root).resolve()
    native = data_root / "agents/cloudops_skill_agent"
    if not (native / "runtime/core.py").is_file():
        raise ValueError("--data-root must contain the Cloud-OpsBench skill-agent source")
    with TemporaryDirectory(prefix="rca-v31-runtime-") as temporary:
        workspace = Path(temporary).resolve()
        # The extracted ledger is the sole runtime implementation. Historical
        # source restoration through ledger.restore remains unchanged.
        archived_ledger = f"{STUDY}/CDEA嵌入Agent/evidence_ledger.py"
        advisor_root = f"{STUDY}/CDEA嵌入Agent/"
        advisor_aliases = {
            "advisor.py": "ALIASES, resource_type, CDEAAdvisor",
            "scoped_advisor.py": "CDEAAdvisor, resource_type, SCHEDULING_EVENT, REASON_SEPARATOR, SCOPE_GUIDANCE, scheduling_scope, ScopedAdvisor",
            "evidence_aware_advisor.py": "ScopedAdvisor, resource_type, action_key, TRANSIENT_ERROR, MISSING_DATA, EVENT_AGE, relevant_observations, observation_values, retryable_attempts, EvidenceAwareAdvisor",
        }
        superseded = {archived_ledger, *(advisor_root + name for name in advisor_aliases)}
        restore(workspace, include=lambda path: path.as_posix() not in superseded
                and (path.suffix == ".py" or path.name in {"component_policy.json", "evidence_rules.json"}))
        # Preserve import names, not historical implementations. Only the
        # disposable runtime workspace contains these compatibility shims.
        for name, exports in advisor_aliases.items():
            alias = workspace / advisor_root / name
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.write_text("from cdea_advisor import " + exports + "\n", encoding="utf-8")
        for path in workspace.rglob("*.py"):
            raw = path.read_bytes()
            migrated = raw.replace(b'D:/RCA/data/Cloud-OpsBench', data_root.as_posix().encode()).replace(
                b'$WORKSPACE', workspace.as_posix().encode())
            # Bind the shared action gate before any historical consumer imports
            # claim_review. Retain the frozen callables only for parity tests.
            if path.relative_to(workspace).as_posix() == f"{STUDY}/CDEA嵌入Agent/claim_review.py":
                migrated += (b"\n\n_frozen_select_check = select_check\n"
                             b"_frozen_validated_arguments = validated_arguments\n"
                             b"from cdea_actions import select_check, validated_arguments\n")
            relative = path.relative_to(workspace).as_posix()
            if relative == f"{STUDY}/CDEA证据缺口改进/cdea_control.py":
                migrated += (b"\n\n_frozen_inventory = inventory\n"
                             b"_frozen_scoped_warnings = scoped_warnings\n"
                             b"from observation_helpers import inventory, scoped_warnings\n")
            elif relative == f"{STUDY}/集成预实验/controller.py":
                migrated += (b"\n\n_frozen_Check = Check\n_frozen_choose = choose\n"
                             b"from cdea_actions import Check\nfrom cdea import Action, choose\n")
            elif relative == f"{STUDY}/{DUAL}/v3.1统一诊断入口/runtime_v31.py":
                old = (b"        actions = [Action(c.signature, frozenset({c.signature})) for c in checks]\n"
                       b"        branches = tuple(Branch(\"supports\", a.outputs, question) for a in actions)\n"
                       b"        selected = select(Question(question, branches), set(), actions, set(), self.tools.remaining, self.strategy) if checks else {}")
                new = (b"        from cdea import advice_decision\n"
                       b"        selected = advice_decision(question, checks, None, self.strategy) if checks else {}")
                if migrated.count(old) != 1:
                    raise RuntimeError("Unexpected frozen BudgetAdvisor source")
                migrated = migrated.replace(old, new)
                # Neither suppress a scoped offer nor prompt Submit just
                # because a tool/model execution boundary is approaching.
                migrated = _replace_once(migrated,
                    b'if self.tools.remaining > 0 and self.strategy != "native"',
                    b'if self.strategy != "native"')
                migrated = _replace_once(migrated,
                    b'        if self.tools.remaining == 0:\n'
                    b'            prompt += "\\n\\nTool budget is exhausted. Use the recorded evidence to submit when supported."\n',
                    b'')
                migrated = _replace_once(migrated,
                    b'        if self.settings.stopping == "asrs" and self.agent.remaining == 2:\n'
                    b'            prompt += "\\n\\nTwo model requests remain, including the required review. If the evidence supports a conclusion, submit your draft now."\n',
                    b'')
            elif relative == f"{STUDY}/{DUAL}/统一入口预实验/unified_runtime.py":
                old = (b"        branches = tuple(Branch(\"supports\", frozenset({c.signature}), question) for c in checks)\n"
                       b"        actions = [Action(c.signature, frozenset({c.signature})) for c in checks]\n"
                       b"        chosen = select(Question(question, branches), set(), actions, set(), DEFAULT_TOOL_LIMIT - self.tools.calls, self.strategy)")
                new = (b"        from cdea import advice_decision\n"
                       b"        chosen = advice_decision(question, checks, None, self.strategy)")
                if migrated.count(old) != 1:
                    raise RuntimeError("Unexpected frozen UnifiedAdvisor source")
                migrated = migrated.replace(old, new)
                migrated = _replace_once(migrated, b'if not checks or len(checks) > remaining:', b'if not checks:')
                migrated = _replace_once(migrated, b'set(), remaining, self.strategy)', b'set(), None, self.strategy)')
                dispatch = b'        response = self.tools.execute(chosen["tool"], chosen["arguments"])'
                migrated = _replace_once(migrated, dispatch,
                    b'        if remaining <= 0:\n'
                    b'            event["execution_limit"] = {"resource":"tools", "decision":decision, "action":chosen}\n'
                    b'            return False\n' + dispatch)
            elif relative == f"{STUDY}/{DUAL}/v3.1补查闭环跨机制预实验/shared_gap_loop.py":
                old = (b"        _, admissible = select_check([check.wire() for check in offered], ledger, registry)\n"
                       b"        allowed = {action_key(row[\"tool\"], validated_arguments(row[\"tool\"], row[\"arguments\"], registry, ledger.namespace))\n"
                       b"                   for row in admissible}\n"
                       b"        current = {item.name: item for item in offered\n"
                       b"                   if (args := validated_arguments(item.tool, item.args, registry, ledger.namespace)) is not None\n"
                       b"                   and action_key(item.tool, args) in allowed}")
                new = (b"        from cdea_actions import admitted_checks, named_action_pool\n"
                       b"        current = named_action_pool(admitted_checks(offered, ledger, registry))")
                if migrated.count(old) != 1:
                    raise RuntimeError("Unexpected frozen shared gap loop source")
                migrated = migrated.replace(old, new)
                migrated = _replace_once(migrated,
                    b'while enabled and finding.status == "unresolved" and tools.remaining > 0:',
                    b'while enabled and finding.status == "unresolved":')
                migrated = _replace_once(migrated, b'set(), tools.remaining, "cdea")', b'set(), None, "cdea")')
                dispatch = b'        response = tools.execute(item.tool, item.args)'
                migrated = _replace_once(migrated, dispatch,
                    b'        if tools.remaining <= 0:\n'
                    b'            decision["execution_limit"] = {"resource":"tools", "action":item.wire()}\n'
                    b'            break\n' + dispatch)
            if raw != migrated:
                path.write_bytes(migrated)
        dual = workspace / STUDY / DUAL
        roots = (native, dual / "v3.1证据身份复用在线预实验", dual / "v3.1配额独立采集对照",
                 dual / "v3.1组件可用性核验", workspace / STUDY)
        # Legacy modules retain their original paths for Python imports. These paths are isolated to this process.
        sys.path[:0] = [str(root) for root in roots]
        import cdea
        import model_runtime
        sys.modules["selection"] = cdea
        # Keep one model implementation even for historical callers importing budget_model.
        sys.modules["budget_model"] = model_runtime
        target = importlib.import_module("canonical_quota_target")
        component = importlib.import_module("run_component_live")
        receipts = importlib.import_module("receipt_gate")
        from asrs_receipts import guard_receipt_assessor
        receipts.identity_assess = guard_receipt_assessor(receipts.quota, receipts.identity_assess)
        receipt_pilot = importlib.import_module("run_receipt_pilot")
        from budget_model import BudgetModel
        import budget_model
        from incident_quota_online import RequestContext, registry
        from quota_request_adapter import prefix
        from run_quota_incident_pilot import QUESTION
        raw_component = component.component
        # Re-entering engine() after a native run reuses the cached module.
        # Its previous temporary rule directory has already been deleted.
        # Reload from this restoration before binding the shared rule file.
        if not Path(raw_component.__file__).is_file():
            importlib.invalidate_caches()
            raw_component = importlib.reload(raw_component)
        raw_component.KNOWLEDGE = RESEARCH / "configs/evidence_rules.json"
        kernel = component.r6.kernel
        import evidence_ledger
        if (Path(evidence_ledger.__file__).resolve() != HERE / "state/evidence_ledger.py"
                or kernel.core.EvidenceLedger is not evidence_ledger.EvidenceLedger):
            raise RuntimeError("Runtime evidence ledger is not the extracted implementation")
        import claim_review
        import cdea_actions
        if (claim_review.select_check is not cdea_actions.select_check
                or claim_review.validated_arguments is not cdea_actions.validated_arguments):
            raise RuntimeError("Runtime did not bind the shared CDEA action gate")
        import advisor
        import scoped_advisor
        import evidence_aware_advisor
        import cdea_advisor
        if (advisor.CDEAAdvisor is not cdea_advisor.CDEAAdvisor
                or scoped_advisor.ScopedAdvisor is not cdea_advisor.ScopedAdvisor
                or evidence_aware_advisor.EvidenceAwareAdvisor is not cdea_advisor.EvidenceAwareAdvisor):
            raise RuntimeError("Runtime did not bind the consolidated CDEA advisor")
        import controller
        import cdea_control
        import observation_helpers
        if (controller.choose is not cdea.choose
                or controller.Action is not cdea.Action
                or controller.Check is not cdea_actions.Check
                or cdea_control.inventory is not observation_helpers.inventory
                or cdea_control.scoped_warnings is not observation_helpers.scoped_warnings):
            raise RuntimeError("Runtime did not bind the shared candidate contracts")
        kernel.core.SOURCE = data_root
        yield SimpleNamespace(kernel=kernel, component=raw_component, target=target, model_module=budget_model,
                              model_class=BudgetModel, registry=registry, prefix=prefix, request_context=RequestContext,
                              request_question=QUESTION, data_root=data_root, receipts=receipts, receipt_pilot=receipt_pilot)


def model_configuration(args):
    """Validate connection configuration without network requests or logging secrets."""
    from urllib.parse import urlsplit
    endpoint = args.api_base or os.environ.get("RCA_API_BASE") or os.environ.get("OPENAI_BASE_URL")
    secret = os.environ.get("RCA_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not args.model or not endpoint or not secret or not secret.strip():
        raise ValueError("Set the model ID, an approved endpoint via --api-base or RCA_API_BASE, and RCA_API_KEY")
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Model endpoint must be an HTTP(S) base URL without embedded credentials")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use HTTPS for non-loopback model endpoints")
    return endpoint, secret


@contextmanager
def model_client(args, runtime):
    from openai import OpenAI

    endpoint, secret = model_configuration(args)
    runtime.model_module.MODEL = args.model
    runtime.model_module.TEMPERATURE = args.temperature
    with OpenAI(base_url=endpoint, api_key=secret, max_retries=0, timeout=60) as sdk:
        def completion(**parameters):
            if not args.qwen:
                parameters.pop("extra_body", None)
            return sdk.chat.completions.create(**parameters)

        yield SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
