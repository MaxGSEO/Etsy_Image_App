import json
import unittest
from pathlib import Path


EXAMPLES = Path(__file__).resolve().parents[2] / "qa" / "04-market-data" / "examples"


def example(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


class ExampleTests(unittest.TestCase):
    def test_evidence_and_query_links(self):
        for name in ("fixture.json", "elephant-fixture.json"):
            with self.subTest(name=name):
                snapshot = example(name)
                self.assertEqual(snapshot["schema_version"], 1)
                runs = {row["run_id"] for row in snapshot["source_runs"]}
                queries = {row["query_id"] for row in snapshot["queries"]}
                for row in snapshot["terms"] + snapshot["offers"]:
                    self.assertIn(row["source_run_id"], runs)
                for row in snapshot["offers"]:
                    self.assertIsInstance(row["remote_id"], str)
                    self.assertIsInstance(row["price"], str)
                    self.assertTrue(set(row["matched_query_ids"]) <= queries)

    def test_historical_precision_and_pending_relevance(self):
        snapshot = example("elephant-fixture.json")
        self.assertIsNone(snapshot["captured_at"])
        self.assertIsNone(snapshot["cost"])
        self.assertEqual(len(snapshot["terms"]), 13)
        self.assertEqual(len(snapshot["offers"]), 5)
        self.assertTrue(all(row["inclusion"] == "pending review" for row in snapshot["offers"]))
        self.assertTrue(all(row["observed_at"] is None for row in snapshot["offers"]))
        terms = {row["key"]: row for row in snapshot["terms"]}
        self.assertEqual(terms["elephant figurine"]["raw_searches"], "< 20")
        self.assertIsNone(terms["elephant figurine"]["searches"])

    def test_synthetic_unknown_with_no_offers(self):
        snapshot = example("fixture.json")
        self.assertEqual(snapshot["offers"], [])
        self.assertEqual(snapshot["cost"]["credits"], 0)
        self.assertEqual(snapshot["source_runs"][0]["status"], "partial")
        self.assertEqual(snapshot["terms"][0]["raw_searches"], "Unknown")
        self.assertIsNone(snapshot["terms"][0]["searches"])
