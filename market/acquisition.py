"""Explicit, capped Etsy requests. Reopening a plan only reads its recorded run."""

import hashlib
import json
import os
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal

import db
from market.providers import APIFY_DETAIL, APIFY_SEARCH, SCRAPIER_DETAIL, listing_url, provider_snapshot
from market.storage import SnapshotStore, read_json, write_once


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["apify", "scrapier"]
    keyword: str = Field(min_length=1, max_length=40, pattern=r"\w")
    urls: list[str] = Field(default_factory=list, max_length=5)
    max_usd: Literal["0.06", "0.02"] | None = None
    max_credits: int | None = Field(default=None, ge=10, le=50)

    @model_validator(mode="after")
    def check(self):
        ids = [listing_url(url, require_slug=self.provider == "apify").split("/")[4] for url in self.urls]
        if len(set(ids)) != len(ids):
            raise ValueError("Use a single canonical Etsy URL for each product.")
        if self.provider == "scrapier":
            if not self.urls or self.max_credits != 10 * len(ids) or self.max_usd is not None:
                raise ValueError("Confirm the Scrapier estimate of 10 credits per listing.")
        elif self.max_usd != ("0.02" if self.urls else "0.06") or self.max_credits is not None:
            raise ValueError("Confirm the Apify run limit.")
        return self

    def identity(self):
        # Reordering URLs or editing their slugs must not trigger another charge.
        targets = sorted(url.split("/")[4] for url in self.urls) or [self.keyword.casefold()]
        digest = hashlib.sha256(json.dumps(["detail" if self.urls else "search", targets]).encode()).hexdigest()[:32]
        return f"{self.provider}-{datetime.now(timezone.utc):%Y%m%d}-{digest}"


def apify_input(plan):
    if plan.urls:
        return APIFY_DETAIL, {"directs": plan.urls}
    return APIFY_SEARCH, {"query": plan.keyword, "maxItems": 5}


def apify(client, plan, folder, first):
    actor, body = apify_input(plan)
    root = "https://api.apify.com/v2"
    receipt = folder / "actor.json"
    if first:
        response = client.post(f"{root}/acts/{actor.replace('/', '~')}/runs", json=body,
                               params={"timeout": 150, "maxTotalChargeUsd": plan.max_usd})
        response.raise_for_status()
        run_id = response.json()["data"]["id"]
        write_once(receipt, {"id": run_id})
    if not receipt.exists():
        raise HTTPException(409, "Apify start is unresolved. Check the provider run before making a new request.")
    run_id = read_json(receipt)["id"]
    response = client.get(f"{root}/actor-runs/{run_id}")
    response.raise_for_status()
    run = response.json()["data"]
    if run["status"] in ("READY", "RUNNING", "TIMING-OUT", "ABORTING"):
        raise HTTPException(409, f"Apify {run_id} is running. Check this search again to retrieve the same run.")
    cost = {"usd": run.get("usageTotalUsd"), "limit_usd": plan.max_usd, "credits": None}
    info = dict(source=actor, run_id=run_id, status=run["status"], fetched_at=run["finishedAt"])
    if run["status"] != "SUCCEEDED":
        return info, [], cost
    response = client.get(f"{root}/datasets/{run['defaultDatasetId']}/items",
                          params={"limit": len(plan.urls) or 5})
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Invalid Apify dataset.")
    return info, rows, cost


def scrapier(client, plan, folder, first):
    if not first:
        raise HTTPException(409, "Scrapier outcome is unresolved. Check the provider before dispatching again.")
    rows = []
    attempts = []
    for url in plan.urls:
        listing_id = url.split("/")[4]
        response = client.get(f"https://api.scrapier.io/api/v2/{SCRAPIER_DETAIL}/",
                              params=dict(urls=url, country="US", currency="USD", language="en-US"))
        attempts.append({"listing_id": listing_id, "status": response.status_code})
        write_once(folder / f"attempt-{listing_id}.json", attempts[-1])
        if not response.is_success:
            break
        product = response.json()["data"]["product"]
        if str(product.get("listing_id")) != listing_id:
            raise ValueError("Unexpected product.")
        rows.append(product)
    status = "complete" if len(rows) == len(plan.urls) else "partial" if rows else "failed"
    return (dict(source=SCRAPIER_DETAIL, run_id=folder.name, status=status, fetched_at=db._now_iso(),
                 attempts=attempts), rows,
            dict(usd=None, credits=None, estimated_credits=len(rows) * 10, limit_credits=plan.max_credits))


def acquire(plan):
    key = plan.identity()
    folder = db.DATA_DIR / "pod-runs" / key
    store = SnapshotStore(db.DATA_DIR)
    try:
        return store.load(key)
    except FileNotFoundError:
        pass
    use_apify = plan.provider == "apify"
    credential = os.getenv("APIFY_TOKEN" if use_apify else "SCRAPIER_API_KEY")
    if not credential:
        raise HTTPException(409, "This research provider is not configured.")
    first = True
    try:
        write_once(folder / "plan.json", plan.model_dump())
    except FileExistsError:
        first = False
        plan = Plan.model_validate(read_json(folder / "plan.json"))
    headers = {"Authorization": "Bearer " + credential} if use_apify else {"X-API-Key": credential}
    try:
        with httpx.Client(headers=headers, timeout=25, follow_redirects=False) as client:
            run, rows, cost = (apify if use_apify else scrapier)(client, plan, folder, first)
        run["query"] = plan.keyword
        expected = [url.split("/")[4] for url in plan.urls]
        snapshot = provider_snapshot(key, run, rows, plan.keyword, cost, expected or None)
        store.save(snapshot)
        return snapshot
    except (httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise HTTPException(502, "Provider response unavailable. Check the recorded run before retrying.") from exc
