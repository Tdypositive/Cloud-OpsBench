"""Bounded Github CAS readback telemetry; never retry writes or provider dispatch."""
import base64
import binascii
import json
import re
import time

READ_RETRYABLE={408,425,429,500,502,503,504}
EXPORTED_STATES={
    "ledger_read_transport","ledger_read_invalid_payload","ledger_read_stale_after_cas",
    "ledger_write_transport","ledger_write_invalid_receipt","ledger_write_conflict","ledger_write_readback_mismatch"
}
NUMERIC_STATUS=re.compile(r"ledger_(?:read|write)_http_[1-5][0-9][0-9]")
KNOWN_PREFIX={
    "Unrecognized request shape", "Request differs from frozen diagnostic route",
    "Retry, inactive arm, or unresolved request","Review alias rejected before reservation",
    "Identical review request already attempted","Ledger compare-and-swap unconfirmed; no retry",
    "Ledger read unavailable","Durable reservation not confirmed","Reservation would exceed cumulative night cap",
    "Incomplete or unexpected usage/response; full reservation retained","Provider returned non-200",
    "Reservation lost before settlement","Missing active claim","Invalid ledger state",
    "Reservation CAS version or identity mismatch","Missing or incompatible shared ledger",
    "Prior unresolved or invalid charge","Frozen predecessor does not match shared history",
    "Outside authorization window or insufficient time to finish","Invalid request length"
}

def reason(error,deny):
    if isinstance(error,deny) and error.args and isinstance(error.args[0],str):
        candidate=error.args[0]
        if candidate in EXPORTED_STATES or candidate in KNOWN_PREFIX or NUMERIC_STATUS.fullmatch(candidate):
            return candidate
    return type(error).__name__

def valid_sha(value):
    return isinstance(value,str) and re.fullmatch(r"[a-f0-9]{40}",value)

def blob_sha(encoded):
    from hashlib import sha1
    raw=base64.b64decode(encoded,validate=True)
    return sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()

class DurableCAS:
    def __init__(self,client,url,branch,deny,*,sleep=time.sleep):
        self.client,self.url,self.branch,self.deny=client,url,branch,deny
        self.sleep=sleep
        self.expected_readback=None

    def read(self):
        for attempt in range(3):
            delay=0.2*(2**attempt)
            try:
                r=self.client.get(self.url,params={"ref":self.branch},
                    headers={"Cache-Control":"no-cache, max-age=0","Pragma":"no-cache"})
            except Exception:
                status="ledger_read_transport"
            else:
                status=f"ledger_read_http_{r.status_code}"
                if r.status_code==404 and self.expected_readback is None:
                    return 0,None
                if r.status_code==200:
                    try:
                        body=r.json()
                        encoded="".join(body["content"].splitlines())
                        if body["encoding"]!="base64" or not valid_sha(body["sha"]) or blob_sha(encoded)!=body["sha"]:
                            raise ValueError()
                        doc=json.loads(base64.b64decode(encoded,validate=True))
                        if not isinstance(doc,dict):
                            raise ValueError()
                    except (KeyError,TypeError,ValueError,AttributeError,binascii.Error) as exc:
                        raise self.deny("ledger_read_invalid_payload") from exc
                    if self.expected_readback is None or body["sha"]==self.expected_readback:
                        return body["sha"],doc
                    status="ledger_read_stale_after_cas"
                elif r.status_code==404:
                    status="ledger_read_stale_after_cas"
                elif r.status_code==403 and r.headers.get("X-RateLimit-Remaining")=="0":
                    raise self.deny(status)
                elif r.status_code not in READ_RETRYABLE and not (r.status_code==403 and r.headers.get("Retry-After")):
                    raise self.deny(status)
                retry_after=r.headers.get("Retry-After")
                if retry_after:
                    try:
                        wait=float(retry_after)
                    except (ValueError,TypeError):
                        wait=4
                    if not 0<=wait<=3:
                        raise self.deny(status)
                    delay=max(delay,wait)
            if attempt<2:
                self.sleep(delay)
        raise self.deny(status)

    def save(self,expected,value):
        encoded=base64.b64encode(json.dumps(value,sort_keys=True).encode()).decode()
        wanted=blob_sha(encoded)
        if self.expected_readback is not None and expected!=self.expected_readback:
            raise self.deny("ledger_write_readback_mismatch")
        payload=dict(branch=self.branch,message="Record scoped RCA cumulative execution ledger",content=encoded)
        if expected!=0:
            if not valid_sha(expected):
                raise self.deny("ledger_write_conflict")
            payload["sha"]=expected
        try:
            r=self.client.put(self.url,json=payload)
        except Exception as exc:
            raise self.deny("ledger_write_transport") from exc
        if r.status_code!=(201 if expected==0 else 200):
            raise self.deny("ledger_write_conflict" if r.status_code==409 else f"ledger_write_http_{r.status_code}")
        try:
            actual=r.json()["content"]["sha"]
            if not valid_sha(actual) or actual!=wanted:
                raise ValueError()
        except (KeyError,TypeError,ValueError,AttributeError) as exc:
            raise self.deny("ledger_write_invalid_receipt") from exc
        # The caller's existing post-reservation reread must match this exact
        # content ID before reaching the provider; no additional write attempt.
        self.expected_readback=actual

def adapt(text):
    a=text.index("    def read(self):",text.index("class GitHubCAS:"))
    b=text.index("\n\ndef quarantine_incomplete",a)
    old=text[a:b]
    if "self.client.put" not in old or "self.client.get" not in old:
        raise ValueError("Expected historical CAS adapter")
    replacement="""    def adapter(self):
        from continuous_cas_wire import DurableCAS
        if not hasattr(self,"_durable"):
            self._durable=DurableCAS(self.client,self.url,BRANCH,Denied)
        return self._durable

    def read(self):
        return self.adapter().read()

    def save(self,expected,value):
        return self.adapter().save(expected,value)"""
    patched=text[:a]+replacement+text[b:]
    a=patched.index("                reasons={")
    b=patched.index("                try:",a)
    return patched[:a]+"""                from continuous_cas_wire import reason
                print("CONTINUOUS_GUARD_FAILURE "+json.dumps(dict(arm_index=index,cause=reason(exc,Denied))),flush=True)
"""+patched[b:]
