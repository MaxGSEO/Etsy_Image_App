"""Start a private Studio server and stop it after browser verification."""
from pathlib import Path
import socket
import subprocess
import sys
import time

qa = Path(__file__).resolve().parent
check = "five.py"
if "--keywords" in sys.argv:
    sys.argv.remove("--keywords")
    check = "keywords.py"
with socket.socket() as probe:
    probe.bind(("127.0.0.1",8920))
server = subprocess.Popen([sys.argv[1], "-B", qa/"serve.py", *sys.argv[2:]])
try:
    for _ in range(150):
        if server.poll() is not None:
            raise RuntimeError("Fixture startup failed")
        try:
            with socket.create_connection(("127.0.0.1",8920), timeout=0.2):
                break
        except OSError:
            time.sleep(0.2)
    else:
        raise TimeoutError("Studio did not start")
    subprocess.run([sys.executable, qa/check], check=True)
finally:
    server.terminate()
    server.wait()
