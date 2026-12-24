"""Fixed second read-only P1 audit, retaining the failed first audit unchanged."""
import os, re, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import entry as old
p=old.p; g=old.g
BASE='64f480e594472f205d7df3003e616e3916e07bb6'
BASE_TREE='caf53ec0ea68977e61838bd6f5da26a533642e55'
V1_INSTALL='6546826e6e59628ad7e5be0ed263db1daa1ac7e6'
V1_TREE='dee5f789dd177d1f004cfb7fd0885bf932943fab'
V1_MARKER='c896819dd5317bc385bef15646992a6d27fe71b3'
ORIG_WF=p.WORKFLOW
WF='.github/workflows/rca-p1-current-hold-receipt-audit-v2.yml'
CODE=p.AUDIT+'/entry_v2.py'
MARKER=p.AUDIT+'/request-v2.json'
MODE='read-only-current-p1-hold-receipt-v2'
def verify_event():
    e=os.environ; root=Path(e['GITHUB_WORKSPACE']).resolve(strict=True)
    g.need(HERE==root/p.AUDIT and e['GITHUB_REPOSITORY']==p.REPO and e['GITHUB_REF']=='refs/heads/'+p.BRANCH and e['GITHUB_EVENT_NAME']=='push' and e['GITHUB_RUN_ATTEMPT']=='1' and e['GITHUB_ACTOR_ID']==str(p.ACTOR) and re.fullmatch('[0-9]+',e['GITHUB_RUN_ID']))
    ev=old.json.loads(old.limited_read(Path(e['GITHUB_EVENT_PATH']),256<<10),object_pairs_hook=g.unique,parse_constant=g.invalid)
    head=e['GITHUB_SHA']; parent=ev.get('before'); g.need(g.hexn(head,40) and g.hexn(parent,40) and ev.get('after')==head and ev.get('ref')==e['GITHUB_REF'] and ev.get('forced') is False and ev.get('deleted') is False)
    def rev(spec): return old.git(root,'rev-parse',spec).decode().strip()
    def delta(a,b): return sorted(old.git(root,'diff','--no-renames','--name-only',a,b).decode().splitlines())
    g.need(rev('HEAD')==head and rev(head+'^@')==parent and rev(parent+'^@')==BASE and rev(BASE+'^@')==V1_INSTALL and rev(V1_INSTALL+'^@')==p.INSTALL_BASE and rev(p.INSTALL_BASE+'^@')==p.TERMINAL)
    g.need(rev(BASE+'^{tree}')==BASE_TREE and rev(V1_INSTALL+'^{tree}')==V1_TREE and rev(p.INSTALL_BASE+'^{tree}')==p.INSTALL_BASE_ROOT and rev(p.TERMINAL+'^{tree}')==p.TERMINAL_ROOT)
    g.need(delta(p.TERMINAL,p.INSTALL_BASE)==sorted(p.STAGE_PATHS) and delta(p.INSTALL_BASE,V1_INSTALL)==sorted(p.INSTALL_PATHS) and delta(V1_INSTALL,BASE)==[p.REQUEST] and delta(BASE,parent)==sorted([WF,CODE]) and delta(parent,head)==[MARKER])
    g.need(old.git_blob(root,BASE,p.REQUEST)==V1_MARKER and old.git_blob(root,head,p.REQUEST)==V1_MARKER)
    marker=old.parse(old.limited_read(root/MARKER,4096))
    expected={'schema':2,'owner':p.BRANCH,'mode':MODE,'install_base':BASE,'installation_tree':rev(parent+'^{tree}'),'artifact_id':p.ARTIFACT.artifact_id,'run_id':p.ARTIFACT.run_id}
    g.need(g.canonical(marker)==g.canonical(expected) and g.hexn(expected['installation_tree'],40))
    g.need(not old.git(root,'status','--porcelain','--untracked-files=no'))
    for file,digest in p.SOURCE_SHA.items():
        g.need(old.hash_file_bytes(old.limited_read(HERE/file,128<<10))==digest)
    for name,oid in {'journal.json':p.TERMINAL_JOURNAL,'activation.json':p.TERMINAL_ACTIVATION,'live-request.json':p.LIVE_MARKER,'preflight-request.json':p.FREE_MARKER,'plans/'+p.RECEIPT.plan+'.json':p.PLAN_BLOB,'approvals/'+p.RECEIPT.plan+'.json':p.APPROVAL_BLOB}.items():
        g.need(all(old.git_blob(root,z,p.HOME+'/'+name)==oid for z in (head,BASE,p.TERMINAL)))
    g.need(all(old.git_blob(root,z,'research/rca_evidence/accounting/typed_source_public.py')==p.REGISTRY_BLOB for z in (head,BASE,p.TERMINAL)))
    p.ARTIFACT.validate();p.RECEIPT.validate()
    return head,int(e['GITHUB_RUN_ID'])
p.WORKFLOW=WF
old.verify_event=verify_event
if __name__=='__main__':
    try: old.main()
    except BaseException: sys.exit(1)
