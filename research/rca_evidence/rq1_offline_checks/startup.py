"""Offline A0 first-frame acceptance. No finance, case selection, scorer, or network service."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
from importlib.metadata import version
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

RELEASE = Path('research/rca_evidence/rq1_release')
MANIFEST = 'f77a8b8f8bfa8c4ca1e9e5cd1cbb39b2e75f274b7c8a8bb123969123aadc9559'
EXPECTED = ('sdk', 'tool', 'sdk', 'done')
MODEL = 'qwen3.8-flash'
ARGS = {'resource_type': 'deployments', 'name': 'larch', 'namespace': 'imaginary'}
ANSWER = {'key_evidence_summary': 'Invented exercise only.', 'top_3_predictions': [
    {'rank': i, 'fault_object': 'namespace/imaginary', 'root_cause': 'invented-'+str(i)} for i in (1, 2, 3)]}
def action(n, a):
    return 'Thought: Synthetic test.\nAction: '+n+'\nAction Input: '+json.dumps(a)
REPLIES = (action('DescribeResource', ARGS), action('Submit', ANSWER))
def need(ok):
    if not ok:
        raise ValueError('closed check')
def sha(b):
    return hashlib.sha256(b).hexdigest()

def offline_boundary():
    # Additional Python-level backstop; the SDK transport itself is an in-memory MockTransport.
    def audit(event, args):
        if event in ('socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg'):
            raise PermissionError('offline only')
    sys.addaudithook(audit)
def versions(src):
    pins=[line.split(' ',1)[0].split('==') for line in (src/RELEASE/'requirements.lock').read_text().splitlines()]
    need(sys.version_info[:2]==(3,11) and len(pins)==17 and all(version(k)==v for k,v in pins))
def sources(repository, target):
    """Open only exact paths of the known production closure. Never walk the input repository."""
    def read(rel):
        path=repository/rel
        need(not path.is_symlink() and path.resolve().is_relative_to(repository) and path.is_file())
        return path.read_bytes()
    raw=read(RELEASE/'MANIFEST.json');need(sha(raw)==MANIFEST)
    pins=json.loads(raw);need(len(pins)==62)
    for rel,(oid,n,h) in pins.items():
        b=read(rel);need(len(b)==n and sha(b)==h and hashlib.sha1(b'blob '+str(n).encode()+b'\0'+b).hexdigest()==oid)
        to=target/rel;to.parent.mkdir(parents=True,exist_ok=True);to.write_bytes(b)
    (target/RELEASE/'MANIFEST.json').write_bytes(raw)

def fixture(tmp):
    case=tmp/'fiction'/'boutique'/'imaginary-category'/'90001';(case/'raw_data').mkdir(parents=True)
    for k,v in {'metadata.json':{'namespace':'imaginary','query':'An invented alert for the offline acceptance.'},
                'tool_cache.json':{'DescribeResource:'+json.dumps(ARGS,separators=(',',':')):'Fictional receipt for larch.'},
                'raw_data/logs.json':[]}.items():
        (case/k).write_text(json.dumps(v),encoding='utf8')
    return case

def client(wires):
    import httpx
    import openai
    def fake(req):
        i=len(wires);need(i<2 and str(req.url)=='https://fixture.invalid/v1/chat/completions')
        wires.append(bytes(req.content))
        return httpx.Response(200,json={'id':'fixture-'+str(i),'object':'chat.completion','created':1,'model':MODEL,
            'choices':[{'index':0,'message':{'role':'assistant','content':REPLIES[i]},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}})
    return openai.OpenAI(api_key='not-a-credential',base_url='https://fixture.invalid/v1',max_retries=0,timeout=180,
        http_client=httpx.Client(transport=httpx.MockTransport(fake),trust_env=False,follow_redirects=False))

def official(n,tmp,case):
    gold=[]
    with client(gold) as sdk:
        runner=n.ModelRunner.__new__(n.ModelRunner)
        for k,v in dict(client=sdk,model_name=MODEL,provider='openai_compatible',api_base='https://fixture.invalid/v1',
            api_key=None,temperature=0.0,max_tokens=4096,timeout=180,enable_thinking=None).items():setattr(runner,k,v)
        skills=n.SymptomDagRegistry.load(n.PROJECT_ROOT/'harness/skills/boutique',expected_system='boutique')
        cfg={'model':{'model':MODEL},'diagnosis':{'system':'boutique','fault_category':case.parent.name,'case_name':case.name,
            'dataset_root':str(tmp/'fiction'),'save_root':str(tmp/'gold'),'max_iterations':200}}
        with contextlib.redirect_stdout(io.StringIO()):n.run_case(cfg,case,runner,skills)
    need(len(gold)==2 and b'Fictional receipt for larch.' in gold[1])
    return gold

def exercise(src,tmp,case,reference,report):
    from supervisor import Framed,Mirror
    from runtime_contract import CASE,CAPTURE,canonical,bind,science_lane,registry_digest,snapshot_rows,dig,sha,raw_bytes
    from episode import native_at
    from research.rca_evidence.kc_v4_dev.native import diagnostic_packet
    n=native_at(src)
    reg=n.build_tool_registry(n.create_k8s_tools(str(case),system=n.TOOL_SYSTEM['boutique'],fault_category=case.parent.name))
    lane=science_lane(dict(capture=CAPTURE,public_id=dig(['invented offline fixture']),registry=registry_digest(reg),
        namespace='imaginary',private_snapshot=snapshot_rows(case),limits={'tools':200,'models':200}))
    # Frozen constants identify the worker protocol. No real capture, grant or provider is accessed.
    need(lane['case']==CASE)
    gold=official(n,tmp,case);report['last']='OFFICIAL_GOLDEN'
    # As in production, the scientific consumer sees a neutral path, not the official locator.
    anon=tmp/'scoped-input';shutil.copytree(case,anon);case=anon
    work=tmp/'A0';work.mkdir(mode=0o700)
    proc=mirror=None;wires=[];sid=secrets.token_hex(16);physical=0
    def write(value):
        view=memoryview(canonical(value));need(len(view)<=1000000)
        while view:
            n=proc.stdin.write(view);need(n);view=view[n:]
    try:
        if not reference:
            proc=subprocess.Popen([sys.executable,'-I','-B',str(src/RELEASE/'worker.py'),str(src),str(case)],
              cwd=work,env={'PATH':'/usr/bin:/bin','HOME':str(work),'LANG':'C.UTF-8'},close_fds=True,bufsize=0,
              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            report['last']='SPAWNED';reader=Framed(proc.stdout)
            slot=bind(lane,'A0');write(dict(session=sid,study=lane,role='A0',slot=slot,capture=CAPTURE))
            report['last']='HELLO_SENT'
            need(canonical(reader.read())==canonical(dict(tag='ready',pid=proc.pid,session=sid,slot=slot,
                 capture=CAPTURE,kernel_denials={'open':True,'socket':True})))
            report['last']='WORKER_READY'
        mirror=Mirror(src,case,lane,'A0');mirror.thread.start()
        if not reference:report['last']='MIRROR_STARTED'
        with client(wires) as sdk:
            for seq,kind in enumerate(EXPECTED):
                ref=mirror.out.get(timeout=20);need(ref.get('kind')==kind)
                if proc:
                    msg=reader.read();need(canonical(msg)==canonical(dict(tag='event',session=sid,seq=seq,frame=ref)))
                if kind=='sdk':
                    need(ref['refs']==[] and ref['raw_order_sha']==sha(raw_bytes(ref['raw'])) and ref['registry']==lane['registry'])
                    if seq==0 and proc:report['last']='FIRST_FRAME_MATCH'
                    val=sdk.chat.completions.create(**diagnostic_packet(ref['raw'],'A0')).model_dump(mode='json')
                    need(wires[-1]==gold[len(wires)-1]);typ='SETTLED_REPLY'
                elif kind=='tool':
                    need(ref['tool']=='DescribeResource' and canonical(ref['args'])==canonical(ARGS))
                    val=mirror.real_tools.execute(ref['tool'],ref['args'])
                    need(val.get('success') is True and val.get('observation')=='Fictional receipt for larch.')
                    physical+=1;typ='TOOL_RETURN'
                else:
                    need(ref['reason']=='submit' and ref['valid'] is True and ref['sdk']==2)
                    val=None;typ='DONE'
                if proc:
                    write(dict(session=sid,seq=seq,type=typ,value=val,digest=dig(val)))
                    if kind=='sdk':
                        need(canonical(reader.read())==canonical(dict(tag='ack',session=sid,seq=seq,digest=dig(val))))
                        report['last']='FIRST_ACK' if seq==0 else 'SECOND_ACK'
                mirror.back.put(val)
        need(len(wires)==2 and physical==1)
        if proc:need(proc.wait(timeout=10)==0 and reader.ended())
        mirror.close();mirror=None
        report.update(last='REFERENCE_ONLY' if reference else 'WORKER_DONE',mock_http=2,physical_tools=1)
    finally:
        if proc is not None:
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=10);proc.stdin.close();proc.stdout.close();report['reaped']=True
        if mirror is not None:mirror.close()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[3])
    ap.add_argument('--reference-only',action='store_true',help='separate mirror/golden control, never a worker pass')
    args=ap.parse_args();offline_boundary()
    report={'mode':'reference' if args.reference_only else 'strict_worker','last':'INIT','reaped':False}
    try:
        with TemporaryDirectory(prefix='rq1-fiction-') as d:
            t=Path(d);src=t/'source';sources(args.repo.resolve(),src);report['last']='SOURCE_PINNED';versions(src);report['last']='DEPENDENCIES_MATCH'
            sys.path[:0]=[str(src/RELEASE),str(src)]
            exercise(src,t,fixture(t),args.reference_only,report)
        report['passed']=True
    except Exception:report['passed']=False
    print(json.dumps(report,sort_keys=True))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
