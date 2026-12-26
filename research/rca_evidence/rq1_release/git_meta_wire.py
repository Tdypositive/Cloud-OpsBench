"""Strict bounded reader for one ORIGINAL Git commit's raw bytes, not a repository fetch/clone.
No HTTP client, repo credential, data/label/journal reader or branch mutation. Transport contract:
authenticated authorized repo only; no redirects/retries/fallback; stream (do not buffer a whole
server pack); caller supplies a preapproved corridor of control commit OIDs. Private finance plane only.
"""
import hashlib,io,re,struct,zlib
class Reject(ValueError):pass
def must(p):
    if not p:raise Reject('unqualified object transport')
def oid(x):return type(x)is str and re.fullmatch(r'[0-9a-f]{40}',x) is not None
def read(f,n):
    out=b''
    while len(out)<n:
        z=f.read(n-len(out));must(z and type(z)is bytes);out+=z
    return out
def plen(f):
    h=read(f,4);must(re.fullmatch(b'[0-9a-f]{4}',h));n=int(h,16);must(n in (0,1,2) or 4<=n<=65520);return n
def capabilities(f):
    rows=[]
    for _ in range(32):
        n=plen(f)
        if n==0:break
        must(4<n<=1024);rows.append(read(f,n-4).rstrip(b'\n'))
    else:raise Reject()
    fetch=[v.removeprefix(b'fetch=').split() for v in rows if v.startswith(b'fetch=')]
    must(rows and rows[0]==b'version 2' and rows.count(b'object-format=sha1')==1 and len(fetch)==1 and {b'filter',b'shallow'}<=set(fetch[0]))
def wire_request(want):
    must(oid(want))
    def line(s):
        b=s+b'\n';return f'{len(b)+4:04x}'.encode()+b
    return line(b'command=fetch')+b'0001'+b''.join(line(s) for s in [b'no-progress',b'filter tree:0',b'deepen 1',b'want '+want.encode(),b'done'])+b'0000'
class Sideband:
    def __init__(self,f):self.f=f;self.left=0;self.total=0;self.sha=hashlib.sha1()
    def take(self,n,*,hashit=True):
        out=b''
        while len(out)<n:
            if not self.left:
                size=plen(self.f);must(size>=6 and read(self.f,1)==b'\1');self.left=size-5
            a=min(n-len(out),self.left);out+=read(self.f,a);self.left-=a;self.total+=a;must(self.total<=150000)
        if hashit:self.sha.update(out)
        return out
def commit_from_response(f,want):
    must(oid(want))
    def control():
        n=plen(f);must(n in (0,1,2) or 4<n<=85);return n if n in (0,1,2) else read(f,n-4).rstrip(b'\n')
    first=control()
    if first==b'shallow-info':
        # Root commits may have no shallow record. No other history IDs or progress channels.
        s=control()
        if s!=1:must(s==b'shallow '+want.encode() and control()==1)
        first=control()
    must(first==b'packfile');p=Sideband(f)
    must(p.take(12)==b'PACK'+struct.pack('>II',2,1))
    hdr=p.take(1)[0];must((hdr>>4)&7==1) # reject tree/blob/tag/any delta before its compressed bytes
    n=hdr&15;shift=4
    while hdr&128:
        hdr=p.take(1)[0];n|=(hdr&127)<<shift;shift+=7;must(shift<=25)
    must(0<n<=131072);z=zlib.decompressobj();out=bytearray()
    # Exact streaming stop at end of this one object's compressed representation, never slurp a whole pack.
    while not z.eof:
        out.extend(z.decompress(p.take(1),n+1-len(out)));must(len(out)<=n and not z.unconsumed_tail)
    must(len(out)==n and not z.unused_data);trailer=p.take(20,hashit=False)
    must(trailer==p.sha.digest() and not p.left and plen(f)==0 and f.read(1)==b'')
    b=bytes(out);must(hashlib.sha1(b'commit '+str(n).encode()+b'\0'+b).hexdigest()==want and re.match(b'tree [0-9a-f]{40}\n',b))
    return b
def request_commit(want,allowed,advertise,fetch):
    must(isinstance(allowed,frozenset) and 0<len(allowed)<=98 and want in allowed and all(oid(x) for x in allowed))
    with advertise() as f:capabilities(f)
    with fetch(wire_request(want)) as f:return commit_from_response(f,want)
