"""Research-only adapter for the observed misplaced semantic sidecar.

The original parser always has priority. Recover only a single terminal
JSON-array sidecar from a previously rejected, otherwise valid response.
Never rewrite actions, parameters, predictions or the recorded raw response.
"""
import json
import re
from semantic_fact_proposals import MARKER

_HEADER=re.compile(r"^\s*(?:\*\*)?(Thought|Action Input|Action)(?:\*\*)?\s*:",re.I|re.M)


class SemanticSidecarParser:
    def __init__(self,native):
        self.native=native

    def parse(self,text):
        original=self.native.parse(text)
        if original.get("type")=="tool":
            return original
        if (not isinstance(text,str) or original.get("error")!=
                "Action Input must be one JSON object with no trailing text"):
            return original
        lines=text.strip().splitlines()
        hits=[i for i,l in enumerate(lines) if l.startswith(MARKER)]
        if len(hits)!=1 or hits[0]!=len(lines)-1:
            return original
        try:
            rows=json.loads(lines[-1][len(MARKER):])
        except (ValueError,RecursionError):
            return original
        if not isinstance(rows,list):
            return original
        prefix="\n".join(lines[:-1])
        if [h.lower() for h in _HEADER.findall(prefix)]!=["thought","action","action input"]:
            return original
        parsed=self.native.parse(prefix)
        if parsed.get("type")!="tool":
            return original
        # Pass the original native parsed fields intact. Only the shadow
        # consumes this additional field; the harness keeps the raw output.
        return dict(parsed,semantic_tail=lines[-1])

    def validate_submit_payload(self,value):
        return self.native.validate_submit_payload(value)
