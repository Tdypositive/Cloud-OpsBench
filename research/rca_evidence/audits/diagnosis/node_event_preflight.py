"""Offline native-worker preflight on a fixed sample. Mock model, in-memory v2 journal only."""
from hashlib import sha256
import json
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from archive_review_pairs import collect, read, restore
from branch_execution import execute_guarded, native_spec
from branch_ledger import SELECT, REPO, RESERVE, batch_id, paths, digest, fold, approval
import native_main_experiment as n
import overnight_budget as budget
from cdea_event_delivery import MARKER


class Memory:
    def __init__(self, a):
        home=n.ROOT/paths(SELECT)
        self.doc=read(home/"journal.json")
        self.a=a
        self.head=a["source_commit"]
        self.home=home

    def read_config_at(self, b, h, path):
        assert b==SELECT and h==self.head and path.startswith(paths(b))
        if path==paths(b)+"approvals/"+self.a["plan"]+".json":
            return self.a
        return read(n.ROOT/path)

    def read_at(self,b,h,path):
        assert b==SELECT and h==self.head and path==paths(b)+"journal.json"
        return self.doc

    def commit(self,b,h,path,obj):
        self.read_at(b,h,path)
        self.doc=obj
        self.head=digest(obj)[:40]
        return self.head


class Fixture:
    """Only return saved completion text. No network or provider SDK."""
    def __init__(self, answers):
        self._client=self
        self.base_url=budget.ENDPOINT
        self.max_retries=0
        self.follow_redirects=False
        self.chat=NS(completions=self)
        self.answers=iter(answers)
        self.calls=0

    def create(self,**kwargs):
        from openai.types.chat import ChatCompletion
        self.calls+=1
        return ChatCompletion.model_validate(dict(id="offline-"+str(self.calls),model=budget.MODEL,
            object="chat.completion",created=1,choices=[dict(index=0,finish_reason="stop",
            message=dict(role="assistant",content=next(self.answers)))],
            usage=dict(prompt_tokens=10,completion_tokens=2,total_tokens=12,
                       completion_tokens_details=dict(reasoning_tokens=0))))


def main(root):
    from node_event_prefix import historical,trial
    hist=root/"history"
    # Sample distinct previously exposed cases using pre-read eligibility only.
    eligible={tuple(case) for case,rows in historical(hist)
              if case[0]=="scheduling" and trial(case,rows)["events"]}
    assert len(eligible)==10
    sample=sorted(eligible,key=lambda k:sha256(("node-event-native-v1:"+"/".join(k)).encode()).hexdigest())[:4]
    cases=["boutique/"+"/".join(case) for case in sample]
    saved={}
    for rec in collect(hist):
        trace=read(hist/rec["path"])
        saved.setdefault("boutique/"+"/".join(rec["case"]),[s["raw_model_output"] for s in trace["steps"][:rec["n"]]])
    study=n.make_plan(n.ROOT,cases,cohort_digest=digest(dict(schema=1,purpose="development_only_not_confirmatory_test",cases=cases)),
        model=budget.MODEL, temperature=0, qwen=False, settings=dict(models=40,tools=40,diagnostic_tokens=4096,review_tokens=16384),
        seed=20261222,provider_timeout_seconds=300,stateful_cdea=True,node_event_lines=True,
        selected_arms=["native_baseline","native_cdea"])
    _, seq, slots=native_spec(n,n.ROOT,study)
    auth=digest(["fixture-only",study["plan_id"]])
    pid=batch_id(SELECT,auth,study["plan_id"])
    plan=dict(plan_id=pid,kind="native",study=study)
    src=study["code_revision"]
    a=dict(owner=SELECT,repo=REPO,plan=pid,source_commit=src,auth_id=auth,calls=len(slots),
           batch_cap=5000000,reserve=RESERVE,slots=slots,kind="native",model=budget.MODEL,
           timeout=300,study_id=study["plan_id"],plan_document_sha256=digest(plan))
    store=Memory(a)
    sdk=Fixture([x for case,arm in seq for x in saved[case]])
    env=dict(GITHUB_REF="refs/heads/"+SELECT,GITHUB_REPOSITORY=REPO,GITHUB_RUN_ATTEMPT="1",
             GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="000001")
    output=root/"simulation"
    try:
        result=execute_guarded(store=store,env=env,at=src,approved_digest=approval(a,SELECT,pid),
                    code=n.ROOT,revision=src,plan=plan,output=output,budget=budget,sdk=sdk,native=n)
    except Exception:
        for p in sorted(output.glob("worker-*.txt")):
            for line in p.read_text().splitlines()[-12:]:
                if "Error" in line or 'File "' in line:
                    print(line[:220])
        raise
    delivered=0
    for case,arm in seq:
        folder=n.arm_path(output,case,arm)
        steps=read(folder/"trace.json")["steps"]
        changed=any(MARKER in s["prompt"] for s in steps)
        assert not changed or arm=="native_cdea"
        delivered+=changed
    state=fold(store.doc,read(store.home/"opening.json"),SELECT,store.doc["opening"])
    assert state["open_new"]==0 and result["requests"]==sdk.calls and delivered>0
    print("FROZEN mock",len(seq),sdk.calls,"deliveries",delivered,"live_calls",0)
    data=json.dumps(study,ensure_ascii=True,sort_keys=True,separators=(",",":"))
    for i in range(0,len(data),800):
        print("STUDY",data[i:i+800])


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        main(Path(tmp))
