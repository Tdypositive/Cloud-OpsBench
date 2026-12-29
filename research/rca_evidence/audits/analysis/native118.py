"""Offline native workers with identical archived replies. No new model decisions."""
from collections import Counter
from contextlib import ExitStack, nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
RESULTS = BASE / "experiments/results"
MODES = ("baseline", "v3", "direct")


def read(path):
    return json.loads(path.read_bytes())


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def need(ok, message):
    if not ok:
        raise ValueError(message)


def offline(*args, **kwargs):
    raise RuntimeError("Offline replay forbids network access")


def run_worker(root, mode):
    # Separate interpreter per configuration. No model credentials and no live SDK requests.
    import native_main_experiment as native
    import overnight_budget as budget
    from openai.types.chat import ChatCompletion

    direct = mode == "direct"
    arm = "native_baseline" if mode == "baseline" else "native_cdea"
    switches = dict(evidence_guidance=True, address_guidance=True) if mode != "baseline" else {}
    if direct:
        switches.update(gap_lifecycle=True, supplemental_checks=True)
    plans = {}
    with ExitStack() as stack:
        if mode != "baseline":
            import native_treatment
            rt = stack.enter_context(native_treatment.engine(native.ROOT))
            stack.enter_context(patch.object(native_treatment, "engine", lambda _: nullcontext(rt)))
        if direct:
            import cdea_supplement as supp
            admit = supp.Supplements.plan

            def inspect(self, acq, last, *args):
                result = admit(self, acq, last, *args)
                if result["reason"] == "defer_to_v3":
                    # Read-only counterfactual at the same prefix. Do not run a tool.
                    ledger, reg = acq.ledger, acq.registry
                    choice, reason = supp.choose(ledger, reg)
                    record = acq.records[-1]
                    front = record["frontier"]
                    wire = front[0].get("check") if front else None
                    key = supp.canonical(wire["tool"], wire["arguments"], reg, ledger.namespace) if wire else None
                    shadow[str(last.step_id)] = dict(reason=reason, same=bool(choice and key == choice["key"]))
                return result

            stack.enter_context(patch.object(supp.Supplements, "plan", inspect))

        for item in read(root / "scripts.json"):
            case, number, answers = item["case"], item["trace"], item["answers"]
            if case not in plans:
                plans[case] = native.make_plan(
                    native.ROOT, [case], cohort_digest=native.digest([case]), model=budget.MODEL,
                    seed=118, temperature=0, qwen=False, provider_timeout_seconds=180,
                    settings=dict(models=40, tools=40, diagnostic_tokens=4096, review_tokens=16384),
                    selected_arms=native.ARMS[:2], shared_output_protocol=True, **switches)
            study, sent, shadow = plans[case], [], {}
            path = root / str(number) / mode

            def respond(unused, *, endpoint, timeout, payload):
                i = len(sent)
                need(payload["model"] == budget.MODEL and timeout == 180 and i < len(answers), "Script drift")
                sent.append(payload["messages"][0]["content"])
                return ChatCompletion.model_validate(dict(
                    id="fixture-" + str(i), model=budget.MODEL, created=1, object="chat.completion",
                    choices=[dict(index=0, finish_reason="stop", message=dict(role="assistant", content=answers[i]))],
                    usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12)))

            with patch.object(budget, "guard", respond):
                native.worker(native.ROOT, study, case, arm, path, "http://127.0.0.1:1/v1")
            row = native.arm_record(path, case, arm, study)
            steps = read(path / "trace.json")["steps"]
            need(row["status"] == "accept" and row["model_calls"] == len(answers), f"Status drift {number} {mode}")
            need(sent == [s["prompt"] for s in steps], f"SDK drift {number} {mode}")
            # The original ModelRunner strips outer whitespace after receiving content.
            outputs = [s["raw_model_output"] for s in steps]
            expected = [x.strip() for x in answers] if mode == "baseline" else answers
            need(outputs == expected, f"Output drift {number} {mode}")
            if direct:
                (path / "shadow.json").write_text(encode(shadow), encoding="utf-8")


def paths(rec, steps, advice, events, shadow, prior, registry, ns, rt):
    import replay98
    from opportunities98 import canonical, tag

    native = [s for s in steps if s["action_type"] == "tool"]
    initial, trail, _ = replay98.plan(native, ns, registry, rt, rt.component.load_rules())
    route = [tag(key) for key, goals, step in trail]
    need(route == [r["action"] for r in prior["route"]] and initial == prior["initial"]
         and all(not s["error"] for key, goals, s in trail), "Historical route drift")
    first = trail[0][0]
    matches = []
    for event in events:
        i = event["native"]
        record = advice[i-1]
        frontier = record["frontier"]
        wire = frontier[0].get("check") if frontier else None
        if wire and canonical(wire["tool"], wire["arguments"], registry, ns) == first:
            matches.append(dict(parent=i, v3=record["reason"], gate=event["reason"],
                                shadow=shadow.get(str(i))))
    need(any(x["v3"] == "offer" for x in matches), "Missing first offer")
    need(not any(canonical(s["action_name"], s["action_input"], registry, ns) == first for s in native),
         "Route already read")
    return dict(initial=initial, route=route, matched=matches, last_gate=events[-1]["reason"],
                final_advice=advice[-1]["reason"])


def inspect_trace(rec, old, controls, folder, tok, rt):
    import fixed107 as fixed
    from replay98 import registry
    from replay_priority105 import fixture, sha
    from opportunities98 import tag

    index = old["trace"]
    previous, saved, route = [mapping[index] for mapping in controls]
    a, b, c = [read(folder / arm / "trace.json")["steps"] for arm in MODES]
    reports = [read(folder / arm / "result.json") for arm in MODES]
    v3, direct = [read(folder / arm / "advice.json") for arm in MODES[1:]]
    obs = read(folder / "direct/observations.json")
    events = read(folder / "direct/supplement.json")
    history = read(folder / "direct/gap_history.json")
    shadow = read(folder / "direct/shadow.json")
    original = fixture.tool_steps(rec)
    fixture.bind(original, [s for s in a if s["action_type"] == "tool"])
    need([r for r in obs if r["step"] > 0] == read(folder / "v3/observations.json"), "Receipt lost")
    need([e["native"] for e in events] == [r["step"] for r in obs if r["step"] > 0], "Gate coverage")
    need(not any(s.get("error") for s in a if s["action_type"] == "tool"), "Tool error")
    deltas = Counter(trimmed=sum(x["raw_model_output"] != y["raw_model_output"] for x,y in zip(a,b)))
    for i, (x, y, z, ref) in enumerate(zip(a, b, c, old["rows"], strict=True)):
        need(fixture.signature(x) == fixture.signature(y) == fixture.signature(z), "Native action or receipt drift")
        need(sha(y["prompt"]) == ref["a"], "v3 drift")
        plain = x["prompt"].removesuffix(fixture.REMINDER)
        for name, steps, records in (("v3", b, v3), ("direct", c, direct)):
            supplement_free = steps[i]["prompt"].partition(fixed.MARKER)[0].removesuffix(fixture.REMINDER)
            notice = fixture.old.render(records[i-1]["packet"]) if i else ""
            need(supplement_free == plain + notice, f"Underlying context changed {index} {name} {i}")
        deltas.update(v3_changed=int(x["prompt"] != y["prompt"]),
                      direct_changed=int(x["prompt"] != z["prompt"]))
    ns = read(rec[0])["metadata"]["namespace"]
    counts = fixed.check_delivery(b, c, obs, tok)
    counts.update(fixed.inspect_reads(obs, events, history, rec[1], ns))
    for name in ("deliveries","receipt_copies","proxy_tokens","other_prompt_changes","later_native_duplicate"):
        # Phase 107 never created delivery counters for a run without extra reads.
        control = previous["direct"]
        expected = control[name] if control["extras"] else control.get(name, 0)
        need(counts[name] == expected, f"107 drift {index} {name}")
    charged = [e for e in events if e["charged"]]
    parents = [e["native"] for e in charged]
    need(parents == previous["direct"]["parents"] and len(parents) == saved["direct"]["extra"], "Parent drift")
    need(len(a) == saved["direct"]["requests"] and saved["group"] == old["group"], "116 drift")
    n = len(original)
    need([r["tools"] for r in reports] == [n, n, n+len(parents)] and n == saved["direct"]["native"], "Cost drift")
    need(all(e["reason"] == "observed" for e in charged), "Failed supplement")
    need(set(shadow) == {str(e["native"]) for e in events if e["reason"] == "defer_to_v3"}, "Shadow drift")
    result = dict(trace=index, group=old["group"], family=route["family"], short=bool(old["short"]),
                  draft=saved["draft"], native=n, requests=len(a), extra=len(parents), parents=parents,
                  actions=[tag((e["tool"], encode(e["arguments"]))) for e in charged],
                  gates=dict(Counter(e["reason"] for e in events)),
                  shadow=dict(Counter(e["reason"] for e in shadow.values())),
                  same=sum(e["same"] for e in shadow.values()),
                  first_ab=next((i for i,(x,y) in enumerate(zip(a,b),1) if x["prompt"]!=y["prompt"]),0),
                  first_bc=next((i for i,(x,y) in enumerate(zip(b,c),1) if x["prompt"]!=y["prompt"]),0),
                  deliveries=counts["deliveries"], copies=counts["receipt_copies"],
                  later_duplicate=counts["later_native_duplicate"], other_changes=counts["other_prompt_changes"],
                  proxy=counts["proxy_tokens"], **deltas)
    if not saved["draft"] and route["add_bm"] and not parents:
        result["missed"] = paths(rec, c, direct, events, shadow, route, registry(rec[1]), ns, rt)
    return result


def summarize(rows):
    out = dict(traces=len(rows), cases=len({r["group"] for r in rows}),
               triggered=sum(bool(r["extra"]) for r in rows),
               missed=sum("missed" in r for r in rows))
    for k in ("native","requests","short","trimmed","extra","deliveries","copies","proxy","later_duplicate",
              "other_changes","v3_changed","direct_changed","same"):
        out[k] = sum(r[k] for r in rows)
    for k in ("shadow","gates","actions"):
        out[k] = dict(sum((Counter(r[k]) for r in rows), Counter()))
    for k in ("first_ab","first_bc"):
        out[k] = sum(bool(r[k]) for r in rows)
    return out


def main():
    import tiktoken
    tok = tiktoken.get_encoding("cl100k_base")
    from replay_priority105 import REPO, stage, engine, fixture
    refs = read(RESULTS / "STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as temp, redirect_stdout(StringIO()):
        root = Path(temp)
        _, records = stage(root)
        pairs = [(rec, ref) for rec, ref in zip(records, refs, strict=True) if ref["exact"]]
        scripts = []
        for rec, ref in pairs:
            saved = read(rec[0])["steps"][:rec[2]]
            prefix = fixture.tool_steps(rec) if ref["short"] else saved[:-1]
            answers = [s["raw_model_output"] for s in [*prefix, saved[-1]]]
            need(rec[-1] == "exact_receipt" and len(answers) == len(ref["rows"]), "Script mismatch")
            scripts.append(dict(case="boutique/"+"/".join(rec[1]), trace=ref["trace"], answers=answers))
        (root / "scripts.json").write_text(encode(scripts), encoding="utf-8")
        env = {k:os.environ[k] for k in ("PATH", "PYTHONPATH", "PYTHONHASHSEED") if k in os.environ}
        env.update(RCA_CAPTURE_MODEL_PROMPTS="1", RCA_API_KEY="fixture-only", PYTHONNOUSERSITE="1",
                   HOME=temp, OPENAI_LOG="error")
        for mode in MODES:
            subprocess.run([sys.executable, "-B", __file__, mode, temp], env=env, check=True)
            print("Completed", mode, file=sys.stderr, flush=True)
        controls = [{r["trace"]: r for r in read(RESULTS / (key+".json"))["rows"]}
                    for key in ("FIXED107","STATE_DELIVERY116","MISSED_EVIDENCE")]
        with engine(REPO) as rt:
            rows = [inspect_trace(rec, ref, controls, root/str(ref["trace"]), tok, rt) for rec, ref in pairs]
        summary = summarize(rows)
        need([summary[k] for k in ("traces","cases","native","requests","extra","triggered","missed")]
             == [136,95,620,881,80,73,7], "Cohort drift")
        families = {k:summarize([r for r in rows if r["family"] == k]) for k in {r["family"] for r in rows}}
        wrong = summarize([r for r in rows if not r["draft"]])
    print(encode(dict(all=summary, wrong=wrong, by_family=families, rows=rows)))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        mode, directory = sys.argv[1:]
        need(mode in MODES, "Invalid fixture")
        with patch.object(socket.socket, "connect", offline), patch.object(socket.socket, "connect_ex", offline), redirect_stdout(StringIO()):
            run_worker(Path(directory), mode)
