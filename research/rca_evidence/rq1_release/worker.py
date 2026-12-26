"""Child science process: no provider credentials, ledger, secrets or scoring truth; only typed IPC."""
import ctypes as C,contextlib,errno,json,os,socket,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from runtime_contract import canonical,unpack,dig,need,snapshot_rows,verify_lane,bind,ROLES
from episode import native_at,prepare,StopEpisode

def lock_science(network_only=False):
    if sys.platform!="linux":raise RuntimeError("offline child needs kernel syscall filter")
    # All imports and immutable case/skills construction are finished. From this point only
    # inherited protocol streams and in-memory evidence are needed; no filesystem read or sockets.
    lib=C.CDLL("libseccomp.so.2",use_errno=True)
    lib.seccomp_init.argtypes=[C.c_uint32];lib.seccomp_init.restype=C.c_void_p
    lib.seccomp_rule_add.argtypes=[C.c_void_p,C.c_uint32,C.c_int,C.c_uint]
    lib.seccomp_syscall_resolve_name.argtypes=[C.c_char_p];lib.seccomp_load.argtypes=[C.c_void_p]
    lib.seccomp_release.argtypes=[C.c_void_p]
    f=lib.seccomp_init(0x7fff0000);need(f,"seccomp unavailable")
    critical={"open","openat","socket","connect","execve","fork","clone","ptrace","process_vm_readv","pidfd_getfd","io_uring_setup"}
    names=("open openat openat2 creat open_by_handle_at name_to_handle_at socket socketpair connect bind listen accept accept4 sendto sendmsg sendmmsg recvmsg recvmmsg execve execveat fork vfork clone clone3 ptrace process_vm_readv process_vm_writev pidfd_open pidfd_getfd io_uring_setup io_uring_register io_uring_enter mount umount2 unshare setns bpf perf_event_open kill tgkill userfaultfd readlink readlinkat link linkat symlink symlinkat rename renameat renameat2 unlink unlinkat mkdir mkdirat mknod mknodat truncate ftruncate chmod fchmod chown fchown fchmodat chdir fchdir statx getdents getdents64 keyctl add_key request_key").split()
    if network_only:
        names="socket socketpair connect bind listen accept accept4 sendto sendmsg sendmmsg recvmsg recvmmsg execve execveat fork vfork clone clone3 ptrace process_vm_readv process_vm_writev pidfd_open pidfd_getfd io_uring_setup mount setns unshare bpf".split()
    for n in names:
        nr=lib.seccomp_syscall_resolve_name(n.encode())
        if nr<0:need(n not in critical,"required syscall unknown");continue
        need(lib.seccomp_rule_add(f,0x50000|errno.EPERM,nr,0)==0,"seccomp rule")
    need(lib.seccomp_load(f)==0,"seccomp load refused");lib.seccomp_release(f)
    def blocked(op):
        try:op()
        except OSError as e:return e.errno==errno.EPERM
        return False
    if network_only:return {"socket":blocked(lambda:socket.socket(socket.AF_INET,socket.SOCK_STREAM))}
    return {"open":blocked(lambda:os.open("invented-canary",os.O_RDONLY)),"socket":blocked(lambda:socket.socket(socket.AF_INET,socket.SOCK_STREAM))}
def read():
    b=sys.stdin.buffer.readline(1000001);need(0<len(b)<=1000000 and b.endswith(b"\n"),"invalid wire input")
    return unpack(b)
WIRE=sys.stdout.buffer
def emit(x):WIRE.write(canonical(x));WIRE.flush()
def main():
    src,case=map(lambda p:Path(p).resolve(),sys.argv[1:])
    need(lock_science(network_only=True)=={"socket":True},"no early science sandbox")
    from worker_fs import limit
    limit(src,case)
    hello=read()
    study,role,session=verify_lane(hello["study"]),hello["role"],hello["session"]
    need(role in ROLES and hello["slot"]==bind(study,role) and hello["capture"]==study["capture"] and dig(snapshot_rows(case))==study["snapshot_receipt"],"child case scope")
    need(set(os.environ)<={"PATH","HOME","LANG","LC_ALL"},"worker has unexpected environment")
    native_at(src)
    seq=0
    def exchange(frame):
        nonlocal seq
        ep=seq;seq+=1
        emit({"tag":"event","session":session,"seq":ep,"frame":frame})
        rx=read();need(rx.get("session")==session and type(rx.get("seq")) is int and rx["seq"]==ep,"unbound outcome")
        if rx.get("type") in ("SEALED_BEFORE_SEND","BATCH_STOP"):
            need(set(rx)=={"session","seq","type"},"unexpected stop fields")
            emit({"tag":"stopped","session":session,"seq":ep,"type":rx["type"]});raise StopEpisode()
        expected={"sdk":"SETTLED_REPLY","tool":"TOOL_RETURN","done":"DONE"}[frame["kind"]]
        need(set(rx)=={"session","seq","type","value","digest"} and rx["type"]==expected and rx["digest"]==dig(rx["value"]),"malformed outcome")
        if expected=="SETTLED_REPLY":
            # ACK means matched response accepted by this bound process, not model adoption.
            from openai.types.chat import ChatCompletion
            ChatCompletion.model_validate(rx["value"])
            emit({"tag":"ack","session":session,"seq":ep,"digest":rx["digest"]})
        return rx["value"]
    run,_=prepare(src,case,study,role,exchange)
    safe=lock_science();need(all(safe.values()),"science not isolated")
    emit({"tag":"ready","session":session,"pid":os.getpid(),"slot":bind(study,role),"capture":study["capture"],"kernel_denials":safe})
    try:
        with contextlib.redirect_stdout(sys.stderr):run()
    except StopEpisode:pass
if __name__=="__main__":main()
