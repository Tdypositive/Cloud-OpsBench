"""Escrow a single returned provider body before usage settlement.

This module never sends a request, settles a reservation, or authorizes
using a response. It keeps evidence available when the billing proof fails.
The caller must upload the private encrypted file even on job failure.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

MAX_REPLY_BYTES = 8 * 1024 * 1024


class EscrowError(RuntimeError):
    pass


def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
                             ensure_ascii=False).encode()).hexdigest()


def gpg(temp):
    return ["gpg","--homedir",str(temp),"--batch","--no-tty",
            "--pinentry-mode","loopback","--passphrase-fd","0"]


def atomic_new(path, data):
    with TemporaryDirectory(dir=path.parent,prefix=".escrow-write-") as tmp:
        scratch=Path(tmp)/"points"
        with scratch.open("xb") as stream:
            os.chmod(scratch,0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(scratch,path,follow_symlinks=False)
        except FileExistsError as exc:
            raise EscrowError("Duplicate response escrow") from exc


def capture(out, key, data, *, request_sha256):
    """Seal body plus exact request identity before parsing response/usage."""
    if not isinstance(data,bytes) or len(data)>MAX_REPLY_BYTES:
        raise EscrowError("Provider body unavailable or too large")
    if not isinstance(request_sha256,str) or not re.fullmatch(r"[a-f0-9]{64}",request_sha256):
        raise EscrowError("Malformed request fingerprint")
    if not isinstance(key,str) or not key or any(c in key for c in "\r\n"):
        raise EscrowError("Missing or invalid escrow passphrase")
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True,mode=0o700)
    if (out/"provider-body.gpg").exists() or (out/"provider-body-meta.json").exists():
        raise EscrowError("Duplicate response escrow")
    prefix=json.dumps(dict(request_sha256=request_sha256,raw_body_sha256=sha256(data).hexdigest()),
                      sort_keys=True,separators=(",",":")).encode()+b"\n"
    with TemporaryDirectory() as tmp:
        work=Path(tmp)
        raw=work/"body"
        with raw.open("xb") as stream:
            os.chmod(raw,0o600)
            stream.write(prefix)
            stream.write(data)
        dest=work/"reply.gpg"
        try:
            subprocess.run(gpg(tmp)+["--symmetric","--cipher-algo","AES256","--output",str(dest),str(raw)],
                input=(key+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                check=True,timeout=45)
        except (OSError,subprocess.SubprocessError) as exc:
            raise EscrowError("Could not encrypt provider body") from exc
        ciphertext=dest.read_bytes()
        if not ciphertext:
            raise EscrowError("Encrypted provider body is unavailable")
        atomic_new(out/"provider-body.gpg",ciphertext)
    meta=dict(request_sha256=request_sha256,ciphertext_sha256=sha256(ciphertext).hexdigest(),
              billing_verified=False)
    atomic_new(out/"provider-body-meta.json",json.dumps(meta,sort_keys=True).encode())
    return meta


def receive_and_escrow(send,payload,out,key):
    """Wrap only the post-reservation provider exchange; never retry send."""
    response=send(payload)
    if response.status_code!=200:
        raise EscrowError("Provider returned non-200")
    capture(out,key,response.content,request_sha256=fingerprint(payload))
    result=json.loads(response.content)
    if not isinstance(result,dict):
        raise EscrowError("Provider response is not an object")
    return result


def usage_shape(body, *, expected_model, max_limits):
    """Whitelisted booleans about a body; no raw reply, usage or labels."""
    if not isinstance(body,dict):
        return dict(object_body=False)
    usage=body.get("usage")
    u=usage if isinstance(usage,dict) else {}
    d=u.get("completion_tokens_details")
    details=d if isinstance(d,dict) else {}
    p,c,t,r=[u.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens")]+[details.get("reasoning_tokens")]
    vals=(p,c,t,r)
    return dict(object_body=True,usage_object=isinstance(usage,dict),reasoning_details_object=isinstance(d,dict),
        token_types_valid=all(type(x) is int and x>=0 for x in vals),
        total_consistent=all(type(x) is int and x>=0 for x in (p,c,t)) and p+c==t>0,
        within_bounds=all(type(x) is int and 0<=x<=limit for x,limit in zip((p,c,r),max_limits,strict=True)),
        model_exact=body.get("model")==expected_model)
