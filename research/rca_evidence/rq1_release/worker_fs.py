"""Unprivileged, fail-closed Linux FS boundary, applied by the identified child BEFORE it receives its HELLO.
No access to /proc, parent HOME/env, Git token files, receipt storage, score labels, other cases, or write operations."""
import ctypes,os,sys,sysconfig,resource
from pathlib import Path
from rq1_profile import require
def limit(source,case):
    require(sys.platform=='linux' and os.uname().machine=='x86_64')
    c=ctypes.CDLL(None,use_errno=True);sc=c.syscall
    ver=sc(444,0,0,1);require(ver>=1)
    # Rights 0..12 available in ABI1; optionally REFER/TRUNCATE. Deny writes everywhere.
    rights=(1<<13)-1
    if ver>=2:rights|=1<<13
    if ver>=3:rights|=1<<14
    attr=ctypes.c_uint64(rights);rs=sc(444,ctypes.byref(attr),ctypes.sizeof(attr),0);require(rs>=0)
    class Rule(ctypes.Structure):_pack_=1;_fields_=[('access',ctypes.c_uint64),('fd',ctypes.c_int32)]
    try:
        # No broad /usr or user's home, site root, /proc or machine account workspace.
        # Libraries come from the pinned Python installation, not from case metadata.
        paths={Path(source).resolve(),Path(case).resolve(),Path(sysconfig.get_path('purelib')).resolve(),Path(sysconfig.get_path('platlib')).resolve()}
        for libpath in {Path(sysconfig.get_path('stdlib')).resolve(),Path(sysconfig.get_path('platstdlib')).resolve()}:
            for child in libpath.iterdir():
                if child.name not in ('site-packages','dist-packages') and not child.is_symlink() and (child.is_dir() or child.is_file()):paths.add(child)
        for p in paths:
            require((p.is_dir() or p.is_file()) and p!=Path('/') and p!=Path('/proc'));fd=os.open(p,os.O_PATH|os.O_CLOEXEC)
            try:require(sc(445,rs,1,ctypes.byref(Rule(((1<<2)|(1<<3)) if p.is_dir() else (1<<2),fd)),0)==0)
            finally:os.close(fd)
        require(c.prctl(38,1,0,0,0)==0 and sc(446,rs,0)==0)
    finally:os.close(rs)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    try:os.open('/proc/self/environ',os.O_RDONLY)
    except PermissionError:pass
    else:raise RuntimeError('worker filesystem scope not enforced')
