"""Loopback QA only. No credentials, external connections or provider dispatch."""

import json, os, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
for k in list(os.environ):
    if k.startswith(
        (
            "ETSY_",
            "ERANK_",
            "SCRAPIER_",
            "GOOGLE_",
            "RAILWAY_",
            "GEMINI_",
            "OPENROUTER_",
        )
    ):
        del os.environ[k]
os.environ.update(
    DATA_DIR=tempfile.mkdtemp(prefix="studio-qa-"),
    APP_PASSWORD="",
    PYTHON_DOTENV_DISABLED="1",
    STUDIO_LOCAL_CHATGPT="0",
    LISTING_PROVIDER="openrouter",
)


def restrict(event, args):
    if event == "socket.connect" and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("Offline QA")


sys.addaudithook(restrict)
import app, uvicorn

row = json.loads(Path(__file__).with_name("sol_v9_v10.json").read_text("utf8"))[0]


def local(model, parts, schema, timeout, *, receipt=None):
    if "observations" in schema["properties"]:
        return json.dumps(
            dict(
                observations=[dict(photo=1, detail="A red circle")],
                question="Confirm the shape.",
            )
        )
    assert json.loads(parts[0]["text"].splitlines()[-1])["evidence"] == row["facts"]
    return json.dumps(row["raw"])


app.listings.routed_text = local


def disabled(*a, **kw):
    raise RuntimeError("External client disabled")


app.get_genai_client = disabled
if __name__ == "__main__":
    uvicorn.run(app.app, host="127.0.0.1", port=8936, access_log=False)
