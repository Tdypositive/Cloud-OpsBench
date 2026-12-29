"""Fresh, unprivileged native arm process. No ledger or provider credentials are passed."""
import contextlib,json,os,sys
from pathlib import Path

def main():
    code,plan_file,case,arm,out,base=sys.argv[1:];code=Path(code)
    runtime = code / "research/rca_evidence/runtime"
    sys.path[:0] = [str(runtime), str(runtime / "experiments")]
    import overnight_budget as budget
    import native_main_experiment as n
    from openai.types.chat import ChatCompletion
    read=sys.stdin.buffer;wire=sys.stdout.buffer
    def emit(o):wire.write((json.dumps(o,ensure_ascii=True,separators=(",",":"))+"\n").encode());wire.flush()
    def gate(_unused,*,endpoint,timeout,payload):
        emit(dict(event="request",endpoint=endpoint,timeout=timeout,payload=payload))
        obj=json.loads(read.readline());return ChatCompletion.model_validate(obj["response"])
    budget.guard=gate
    # A direct call outside the guard has no real provider key, and no direct network transport.
    # Deny nonlocal networking even when a future native code path ignores our guard.
    import socket
    def denied(*a,**kw):raise PermissionError("No network in native worker")
    socket.socket.connect=denied;socket.socket.connect_ex=denied
    plan=json.loads(Path(plan_file).read_bytes());output=Path(out)
    with contextlib.redirect_stdout(sys.stderr):
        n.worker(code,plan,case,arm,output,base); r=n.arm_record(output,case,arm,plan)
    emit({"event":"done","valid":bool(r and r["status"]!="run_failure" and r["model_accounting"]["provider_stop"] is None),"calls":r["model_calls"] if r else -1})

if __name__=="__main__":main()
