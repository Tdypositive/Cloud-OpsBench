"""Second single-purpose audit: two fixed archive origins, four arms, 44 expected requests. No 3rd-case fallback."""
import os,sys,pathlib,tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from prior_io import (CODE,need,wire,parse,load_policy,selected,artifact_bytes,member,gpg,inflate,
                      read_one,child_projection,project_selected,confined)
def locked(rows):
    need([(r["ordinal"],r["run"],r["artifact"],r["expected_calls"]) for r in rows]==
         [(1,51287012194,17644191277,[15,13]),(2,51289984856,17645440104,[7,9])])
def check_report(report,rows):
    from archive_payload import validate_payload
    locked(rows);need(type(report)is dict and set(report)=={"pairs","schema"} and report["schema"]=="two_pairs_native_link_v2"
        and type(report["pairs"])is list and len(report["pairs"])==2)
    for i,(section,r) in enumerate(zip(report["pairs"],rows,strict=True),1):
        need(type(section)is dict and set(section)=={"ordinal","state","data"} and type(section["ordinal"])is int and section["ordinal"]==i and
             type(section["data"])is dict and validate_payload(section["data"],r) is True)
        n=sum(a is not None for a in section["data"]["process"]["arms"].values());need(section["state"]==("complete" if n==2 else "partial" if n else "reviewed_no_arms"))
    need(len(wire(report))<100000)
    return report
def extract(rows,pwd,home):
    from archive_payload import validate_payload
    locked(rows);parts=[]
    for r in rows:
        p=pathlib.Path("/cipher")/(str(r["ordinal"])+".zip");need(p.is_file() and p.stat().st_size==r["size"]<1048576)
        # On failed authentication, archive-layout problem or failed sandbox: STOP, never retry or try an alternate key.
        files=read_one(r,p.read_bytes(),pwd,home)
        data=child_projection(r,files);need(validate_payload(data,r) is True)
        n=sum(a is not None for a in data["process"]["arms"].values())
        parts.append({"ordinal":r["ordinal"],"state":"complete" if n==2 else "partial" if n else "reviewed_no_arms","data":data})
    return check_report({"schema":"two_pairs_native_link_v2","pairs":parts},rows)
def main():
    confined();rows=load_policy()["study"];locked(rows);op=sys.argv[1]
    if op=="project":
        n=int(sys.argv[2]);need(1<=n<=2);project_selected(rows[n-1]);return
    if op=="probe":
        from archive_fixture import run
        run();sys.stdout.buffer.write(b"probe-ok");return
    if op=="publish":
        raw=sys.stdin.buffer.read(100001);need(len(raw)<=100000)
        sys.stdout.buffer.write(wire(check_report(parse(raw),rows)));return
    need(op=="read");pw=sys.stdin.buffer.read(4097);need(1<=len(pw)<=4096 and b"\n" not in pw and b"\0" not in pw)
    with tempfile.TemporaryDirectory(dir="/tmp") as home:r=extract(rows,pw,pathlib.Path(home))
    sys.stdout.buffer.write(wire(r))
if __name__=="__main__":
    try: main()
    except BaseException: os._exit(3)
