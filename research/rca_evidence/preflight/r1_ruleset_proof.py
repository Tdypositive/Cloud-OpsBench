"""Pure policy checker for an independently authenticated administrator's reads.

NO credentials, signatures, network, issuer, workflow or authorization. Output
is only a binding digest. Upstream must authenticate fresh HTTPS responses
(no redirects/caches, complete pagination), pin the approved rule identity
outside the mutable ref and read history before and after each check. Missing
bypass_actors is *unknown* and fails. A read-only view alone is insufficient.
This does not establish rule continuity between checks, branch existence,
single-run rights or ledger permissions. An external production authority
must provide those; it must never give admin tokens to a worker.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re
from urllib.parse import quote

REPO = "Tdypositive/Cloud-OpsBench"
BRANCH = "research/rca-evidence-validation-2026-12-14"
REF = "refs/heads/"+BRANCH
API = "https://api.github.com/repos/"+REPO
RULES = ("deletion", "non_fast_forward", "required_linear_history")


def check(value):
    if not value:
        raise ValueError("Incomplete or changed authenticated ruleset evidence")


def unique(pairs):
    out = {}
    for key, val in pairs:
        check(key not in out)
        out[key] = val
    return out


def digest(body):
    return sha256(json.dumps(body, ensure_ascii=False, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Read:
    url: str
    status: int
    complete: bool
    body: bytes

    def at(self, url):
        check(self.url == url and type(self.status) is int and self.status == 200
              and self.complete is True and type(self.body) is bytes)
        return json.loads(self.body.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=lambda _:check(False))


@dataclass(frozen=True)
class Pin:
    rule_id: int
    node_id: str
    name: str
    version_id: int
    actor_id: int
    actor_type: str
    created_at: str

    def urls(self):
        for value in (self.rule_id,self.actor_id,self.version_id):
            check(type(value) is int and value > 0)
        for value in (self.node_id,self.name):
            check(type(value) is str and value.strip()==value and bool(value)
                  and all(c.isprintable() for c in value))
        check(self.actor_type in ("User","Bot"))
        check(type(self.created_at) is str and
              re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",self.created_at))
        datetime.strptime(self.created_at,"%Y-%m-%dT%H:%M:%SZ")
        detail = API+"/rulesets/"+str(self.rule_id)
        history = detail+"/history?per_page=100&page=1"
        version = detail+"/history/"+str(self.version_id)
        active = API+"/rules/branches/"+quote(BRANCH,safe="")+"?per_page=100&page=1"
        return history, detail, version, active, history


def parse_rules(rows, *, origin):
    check(type(rows) is list and len(rows)==len(RULES))
    seen = set()
    for row in rows:
        check(type(row) is dict and type(row.get("type")) is str)
        kind = row["type"]
        check(kind in RULES and kind not in seen and digest(row)==digest(dict(type=kind,**origin)))
        seen.add(kind)
    check(seen==set(RULES))


def evidence_digest(pin, reads):
    """Only a brand-new ruleset with one immutable history row is eligible.

    Reject any edited-and-restored rule, inherited substitutes, branch aliases,
    patterns, exceptions and unapproved extra gates. Never bootstrap from a
    currently visible mutable rule without separate trusted pin validation.
    """
    check(type(pin) is Pin and type(reads) is tuple and len(reads)==5)
    check(all(type(r) is Read for r in reads))
    before, detail, version, active, after = [r.at(u) for r,u in zip(reads,pin.urls())]
    expected = dict(version_id=pin.version_id, actor=dict(id=pin.actor_id,type=pin.actor_type),
                    updated_at=pin.created_at)
    check(digest(before)==digest([expected])==digest(after))
    check(type(version) is dict and "state" in version)
    state = version.pop("state")
    check(digest(version)==digest(expected))
    policy = dict(id=pin.rule_id,name=pin.name,target="branch",source_type="Repository",
                  source=REPO,enforcement="active",bypass_actors=[],
                  conditions=dict(ref_name=dict(include=[REF],exclude=[])))
    check(type(detail) is dict)
    links=detail.pop("_links",{})
    check(type(links) is dict and set(links)<={"self","html"})
    for key in ("node_id","created_at","updated_at"):
        check(key in detail and detail.pop(key)==(pin.node_id if key=="node_id" else pin.created_at))
    for obj in (detail,state):
        check(type(obj) is dict and "rules" in obj)
        parse_rules(obj.pop("rules"),origin={})
        check(digest(obj)==digest(policy))
    parse_rules(active,origin=dict(ruleset_source_type="Repository",ruleset_source=REPO,ruleset_id=pin.rule_id))
    return digest(dict(schema="single_ref_guard_v1",repo=REPO,ref=REF,rule_node=pin.node_id,
                       policy=policy,types=RULES,first_and_only_history_entry=expected))


def verify(pin, reads, *, independent_sha256):
    check(type(independent_sha256) is str and re.fullmatch("[0-9a-f]{64}",independent_sha256))
    check(evidence_digest(pin,reads)==independent_sha256)
    return independent_sha256
