import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from market import replay
from market.replay import Budget, Recording, Request, replay_scrapier
from market.snapshot import capture_snapshot


STAMP = "2026-12-19T11:00:00Z"
BODY = b'{"data":{"listings":[{"listing_id":"123","title":"Temple bell with stand"}]}}'
EMPTY = b'{"data":{"listings":[]}}'


def recording(body=BODY, **changes):
    fields = dict(origin="synthetic test recording", body=body, fetched_at=STAMP, billed_pages=1, latency_ms=5)
    return Recording(**(fields | changes))


class ReplayTests(unittest.TestCase):
    def setUp(self):
        data_dir = tempfile.TemporaryDirectory()
        self.addCleanup(data_dir.cleanup)
        self.root = Path(data_dir.name)
        self.options = dict(
            market="US", locale="en-US", requests=[Request(replay.SEARCH, query="temple bell with stand")],
            budget=Budget(30, 3, 1, 1000, 10), as_of=STAMP, max_age_seconds=60,
            credentials_available=True,
        )

    def run_replay(self, recordings, **changes):
        return replay_scrapier(self.root, "test-run", recordings=recordings, **(self.options | changes))

    def test_partial_rate_limit_resumes_at_cursor_and_keeps_first_result(self):
        self.options["requests"].append(Request(replay.SEARCH, query="temple bell with stand", cursor="page2"))
        state = self.run_replay({
            0: recording(next_cursor="page2"),
            1: recording(b"rate limited", http_status=429, billed_pages=0),
        })
        self.assertEqual(state["status"], "rate_limited")
        self.assertEqual(state["next_request"]["cursor"], "page2")
        self.assertEqual(state["remaining_pages"], 1)
        self.assertEqual(state["remaining_credits"], 20)
        partial = capture_snapshot("test", seed="temple bell with stand", market="US", locale="en-US",
                                   captured_at=STAMP, replay=state)
        self.assertEqual(len(partial["offers"]), 1)
        self.assertIn("Scrapier replay stopped: rate_limited.", partial["limitations"])

        resumed = self.run_replay({1: recording(EMPTY, billed_pages=0)})
        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(resumed["paid_upstream_pages"], 1)
        self.assertEqual(resumed["retained_pages"], 2)
        self.assertEqual([row["status"] for row in resumed["attempts"]], ["ok", "rate_limited", "empty"])
        self.assertEqual(self.run_replay({}), resumed)

    def test_uncertain_billing_holds_reservation_and_disallows_retry(self):
        self.options["requests"].append(Request(replay.SEARCH, query="other"))
        state = self.run_replay({0: recording(b"{malformed", billed_pages=None), 1: recording()})
        self.assertEqual(state["status"], "billing_uncertain")
        self.assertEqual(state["reserved_credits"], 10)
        self.assertEqual(state["remaining_credits"], 20)
        self.assertIsNone(state["attempts"][0]["upstream_pages"])
        self.assertEqual(len(state["attempts"]), 1)
        self.assertEqual(self.run_replay({0: recording()}), state)

    def test_malformed_json_with_confirmed_charge_keeps_cost_and_emits_no_rows(self):
        state = self.run_replay({0: recording(b"{malformed")})
        self.assertEqual(state["status"], "malformed_response")
        self.assertEqual(state["confirmed_credits"], 10)
        self.assertEqual(state["retained_pages"], 0)
        self.assertEqual(state["next_index"], 0)

    def test_stale_or_future_cache_performs_no_dispatch(self):
        for stamp in ("2026-12-19T10:58:59Z", "2026-12-19T11:00:01Z"):
            with self.subTest(stamp=stamp):
                state = self.run_replay({0: recording(fetched_at=stamp)})
                self.assertEqual(state["status"], "stale_cache")
                self.assertEqual(state["attempts"], [])
                self.assertEqual(state["remaining_credits"], 30)
        self.assertEqual(self.run_replay({0: recording()})["status"], "complete")

    def test_missing_credentials_and_recording_perform_no_dispatch(self):
        state = self.run_replay({0: recording()}, credentials_available=False)
        self.assertEqual(state["status"], "missing_credentials")
        self.assertEqual(state["attempts"], [])
        state = self.run_replay({})
        self.assertEqual(state["status"], "missing_recording")
        self.assertEqual(state["remaining_credits"], 30)

    def test_credit_exhaustion_keeps_retained_results(self):
        self.options["budget"] = Budget(10, 2, 1, 1000, 10)
        self.options["requests"].append(Request(replay.SEARCH, query="other"))
        state = self.run_replay({0: recording(), 1: recording()})
        self.assertEqual(state["estimate"]["planned_credits"], 20)
        self.assertEqual(state["status"], "budget_exhausted")
        self.assertEqual(state["retained_pages"], 1)
        self.assertEqual(state["remaining_credits"], 0)
        self.assertEqual(state["next_request"]["query"], "other")

    def test_page_cap_counts_dispatch_even_with_a_confirmed_zero_charge(self):
        self.options["budget"] = Budget(20, 1, 1, 1000, 10)
        self.options["requests"].append(Request(replay.SEARCH, query="other"))
        state = self.run_replay({0: recording(billed_pages=0), 1: recording()})
        self.assertEqual(state["status"], "budget_exhausted")
        self.assertEqual(state["paid_upstream_pages"], 0)
        self.assertEqual(state["retained_pages"], 1)
        self.assertEqual(state["remaining_credits"], 20)

    def test_detail_cap_and_elapsed_cap(self):
        self.options["requests"] = [Request(replay.DETAIL, listing_id="123"),
                                    Request(replay.REVIEWS, listing_id="123")]
        detail = recording(b'{"data":{"listing":{"listing_id":123}}}')
        state = self.run_replay({0: detail})
        self.assertEqual(state["status"], "detail_limit")
        self.assertEqual(state["remaining_detail_requests"], 0)
        with tempfile.TemporaryDirectory() as directory:
            self.root = Path(directory)
            state = self.run_replay({0: recording(latency_ms=1001)})
        self.assertEqual(state["status"], "elapsed_limit")
        self.assertEqual(state["attempts"], [])

    def test_sampled_page_and_unexpected_cursor(self):
        self.assertEqual(self.run_replay({0: recording(next_cursor="more")})["status"], "sampled")
        self.options["requests"].append(Request(replay.SEARCH, query="temple bell with stand", cursor="expected"))
        with tempfile.TemporaryDirectory() as directory:
            self.root = Path(directory)
            state = self.run_replay({0: recording(next_cursor="wrong")})
        self.assertEqual(state["status"], "cursor_mismatch")
        self.assertEqual(state["retained_pages"], 1)

    def test_simulated_crash_after_reservation_holds_budget_on_reload(self):
        write = replay.write_once

        def interrupted(path, state):
            if state["attempts"] and state["attempts"][-1]["status"] == "ok":
                raise OSError("Simulated interruption before reconciliation.")
            return write(path, state)

        with patch.object(replay, "write_once", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.run_replay({0: recording()})
        restarted = self.run_replay({0: recording()})
        self.assertEqual(restarted["status"], "reserved")
        self.assertEqual(restarted["reserved_credits"], 10)
        self.assertEqual(restarted["attempts"][0]["status"], "reserved")

    def test_persisted_plan_cannot_be_changed(self):
        self.run_replay({})
        with self.assertRaisesRegex(ValueError, "plan differs"):
            self.run_replay({}, budget=Budget(100, 10, 10, 1000, 10))

    def test_unknown_schema_or_mismatched_detail_id_is_a_partial_failure(self):
        self.options["requests"] = [Request(replay.DETAIL, listing_id="123")]
        for body in (b'{"listings":[]}', b'{"data":{"listing":{"listing_id":"456"}}}'):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as directory:
                self.root = Path(directory)
                state = self.run_replay({0: recording(body)})
                self.assertEqual(state["status"], "malformed_response")
                self.assertEqual(state["retained_pages"], 0)
