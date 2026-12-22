"""GitHub branch-CAS adapter; no retries, no redirects, no provider credential."""
import base64
import json
import re
import urllib.error
import urllib.request
from branch_ledger import REPO, canonical, need, oid, paths

GQL = """mutation($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){commit{oid parents(first:1){nodes{oid}}}}}"""


def rejection_kind(errors):
    """Fixed categories only. Never log API messages, variables, or headers."""
    allowed={"RATE_LIMITED","FORBIDDEN","UNPROCESSABLE","CONFLICT","UNAUTHORIZED",
             "NOT_FOUND","INTERNAL","SERVICE_UNAVAILABLE","BAD_USER_INPUT","STALE_DATA"}
    categories=set()
    for error in errors if isinstance(errors,list) else []:
        if not isinstance(error,dict):
            continue
        extra=error.get("extensions")
        code=extra.get("code") if isinstance(extra,dict) else None
        for value in (error.get("type"),code):
            if isinstance(value,str) and value in allowed:
                categories.add(value)
    return ",".join(sorted(categories)) or "UNCLASSIFIED"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):
        return None


class GitHubStore:
    def __init__(self, owner, token, transport=None):
        paths(owner);need(bool(token),"no ledger token")
        self.owner=owner;self._token=token;self._transport=transport or self._http

    def _http(self,verb,url,body):
        headers={"Authorization":"Bearer "+self._token,"Accept":"application/vnd.github+json","User-Agent":"rca-branch-accounting-v2","X-GitHub-Api-Version":"2022-11-28"}
        if body is not None:headers["Content-Type"]="application/json"
        req=urllib.request.Request("https://api.github.com"+url,data=None if body is None else canonical(body),headers=headers,method=verb)
        # No transparent replay of conditional writes.
        op=urllib.request.build_opener(NoRedirect)
        with op.open(req,timeout=30) as r:return json.load(r)

    def _target(self,branch,head,path):
        need(branch==self.owner and oid(head,40) and path==paths(branch)+"journal.json","wrong CAS target")

    def read_at(self,branch,head,path):
        self._target(branch,head,path)
        d=self._transport("GET","/repos/"+REPO+"/contents/"+path+"?ref="+head,None)
        need(d.get("type")=="file" and d.get("path")==path and d.get("encoding")=="base64","missing pinned ledger")
        return json.loads(base64.b64decode(d["content"]))

    def read_config_at(self,branch,head,path):
        need(branch==self.owner and oid(head,40) and re.fullmatch(re.escape(paths(branch))+r"(opening\.json|activation\.json|approvals/[a-f0-9]{64}\.json)",path),"wrong config path")
        d=self._transport("GET","/repos/"+REPO+"/contents/"+path+"?ref="+head,None)
        need(d.get("type")=="file" and d.get("path")==path and d.get("encoding")=="base64","missing pinned config")
        return json.loads(base64.b64decode(d["content"]))

    def current_head(self,branch):
        need(branch==self.owner,"foreign head read")
        d=self._transport("GET","/repos/"+REPO+"/git/ref/heads/"+branch,None)
        need(d.get("ref")=="refs/heads/"+branch and d["object"]["type"]=="commit" and oid(d["object"]["sha"],40),"unknown branch tail")
        return d["object"]["sha"]

    def commit(self,branch,head,path,doc):
        self._target(branch,head,path)
        d=self._transport("POST","/graphql",{"query":GQL,"variables":{"input":{"branch":{"repositoryNameWithOwner":REPO,"branchName":branch},"expectedHeadOid":head,"message":{"headline":"Record branch-scoped experiment accounting"},"fileChanges":{"additions":[{"path":path,"contents":base64.b64encode(canonical(doc)).decode()}]}}}})
        if d.get("errors"):
            # The phase matters: a rejected reservation occurs before dispatch.
            events=doc.get("events") if isinstance(doc,dict) else None
            last=events[-1] if isinstance(events,list) and events else {}
            phase=last.get("kind") if isinstance(last,dict) else None
            if phase not in ("claim","reserve","settle"):
                phase="unknown"
            need(False,"ref rejected; do not resend or retry [%s/%s]" %
                 (phase,rejection_kind(d["errors"])))
        x=d["data"]["createCommitOnBranch"]["commit"]
        need(oid(x["oid"],40) and x["parents"]["nodes"]==[{"oid":head}],"unconfirmed commit parent")
        return x["oid"]
