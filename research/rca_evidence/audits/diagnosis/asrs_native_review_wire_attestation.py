"""Research-only wire guard: freeze the actual native ASRS defaults.

No API calls, subprocesses, provider credentials or spending authorization.
Use actual intercepted SDK kwargs, not a manually reconstructed request.
Only maximum-token alias normalization is allowed in this interface.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math
import re

from night_asrs_review_wire import normalize

FIELDS={"model","messages","temperature","max_completion_tokens","response_format"}
WIRE_FIELDS={"model","messages","temperature","max_tokens","response_format"}
SHA=re.compile(r"[a-f0-9]{64}")
MODEL="qwen3.8-flash"
POLICY="native_structured_review_wire_defaults_v1"


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def _temperature(x):
    return type(x) in (int,float) and math.isfinite(x) and 0<=x<=2


def _shape(settings,packet,limit_key):
    if not isinstance(settings,dict) or settings.get("model")!=MODEL or settings.get("qwen") is not False:
        raise ValueError("Unapproved model settings or thinking override")
    if not isinstance(settings.get("settings"),dict):
        raise ValueError("Missing frozen review settings")
    if (not _temperature(settings.get("temperature")) or not _temperature(packet.get("temperature"))
            or packet["temperature"]!=settings["temperature"] or packet.get("model")!=MODEL):
        raise ValueError("Native review temperature/model mismatch")
    out=settings["settings"].get("review_tokens")
    if type(out) is not int or out!=16384 or type(packet.get(limit_key)) is not int or packet[limit_key]!=out:
        raise ValueError("Native review output limit mismatch")
    if packet.get("response_format")!={"type":"json_object"}:
        raise ValueError("Native structured review response format mismatch")
    m=packet.get("messages")
    if (not isinstance(m,list) or len(m)!=1 or not isinstance(m[0],dict) or set(m[0])!={"role","content"}
            or m[0]["role"]!="user" or not isinstance(m[0]["content"],str) or not m[0]["content"].strip()):
        raise ValueError("Not an actual isolated structured-review message")


def freeze_native_review(raw_sdk, settings):
    if not isinstance(raw_sdk,dict) or set(raw_sdk)!=FIELDS:
        raise ValueError("Expected native SDK kwargs only; no provider overrides")
    _shape(settings,raw_sdk,"max_completion_tokens")
    packet=normalize(deepcopy(raw_sdk),"native_cdea_asrs")
    head=dict(policy=POLICY,wire_sha256=digest(packet),sdk_sha256=digest(raw_sdk),
              model=MODEL,temperature=packet["temperature"],output_tokens=packet["max_tokens"],
              provider_default_thinking=True,
              prompt_sha256=sha256(packet["messages"][0]["content"].encode()).hexdigest(),
              qwen=False,provider_calls=0,authorizes_dispatch=False)
    return packet,head


def verify_frozen_wire(packet,settings,proof):
    if not isinstance(packet,dict) or set(packet)!=WIRE_FIELDS:
        raise ValueError("Unexpected serialized wire field or thinking override")
    _shape(settings,packet,"max_tokens")
    if (not isinstance(proof,dict) or proof.get("policy")!=POLICY or proof.get("provider_default_thinking") is not True
            or proof.get("authorizes_dispatch") is not False or proof.get("provider_calls")!=0
            or not isinstance(proof.get("wire_sha256"),str) or SHA.fullmatch(proof["wire_sha256"]) is None
            or proof["wire_sha256"]!=digest(packet)):
        raise ValueError("Unverified or modified native wire")
    if (proof["temperature"]!=packet["temperature"] or proof["model"]!=packet["model"]
            or proof["output_tokens"]!=packet["max_tokens"] or proof.get("qwen") is not False):
        raise ValueError("Wire proof settings do not match")
    if proof["prompt_sha256"]!=sha256(packet["messages"][0]["content"].encode()).hexdigest():
        raise ValueError("Prompt proof does not match")
    return True
