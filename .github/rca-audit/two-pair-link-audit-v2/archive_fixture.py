"""Fully fictitious post-hoc link/error samples only. No call to any model or read of past experiment data."""
import gzip,hashlib,io,json,pathlib,tarfile,tempfile,zipfile
from guard import need,permitted_members
from archive_inner import selected,gpg,read_one,child_projection,wire,check_report,load_policy
from synthetic_archive import synthetic
def fakefiles(r,variation="edge"):
    files=synthetic(r);a="native_baseline";k=(a,"model.jsonl")
    qs=[json.loads(x) for x in files[k].splitlines()]
    if variation=="edge":qs[2]["text"]=" \t"+qs[2]["text"]+"\r\n"
    elif variation=="inside_change":qs[2]["text"]=qs[2]["text"].replace("Test fixture","Test DIFFERENT_INTERIOR fixture",1)
    elif variation=="duplicate":qs[2]["response_id"]=qs[1]["response_id"]
    elif variation=="wrong_round":qs[2]["round"]+=1
    elif variation=="wrong_prompt":qs[2]["prompt"]+="Different synthetic prompt"
    elif variation not in ("exact","cdea_trim","unknown_error"):raise ValueError()
    files[k]=b"\n".join(wire(x) for x in qs)+b"\n"
    if r["ordinal"]==2:
        key=("native_cdea","trace.json");rq=("native_cdea","model.jsonl");t=json.loads(files[key])
        z=[json.loads(x) for x in files[rq].splitlines()]
        for i,reason,reply in [(7,"Expected exactly one Action and Action Input block","Synthetic response lacking required envelope"),(8,"Action Input is not a valid object: PRIVATE_DIAGNOSTIC_CANARY","Action: Synthetic\nAction Input: {not-a-document")]:
            if i==8 and variation=="unknown_error":reason="PRIVATE_DIAGNOSTIC_CANARY family not established"
            step=t["steps"][i-1];step.update(action_type="invalid",action_name=None,action_input=None,error=reason,raw_model_output=reply)
            z[i-1]["text"]=reply
        if variation=="cdea_trim":z[6]["text"]=" "+z[6]["text"]+"\n"
        files[key]=wire(t);files[rq]=b"\n".join(wire(x) for x in z)+b"\n"
    return files
def pack(r,files,*,missing=False):
    sel,marks,_=permitted_members(r);b=io.BytesIO()
    with tarfile.open(fileobj=b,mode="w:",format=tarfile.USTAR_FORMAT) as t:
        def add(n,v):
            z=tarfile.TarInfo(n);z.size=len(v);t.addfile(z,io.BytesIO(v))
        for name,s in sel.items():add(name,files[s])
        for i,n in enumerate(marks):
            if i or not missing:add(n,b"")
        add("v2-run/not-selected/placeholder.txt",b"UNRELATED_FIXTURE_DO_NOT_RELEASE")
    return b.getvalue()
def archive(r,t,pw,h):
    data=gpg(gzip.compress(t,mtime=0),pw,h,"fixture-encrypt");z=io.BytesIO()
    with zipfile.ZipFile(z,"w") as out:out.writestr("v2-sealed.gpg",data)
    b=z.getvalue();return b,dict(r,size=len(b),digest="sha256:"+hashlib.sha256(b).hexdigest())
def run():
    rows=load_policy()["study"];parts=[];pw=b"fixture-only-plaintext-not-a-key"
    with tempfile.TemporaryDirectory(dir="/tmp") as h:
        for r in rows:
            fake=fakefiles(r);tar=pack(r,fake);z,fixture=archive(r,tar,pw,h);b=read_one(fixture,z,pw,h)
            need(len(b)==11 and all(b"UNRELATED_FIXTURE" not in v for v in b.values()))
            v=child_projection(r,b);parts.append(dict(ordinal=r["ordinal"],state="complete",data=v))
            need(all(x is not None for x in v["process"]["arms"].values()) and v["audit_binding_v2"]["native_baseline"]=="verified_native_edge_trim" and v["audit_binding_v2"]["native_cdea"]=="verified_exact" and v["baseline_comparison_counts"]==[r["expected_calls"][0]-1,1])
            if r["ordinal"]==2:
                need(v["registered_invalid_reasons"]==[[7,"missing_required_block"],[8,"input_not_valid_object"]])
                bad=child_projection(r,fakefiles(r,"cdea_trim"));need(bad["process"]["arms"]["native_cdea"] is None and bad["audit_binding_v2"]["native_cdea"]=="response_text_unverified")
                unk=child_projection(r,fakefiles(r,"unknown_error"));need(unk["registered_invalid_reasons"]==[[7,"missing_required_block"],[8,"unknown"]])
            else:need(v["registered_invalid_reasons"]==[])
            for variation in ("inside_change","duplicate","wrong_prompt","wrong_round"):
                fail=child_projection(r,fakefiles(r,variation));need(fail["process"]["arms"]["native_baseline"] is None)
            for op in (lambda:selected(r,pack(r,fake,missing=True)),lambda:read_one(fixture,z+b"!",pw,h)):
                try:op()
                except Exception:pass
                else:raise ValueError()
        try:read_one(fixture,z,b"wrong-fixture-key",h)
        except Exception:pass
        else:raise ValueError()
    doc=check_report(dict(schema="two_pairs_native_link_v2",pairs=parts),rows);s=wire(doc)
    need(all(x not in s for x in (b"UNRELATED_FIXTURE",pw,b"Synthetic data only",b"PRIVATE_DIAGNOSTIC_CANARY",b"boutique/",b"DIFFERENT_INTERIOR")))
    unsafe=json.loads(s);unsafe["pairs"][1]["data"]["error_full"]="PRIVATE_DIAGNOSTIC_CANARY"
    try:check_report(unsafe,rows)
    except Exception:pass
    else:raise ValueError()
