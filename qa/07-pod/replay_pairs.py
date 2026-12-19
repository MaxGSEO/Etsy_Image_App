"""Exercise the POD HTTP boundary on the private recordings without provider calls."""
import os
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

QA = Path(__file__).resolve().parent
sys.path.insert(0, str(QA.parents[1]))
os.environ["DATA_DIR"] = str(QA / "run" / ("pairs-" + uuid4().hex))
from offline_app import app
from compare_live import IDS, read
from fastapi.testclient import TestClient
from market.providers import APIFY_DETAIL, SCRAPIER_DETAIL, provider_snapshot

BASE = "/api/listings/pod"
products = [read("scr-" + key)["data"]["product"] for key in IDS]
with TestClient(app) as client:
    for provider, src, rows in [("apify", APIFY_DETAIL, read("canonical-items")),
                                ("scrapier", SCRAPIER_DETAIL, products)]:
        run = dict(source=src, run_id=provider, fetched_at=read("canonical-final")["finishedAt"]
                   if provider == "apify" else max(p["scraped_at"] for p in products), status="replay")
        snap = provider_snapshot(provider + "-recorded", run, rows, "gardening shirt", {}, IDS)
        plan = dict(provider=provider, keyword="gardening shirt", urls=[p["url"] for p in products])
        plan.update(dict(max_usd="0.02") if provider == "apify" else dict(max_credits=50))
        with patch("pod.routes.acquire", return_value=snap):
            result = client.post(BASE + "/provider-search", json=plan)
            result.raise_for_status()
            search = result.json()
        assert all(row["image"] and not row["excluded"] for row in search["products"])
        selected = [row["remote_id"] for row in search["products"]]
        assert sorted(selected) == sorted(IDS)
        response = client.post(BASE + "/opportunities", json=dict(
            search_id=search["search_id"], listings=selected, buyer_group="Gardeners",
            theme="Gardening", test="Compare designs"))
        response.raise_for_status()
        saved = response.json()
        assert saved["products"] == saved["shops"] == 5
        assert client.get(BASE + "/explore/" + search["search_id"]).json() == search
        print(provider, "5 listings, 5 preview URLs, 5 shops, saved and reopened")
    assert len(client.get(BASE + "/opportunities").json()["items"]) == 2
