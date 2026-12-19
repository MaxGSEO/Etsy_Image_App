import json
import runpy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from market.replay import SEARCH, Budget, Recording, Request, replay_scrapier
from market.snapshot import capture_snapshot
from market.storage import SnapshotStore
from research import Evidence, Keyword, Offer


ROOT = Path(__file__).resolve().parents[2]
run_example = runpy.run_path(str(ROOT / "qa" / "04-market-data" / "replay_example.py"))["run_example"]


class SnapshotTests(unittest.TestCase):
    def test_examples_cover_all_operations_and_families(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot, state = run_example(directory)
            saved = SnapshotStore(directory).load("synthetic-five-families")
        expected = ROOT / "qa" / "04-market-data" / "examples" / "synthetic-five-families.json"
        self.assertEqual(saved, snapshot)
        self.assertEqual(snapshot, json.loads(expected.read_text(encoding="utf-8")))
        self.assertEqual(len(snapshot["offers"]), 10)
        self.assertEqual(sum(row["inclusion"] == "pending review" for row in snapshot["offers"]), 5)
        self.assertEqual({row["item_type"] for row in snapshot["offers"] if row["inclusion"] == "excluded"},
                         {"digital", "component", "different package", "supplies"})
        self.assertEqual(state["paid_upstream_pages"], 10)
        self.assertEqual(state["retained_pages"], 11)
        self.assertEqual(state["confirmed_credits"], 100)
        self.assertEqual(snapshot["cost"]["credits"], 0)
        self.assertEqual(len({row["operation"] for row in snapshot["source_runs"]}), 6)
        self.assertEqual(snapshot["terms"][0]["measurement_basis"], "Autocomplete suggestion")
        self.assertIsNone(snapshot["terms"][0]["searches"])

    def test_dedup_retains_positions_currency_and_missing_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot, _ = run_example(directory)
        offers = {row["remote_id"]: row for row in snapshot["offers"]}
        elephant = offers["8001"]
        self.assertEqual(len(elephant["matched_query_ids"]), 2)
        self.assertEqual(len(elephant["observations"]), 5)
        self.assertEqual(elephant["observations"][1]["position"], 4)
        self.assertEqual(elephant["observations"][1]["price"], "29.50")
        self.assertEqual(elephant["observations"][3]["review_evidence"][0]["observed_rating"], 5)
        self.assertEqual(len(elephant["media_ids"]), 2)
        self.assertTrue(all(row["media_id"].startswith("research:") and row["usage_status"] == "research_only"
                            for row in snapshot["media"]))
        self.assertEqual((offers["8003"]["currency"], offers["8003"]["price"], offers["8003"]["price_max"]),
                         ("EUR", "41.75", "68.25"))
        self.assertIsNone(offers["8003"]["tags"])
        self.assertIn("media_ids", offers["8003"]["missing_reason"])
        self.assertEqual(offers["8005"]["tags"], [])
        self.assertEqual(offers["8005"]["media_ids"], [])
        self.assertEqual(offers["8007"]["review_evidence"], {"observed_count": 0})

    def test_rejected_id_and_invalid_fields_are_reported_as_loss(self):
        stamp = "2026-12-19T11:00:00Z"
        body = b"""{"data":{"listings":[
          {"listing_id":null,"title":"Unidentified"},
          {"listing_id":"0012","price":"8.00","price_max":"3.00","price_basis":"variant range",
           "currency":"$","tags":"broken","image_urls":["invalid-url"]}
        ]}}"""
        with tempfile.TemporaryDirectory() as directory:
            state = replay_scrapier(
                directory, "invalid", market="US", locale="en-US",
                requests=[Request(SEARCH, query="bell")], budget=Budget(10, 1, 0, 1000, 10),
                recordings={0: Recording("synthetic malformed fields", body, stamp, billed_pages=1)},
                as_of=stamp, max_age_seconds=60, credentials_available=True,
            )
        snapshot = capture_snapshot("invalid", seed="bell", market="US", locale="en-US",
                                    captured_at=stamp, replay=state)
        self.assertEqual(len(snapshot["offers"]), 1)
        offer = snapshot["offers"][0]
        self.assertEqual((offer["remote_id"], offer["raw_listing_id"]), ("12", "0012"))
        self.assertIsNone(offer["price"])
        self.assertIsNone(offer["price_max"])
        self.assertIsNone(offer["currency"])
        self.assertIsNone(offer["tags"])
        self.assertEqual(offer["missing_reason"]["price"], "invalid_or_incomplete_range")
        self.assertEqual(offer["missing_reason"]["tags"], "invalid_or_unsupported")
        self.assertEqual(snapshot["media"], [])
        self.assertIn("scrapier-1: 1 rows lacked a valid Etsy listing ID.", snapshot["limitations"])

    def test_legacy_erank_snapshot_preserves_raw_missing_and_zero(self):
        saved = Evidence(
            source="eRank", date="2026-12-18",
            keywords=[Keyword(phrase=" Teak  Elephant ", searches="< 20", competition="1,234",
                              clicks="0", ctr="Unknown", checked_on="2026-12-18")],
            offers=[Offer(listing_id=72, shop="Example", title="Teak Elephant SVG", price="19.00 THB",
                          query="teak elephant · #3")],
        )
        original = saved.model_dump()
        snapshot = capture_snapshot("saved", seed="teak elephant", market="US", locale="en-US",
                                    captured_at=None, evidence=saved, evidence_origin="synthetic legacy save")
        term = snapshot["terms"][0]
        self.assertEqual(term["key"], "teak elephant")
        self.assertEqual(term["competition"], 1234)
        self.assertEqual(term["clicks"], 0)
        self.assertNotIn("clicks", term["missing_reason"])
        self.assertEqual(term["raw_searches"], "< 20")
        self.assertIsNone(term["searches"])
        self.assertEqual(term["missing_reason"]["ctr"], "Unknown")
        self.assertIsNone(snapshot["cost"])
        offer = snapshot["offers"][0]
        self.assertEqual(offer["remote_id"], "72")
        self.assertEqual(offer["currency"], "THB")
        self.assertEqual(offer["position"], 3)
        self.assertEqual(offer["inclusion"], "pending review")
        self.assertEqual(offer["missing_reason"]["observed_at"], "date_precision_only")
        self.assertEqual(original, saved.model_dump())

    def test_analyst_note_changes_only_a_new_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot, state = run_example(directory)
            store = SnapshotStore(directory)
            corrected = capture_snapshot(
                "analyst-review", seed=snapshot["seed"], market="US", locale="en-US", captured_at=snapshot["captured_at"],
                replay=state, decisions={"8001": dict(inclusion="included", note="Same package contents.", analyst="reviewer")},
            )
            store.save(corrected)
            self.assertEqual(store.load(snapshot["snapshot_id"])["offers"][0]["inclusion"], "pending review")
            self.assertEqual(store.load("analyst-review")["offers"][0]["reason"], "Same package contents.")

    def test_storage_is_immutable_under_concurrent_saves_and_oversize_draft_evidence(self):
        snapshot = {"schema_version": 1, "snapshot_id": "test-snapshot",
                    "limitations": ["x" * 300001], "cost": {"credits": 0}}
        with tempfile.TemporaryDirectory() as directory:
            store = SnapshotStore(directory)
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(store.save, [snapshot] * 8))
            self.assertEqual(store.load("test-snapshot"), snapshot)
            with self.assertRaisesRegex(ValueError, "different evidence"):
                store.save(snapshot | {"limitations": []})
            with self.assertRaisesRegex(ValueError, "different evidence"):
                store.save(snapshot | {"cost": {"credits": False}})
            with self.assertRaises(ValueError):
                store.load("../studio")
            self.assertEqual(len(list((Path(directory) / "market-snapshots").iterdir())), 1)
