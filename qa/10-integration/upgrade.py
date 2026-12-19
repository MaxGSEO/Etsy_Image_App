"""Exercise additive upgrades from a disposable baseline copy, never the catalog."""
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
import json

from fastapi.testclient import TestClient

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
temp = Path(tempfile.mkdtemp(prefix="studio-upgrade-"))
os.environ.update(DATA_DIR=str(temp), PYTHON_DOTENV_DISABLED="1", APP_PASSWORD="temporary",
                  POD_ENABLED="1", ETSY_DRAFT_WRITES="false")
key = str(uuid4())
path = "/api/listings/" + key
old = temp / "old"
old.mkdir()
for name in ("db.py", "listings.py", "research.py"):
    (old/name).write_bytes(subprocess.check_output(["git", "show", "fff05e7:" + name], cwd=root))
subprocess.run([sys.executable, "-c", """
import db, listings, sys, uuid
db.init_db()
listings.save_draft(uuid.UUID(sys.argv[1]), listings.Draft(name="Old Studio record", sku="OLD-1",
    fields={"title":"Sculpture", "description":"Old text", "tags":["art"]}))
with db.get_conn() as c:
    c.execute("INSERT INTO etsy_attempts VALUES (?,?,?,?,?,?,?)",
              ("7011",sys.argv[1],1,"old-1",None,"unknown",db._now_iso()))
""", key], cwd=old, env={**os.environ, "DATA_DIR":str(old)}, check=True)
with sqlite3.connect(old/"studio.db") as src, sqlite3.connect(temp/"studio.db") as dst:
    src.backup(dst)

import app
from market.storage import SnapshotStore
from pod import library

backup = temp / "studio.before-operations.sqlite"
assert backup.is_file()
with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as before:
    assert before.execute("SELECT status FROM etsy_attempts").fetchone()[0] == "unknown"
    assert not before.execute("SELECT 1 FROM sqlite_master WHERE name='etsy_operations'").fetchone()
stamp = backup.stat().st_mtime_ns
app.db.init_db()
assert backup.stat().st_mtime_ns == stamp
library.init()
with TestClient(app.app) as client:
    for url in (path, "/api/etsy/status", "/api/listings/pod/library"):
        assert client.get(url).status_code == 401
    assert client.post("/api/auth/login", json={"password":"temporary"}).is_success
    assert not client.get("/api/etsy/status").json()["configured"]
    assert client.get("/pod-lab").is_success
    scan = "/api/listings/pod/scans"
    assert client.post(scan, headers={"Origin":"https://invalid.example"}, json={}).status_code == 403
    snap = json.loads((root/"qa/04-market-data/examples/elephant-fixture.json").read_text())
    SnapshotStore(temp).save(snap)
    envelope = dict(snapshot=snap, query=snap["seed"], collection_limits={"calls":0},
                    remaining_budget={"calls":0}, run_state="partial", occurrences=[])
    response = client.post(scan, json=envelope)
    assert response.is_success, response.text[:600]
    data = client.get(path).json()
    assert data["fields"]["description"] == "Old text" and data["revision"] == 1
    data["market_snapshot_id"] = snap["snapshot_id"]
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _:client.put(path,json=data).status_code, range(2)))
    assert sorted(codes) == [200,409], codes
    current = client.get(path).json()
    assert current["revision"] == 2 and current["market_snapshot_id"] == snap["snapshot_id"]
    assert client.put(path,json=dict(current,buyer_photos=[{"image_id":"missing.png"}])).status_code == 409
    assert client.get(path).json() == current
    assert client.get(path+"?revision=1").json()["fields"] == data["fields"]
    assert client.post("/api/auth/logout").is_success
    assert client.get(path).status_code == 401

with app.db.get_conn() as conn:
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert conn.execute("SELECT status FROM etsy_attempts WHERE id=?", (key,)).fetchone()[0] == "unknown"
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
print("Upgrade, session, origin, historical snapshot, stale write, rollback and receipt checks passed.")
