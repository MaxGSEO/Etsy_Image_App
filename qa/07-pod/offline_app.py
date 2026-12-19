"""Mount the pending integration locally with outbound connections disabled."""

import os
import socket
from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[2]
data = Path(os.environ["DATA_DIR"]).resolve()
if not data.is_relative_to(WORKTREE / "qa" / "07-pod" / "run") or data == WORKTREE / "qa" / "07-pod" / "run":
    raise RuntimeError("Set DATA_DIR to a private directory below qa/07-pod/run.")

# Windows asyncio uses localhost sockets for its wakeup pipe.
def loopback_only(connect):
    def guarded(sock, address):
        if address[0] not in ("127.0.0.1", "::1"):
            raise RuntimeError("Outbound connections are disabled in POD QA.")
        return connect(sock, address)
    return guarded


def numeric_resolution(host, *args, **kwargs):
    if host not in ("127.0.0.1", "::1"):
        raise RuntimeError("External DNS is disabled in POD QA.")
    return getaddrinfo(host, *args, **kwargs)


getaddrinfo = socket.getaddrinfo
socket.socket.connect = loopback_only(socket.socket.connect)
socket.socket.connect_ex = loopback_only(socket.socket.connect_ex)
socket.getaddrinfo = numeric_resolution
os.environ["DOTENV_DISABLE"] = "1"
for key in ("GEMINI_API_KEY", "SCRAPIER_API_KEY", "ERANK_ACCESS_TOKEN", "ERANK_VIA_CHATGPT",
            "ETSY_KEYSTRING", "ETSY_SHARED_SECRET", "ETSY_DRAFT_WRITES"):
    os.environ[key] = ""

from app import app  # noqa: E402
from pod import library, routes  # noqa: E402

library.init()
app.include_router(routes.router)
