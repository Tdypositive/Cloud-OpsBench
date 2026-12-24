"""Receipt-only isolated child. Inherit one read-only decrypted gzip pipe; no credentials, file/network or process operations."""
import ctypes,errno,json,os,resource,socket,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import receipt_gate as gate
import policy

def limit():
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_AS,(512<<20,512<<20));resource.setrlimit(resource.RLIMIT_CPU,(10,12));resource.setrlimit(resource.RLIMIT_FSIZE,(4096,4096))
    lib=ctypes.CDLL('libseccomp.so.2',use_errno=True);P=ctypes.c_void_p;U=ctypes.c_uint;I=ctypes.c_int
    lib.seccomp_init.argtypes=[U];lib.seccomp_init.restype=P;lib.seccomp_rule_add.argtypes=[P,U,I,U];lib.seccomp_rule_add.restype=I;lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p];lib.seccomp_syscall_resolve_name.restype=I;lib.seccomp_load.argtypes=[P];lib.seccomp_load.restype=I;lib.seccomp_release.argtypes=[P]
    ctl=lib.seccomp_init(0x00050000|errno.EPERM);gate.need(bool(ctl))
    # No filesystem/path/socket/descriptor duplication or process creation after loading.
    for n in 'read write close brk mmap munmap mremap madvise mprotect clock_gettime futex rt_sigreturn rt_sigprocmask getpid gettid exit exit_group'.split():
        nr=lib.seccomp_syscall_resolve_name(n.encode());gate.need(nr>=0 and lib.seccomp_rule_add(ctl,0x7fff0000,nr,0)==0)
    gate.need(lib.seccomp_load(ctl)==0);lib.seccomp_release(ctl)
    for op in (lambda:os.open('/dev/null',os.O_RDONLY),lambda:socket.socket()):
        try:op()
        except PermissionError:continue
        raise ValueError('audit unavailable')
    # The child cannot use a network or extra inherited paths/FDS.

def main():
    gate.need(len(sys.argv)==3 and sys.argv[1] in ('actual','self-test') and sys.argv[2].isascii() and sys.argv[2].isdigit() and set(os.environ)<= {'LC_CTYPE','LC_ALL'})
    fd=int(sys.argv[2]);gate.need(3<=fd<=1024 and sys.flags.isolated and sys.flags.no_site);binding=policy.RECEIPT if sys.argv[1]=='actual' else policy.FIXTURE;binding.validate()
    # FD construction (which may fstat) is done before filter; no other data file is opened.
    stream=os.fdopen(fd,'rb',buffering=0,closefd=True);limit();out=gate.inspect_gzip_tar(stream,binding);raw=gate.canonical(out);gate.need(len(raw)<=1024);os.write(1,raw);stream.close()
if __name__=='__main__':
    try:main()
    except BaseException:sys.exit(1)
