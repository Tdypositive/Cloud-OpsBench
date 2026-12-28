"""Count research functions reached in existing offline fixtures. No raw data output."""
import argparse
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rca_layout import RESEARCH, module_files

FILES = {str(p): name for name, p in module_files().items() if name != 'test_suite'}
HARNESS = str(RESEARCH.parents[1] / "agents/cloudops_skill_agent/harness/harness.py")
RESULTS = RESEARCH / "experiments/results"


class Coverage:
    """Each observation is a set, so repeated invocations only contribute once."""
    def __init__(self):
        self.runs = 0
        self.modules = Counter()
        self.functions = Counter()

    def record(self, hits):
        if not hits:
            raise RuntimeError("Empty measurement")
        self.runs += 1
        self.modules.update({name for name, fn in hits})
        self.functions.update(f"{name}:{fn}" for name, fn in hits)

    def report(self):
        return dict(runs=self.runs, modules=self.modules, functions=self.functions)


def measure(fn, *, native):
    """Observe only the current thread. Exclude imports, class bodies and generated code."""
    spans = []
    active = None
    if not native:
        active = set()
        spans.append(active)

    def watch(frame, event, arg):
        nonlocal active
        if event not in ("call", "return"):
            return
        code = frame.f_code
        if native and code.co_qualname == "CloudOpsHarness.run_case" and code.co_filename == HARNESS:
            if event == "call":
                active = set()
                spans.append(active)
            else:
                active = None
        if active is None or event != "call":
            return
        name = FILES.get(code.co_filename)
        if name and code.co_flags & 1 and not code.co_name.startswith("<"):
            active.add((name, code.co_qualname))

    previous = sys.getprofile()
    try:
        sys.setprofile(watch)
        result = fn()
    finally:
        sys.setprofile(previous)
    return result, spans


def acquisition():
    # The fixture validates prompt bindings, native actions, receipts and sample membership.
    import fixed107 as fixed
    tokeniser = fixed.tiktoken.get_encoding("cl100k_base")
    refs = fixed.fixture.read(RESULTS / "STATE_GUIDANCE.json")["traces"]
    coverage = {arm: Coverage() for arm in fixed.ARMS}
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, records = fixed.stage(root)
        samples = []
        with fixed.engine(fixed.REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            for rec, ref in zip(records, refs, strict=True):
                folder = root / str(ref["trace"])
                sample, spans = measure(lambda: fixed.collect(rec, ref, folder, tokeniser, rt), native=True)
                samples.append(sample)
                if not sample.strict:
                    continue
                for arm, hits in zip(fixed.ARMS, spans, strict=True):
                    if ("native_treatment", "execute.<locals>.Context.build") not in hits:
                        raise ValueError("Missing native prompt construction")
                    coverage[arm].record(hits)
        result = fixed.summarize(samples)
        if json.loads(fixed.encode(result)) != fixed.fixture.read(RESULTS / "FIXED107.json"):
            raise ValueError("Instrumented replay changed the phase 107 report")
    return {arm: counts.report() for arm, counts in coverage.items()}


def gates():
    """First-draft protocol only. Not a live or end-to-end ASRS run."""
    import score_frozen_gates as gate
    original = gate.replay
    coverage = Coverage()

    def observed(*args, **kwargs):
        result, spans = measure(lambda: original(*args, **kwargs), native=False)
        if ("asrs_decision", "decide") in spans[0]:
            coverage.record(spans[0])
        return result

    with TemporaryDirectory() as tmp, gate.engine(gate.REPO) as rt, patch.object(gate, "replay", observed):
        frozen = json.loads(gate.freeze(Path(tmp), rt))
    if coverage.runs != len(frozen) or coverage.runs != 107:
        raise ValueError("Draft coverage mismatch")
    return {"drafts": coverage.report()}


def combined():
    """One scripted integration fixture. Never pool it with the archived histories."""
    import native_qualified_feedback_smoke as fixture
    _, spans = measure(fixture.main, native=True)
    hits, = spans
    coverage = Coverage()
    coverage.record(hits)
    return {"joint_fixture": coverage.report()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    methods = dict(acquisition=acquisition, gates=gates, combined=combined)
    parser.add_argument("scope", choices=methods)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Replay requires all fixture assertions")
    import block_models88  # existing offline provider guard
    with redirect_stdout(StringIO()):
        report = methods[args.scope]()
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
