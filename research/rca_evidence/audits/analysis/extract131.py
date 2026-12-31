"""Offline extraction of public message fields from the private 131.1 archive.

The projection is still private. Pipe it to encryption or a private review
directory only. No prompts, provider reasoning text, credentials or raw IDs.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

PLAN = "7915fe356069654150707b7635e5c33e52559b77fb688ecd44762fd42901894d"
RUN = "52994517899"
INPUT = "f9b93f558a9b27a371b6bdf24bbad0a7ab54cfc9ad00eadf6b5ebe2939ca573d"


def require(ok):
    if not ok:
        raise ValueError("131.1 archive mismatch")


def projection(path):
    with tarfile.open(path, "r:gz") as arc:
        def read(name):
            key = "v2-run/" + name
            entries = [m for m in arc if m.name == key]
            require(len(entries) == 1 and entries[0].isfile() and entries[0].size < 8_000_000)
            return arc.extractfile(entries[0]).read()

        require(sha256(read("registered-input.gpg")).hexdigest() == INPUT)
        lines = read("replies.jsonl").splitlines()
        require(len(lines) == 40)
        rows = []
        for i, line in enumerate(lines):
            r = json.loads(line)
            meta = json.loads(read(f"receipts/{PLAN}-{i}.json"))
            e = meta["confirmed"]
            rid = json.dumps([r["model"], r["id"]], separators=(",", ":")) + "\n"
            require(r["model"] == "qwen3.8-flash" and
                    e["receipt"] == sha256(rid.encode()).hexdigest() and
                    e["run"] == RUN and e["plan"] == PLAN and e["index"] == i and e["kind"] == "settle")
            choice, = r["choices"]
            u = r["usage"]
            rows.append(dict(index=i, request=e["request"], receipt=e["receipt"],
                             finish=choice["finish_reason"], content=choice["message"]["content"],
                             prompt_tokens=u["prompt_tokens"], completion_tokens=u["completion_tokens"],
                             total_tokens=u["total_tokens"],
                             reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                             cached_tokens=(u.get("prompt_tokens_details") or {}).get("cached_tokens")))
        require(len({r["receipt"] for r in rows}) == len(rows))
        return rows


if __name__ == "__main__":
    with Path(sys.argv[2]).open("x", encoding="utf-8") as out:
        json.dump(projection(sys.argv[1]), out)
