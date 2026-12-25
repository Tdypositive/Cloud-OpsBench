"""Local Git release simulator; the real prior v2 preflight is mandatory. No network or live route."""
import contextlib,os,subprocess,tempfile
from pathlib import Path
from weakref import WeakKeyDictionary
_FREE=WeakKeyDictionary()  # synthetic, process-private governance receipt, NOT a live owner grant
from contract import *

def git(repo,*argv):
    env={"PATH":"/usr/bin:/bin","HOME":str(repo.parent),"LANG":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_NO_REPLACE_OBJECTS":"1","GIT_TERMINAL_PROMPT":"0"}
    return subprocess.check_output(["git","-c","core.hooksPath=/dev/null","-C",str(repo),*argv],env=env,stderr=subprocess.DEVNULL)
def blob(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def pinned(repo,rev,path):return unpack(git(repo,"show",rev+":"+path))
def checked_source(repo,rev,source):
    pins=unpack((ROOT/"source-closure.json").read_bytes())
    # Source-only immutable checkpoint. Never checkout the complete tree or follow remote paths.
    expected={"source/"+k:v[0] for k,v in pins.items()}
    expected.update({"adapter/"+k:blob((ROOT/k).read_bytes()) for k in
                    ("contract.py","episode.py","worker.py","supervisor.py","ingress.py","contrasts.py","score_after.py","source-closure.json")})
    rows={}
    for line in git(repo,"ls-tree","-r",rev,"--","source","adapter").decode().splitlines():
        meta,k=line.split("\t");mode,t,h=meta.split();need(mode=="100644" and t=="blob","unsupported source entry");rows[k]=h
    need(rows==expected and checked_closure(source)==dig(pins),"source commit/active source differ")
def event_for(before,head,branch):
    return {"ref":"refs/heads/"+branch,"before":before,"after":head,"forced":False,"deleted":False}
def qualify(repo,event,env,store,source,case):
    from branch_ledger import TARGET,REPO,RESERVE,paths,fold,validation_basis
    from test_branch_ledger import Mem
    need(type(store) is Mem,"synthetic store only")
    repo=Path(repo).resolve();head=event["after"];base=event["before"]
    need(repo.name=="local-fixture-git" and repo.parent.name.startswith("rq1-canary-") and repo.parent.parent.resolve()==Path(tempfile.gettempdir()).resolve() and not git(repo,"remote") and git(repo,"rev-parse","--show-toplevel").decode().strip()==str(repo),"local synthetic fixture Git only")
    need(env["GITHUB_REPOSITORY"]==REPO and env["GITHUB_REF"]=="refs/heads/"+TARGET and env["GITHUB_RUN_ATTEMPT"]=="1" and env["GITHUB_ACTOR_ID"]=="150166460" and env["GITHUB_RUN_ID"]=="770202" and canonical(event)==canonical(event_for(base,head,TARGET)),"wrong event/owner")
    need(re.fullmatch("[0-9a-f]{40}",head) and re.fullmatch("[0-9a-f]{40}",base) and git(repo,"rev-parse","refs/heads/"+TARGET).decode().strip()==head and git(repo,"rev-parse",head+"^@").decode().splitlines()==[base],"changed/non-single-parent head")
    home=paths(TARGET);change=git(repo,"diff","--no-renames","--name-only",base,head).decode().splitlines()
    need(len(change)==1 and change[0] in (home+"preflight-request.json",home+"live-request.json"),"sole native marker required")
    req=pinned(repo,head,change[0]);pid=req["plan"]
    need(type(pid)is str and re.fullmatch("[0-9a-f]{64}",pid) and req.get("parent")==base and req.get("owner")==TARGET,"unqualified marker")
    # Fail closed on missing / unknown / legacy profile before intake or ledger fold.
    outer=pinned(repo,base,home+"plans/"+pid+".json");grant=pinned(repo,base,home+"approvals/"+pid+".json")
    need(outer.get("domain")==PROFILE and grant.get("kind")=="native" and dig(outer)==grant["plan_document_sha256"] and dig(grant)==req["approval_sha256"],"not an exact registered source-only profile")
    act=pinned(repo,base,home+"activation.json");rec=act["authorized_plans"][pid];study=outer["study"];sid=dig(study)
    need(rec["authority"]=="specific-owner-grant" and rec["reviewed_authority_ref"]==dig(["explicitly-synthetic-only",pid,sid]) and rec["approval_sha256"]==dig(grant) and rec["profile"]==PROFILE and rec["plan_document_sha256"]==dig(outer),"unknown canary enrolment")
    need(outer["plan_id"]==pid and grant["plan"]==pid and grant["study_id"]==sid and study["domain"]==PROFILE and rec["source_commit"]==grant["source_commit"]==study["source"],"authority/source mismatch")
    checked_source(repo,study["source"],source)
    original=Path.cwd();oldenv=os.environ.copy()
    try:
        os.environ.clear();os.environ.update(PATH="/usr/bin:/bin",HOME=str(repo.parent),LANG="C",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_NO_REPLACE_OBJECTS="1",GIT_TERMINAL_PROMPT="0")
        os.chdir(repo)
        from branch_preflight import preflight
        need(Path(preflight.__code__.co_filename).resolve()==source/"research/rca_evidence/accounting/branch_preflight.py","unverified original preflight source")
        check_loaded(source)
        native=preflight(REPO,env["GITHUB_REF"],env["GITHUB_RUN_ATTEMPT"],env["GITHUB_ACTOR_ID"],head,event)
    finally:
        os.chdir(original);os.environ.clear();os.environ.update(oldenv)
    need(native["plan"]==pid and native["approval"]==dig(grant) and native["provider_calls"]==0 and native["writes"]==0,"native preflight did not qualify")
    need(store.current_head(TARGET)==head,"execution anchor drift")
    # Trusted financial kernel only. This fixture has no connection to the real branch store.
    journal=pinned(repo,base,home+"journal.json");cut=pinned(repo,base,home+"opening.json")
    for p,doc in [(home+"activation.json",act),(home+"opening.json",cut),(home+"approvals/"+pid+".json",grant)]:
        need(canonical(store.read_config_at(TARGET,head,p))==canonical(doc),"store/Git scope disagreement")
    need(canonical(store.read_at(TARGET,head,home+"journal.json"))==canonical(journal),"changed anchored journal")
    _,prior=validation_basis(cut,act.get("validation_cap_qualification"),act.get("validation_accounting_policy"))
    bal=fold(journal,cut,TARGET,act["opening_sha256"]);occ=prior+bal["new_debit"]
    need(outer["accounting"]=={"journal_git":git(repo,"rev-parse",base+":"+home+"journal.json").decode().strip(),"open_new":bal["open_new"],"retain_existing":True},"retention not approved at exact anchor")
    n=study["limits"]["models"];slots=[bind(study,r) for r in study["order"] for _ in range(n)]
    need(grant["batch_cap"]==12000000 and grant["arm_token_cap"]==4000000 and grant["reserve"]==RESERVE and 30000000-occ>=grant["batch_cap"] and grant["calls"]==len(slots) and grant["slots"]==slots,"whole triple headroom or arm scope")
    if native["status"]=="approved-live":
        need(_FREE.get(store)==(base,pid,dig(outer),dig(grant),outer["accounting"]["journal_git"]),"no fresh successful prior free verdict for this exact scope")
    verify_plan(study,source,case)  # fictional input only and only after all native financial/retention gates
    return dict(status=native["status"],outer=outer,grant=grant,occupancy=occ,open_new=bal["open_new"],source=study["source"],anchor=head)
def enter(repo,event,env,store,source,case,output,*,budget=None,sdk=None):
    q=qualify(repo,event,env,store,source,case)
    if q["status"]=="offline-preflight":
        need(budget is None and sdk is None,"preflight accepts no sender")
        _FREE[store]=(event["after"],q["outer"]["plan_id"],dig(q["outer"]),dig(q["grant"]),q["outer"]["accounting"]["journal_git"])
        return {"status":"offline-preflight","occupancy":q["occupancy"],"open_new":q["open_new"],"remaining":30000000-q["occupancy"],"provider_calls":0,"writes":0}
    need(q["status"]=="approved-live" and sdk is not None,"no qualified simulation")
    from supervisor import Supervisor
    return Supervisor(source,case,output,q["outer"]["study"],q["outer"],q["grant"],store,env,budget,sdk,anchor=q["anchor"],entry=(repo,event))

def consume_free(store,before):
    receipt=_FREE.pop(store,None)
    need(receipt and receipt[0]==before,"used or stale synthetic preflight verdict")
