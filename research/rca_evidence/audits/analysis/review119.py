"""Offline export of checked, redacted 119.1/2 research records. No network or secrets."""
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

SOURCE = "85fa2e34affb2f7282dd15527e784624a875a749"
BASE = Path("research/rca_evidence/experiments/results")
MASK = "[REDACTED]"
counts = Counter()
aliases = {}
# We intentionally over-mask ambiguous strings. Reject ambiguous multiline secrets.
reject = re.compile(r"(?i)BEGIN [^-\n]*(?:PRIVATE KEY|OPENSSH|CERTIFICATE)|"
                    r"RCA_TRACE_ARCHIVE_PASSPHRASE|\bkind\s*:\s*Secret\b|"
                    r"\b(?:client-key-data|client-certificate-data|ssh-rsa)\b")
rules = {
    "cert": r"(?s)-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
    "credential": r"(?i)\b(?:password|passwd|passphrase|pwd|secret|access[_-]?key|api[_-]?key|private[_-]?key|authorization|credentials?|cookie|auth[_-]?token|access[_-]?token|session[_-]?token|token)\b[\x22\x27 ]{0,10}[:=][^\n]*",
    "env": r"(?i)\b[\w-]*(?:PASSWORD|PASSWD|SECRET|AUTH_TOKEN|API_KEY|ACCESS_KEY|PRIVATE_KEY)[\w-]*[ \x22\x27]*[:=][^\n]*",
    "bearer": r"(?i)\b(?:basic|bearer)\s+[\w+.=/~-]{8,}",
    "key": r"(?i)(?:sk-[\w-]{10,}|github_pat_[\w-]+|gh[pousr]_[\w-]{8,}|(?:A|AS)KIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|eyJ[\w-]+\.[\w-]+\.[\w-]+)",
    "url": r"(?i)\b[a-z][\w+.-]*://[^\s\x22\x27<>]+",
    "mail": r"(?i)[\w.%+-]+@[\w.-]+\.[a-z]{2,}",
    "home": r"(?i)(?:/(?:home|Users)/|[A-Z]:\\Users\\)[^/\\\s]+",
    "phone": r"(?<!\d)(?:\+\d{1,3}[ -]?)?1[3-9]\d{9}(?!\d)",
    "address": r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)|(?i:\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){5,7}\b)",
    "opaque": r"[A-Za-z0-9+/=]{40,}",
}
compiled = [(k, re.compile(v)) for k, v in rules.items()]
sensitive = re.compile(r"(?i)password|passphrase|credential|authorization|cookie|secret|api[_-]?key|private[_-]?key|(?:^|_)token$|response_id|request_id|billing")


def require(ok):
    if not ok:
        raise ValueError("verification failed")


def redact(text):
    text = compiled[0][1].sub(MASK, text)
    require(not reject.search(text))
    for tag, pattern in compiled:
        def hide(m):
            counts[tag] += 1
            if tag == "address":
                return aliases.setdefault(m[0], "[IP-%d]" % (len(aliases) + 1))
            return MASK
        text = pattern.sub(hide, text)
    # Second pass on rendered strings. Never publish on residual credentials.
    require(not re.search(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9+/_=-]{12,}|"
                          r"\b(?:ghp_|github_pat_|sk-)[\w-]{10,}|"
                          r"\b[A-Z0-9_]*(?:PASSWORD|SECRET|API_KEY|AUTH_TOKEN)\b.{0,10}[:=]\s*(?!\[REDACTED\])\S+", text))
    return text


def clean(x):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if sensitive.search(k):
                counts["omitted"] += 1
                continue
            name = redact(k)
            if name in out:
                name = "masked_field_%d" % len(out)
            out[name] = clean(v)
        return out
    if isinstance(x, list):
        return [clean(v) for v in x]
    return redact(x) if isinstance(x, str) else x


def keep(row, fields):
    return {k:row[k] for k in fields.split() if k in row}


def read_round(src, r):
    official = json.loads((BASE / f"NATIVE119_{r}.json").read_text())
    with gzip.open(src, "rb") as z:
        memory = z.read(128 * 1024**2)
        require(not z.read(1))
    with tarfile.open(fileobj=io.BytesIO(memory), mode="r:") as t:
        members = [m for m in t if m.isfile()]
        files = {m.name:m for m in members}
        require(len(files) == len(members))
        plan_name, = [k for k in files if k.split("/")[-1] == "frozen-native-plan.json"]
        root = plan_name[:-len("frozen-native-plan.json")]

        def read(name):
            return t.extractfile(files[root + name]).read().decode("utf-8")

        plan = json.loads(read("frozen-native-plan.json"))
        require(plan["plan_id"] == official["study"] and plan["code_revision"] == official["source"] == SOURCE)
        rows = []
        require(len(official["rows"]) == 12)
        for pub in official["rows"]:
            arm, case = pub["arm"], pub["case"]
            folder = case + "/" + arm + "/"
            def load(name):
                return json.loads(read(folder + name + ".json"))
            trace = load("trace")
            require(trace["stop_reason"] == "submit" and trace["case_id"] == case.split("/")[-1])
            steps = trace["steps"]
            calls = [json.loads(s) for s in read(folder+"model.jsonl").splitlines() if s.strip()]
            require(len(steps) == len(calls) == pub["calls"])
            output = []
            for i, (s,c) in enumerate(zip(steps, calls),1):
                require(i == s["step_id"] and c["prompt"] == s["prompt"] and
                        c["text"].strip() == s["raw_model_output"].strip())
                require(hashlib.sha256(s["prompt"].encode()).hexdigest() == c["prompt_sha256"])
                o = keep(s, "step_id prompt raw_model_output action_type action_name action_input observation error")
                o["usage"] = keep(c["usage"], "input_tokens prompt_tokens completion_tokens output_tokens total_tokens")
                output.append(o)
            item = dict(steps=output, predictions=load("result")["predictions"])
            if arm == "native_cdea":
                adv = load("advice")
                require([a["request"] for a in adv if a["packet"]] == pub["audit"]["context"])
                item["advice"] = [keep(a, "request reason packet") for a in adv]
                item["supplement"] = [keep(e, "native request charged reason tool arguments targets checks")
                                      for e in load("supplement")]
                obs = load("observations")
                require([o["step"] for o in obs] == [f["ref"] for f in pub["audit"]["frames"]])
                item["automatic"] = [keep(o, "step tool arguments observation error") for o in obs if o["step"] < 0]
                item["gap"] = [keep(f,"step changes reason unbound receipt") for f in load("gap_history")["frames"]]
            rows.append(dict(round=r, case=case, arm=arm, **clean(item)))
        return rows


if __name__ == "__main__":
    try:
        for test in ["user@example.org", "ghp_"+"x"*24, "sk-"+"b"*32, "10.0.0.1", "Authorization: Bearer dummy-test-only"]:
            require(test not in redact(test))
        aliases.clear()
        counts.clear()
        rows = []
        for r in (1, 2):
            rows.extend(read_round(Path(sys.argv[r]), r))
            print("Verified round",r)
        require(len(rows) == 24 and sum(len(row["steps"]) for row in rows) == 161)
        out = json.dumps(dict(schema=1,source=SOURCE,redactions=counts,rows=rows),
                         ensure_ascii=False,allow_nan=False,separators=(",",":"))
        require(not reject.search(out))
        Path(sys.argv[3]).write_text(out, encoding="utf-8")
        print("24 trajectories, 161 requests checked")
    except Exception as e:
        print("No release. Verification or screening stopped at",type(e).__name__, e.__traceback__.tb_lineno)
        sys.exit(1)
