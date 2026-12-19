"""Rebuild checked-in synthetic POD replays with explicit evidence origins."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAPTURE = "2026-12-19T10:00:00Z"


def offer(remote_id, shop, title, *, included=True, reviews=None):
    return dict(marketplace="etsy", remote_id=remote_id, shop=shop, title=title,
                url=f"https://etsy.example/listing/{remote_id}", matched_query_ids=["seed"], observed_at=CAPTURE,
                position=int(remote_id) - 100000,
                price={"amount": "24.95", "currency": "USD", "basis": "displayed"},
                currency="USD", price_basis="displayed", reviews=reviews,
                inclusion=dict(decision="include" if included else "exclude",
                               reason="Physical POD candidate" if included else "Downloadable digital file"),
                media_ids=["research-garden-1"] if remote_id == "100001" else [])


def observe(remote_id, text, source, *, strength="direct", product_type="T-shirt", language="en",
            season="Spring", theme="Gardening"):
    origin = {"artwork_ocr": "Synthetic artwork OCR", "artwork_text_free": "Synthetic artwork inspection",
              "seller_title": "Synthetic Etsy title", "listing_tag": "Synthetic Etsy tag",
              "inferred_theme": "Analyst theme annotation"}[source]
    return dict(remote_id=remote_id, source=source, text=text, strength=strength, observed_at=CAPTURE,
                origin=origin, product_type=product_type, season=season, language=language, theme=theme)


def scan(key, seed, offers, observations, run_state="complete", credits=20):
    media = [dict(media_id="research-garden-1", source_url="https://cdn.invalid/research-garden-1.png",
                  attribution="Synthetic research reference", captured_at=CAPTURE,
                  usage_status="research_only", expires_at=None)] if any(row["media_ids"] for row in offers) else []
    return dict(snapshot=dict(schema_version=1, snapshot_id=key, market="US", locale="en-US",
                              captured_at=CAPTURE, seed=seed, source_runs=[
                                  dict(source="synthetic Etsy replay", status=run_state, upstream_pages=0)],
                              terms=[dict(phrase=seed, key=seed, source="synthetic",
                                          intent="Theme", observed_date=CAPTURE[:10],
                                          searches=None, raw_searches="Unknown", clicks=None, ctr=None,
                                          competition=None, measurement_basis="fixture",
                                          missing_reason="unavailable")],
                              offers=offers, media=media,
                              limitations=["Synthetic POD observations. No demand or sales inference."],
                              cost=dict(credits=0, usd="0.00")),
                query=seed, collection_limits=dict(credits=20, offers=100), remaining_budget=dict(credits=credits),
                run_state=run_state, occurrences=observations)


def write(name, payload):
    (HERE / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main():
    shirt = offer("100001", "Terrace Fiction", "Gardening T-shirt with watering can", reviews={"count": 0})
    second = offer("100002", "Terrace Fiction", "Plant keeper tee")
    text_free = offer("100003", "Leaf Fiction", "Text-free seed packet shirt")
    digital = offer("100004", "Digital Fiction", "Gardening slogan SVG download", included=False)
    write("garden", scan("pod-garden-a", "gardening shirt", [shirt, second, text_free, digital], [
        observe("100001", "Dew Bef0re The Doorbell", "artwork_ocr", strength="uncertain"),
        observe("100001", shirt["title"], "seller_title"),
        observe("100001", "garden gifts", "listing_tag"),
        observe("100001", "Gardening", "inferred_theme", strength="inferred"),
        observe("100002", " ROOTS  AT DAWN ", "artwork_ocr"),
        observe("100003", None, "artwork_text_free", language="und"),
        observe("100004", digital["title"], "seller_title", product_type="Digital file"),
    ]))
    write("overlap", scan("pod-garden-b", "gardener gift", [shirt, second], [
        observe("100001", "Dew Bef0re The Doorbell", "artwork_ocr", strength="uncertain"),
        observe("100002", "roots at dawn", "artwork_ocr"),
    ]))
    write("exhausted", scan("pod-exhausted", "other garden seed", [], [], "exhausted", credits=0))
    write("empty", scan("pod-empty", "unmatched garden seed", [], [], "empty"))
    write("failed", scan("pod-failed", "failure replay seed", [], [], "failed"))


if __name__ == "__main__":
    main()
