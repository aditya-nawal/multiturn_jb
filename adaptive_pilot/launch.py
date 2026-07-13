import subprocess, sys
from pathlib import Path
H=Path(__file__).resolve().parent; (H/"outputs").mkdir(exist_ok=True)
LOG=H/"outputs"/"adaptive.log"; PID=H/"outputs"/"adaptive.pid"
f=0x00000008|0x00000200|0x08000000|0x01000000 if sys.platform=="win32" else 0
p=subprocess.Popen([sys.executable,"-u",str(H/"run_adaptive.py")],cwd=str(H),
  stdout=open(LOG,"ab"),stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,creationflags=f,close_fds=True)
PID.write_text(str(p.pid)); print(f"launched pid={p.pid}\n log:{LOG}")
