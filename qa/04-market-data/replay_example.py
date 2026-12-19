"""Produce the synthetic example entirely from versioned local recordings."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from market.replay import Budget, Recording, Request, replay_scrapier
from market.snapshot import capture_snapshot
from market.storage import SnapshotStore


def run_example(data_dir):
    source = Path(__file__).parent / "examples" / "scrapier-replay-input.json"
    replay_input = json.loads(source.read_text(encoding="utf-8"))
    rows = replay_input["recordings"]
    state = replay_scrapier(
        data_dir, "five-families", market=replay_input["market"], locale=replay_input["locale"],
        requests=[Request(**row["request"]) for row in rows], budget=Budget(**replay_input["budget"]),
        as_of=replay_input["fetched_at"], max_age_seconds=86400, credentials_available=True,
        recordings={
            index: Recording(
                origin=f"{source.name}#/recordings/{index}/body",
                body=json.dumps(row["body"], ensure_ascii=False).encode("utf-8"),
                fetched_at=replay_input["fetched_at"], billed_pages=row["billed_pages"],
                latency_ms=row["latency_ms"],
            )
            for index, row in enumerate(rows)
        },
    )
    if state["status"] != "complete":
        raise RuntimeError(f"Unexpected example status: {state['status']}")
    snapshot = capture_snapshot(
        "synthetic-five-families", seed="teak elephant figurine", market=state["market"], locale=state["locale"],
        captured_at=replay_input["fetched_at"], replay=state,
    )
    SnapshotStore(data_dir).save(snapshot)
    return snapshot, state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Isolated directory for replay state and the captured snapshot")
    args = parser.parse_args()
    snapshot, state = run_example(args.data_dir)
    print(json.dumps({
        "snapshot_id": snapshot["snapshot_id"], "status": state["status"],
        "offers": len(snapshot["offers"]), "terms": len(snapshot["terms"]), "media": len(snapshot["media"]),
        "paid_upstream_pages": state["paid_upstream_pages"], "retained_pages": state["retained_pages"],
        "modeled_credits": state["confirmed_credits"], "actual_credits": snapshot["cost"]["credits"],
    }, indent=2))
