"""Offline native harness replay of archived development decisions. Never instantiate a client."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from archive_review_pairs import collect, read, restore
from cdea_gap_guidance import verify, POLICY, MARKER
from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation
from native_baseline import ROOT
from native_treatment import execute
from shared_output_protocol import REMINDER


def run(case, actions, path):
    sent = []

    def respond(**kwargs):
        i = len(sent)
        sent.append(kwargs["messages"][0]["content"])
        return NS(choices=[NS(message=NS(content=actions[i]), finish_reason="stop")],
                  usage=NS(prompt_tokens=10, completion_tokens=5,
                           model_dump=lambda **kw: dict(prompt_tokens=10, completion_tokens=5)),
                  model="fixture", id=str(i))

    with metadata_canary(ROOT/"benchmark"/case) as audit, redirect_stdout(StringIO()):
        sdk = NS(chat=NS(completions=NS(create=guarded_completion(respond, audit))))
        result = execute(ROOT, case, path, cdea=True, asrs=False, gap_guidance=True,
                         settings=dict(tools=40, models=40, diagnostic_tokens=4096, review_tokens=16384),
                         model="fixture", temperature=0, qwen=False, sdk=sdk)
    verify_isolation(audit)
    trace, ledger, advice = [read(path/(name+".json")) for name in ("trace", "ledger", "advice")]
    assert result["cdea_policy_version"] == POLICY and not read(path/"reviews.json")
    assert len(sent) == len(actions) and result["tools"] == len(ledger)
    assert all(s["prompt"] == p and p.endswith(REMINDER)
               for s, p in zip(trace["steps"], sent, strict=True))
    verify(trace, ledger, advice)
    return trace, advice


def follow(case, actions, advice, root, counts):
    """Two scripted read opportunities per terminal decision, never model behavior."""
    if not advice or not advice[-1]["packet"]:
        return
    actions = list(actions)
    seen = set()
    for depth in (1, 2):
        packet = advice[-1]["packet"]
        if not packet or "check" not in packet:
            break
        wire = packet["check"]
        signature = (wire["tool"], json.dumps(wire["arguments"], sort_keys=True))
        assert signature not in seen
        seen.add(signature)
        goal, = packet["goals"]
        actions.insert(-1, f"Thought: Inspect the proposed observation.\nAction: {signature[0]}\nAction Input: {signature[1]}")
        trace, advice = run(case, actions, root / str(depth))
        step = trace["steps"][-2]
        assert step["action_name"] == wire["tool"] and step["action_type"] == "tool"
        counts.update(["scripted_" + goal, "scripted_return_" + advice[-1]["reason"]])
        if step.get("error"):
            counts.update(["scripted_error"])
            break


def main():
    if not __debug__:
        raise RuntimeError("Offline checks require assertions")
    counts = Counter()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        restore(root, include=lambda p: p.name in {"model.jsonl", "trace.json", "result.json",
                "plan.json", "reviews.json", "submission_reviews.json", "review.jsonl"})
        rows = collect(root)
        assert len(rows) == 61
        for i, rec in enumerate(rows):
            case = "boutique/" + "/".join(rec["case"])
            steps = read(root/rec["path"])["steps"][:rec["n"]]
            trace, advice = run(case, [s["raw_model_output"] for s in steps], root/f"gap-{i}")
            counts.update(traces=1, requests=len(steps), with_notice=int(any(r["packet"] for r in advice)),
                          terminal_notice=int(MARKER in trace["steps"][-1]["prompt"]),
                          tools=sum(s["action_type"] == "tool" for s in trace["steps"]))
            counts.update(r["reason"] for r in advice)
            for r in advice:
                if r["reason"] == "offer":
                    counts.update(r["packet"]["goals"])
            follow(case, [s["raw_model_output"] for s in steps], advice, root/f"follow-{i}", counts)
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
