"""Only the authenticated, pre-existing single accounting workflow can reach this program.
Data capabilities never enter a worker. No debug/trace output or retries."""
import contextlib,json,os,sys,tempfile,resource
from pathlib import Path
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT));SRC=ROOT.parents[2]
sys.path[:0]=[str(SRC),str(SRC/'research/rca_evidence/accounting'),str(SRC/'research/rca_evidence/runtime')]
from rq1_profile import *
from git_api import API,strict
from finance import finance,primary_run
from runtime_contract import private_bundle,verify_source,check_loaded
def execute(mode,source,env,event,api,closure,out,*,live_secrets=None):
    require(mode in ('gate','live') and env['GITHUB_SHA']==event['after'] and env['GITHUB_EVENT_NAME']=='push');primary_run(api,env)
    root=api.meta('commits',event['after'])['tree']['sha'];base=api.meta('commits',event['before'])['tree']['sha']
    paths=[p for p in ['preflight-request.json','live-request.json'] if api.entry(root,HOME+p,optional=True)!=api.entry(base,HOME+p,optional=True)]
    require(len(paths)==1);marked='offline' if paths==['preflight-request.json'] else 'live';require(mode=='gate' or marked=='live')
    q=finance(api,event,env,marked,closure,source)
    if mode=='gate':
        require(live_secrets is None)
        # status comes ONLY from the authentic original gate + the stricter total-headroom/owner/profile checks above.
        return {k:q[k] for k in ('status','occupied','remaining','retained')}|{'source_commit':q['study']['source'],'provider_calls':0,'writes':0}
    require(q['status']=='approved-live' and q['free_run'] and live_secrets)
    # Directories are fresh; never inspect, reuse, or decrypt old outputs.
    require(out.is_dir() and not any(out.iterdir()));secret,key,ledger_token=live_secrets
    require(secret and key and ledger_token and not (set(env)&{'V2_MODEL_KEY','V2_LEDGER_TOKEN','V2_ARCHIVE_PASSWORD'}))
    from importlib.metadata import version
    require(sys.version_info[:2]==(3,11));deps=(ROOT/'requirements.lock').read_text().splitlines()
    require(len(deps)==17 and all(version(line.split('==')[0])==line.split('==',1)[1].split(' ',1)[0] for line in deps))
    from github_branch_store import GitHubStore
    import overnight_budget as budget
    from supervisor import ProductionSupervisor,seal_payload
    import openai,httpx
    check_loaded(source)
    require(budget.MODEL==MODEL and budget.ENDPOINT==ENDPOINT and budget.REQUEST_RESERVATION==RESERVE)
    with tempfile.TemporaryDirectory(prefix='rq1-') as tmp:
        ghome=Path(tmp)/'gnupg';ghome.mkdir(mode=0o700);probe=Path(tmp)/'storage-probe';probe.write_bytes(b'static authenticated new-run output check')
        seal_payload(ghome,probe,Path(tmp)/'storage-probe.gpg',secret) # before any case materialization, claim or provider
        import subprocess
        probehome=Path(tmp)/'isolation-only';probehome.mkdir(mode=0o700)
        subprocess.run([sys.executable,'-I','-B',str(ROOT/'probe_worker.py'),str(source),str(probehome)],env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':str(probehome)},stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,check=True,timeout=15)
        case,priv,route,manifest=private_bundle(api,source,Path(tmp)/'scoped-input',q['study'])
        store=GitHubStore(OWNER,ledger_token);live={}
        def on_request(req):
            require(set(live)=={'supervisor'});live['supervisor'].http_attempt(req)
        with openai.OpenAI(api_key=key,base_url=ENDPOINT,max_retries=0,timeout=180,http_client=httpx.Client(follow_redirects=False,trust_env=False,timeout=180,event_hooks={'request':[on_request]})) as sdk:
            service=ProductionSupervisor(source,case,out,priv,route,manifest,api,env,event,closure,store,sdk,budget);live['supervisor']=service;service.run();live.clear()
        return service.seal_and_score(secret,api,ghome)
@contextlib.contextmanager
def private_stdio():
    saved=(os.dup(1),os.dup(2))
    try:
        sys.stdout.flush();sys.stderr.flush()
        with open(os.devnull,'wb') as sink:os.dup2(sink.fileno(),1);os.dup2(sink.fileno(),2)
        yield
    finally:
        sys.stdout.flush();sys.stderr.flush();os.dup2(saved[0],1);os.dup2(saved[1],2);os.close(saved[0]);os.close(saved[1])
def main():
    require(len(sys.argv)==2 and sys.argv[1] in ('gate','live'));mode=sys.argv[1];os.umask(0o077);resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    token=os.environ.pop('RQ1_READ_TOKEN');require(bool(token));secrets=None
    if mode=='live':secrets=tuple(os.environ.pop(k) for k in ('V2_ARCHIVE_PASSWORD','V2_MODEL_KEY','V2_LEDGER_TOKEN'))
    for k in list(os.environ):
        if k.lower().endswith('_proxy'):os.environ.pop(k)
    allowed=('GITHUB_SHA','GITHUB_EVENT_NAME','GITHUB_REPOSITORY','GITHUB_REF','GITHUB_RUN_ATTEMPT','GITHUB_ACTOR_ID','GITHUB_RUN_ID')
    e={k:os.environ[k] for k in allowed};ev=strict(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
    closure=os.environ['RQ1_CLOSURE'];require(verify_source(SRC,closure));a=API(token);out=Path(os.environ['RUNNER_TEMP'])/'v2-run'
    if mode=='live':out.mkdir(mode=0o700,exist_ok=False)
    with private_stdio():result=execute(mode,SRC,e,ev,a,closure,out,live_secrets=secrets)
    if mode=='gate':
        require(result['status'] in ('approved-live','offline-preflight') and hexid(result['source_commit'],40))
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('status='+result['status']+'\nsource_commit='+result['source_commit']+'\n')
    print(json.dumps(result,sort_keys=True),flush=True)
    if mode=='live' and not result['common_scored_triple']:raise SystemExit('incomplete registered block')
if __name__=='__main__':
    try:main()
    except BaseException:raise SystemExit('RQ1 stopped; no automatic retry.')
