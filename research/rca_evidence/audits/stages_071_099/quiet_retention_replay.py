"""Offline integration check against frozen B/B+ requests. No SDK or fifth action."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import os

from quiet_continuation import MODEL, REPO, inputs, need
from native_treatment import execute


class AtBoundary(BaseException):
    """Exit the native loop before any fifth response, including error recovery."""


def replay_native(row, reply, retain):
    archived = row["trace"]["steps"][:3]
    texts = [s["raw_model_output"] for s in archived] + [reply["text"]]
    prompts = []

    def fixture(**payload):
        prompts.append(payload["messages"][0]["content"])
        if len(prompts) == 5:
            raise AtBoundary()
        choice = NS(message=NS(content=texts[len(prompts)-1]), finish_reason="stop")
        return NS(id="offline-"+str(len(prompts)), model=MODEL, choices=[choice],
                  usage=NS(model_dump=lambda **_: dict(prompt_tokens=1, completion_tokens=1, total_tokens=2)))

    settings = dict(tools=40, models=row["trace"]["max_steps"], diagnostic_tokens=4096, review_tokens=4096)
    sdk = NS(chat=NS(completions=NS(create=fixture)))
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        try:
            execute(REPO, "boutique/"+"/".join(row["case"]), Path(tmp)/"replay",
                    settings=settings, model=MODEL, temperature=0, qwen=False, sdk=sdk,
                    shared_output_protocol=False, cdea=True, asrs=False, quiet_placement=True,
                    retain_after_symptom=retain)
        except AtBoundary:
            question = row["trace"]["question"]
            ns = row["trace"]["metadata"]["namespace"]
            quoted = question.replace("namespace "+ns+" ", "namespace `"+ns+"` ", 1)
            field = "Question: " + quoted + "\nCurrent Step: "
            original = "Question: " + question + "\nCurrent Step: "
            need(all(p.count(field) == 1 for p in prompts[3:]), "Unexpected question format")
            fourth, fifth = (p.replace(field, original, 1) for p in prompts[3:])
            need(fourth == row["plain"] + row["msg"], "Fourth request mismatch")
            return fifth
    raise ValueError("Fifth request not reached")


def main():
    rows, _, _ = inputs(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz")
    for item in rows:
        for retain in (False, True):
            expected = item["prompts"]["keep" if retain and "keep" in item["prompts"] else "b"]
            actual = replay_native(item["row"], item["source"]["b"], retain)
            need(actual == expected, "Unmatched native request")
        print("NATIVE77", item["pair"], "match", "retained" if "keep" in item["prompts"] else "unchanged")


if __name__ == "__main__":
    main()
