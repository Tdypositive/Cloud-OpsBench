"""Batch launcher hook for the existing native worker. Installing this module cannot send."""
from pathlib import Path
from branch_failure_stage import Stage,mark
import json
from branch_ledger import CleanArmStop, TARGET, validation_basis, REPO, RESERVE, CAP, binding, paths, need, oid, digest, canonical, transition, guarded_once


class Guard:
    def __init__(self, store, *, env, head, plan, approved_digest, checked_out_source, budget, receipt_dir, slot_for_index):
        mark(Stage.GUARD_SETUP)
        self.b=binding(env["GITHUB_REPOSITORY"],env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"])
        need(str(env["GITHUB_ACTOR_ID"])=="150166460" and str(env["GITHUB_RUN_ID"]).isdigit() and oid(head,40) and oid(plan,64),"unapproved run context")
        self.r=str(env["GITHUB_RUN_ID"]);self.p=plan;self.store=store;home=paths(self.b)
        act=store.read_config_at(self.b,head,home+"activation.json")
        need(act["mode"]=="active" and act["branch"]==self.b and act["limits"]=={"cumulative":CAP[self.b]},"inactive")
        self.opening=act["opening_sha256"];self.cut=store.read_config_at(self.b,head,home+"opening.json")
        qualification=act.get("validation_cap_qualification")
        election=act.get("validation_accounting_policy")
        if self.b==TARGET:validation_basis(self.cut,qualification,election)
        else:need(election is None,"foreign branch accounting election")
        self.a=store.read_config_at(self.b,head,home+"approvals/"+plan+".json")
        need(digest(self.a)==approved_digest and self.a["source_commit"]==checked_out_source and self.a["reserve"]==budget.REQUEST_RESERVATION==RESERVE,"execution/authority source mismatch")
        self.budget=budget;self.out=Path(receipt_dir);self.slot_for_index=slot_for_index
        need(self.out.is_dir(),"receipt journal directory required")
        self.head=transition(store,self.b,head,{"kind":"claim","plan":plan,"run":self.r,"approval":self.a,**({"cap_qualification":qualification,**({"accounting_election":election} if election is not None else {})} if self.b==TARGET else {})},self.cut,self.opening)
        self.i=0;self.poisoned=False;self.retired_slots=set()

    def retain(self,branch,h,event):
        # One attempt, exclusive creation. The caller archives this protected local metadata journal on failure.
        with (self.out/(event["plan"]+"-"+str(event["index"])+".json")).open("xb") as f:
            f.write(canonical({"branch":branch,"reservation_commit":h,"confirmed":event,"opening":self.opening})); f.flush()
            import os
            os.fsync(f.fileno())

    def __call__(self, actual, *, endpoint, timeout, payload):
        mark(Stage.REQUEST_ADMISSION)
        need(not self.poisoned and self.i<len(self.a["slots"]),"invalid or exhausted worker")
        self.poisoned=True
        need(endpoint==self.budget.ENDPOINT and payload.get("model")==self.budget.MODEL==self.a["model"] and timeout==self.a["timeout"] and not payload.get("stream") and type(payload.get("n",1)) is int and payload.get("n",1)==1,"unexpected provider route")
        client=getattr(getattr(actual,"__self__",None),"_client",None)
        need(client is not None and getattr(client,"max_retries",None)==0 and getattr(getattr(client,"_client",None),"follow_redirects",None) is False,"unverified one-send SDK transport")
        selected=self.slot_for_index(self.i)
        idx,slot=selected if isinstance(selected,tuple) else (self.i,selected)
        need(type(idx) is int and 0<=idx<len(self.a["slots"]) and slot==self.a["slots"][idx],"wrong frozen input or worker arm")
        need(slot not in self.retired_slots,"diagnosis already externally capped")
        key=digest(payload) if self.a["kind"]=="fixed" else digest([self.b,self.r,self.p,slot,idx,payload])
        if self.a["kind"]=="fixed":need(slot==key,"frozen payload mismatch")
        def check(resp):
            mark(Stage.PROVIDER_USAGE)
            usage=self.budget.billed_tokens(getattr(resp,"usage",None))
            mark(Stage.PROVIDER_RECEIPT_FIELDS)
            rid=getattr(resp,"id",None)
            need(getattr(resp,"model",None)==self.a["model"] and isinstance(rid,str) and rid and usage,"unverified provider receipt")
            return digest([self.a["model"],rid]),usage
        candidate,reply=guarded_once(self.store,branch=self.b,expected=self.head,plan=self.p,run=self.r,index=idx,slot=slot,request_id=key,cutover=self.cut,opening=self.opening,actual=lambda:actual(**payload),check=check,retain=self.retain,clean_stop=self.a.get("on_clean_arm_cap")=="seal-arm-continue-frozen-order")
        if isinstance(candidate,CleanArmStop):
            mark(Stage.WORKER_CENSOR)
            need((candidate.head,candidate.plan,candidate.index,candidate.slot)==(self.head,self.p,idx,slot),"invalid before-send identity")
            self.retired_slots.add(slot);self.poisoned=False
            return candidate
        self.head=candidate
        self.i+=1;self.poisoned=False
        return reply
