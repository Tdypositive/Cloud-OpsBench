"""Design-only pure audit predicates. No CLI, network, GPG, file paths or actual archive reader.
Input is a separately authorized, in-memory synthetic stream during tests. A future isolated child may receive a verified GPG pipe only.
"""
from dataclasses import dataclass
import gzip, hashlib, io, json, re, stat, zipfile
MAX_ZIP=4<<20; MAX_GZIP=4<<20; MAX_TAR=64<<20; MAX_ENTRIES=1024; MAX_RECEIPT=4096
CAP=1_385_024

def need(v):
    if not v:raise ValueError('audit unavailable')
def hexn(v,n):return type(v)is str and re.fullmatch('[0-9a-f]{'+str(n)+'}',v) is not None
def canonical(obj):return (json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def unique(pairs):
    d={}
    for k,v in pairs:need(k not in d);d[k]=v
    return d
def invalid(*a):raise ValueError('audit unavailable')

@dataclass(frozen=True)
class ReceiptBinding:
    branch:str; plan:str; run:str; index:int; opening:str; reservation_commit:str; request:str; preceding_new_receipts:tuple
    def validate(self):
        need(self.branch=='research/rca-evidence-validation-2026-12-14' and hexn(self.plan,64) and type(self.run)is str and re.fullmatch('[0-9]+',self.run) is not None and self.index==3 and type(self.index)is int and hexn(self.opening,64) and hexn(self.reservation_commit,40) and hexn(self.request,64))
        need(type(self.preceding_new_receipts)is tuple and len(self.preceding_new_receipts)==3 and len(set(self.preceding_new_receipts))==3 and all(hexn(x,64) for x in self.preceding_new_receipts))
    @property
    def target(self):
        self.validate();return f'v2-run/receipts/{self.plan}-{self.index}.json'

@dataclass(frozen=True)
class ArtifactBinding:
    repository:str; branch:str; run_id:int; run_head:str; attempt:int; artifact_id:int; artifact_name:str; archive_sha256:str; archive_bytes:int
    def validate(self):
        need(self.repository=='Tdypositive/Cloud-OpsBench' and self.branch=='research/rca-evidence-validation-2026-12-14' and type(self.run_id)is int and self.run_id>0 and hexn(self.run_head,40) and type(self.attempt)is int and self.attempt==1 and type(self.artifact_id)is int and self.artifact_id>0 and self.artifact_name==f'branch-v2-encrypted-{self.run_id}' and hexn(self.archive_sha256,64) and type(self.archive_bytes)is int and 0<self.archive_bytes<=MAX_ZIP)

def metadata_ok(run,artifact,b):
    """Require authenticated, exact pinned metadata from existing new run, not caller-invented identities. No fetch here."""
    try:
        b.validate();need(type(run)is dict and set(run)=={'repository_full_name','id','head_branch','head_sha','run_attempt','event','status','conclusion','path','actor_id'} and type(artifact)is dict and set(artifact)=={'id','name','size_in_bytes','digest','expired','workflow_run'} and type(run['id'])is int and type(run['run_attempt'])is int and type(artifact['id'])is int and type(artifact['size_in_bytes'])is int and type(artifact['workflow_run'])is dict and type(artifact['workflow_run'].get('id'))is int);need(run['repository_full_name']==b.repository and run['id']==b.run_id and run['head_branch']==b.branch and run['head_sha']==b.run_head and run['run_attempt']==b.attempt and run['event']=='push' and run['status']=='completed' and run['conclusion']=='failure' and run['path']=='.github/workflows/rca-branch-accounting-v2.yml' and type(run['actor_id'])is int and run['actor_id']==150166460)
        need(artifact['id']==b.artifact_id and artifact['name']==b.artifact_name and artifact['size_in_bytes']==b.archive_bytes and artifact['digest']=='sha256:'+b.archive_sha256 and artifact['expired'] is False and artifact['workflow_run']=={'id':b.run_id,'head_branch':b.branch,'head_sha':b.run_head})
        return True
    except (ValueError,KeyError,TypeError,AttributeError):return False

def verified_ciphertext(zip_bytes,b):
    """Return only opaque encrypted member after exact ZIP digest, size and single-member checks. No decryption."""
    b.validate();need(type(zip_bytes)is bytes and len(zip_bytes)==b.archive_bytes and hashlib.sha256(zip_bytes).hexdigest()==b.archive_sha256)
    with zipfile.ZipFile(io.BytesIO(zip_bytes),'r') as z:
        rows=z.infolist();need(len(rows)==1);q=rows[0];need(q.filename=='v2-sealed.gpg' and q.orig_filename=='v2-sealed.gpg' and not q.is_dir() and stat.S_IFMT(q.external_attr>>16) in (0,stat.S_IFREG) and not(q.flag_bits&1) and q.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) and 0<q.file_size<=MAX_GZIP and 0<q.compress_size<=len(zip_bytes));raw=z.read(q);need(type(raw)is bytes and len(raw)==q.file_size);return raw

def classify_receipt(raw,b):
    """The ONLY JSON content permitted to be interpreted inside the TAR stream."""
    b.validate()
    try:
        need(type(raw)is bytes and 0<len(raw)<=MAX_RECEIPT);v=json.loads(raw,object_pairs_hook=unique,parse_constant=invalid);need(type(v)is dict and set(v)=={'branch','reservation_commit','confirmed','opening'} and canonical(v)==raw)
        need(v['branch']==b.branch and v['reservation_commit']==b.reservation_commit and v['opening']==b.opening)
        e=v['confirmed'];need(type(e)is dict and set(e)=={'kind','run','plan','index','request','debit','receipt'} and e['kind']=='settle' and e['run']==b.run and e['plan']==b.plan and type(e['index'])is int and e['index']==b.index and e['request']==b.request and type(e['debit'])is int and 0<e['debit']<=CAP and hexn(e['receipt'],64))
        if e['receipt'] in b.preceding_new_receipts:return ('duplicate-new',None)
        return ('valid',e['debit'])
    except (ValueError,TypeError,KeyError,UnicodeError,OverflowError,RecursionError):return ('invalid',None)

class Limited:
    """Bound compressed GPG stdout. Does not open any path."""
    def __init__(self,stream):self.stream=stream;self.n=0
    def read(self,size=-1):
        need(type(size)is int and size>=0);size=min(size,MAX_GZIP+1-self.n);need(size>=0);buf=self.stream.read(size);need(type(buf)is bytes);self.n+=len(buf);need(self.n<=MAX_GZIP);return buf

class TarReader:
    """Streaming ordinary GNU/USTAR read. No extraction by path, no data interpretation for other members.
    Unsupported extension/symlink/duplicate/truncation/ambiguous structure -> unavailable, never guessed absence.
    """
    def __init__(self,stream):self.raw=Limited(stream);self.gzip=gzip.GzipFile(fileobj=self.raw,mode='rb');self.total=0
    def read(self,n):
        need(type(n)is int and 0<=n<=65536);q=self.gzip.read(n);self.total+=len(q);need(self.total<=MAX_TAR);return q
    def exact(self,n):
        q=self.read(n);need(len(q)==n);return q
    def discard(self,n,zero=False):
        while n:
            k=min(n,65536);q=self.exact(k);n-=len(q)
            if zero:need(not any(q))
    def finish_zero(self):
        # gzip.read to EOF verifies CRC/length. Any nonzero after tar terminator rejects concatenated/incomplete archive.
        while True:
            q=self.read(65536)
            if not q:break
            need(not any(q))

def octal(b):
    v=b.rstrip(b'\0 ').lstrip(b' ');need(bool(v) and all(48<=x<=55 for x in v));return int(v,8)
def field(b):
    # NUL padding only, no hidden suffix; names are reviewed ordinary ASCII.
    if b'\0' in b:
        a,tail=b.split(b'\0',1);need(not any(tail))
    else:a=b
    need(all(32<x<127 for x in a));return a.decode('ascii')
def safe_name(name,is_dir):
    if is_dir and name.endswith('/'):name=name[:-1]
    parts=name.split('/');need(parts[0]=='v2-run' and all(re.fullmatch('[A-Za-z0-9_.-]+',x) and x not in ('.','..') for x in parts));need(len(parts)>1 or is_dir);return name

def inspect_gzip_tar(stream,b):
    """Provisional pre-integrity result: one expected regular JSON entry or safe unavailable.
    Ignore non-target payload bytes without parsing. Never emit paths, identifiers, error text or case contents.
    """
    try:
        target=b.target;reader=TarReader(stream);seen=set();found=None;count=0
        while True:
            head=reader.exact(512)
            if not any(head):need(not any(reader.exact(512)));reader.finish_zero();break
            count+=1;need(count<=MAX_ENTRIES);c=octal(head[148:156]);need(c==sum(head[:148])+8*32+sum(head[156:]));magic=head[257:263];need(magic in (b'ustar\0',b'ustar '));typ=head[156:157];need(typ in (b'0',b'\0',b'5') and field(head[157:257])=='')
            is_dir=typ==b'5';name=field(head[:100]);prefix=field(head[345:500]) if magic==b'ustar\0' else ''
            name=safe_name((prefix+'/' if prefix else '')+name,is_dir);need(name not in seen);seen.add(name);size=octal(head[124:136]);need(0<=size<=MAX_TAR and (size==0 if is_dir else True))
            if name==target:
                need(not is_dir and size<=MAX_RECEIPT and found is None);found=classify_receipt(reader.exact(size),b)
            else:reader.discard(size)
            reader.discard((-size)%512,zero=True)
        return {'archive':'complete','receipt':(found[0] if found is not None else 'absent'),'candidate_debit':(found[1] if found is not None else None)}
    except Exception:return {'archive':'unavailable','receipt':'unavailable','candidate_debit':None}

def finalize(provisional,*,metadata_verified,zip_verified,gpg_integrity_verified):
    """Only release a bounded public enum after all trusted outer integrity checks finish.
    This is diagnostic eligibility, never authority or settlement, even with a candidate receipt.
    """
    try:
        need(metadata_verified is True and zip_verified is True and gpg_integrity_verified is True and type(provisional)is dict and set(provisional)=={'archive','receipt','candidate_debit'} and provisional['archive']=='complete');state=provisional['receipt'];debit=provisional['candidate_debit'];need(state in ('absent','invalid','duplicate-new','valid') and ((type(debit)is int and 0<debit<=CAP) if state=='valid' else debit is None));stage={'valid':'response-record-written','duplicate-new':'response-record-written-unusable','absent':'unknown','invalid':'unknown'}[state]
        return {'schema':'new-hold-receipt-audit-v1','status':'audit-complete','integrity_verified':True,'receipt':state,'stage':stage,'candidate_debit':debit,'historical_duplicate_check_done':False,'settlement_written':False,'provider_calls':0,'writes':0}
    except Exception:return {'schema':'new-hold-receipt-audit-v1','status':'audit-unavailable','integrity_verified':False,'receipt':'unavailable','stage':'unknown','candidate_debit':None,'historical_duplicate_check_done':False,'settlement_written':False,'provider_calls':0,'writes':0}
