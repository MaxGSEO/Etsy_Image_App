"""Exercise the optional integration patch through Studio's normal save route."""

import gc
import json
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class IntegrationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app

        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.enterClassContext(patch.multiple(app.db, DATA_DIR=directory, DB_PATH=directory / "studio.db",
                                             OUTPUTS_DIR=directory / "outputs"))
        app.db.OUTPUTS_DIR.mkdir()
        app.db.init_db()
        cls.addClassCleanup(gc.collect)
        if "market_snapshot_id" not in app.listings.Draft.model_fields:
            raise RuntimeError("Integration checks require the patched Studio copy.")

    def test_pins_snapshot_per_revision_without_embedding_evidence(self):
        import app
        from market.storage import SnapshotStore

        snapshot_id = "large-integration-fixture"
        store = SnapshotStore(app.db.DATA_DIR)
        source = Path(__file__).parent / "examples" / "fixture.json"
        snapshot = json.loads(source.read_text(encoding="utf-8"))
        snapshot.update(snapshot_id=snapshot_id, limitations=["Evidence " * 40000])
        store.save(snapshot)

        listing_id = str(uuid.uuid4())
        path = "/api/listings/" + listing_id
        data = dict(name="Example", facts="Example", fields=dict(
            title="Example", description="Example", tags=["example"]))
        with TestClient(app.app) as client:
            self.assertEqual(client.put(path, json=data).status_code, 200)
            self.assertIsNone(client.get(path).json()["market_snapshot_id"])
            self.assertEqual(client.put(path, json=data | {
                "revision": 1, "market_snapshot_id": "does-not-exist",
            }).status_code, 422)
            self.assertEqual(client.put(path, json=data | {
                "revision": 1, "market_snapshot_id": snapshot_id, "simulation": True,
            }).status_code, 200)
            self.assertEqual(client.put(path, json=data | {"revision": 2}).status_code, 200)
            current = client.get(path).json()
            self.assertTrue(current["simulation"])
            self.assertEqual(current["market_snapshot_id"], snapshot_id)
            self.assertEqual(client.put(path, json=data | {
                "revision": 3, "market_snapshot_id": None,
            }).status_code, 200)
            self.assertIsNone(client.get(path).json()["market_snapshot_id"])

        with closing(app.db.get_conn()) as conn:
            rows = conn.execute("SELECT body FROM listing_versions WHERE id=? ORDER BY revision", (listing_id,)).fetchall()
        self.assertEqual([json.loads(row["body"])["market_snapshot_id"] for row in rows],
                         [None, snapshot_id, snapshot_id, None])
        self.assertTrue(all(len(row["body"]) < 300000 for row in rows))

    def test_research_media_is_rejected_even_if_present_in_gallery_registry(self):
        import app

        media_id = "research:" + uuid.uuid4().hex
        app.db.create_image_record(media_id, 100, 100, "Crafted QA record", "upload")
        app.db.update_review(media_id, review_status="approved")
        path = "/api/listings/" + str(uuid.uuid4())
        with TestClient(app.app) as client:
            response = client.put(path, json={
                "name": "Example", "fields": {"title": "Example", "description": "Example", "tags": ["example"]},
                "buyer_photos": [{"image_id": media_id, "original": True}],
            })
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["detail"], "Research media cannot be used in a buyer gallery.")
            self.assertEqual(client.get(path).status_code, 404)
