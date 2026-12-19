"""Offline replay of the paired December sample. No credentials or network required."""
import json
import sys
from pathlib import Path

QA = Path(__file__).resolve().parent
sys.path.insert(0, str(QA.parents[1]))
from market.providers import APIFY_DETAIL, SCRAPIER_DETAIL, provider_snapshot
from pod.library import Snapshot

IDS = ["4563480570", "4482265356", "1632130828", "1821515508", "1740863397"]


def read(name):
    return json.loads((QA / "run" / "pod2b" / (name + ".json")).read_text(encoding="utf8"))


def replay(source, rows, run_id, timestamp):
    snapshot = provider_snapshot("comparison", dict(source=source, run_id=run_id, fetched_at=timestamp),
                                 rows, "gardening shirt", {}, IDS)
    Snapshot.model_validate(snapshot)
    if snapshot["limitations"] or len(rows) != len(IDS):
        raise ValueError(snapshot["limitations"])
    media = {m["media_id"]: m["source_url"] for m in snapshot["media"]}
    results = {}
    for offer in snapshot["offers"]:
        fields = offer["provider_fields"]
        results[offer["remote_id"]] = dict(
            shop=offer["shop"], shop_id=fields["shop_id"], price=offer["price"], currency=offer["currency"],
            original_price=fields["original_price"], reviews=offer["review_evidence"],
            tags=len(offer["tags"] or []), favorites=fields["favorites"],
            images={media[mid] for mid in offer["media_ids"]}, variants=bool(fields["variants"]),
            shop_age=fields["shop_age"], review_highlights=len(fields["review_highlights"] or []),
            ships_from=fields["country_shipping_from"], delivery_days=[fields["delivery_days_min"],
            fields["delivery_days_max"]], delivery_estimate=fields["delivery_estimate"],
            shipping_cost=fields["shipping_cost"], shipping_currency=fields["shipping_currency"])
    return results


def compare():
    runs = [{**{key: run[key] for key in ("id", "status", "finishedAt")},
             "usageTotalUsd": round(run["usageTotalUsd"], 6)}
            for run in map(read, ["ap-final", "canonical-final", "keyword-final"])]
    products = [read("scr-" + key)["data"]["product"] for key in IDS]
    a = replay(APIFY_DETAIL, read("canonical-items"), runs[1]["id"], runs[1]["finishedAt"])
    b = replay(SCRAPIER_DETAIL, products, "scrapier-sample", max(p["scraped_at"] for p in products))
    paired = []
    for key in IDS:
        left, right = a[key], b[key]
        same_images = left["images"] == right["images"]
        for row in (left, right):
            row["images"] = len(row["images"])
        paired.append(dict(listing_id=key, same_image_urls=same_images, apify=left, scrapier=right))
    return dict(keyword="gardening shirt", market="US", apify_runs=runs, pairs=paired)


if __name__ == "__main__":
    target = QA / "evidence" / "pod2b-comparison.json"
    target.write_bytes((json.dumps(compare(), indent=2) + "\n").encode())
