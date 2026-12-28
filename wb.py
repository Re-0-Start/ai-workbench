"""Single, relocatable entry point for AI Workbench. Python 3.11 or newer."""
import os, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def bootstrap():
    if sys.version_info<(3,11):
        raise SystemExit('Python 3.11+ required')
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(ROOT))
    if sys.platform=='win32' and sys.version_info[:2]==(3,13) and (ROOT/'vendor').is_dir():
        sys.path.insert(1,str(ROOT/'vendor'))
    if (ROOT/'portable_lib').is_dir():
        sys.path.insert(2,str(ROOT/'portable_lib'))
    local_console=(len(sys.argv)>1 and sys.argv[1]=='session') or (len(sys.argv)==1 and os.getenv('AIWB_INTERACTIVE')=='1')
    if (ROOT/'engines').is_dir() and not local_console:
        from aiwb.updates import attach
        attach()
    for stream in [sys.stdout,sys.stdin,sys.stderr]:
        if hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8',errors='strict')
    for var in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ.setdefault(var,'2')

if __name__=='__main__':
    bootstrap()
    from aiwb.cli import main
    sys.exit(main())
