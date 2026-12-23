"""Full-size synthetic 3-pair rehearsal; no real employee/case/secret/tool observations."""
import gzip,hashlib,io,json,pathlib,tarfile,tempfile,zipfile
from guard import need,permitted_members
from archive_inner import selected,read_one,gpg,child_projection,wire,check_report,load_policy
from synthetic_archive import synthetic
def tar_body(r,*,missing=False):
    q=synthetic(r);allow,marks,_=permitted_members(r)
    b=io.BytesIO()
    with tarfile.open(fileobj=b,mode="w:",format=tarfile.USTAR_FORMAT) as t:
        def add(n,v):
            a=tarfile.TarInfo(n);a.size=len(v);t.addfile(a,io.BytesIO(v))
        for name,lookup in allow.items():add(name,q[lookup])
        for i,n in enumerate(marks):
            if not missing or i: add(n,b"")
        # Deliberately unselected placeholder, NOT a captured old archive or old account.
        add("v2-run/not-selected/test-only.txt",b"UNRELATED_FIXTURE_DO_NOT_RELEASE")
    return b.getvalue()
def archive(r,tar,pw,h):
    a=gpg(gzip.compress(tar,mtime=0),pw,h,"fixture-encrypt"); b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:z.writestr("v2-sealed.gpg",a)
    raw=b.getvalue();return raw,dict(r,size=len(raw),digest="sha256:"+hashlib.sha256(raw).hexdigest())
def run():
    rows=load_policy()["study"];reports=[];pw=b"fixture-only-plaintext-not-a-key"
    with tempfile.TemporaryDirectory(dir="/tmp") as h:
        for r in rows:
            tar=tar_body(r);raw,f=archive(r,tar,pw,h);vals=read_one(f,raw,pw,h)
            need(len(vals)==11 and all(b"UNRELATED_FIXTURE" not in v for v in vals.values()))
            obj=child_projection(r,vals);reports.append({"ordinal":r["ordinal"],"state":"complete","data":obj})
            need(all(x is not None for x in obj["process"]["arms"].values()))
            for op in (lambda:selected(r,tar_body(r,missing=True)),lambda:read_one(f,raw+b"!",pw,h)):
                try: op()
                except Exception: pass
                else:raise ValueError()
        r=rows[-1];raw,f=archive(r,tar_body(r),pw,h)
        try:read_one(f,raw,b"wrong-fixture-key",h)
        except Exception:pass
        else:raise ValueError()
    v=check_report({"schema":"three_pairs_v1","pairs":reports},rows)
    safe=wire(v);need(len(reports)==3 and all(s not in safe for s in (b"UNRELATED_FIXTURE",pw,b"Synthetic data only",b"synthetic1",b"boutique/",b"Previously observed")))
    bad=json.loads(safe);bad["pairs"][0]["data"]["raw"]="UNRELATED_FIXTURE_DO_NOT_RELEASE"
    try: check_report(bad,rows)
    except Exception:pass
    else:raise ValueError()
