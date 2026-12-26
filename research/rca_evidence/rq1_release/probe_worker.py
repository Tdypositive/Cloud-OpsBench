"""Mandatory actual host/ABI proof before any real input, claim or provider in the paid lane."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from worker_fs import limit
from worker import lock_science
from rq1_profile import require
if __name__=='__main__':
    require(len(sys.argv)==3 and lock_science(network_only=True)=={'socket':True});limit(*map(Path,sys.argv[1:]));require(all(lock_science().values()))
