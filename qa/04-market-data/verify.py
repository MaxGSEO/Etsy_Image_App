"""Run local market and Studio regressions with external transports disabled."""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
QA = Path(__file__).resolve().parent
LOCAL_ADDRESSES = {"127.0.0.1", "::1", "localhost", None}


def forbidden(*args, **kwargs):
    raise AssertionError("External providers are disabled during offline verification.")


class OfflinePopen(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        forbidden()


def local_connect(original):
    def connect(sock, address):
        if not isinstance(address, tuple) or address[0] not in LOCAL_ADDRESSES:
            forbidden()
        return original(sock, address)

    return connect


def local_resolve(original):
    def resolve(host, *args, **kwargs):
        if host not in LOCAL_ADDRESSES:
            forbidden()
        return original(host, *args, **kwargs)

    return resolve


def integration_copy(directory):
    studio = directory / "studio"
    studio.mkdir()
    for name in ("app.py", "db.py", "etsy_drafts.py", "listings.py", "research.py", "test_listings.py", "Dockerfile"):
        shutil.copyfile(ROOT / name, studio / name)
    shutil.copytree(ROOT / "market", studio / "market")
    subprocess.run(
        ["git", "apply", "--directory=" + studio.relative_to(ROOT).as_posix(),
         str(QA / "studio-integration.patch")], cwd=ROOT, check=True,
    )
    if "market_snapshot_id" not in (studio / "listings.py").read_text(encoding="utf-8"):
        raise RuntimeError("Integration patch did not modify the disposable copy.")
    return studio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integration", action="store_true", help="Test the proposed Studio patch in a disposable copy")
    options = parser.parse_args()

    with ExitStack() as stack:
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="verify-", dir=QA)))
        source = integration_copy(directory) if options.integration else ROOT
        sys.path.insert(0, str(ROOT))
        if source != ROOT:
            sys.path.insert(0, str(source))
        sys.path.append(str(QA))
        provider_prefixes = ("ERANK_", "SCRAPIER_", "ETSY_", "GEMINI_", "GOOGLE_")
        for key in list(os.environ):
            if key.startswith(provider_prefixes):
                del os.environ[key]
        os.environ["DATA_DIR"] = str(directory / "data")
        stack.enter_context(patch.object(tempfile, "tempdir", str(directory)))
        stack.enter_context(patch.object(socket.socket, "connect", local_connect(socket.socket.connect)))
        stack.enter_context(patch.object(socket.socket, "connect_ex", local_connect(socket.socket.connect_ex)))
        stack.enter_context(patch.object(socket, "getaddrinfo", local_resolve(socket.getaddrinfo)))
        stack.enter_context(patch.object(subprocess, "Popen", OfflinePopen))
        loader = unittest.TestLoader()
        suite = unittest.TestSuite()
        suite.addTests(loader.loadTestsFromName("test_listings"))
        if options.integration:
            suite.addTests(loader.loadTestsFromName("integration_checks"))
        suite.addTests(loader.discover(str(ROOT / "tests" / "market")))
        return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
