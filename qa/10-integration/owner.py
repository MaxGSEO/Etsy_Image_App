"""Run the existing mocked seller UI test against a copy of the integrated checkout."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 8912))
with tempfile.TemporaryDirectory(prefix="offline-owner-") as workspace:
    base = Path(workspace)
    qa = base / "qa/02-etsy"
    stage = qa / "_verify-local"
    data = stage / "data"
    data.mkdir(parents=True)
    for file in ("app.py", "db.py", "research.py", "listings.py", "etsy_drafts.py"):
        shutil.copy(root/file, stage)
    for folder in ("static", "market", "pod"):
        shutil.copytree(root/folder, stage/folder)
    shutil.copytree(root/"tests/etsy", base/"tests/etsy")
    for file in ("ui_fixture.py", "ui_smoke.cjs"):
        shutil.copy(root/"qa/02-etsy"/file, qa)
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-sha256","-days","1","-nodes",
                    "-subj","/CN=localhost","-keyout","localhost.key","-out","localhost.crt"],
                   cwd=stage,check=True,stderr=subprocess.PIPE)
    env = dict(os.environ, TMP=str(stage), TEMP=str(stage), ETSY_QA_STAGE=str(stage), DATA_DIR=str(data), PYTHON_DOTENV_DISABLED="1")
    server = subprocess.Popen([sys.executable,"-B",qa/"ui_fixture.py"],env=env)
    try:
        for i in range(120):
            if server.poll() is not None:
                raise RuntimeError("Local fixture failed")
            try:
                with socket.create_connection(("127.0.0.1",8912),timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise TimeoutError("Local fixture unavailable")
        subprocess.run(["node",qa/"ui_smoke.cjs"],env=env,check=True,timeout=75)
    finally:
        server.terminate()
        server.wait()
