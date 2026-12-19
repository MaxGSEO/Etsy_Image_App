"""Write-once JSON for market snapshots and offline replay checkpoints."""

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", value):
        raise ValueError("Use a lowercase evidence ID of up to 80 characters.")
    if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", value):
        raise ValueError("Evidence ID is a reserved file name.")
    return value


def utc_timestamp(value):
    if not isinstance(value, str) or ("T" not in value and " " not in value):
        raise ValueError("Use a precise UTC timestamp.")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() != timezone.utc.utcoffset(None):
        raise ValueError("Use a UTC timestamp.")
    return stamp


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def write_once(path, value):
    """Atomically publish a complete local file, or raise FileExistsError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json_bytes(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            os.link(temporary, path)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


class SnapshotStore:
    def __init__(self, data_dir):
        self.directory = Path(data_dir) / "market-snapshots"

    def save(self, snapshot):
        if type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1:
            raise ValueError("Expected MarketSnapshot v1.")
        path = self.directory / (safe_id(snapshot["snapshot_id"]) + ".json")
        try:
            write_once(path, snapshot)
        except FileExistsError:
            if path.read_bytes() != json_bytes(snapshot):
                raise ValueError("Snapshot ID already refers to different evidence.") from None

    def load(self, snapshot_id):
        snapshot = read_json(self.directory / (safe_id(snapshot_id) + ".json"))
        if (not isinstance(snapshot, dict) or snapshot.get("snapshot_id") != snapshot_id
                or type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1):
            raise ValueError("Stored evidence is not the requested MarketSnapshot v1.")
        return snapshot
