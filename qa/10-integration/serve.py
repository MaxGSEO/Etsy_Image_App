"""Isolated local replay of the historical five-product catalog."""
import os
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "qa/01-catalog")]
for key in list(os.environ):
    if key.startswith(("ETSY_", "ERANK_", "SCRAPIER_", "GOOGLE_", "RAILWAY_", "GEMINI_", "OPENROUTER_")):
        del os.environ[key]
os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="studio-qa-"), APP_PASSWORD="",
                  PYTHON_DOTENV_DISABLED="1", POD_ENABLED="1")


def local_only(event, args):
    if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("External connections disabled in integration QA")


sys.addaudithook(local_only)
import app
import uvicorn
import serve_fixture

if __name__ == "__main__":
    project = Path(sys.argv[1]) if len(sys.argv) > 1 else serve_fixture.SOURCE / "RESEARCH"
    serve_fixture.seed(app, project)
    print(app.db.DATA_DIR, flush=True)
    uvicorn.run(app.app, host="127.0.0.1", port=8920, access_log=False)
