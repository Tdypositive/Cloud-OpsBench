"""Protected ref CAS for first R1 only; no provider or secret source."""
from base64 import b64decode, b64encode
from hashlib import sha1,sha256
from urllib.parse import quote
from dataclasses import dataclass
import json
import re

import r1_terminal_history as h
from route_cdea_live_guard import BRANCH, REPO, Denied
from night_journal import PATH, audit

REPOSITORY = "Tdypositive/Cloud-OpsBench"
TARGET = "research/rca-evidence-validation-2026-12-14"
JOURNAL = ".github/rca-pilot-ledger/continuous-20261214-1953.json"
from r1_b2_authority import Authority, BASE, PATHS, POLICY


def oid(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{40}", s) and s != "0"*40


@dataclass(frozen=True)
class Snapshot:
    head: str
    parents: tuple
    paths: tuple
    file_oid: str
    data: bytes


@dataclass(frozen=True)
class Receipt:
    head: str
    parents: tuple
    paths: tuple
    file_oid: str


def canonical(doc):
    return json.dumps(doc, sort_keys=True, allow_nan=False).encode()


class LinearStore:
    """Injected trusted API: verified_snapshot(), append_if_head(), no retries.

    append_if_head must atomically check the exact ref commit (expectedHeadOid),
    never just the file SHA. It may only replace this existing file. Every
    changed path and the commit's sole parent must be authenticated on reread.
    A true rewind to the *same* OID cannot be excluded by comparing OIDs;
    verified_snapshot fails if the reviewed policy changed or is unknown.
    """
    url = "https://api.github.com/repos/"+REPOSITORY+"/contents/"+JOURNAL

    def __init__(self, api, auth):
        h.require(type(auth) is Authority and auth.anchor["algorithm_revision"] == h.SOURCE and
                  auth.anchor["plan_id"] == h.FIRST and auth.anchor["cap"] == h.LIMIT and
                  oid(auth.head) and auth.head not in (BASE,h.SOURCE) and auth.anchor["attempt"] == 1)
        self.api, self.auth = api, auth
        self.tip = Receipt(auth.head, (BASE,), PATHS, h.BLOB)
        self.seen = {h.SOURCE,BASE,auth.head}
        self.poison = False

    def _inspect(self, tip):
        proof, got = self.api.verified_snapshot(REPOSITORY, TARGET, JOURNAL)
        h.require(proof == POLICY)
        h.require(type(got) is Snapshot and type(got.data) is bytes
                  and Receipt(got.head, got.parents, got.paths, got.file_oid) == tip)
        doc = json.loads(got.data)
        h.require(got.data == canonical(doc))
        h.confirm(got.file_oid, doc)
        prior, batch = audit(doc, h.PREFIX, plan=h.FIRST)
        h.require((batch is None) == (tip.head == self.auth.head))
        if batch is not None:
            h.require(batch["identity"]["run"] == self.auth.anchor["run_id"])
        return got.file_oid, doc, batch

    def read(self):
        h.require(not self.poison)
        self.poison = True
        try:
            version, doc, _ = self._inspect(self.tip)
        except Exception:
            raise Denied("Untrusted first R1 release or journal head") from None
        self.poison = False
        return version, doc

    def save(self, expected, value):
        h.require(not self.poison)
        self.poison = True
        try:
            version, _, old = self._inspect(self.tip)
            h.require(version == expected)
            raw = canonical(value)
            frozen = json.loads(raw)
            _, new = audit(frozen, h.PREFIX, plan=h.FIRST)
            h.require(new is not None and new["identity"]["run"] == self.auth.anchor["run_id"])
            h.transition(old, new)
            wanted = h.blob(frozen)
            h.require(wanted != expected)
            answer = self.api.append_if_head(repo=REPOSITORY, branch=TARGET,
                      expectedHeadOid=self.tip.head, path=JOURNAL, data=raw)
            h.require(type(answer) is Receipt and oid(answer.head) and answer.head not in self.seen)
            target = Receipt(answer.head, (self.tip.head,), (JOURNAL,), wanted)
            h.require(answer == target)
            _, actual, _ = self._inspect(target)
            h.require(canonical(actual) == raw)
            self.tip = target
            self.seen.add(target.head)
        except Exception:
            raise Denied("First R1 commit rejected or uncertain; never retry") from None
        self.poison = False


HOST = "https://api.github.com"
REPO_API = HOST+"/repos/"+REPOSITORY
BRANCH_REF = "refs/heads/"+TARGET
REF_API = REPO_API+"/git/ref/"+quote("heads/"+TARGET,safe="/")
FILE_API = REPO_API+"/contents/"+JOURNAL
MUTATION = """mutation FirstR1($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input:$input) {
    clientMutationId
    commit { oid parents(first: 2) { totalCount nodes { oid } } }
    ref { name prefix target { oid } }
  }
}"""
REST = {"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28",
        "Cache-Control":"no-cache"}
MAX_BODY = 4_000_000


def unique(pairs):
    out={}
    for k,v in pairs:
        h.require(k not in out)
        out[k]=v
    return out


def decode(raw):
    h.require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,
                      parse_constant=lambda _:h.require(False))


def file_oid(data):
    return sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()


class Port:
    """Injected restricted GitHub client + independent authority.

    Authentication is bound to the official GitHub APIs and immutable push.
    Policy reflects a trusted administrator and concurrent/accidental updates.
    No provider or administrative credential is handled by this port.
    """
    def __init__(self, client, auth):
        h.require(type(auth) is Authority and auth.client is client)
        self.client, self.auth = client, auth
        self._cache = None
        self._policy = None
        self._disable = False

    def _json(self, method, url, **kwargs):
        h.require(not self._disable)
        response=getattr(self.client,method)(url,headers=REST,**kwargs)
        # No redirects, retry, paging, partial, or cached stale results.
        # The authenticated caller must enforce response byte/time caps on IO.
        h.require(type(response.status_code) is int and response.status_code==200
                  and str(response.url)==url
                  and not response.history and not any(str(k).lower()=="link" for k in response.headers))
        return decode(response.content)

    def _auth(self):
        return self.auth.verify_rule()

    def _head(self):
        ref=self._json('get',REF_API)
        h.require(ref.get("ref")==BRANCH_REF and ref["object"].get("type")=="commit")
        head=ref["object"].get("sha")
        h.require(oid(head))
        return head

    def _pinned_state(self, head):
        cached=self._cache
        if cached and head==cached.head:
            # Git object contents are immutable; ref was read freshly.
            return cached
        commit=self._json("get",REPO_API+"/commits/"+head)
        h.require(commit.get("sha")==head and type(commit.get("parents")) is list
                  and len(commit["parents"])==1)
        parent=commit["parents"][0].get("sha")
        h.require(oid(parent) and parent!=head)
        files=commit.get("files")
        h.require(type(files) is list and 0<len(files)<=max(1,len(PATHS)))
        for f in files:
            h.require(f.get("status") in ("added","modified") and "previous_filename" not in f
                      and type(f.get("filename")) is str)
        paths=tuple(sorted(f["filename"] for f in files))
        if head==self.auth.head:
            h.require(parent==BASE and paths==PATHS)
        else:
            h.require(paths==(JOURNAL,) and files[0]["status"]=="modified")
        contents=self._json("get",FILE_API+"?ref="+head)
        h.require(contents.get("path")==JOURNAL and contents.get("type")=="file"
                  and contents.get("encoding")=="base64")
        content=contents.get("content")
        h.require(type(content) is str)
        data=b64decode(content.replace("\n",""),validate=True)
        version=file_oid(data)
        h.require(contents.get("sha")==version and type(contents.get("size")) is int
                  and contents["size"]==len(data))
        if head==self.auth.head:
            h.require(version==h.BLOB)
        else:
            h.require(files[0].get("sha")==version)
        new=Snapshot(head,(parent,),paths,version,data)
        self._cache=new
        return new

    def verified_snapshot(self, repo, branch, path):
        h.require(not self._disable and (repo,branch,path)==(REPOSITORY,TARGET,JOURNAL))
        try:
            head=self._head()
            # Identity of every ref is always freshly read. The immutable
            # preceding proof may be reused by journal reads, never provider
            # dispatch or compare-and-swap: both recheck the live rule.
            if self._policy is None:
                self._policy=self._auth()
            evidence=self._policy
            value=self._pinned_state(head)
        except Exception:
            self._disable=True
            raise Denied("Could not verify protected first R1 journal snapshot") from None
        return evidence,value

    def append_if_head(self, *, repo, branch, expectedHeadOid, path, data):
        h.require(not self._disable and (repo,branch,path)==(REPOSITORY,TARGET,JOURNAL))
        try:
            cached=self._cache
            h.require(oid(expectedHeadOid) and cached and cached.head==expectedHeadOid)
            doc=decode(data)
            version=file_oid(data)
            h.require(version!=cached.file_oid and data==json.dumps(doc,sort_keys=True,allow_nan=False).encode())
            _, old=audit(decode(cached.data),h.PREFIX,plan=h.FIRST)
            _, new=audit(doc,h.PREFIX,plan=h.FIRST)
            h.require(new is not None and new["identity"]["run"]==self.auth.anchor["run_id"] and
                      (old is None or old["identity"]["run"]==self.auth.anchor["run_id"]))
            h.transition(old,new)
            self._policy=self._auth()
            marker=sha256((self.auth.head+expectedHeadOid+version).encode()).hexdigest()
            fields=dict(branch={"repositoryNameWithOwner":REPOSITORY,"branchName":TARGET},
                        expectedHeadOid=expectedHeadOid,clientMutationId=marker,
                        message={"headline":"Append audited first R1 request journal"},
                        fileChanges={"additions":[{"path":JOURNAL,"contents":b64encode(data).decode("ascii")}]})
            result=self._json('post',HOST+"/graphql",json={"query":MUTATION,"variables":{"input":fields}})
            h.require(set(result)<= {"data","extensions"} and result.get("data"))
            ack=result["data"]["createCommitOnBranch"]
            ref=ack["ref"]
            commit=ack["commit"]
            head=commit.get("oid")
            h.require(ack.get("clientMutationId")==marker and oid(head) and head!=expectedHeadOid
                      and ref.get("name")==TARGET and ref.get("prefix")=="refs/heads/"
                      and ref.get("target")=={"oid":head}
                      and h.digest(commit["parents"])==h.digest(dict(totalCount=1,nodes=[dict(oid=expectedHeadOid)])))
            return Receipt(head,(expectedHeadOid,),(JOURNAL,),version)
        except Exception:
            self._disable=True
            raise Denied("R1 journal append failed or acknowledgement uncertain; do not retry") from None
