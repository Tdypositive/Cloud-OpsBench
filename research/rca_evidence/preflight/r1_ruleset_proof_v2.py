"""Exact 29790445 rule proof parser, no authorization and no network.

The Pin must originate independently of the runner. The public detail
confirms only the current protected rule. Because common credentials cannot
read version history, do not fill in the pin using guesses or approval text.
This parser does not issue/verify a production attestation or one-run grant.
"""
from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import quote

from r1_ruleset_proof import API, BRANCH, REF, REPO, RULES, Read, check, digest, parse_rules

RULE_ID = 29790445
NODE = "RRS_lACqUmVwb3NpdG9yec5YCD8izgHGkO0"
NAME = "RCA experiment ledger linear history"
CREATED = "2026-12-17T18:31:24.014+09:00"
UPDATED = "2026-12-17T18:31:24.044+09:00"


def instant(s):
    check(type(s) is str and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",s))
    return datetime.fromisoformat(s.replace("Z","+00:00"))


@dataclass(frozen=True)
class Pin:
    version_id: int
    actor_id: int
    actor_type: str
    creation_event: str

    def urls(self):
        check(all(type(i) is int and i>0 for i in (self.version_id,self.actor_id)))
        check(type(self.actor_type) is str and self.actor_type in ("User","Bot"))
        instant(self.creation_event)  # separately verified against the live launch time by the authority
        base=API+"/rulesets/"+str(RULE_ID)
        version=base+"/history/"+str(self.version_id)
        history=base+"/history?per_page=100&page=1"
        active=API+"/rules/branches/"+quote(BRANCH,safe="")+"?per_page=100&page=1"
        return history,base,version,active,history


def core(obj,*,historical):
    check(type(obj) is dict and type(obj.get("rules")) is list)
    obj=dict(obj)
    if not historical:
        check({"node_id","created_at","updated_at"}<=obj.keys())
    for key, expected in (("node_id",NODE),("created_at",CREATED),("updated_at",UPDATED),
                          ("current_user_can_bypass","never")):
        if key in obj:
            if key.endswith("_at"):
                check(instant(obj.pop(key))==instant(expected))
            else:
                check(obj.pop(key)==expected)
    if "_links" in obj:
        links=obj.pop("_links")
        check(type(links) is dict and set(links)<={"self","html"})
    parse_rules(obj.pop("rules"),origin={})
    wanted=dict(id=RULE_ID,name=NAME,target="branch",source_type="Repository",
                source=REPO,enforcement="active",bypass_actors=[],
                conditions={"ref_name":{"include":[REF],"exclude":[]}})
    check(digest(wanted)==digest(obj))
    return wanted


def proof(pin, reads):
    check(type(pin) is Pin and type(reads) is tuple and len(reads)==5 and all(type(x) is Read for x in reads))
    a, details, ver, active, b=[row.at(url) for row,url in zip(reads,pin.urls())]
    def history_row(x):
        check(type(x) is dict and set(x)=={"version_id","actor","updated_at"}
              and instant(x["updated_at"])==instant(pin.creation_event))
        return dict(x,updated_at=pin.creation_event)
    expected=dict(version_id=pin.version_id,actor=dict(id=pin.actor_id,type=pin.actor_type),
                  updated_at=pin.creation_event)
    for hist in (a,b):
        check(type(hist) is list and len(hist)==1 and digest(history_row(hist[0]))==digest(expected))
    check(type(ver) is dict and "state" in ver)
    check(digest(history_row({k:v for k,v in ver.items() if k!="state"}))==digest(expected))
    check(core(details,historical=False)==core(ver["state"],historical=True))
    parse_rules(active,origin=dict(ruleset_source_type="Repository",ruleset_source=REPO,ruleset_id=RULE_ID))
    return digest(dict(schema="r1_rule_29790445_v2",ref=REF,node=NODE,activated=CREATED,
                       last_updated=UPDATED,history=expected,rules=RULES,policy=core(details,historical=False)))


def verify(pin, reads, *, independent_sha256):
    check(type(independent_sha256) is str and re.fullmatch("[0-9a-f]{64}",independent_sha256))
    check(proof(pin,reads)==independent_sha256)
    return independent_sha256
