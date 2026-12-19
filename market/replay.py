"""Budgeted Scrapier replay. Recorded bytes are the only acquisition input."""

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from market.snapshot import remote_id, text
from market.storage import read_json, safe_id, utc_timestamp, write_once


SEARCH = "etsy-search-by-keyword"
DETAIL = "etsy-product-info-by-url"
REVIEWS = "etsy-product-reviews"
SUGGESTIONS = "etsy-search-suggestions"
SHOP = "etsy-shop-products"
SIMILAR = "etsy-similar-products"
OPERATIONS = {SEARCH, DETAIL, REVIEWS, SUGGESTIONS, SHOP, SIMILAR}
DETAIL_OPERATIONS = {DETAIL, REVIEWS}
RETRYABLE = {"rate_limited", "stale_cache", "missing_recording", "missing_credentials",
             "malformed_response", "provider_failure", "pending"}


@dataclass(frozen=True)
class Request:
    operation: str
    query: str | None = None
    cursor: str | None = None
    listing_id: str | None = None
    shop: str | None = None

    def __post_init__(self):
        if self.operation not in OPERATIONS:
            raise ValueError("Unknown Scrapier replay operation.")
        if self.operation in {SEARCH, SUGGESTIONS} and not text(self.query):
            raise ValueError("Search and suggestions require a query.")
        if self.operation in {DETAIL, REVIEWS, SIMILAR} and not remote_id(self.listing_id):
            raise ValueError("Operation requires an Etsy listing ID.")
        if self.operation == SHOP and not text(self.shop):
            raise ValueError("Shop products requires a shop.")
        if self.cursor is not None and not text(self.cursor):
            raise ValueError("A replay cursor must be a nonempty string.")


@dataclass(frozen=True)
class Budget:
    credits: int
    pages: int
    detail_requests: int
    elapsed_ms: int
    credits_per_page: int

    def __post_init__(self):
        if any(type(value) is not int or value < 0 for value in asdict(self).values()):
            raise ValueError("Replay budget limits must be nonnegative integers.")
        if not self.credits_per_page:
            raise ValueError("Supply an explicit simulated per-page credit estimate.")


@dataclass(frozen=True)
class Recording:
    origin: str
    body: bytes
    fetched_at: str
    http_status: int = 200
    billed_pages: int | None = None
    latency_ms: int = 0
    next_cursor: str | None = None

    def __post_init__(self):
        if not text(self.origin) or not isinstance(self.body, bytes):
            raise ValueError("A recording needs an origin and raw response bytes.")
        utc_timestamp(self.fetched_at)
        if type(self.http_status) is not int or not 100 <= self.http_status <= 599:
            raise ValueError("Invalid recorded HTTP status.")
        if type(self.latency_ms) is not int or self.latency_ms < 0:
            raise ValueError("Invalid recorded latency.")
        if self.next_cursor is not None and not text(self.next_cursor):
            raise ValueError("Invalid recorded continuation cursor.")


def estimate(requests, budget):
    """Worst-case estimate under the one-upstream-page-per-request replay contract."""
    planned = len(requests)
    return {
        "provider": "Scrapier", "basis": "synthetic replay estimate",
        "planned_requests": planned, "planned_upstream_pages": planned,
        "planned_detail_requests": sum(req.operation in DETAIL_OPERATIONS for req in requests),
        "credits_per_page": budget.credits_per_page, "planned_credits": planned * budget.credits_per_page,
        "cap": asdict(budget),
    }


def parse_recording(request, body):
    def invalid_constant(_):
        raise ValueError("Nonfinite JSON number.")

    data = json.loads(body, parse_float=str, parse_constant=invalid_constant)["data"]
    operation = request.operation
    if not isinstance(data, dict):
        raise ValueError("Recorded envelope must contain an object.")
    if operation == SUGGESTIONS:
        entries = data["suggestions"]
        if not isinstance(entries, list) or not all(isinstance(row, dict) and text(row.get("query")) for row in entries):
            raise ValueError("Malformed recorded suggestions.")
        return {"suggestions": [row["query"] for row in entries]}
    if operation == DETAIL:
        if "product" in data and isinstance(data["product"], dict):
            from market.providers import normalize_product
            listing = normalize_product(data["product"], DETAIL)
        else:
            listing = data["listing"]
        if not isinstance(listing, dict) or remote_id(listing.get("listing_id")) != remote_id(request.listing_id):
            raise ValueError("Recorded detail ID differs from the requested listing.")
        entries = [listing]
    elif operation == REVIEWS:
        if remote_id(data.get("listing_id")) != remote_id(request.listing_id):
            raise ValueError("Recorded review ID differs from the requested listing.")
        reviews = data["reviews"]
        if not isinstance(reviews, list) or not all(isinstance(row, dict) for row in reviews):
            raise ValueError("Malformed recorded reviews.")
        entries = [{"listing_id": request.listing_id, "review_evidence": reviews}]
    else:
        entries = data["listings"]
    if not isinstance(entries, list) or not all(isinstance(row, dict) for row in entries):
        raise ValueError("Malformed recorded listing rows.")
    # Query attribution comes from the request, or a deliberately unscoped request.
    items = [{key: value for key, value in row.items() if key not in {"query", "exclusion", "observed_date"}}
             for row in entries]
    return {"items": items}


def next_request(requests, index):
    return asdict(requests[index]) if index < len(requests) else None


def continuation_matches(requests, index, cursor):
    current = asdict(requests[index])
    following = next_request(requests, index + 1)
    if cursor is not None and cursor == current["cursor"]:
        return False
    if not following:
        return True
    same_chain = all(following[key] == current[key] for key in current if key != "cursor")
    if same_chain:
        return cursor is not None and following["cursor"] == cursor
    return following["cursor"] is None


def replay_scrapier(data_dir, run_id, *, market, locale, requests, budget, recordings,
                    as_of, max_age_seconds, credentials_available):
    """Walk a fixed local plan and persist state before consuming each recording.

    Recordings are keyed by zero-based request index. A retry may replace the
    pending recording after a reconciled stop. An unresolved reservation
    cannot be retried by this runner.
    """
    if not requests or requests[0].cursor is not None or len(set(requests)) != len(requests):
        raise ValueError("Replay requires unique requests and an initial request without a cursor.")
    if type(max_age_seconds) is not int or max_age_seconds < 0:
        raise ValueError("Replay requires a nonnegative cache age limit.")
    as_of = utc_timestamp(as_of)
    folder = Path(data_dir) / "market-replays" / safe_id(run_id)
    plan = {
        "market": market, "locale": locale, "requests": [asdict(request) for request in requests],
        "budget": asdict(budget), "max_age_seconds": max_age_seconds,
    }

    def commit(state):
        nonlocal revision
        revision += 1
        try:
            write_once(folder / f"{revision:012}.json", state)
        except FileExistsError:
            raise RuntimeError("Replay checkpoint changed. Reload before continuing.") from None

    latest = max(folder.glob("[0-9]" * 12 + ".json"), default=None)
    revision = int(latest.stem) if latest else -1
    if latest:
        state = read_json(latest)
        if state["plan"] != plan:
            raise ValueError("Replay plan differs from the persisted reservation.")
    else:
        state = {
            "market": market, "locale": locale, "plan": plan, "estimate": estimate(requests, budget),
            "status": "pending", "next_index": 0, "next_request": next_request(requests, 0),
            "remaining_credits": budget.credits, "confirmed_credits": 0, "reserved_credits": 0,
            "remaining_pages": budget.pages, "paid_upstream_pages": 0, "retained_pages": 0,
            "remaining_detail_requests": budget.detail_requests, "elapsed_ms": 0, "attempts": [],
        }
        commit(state)
    if state["status"] not in RETRYABLE:
        return state

    call_started = time.monotonic()
    simulated_ms = state["elapsed_ms"]

    def stop(status):
        if state["status"] != status:
            state["status"] = status
            commit(state)
        return state

    while state["next_index"] < len(requests):
        index = state["next_index"]
        request = requests[index]
        if not credentials_available:
            return stop("missing_credentials")
        if state["remaining_pages"] == 0 or state["remaining_credits"] < budget.credits_per_page:
            return stop("budget_exhausted")
        detail = request.operation in DETAIL_OPERATIONS
        if detail and state["remaining_detail_requests"] == 0:
            return stop("detail_limit")
        if simulated_ms + (time.monotonic() - call_started) * 1000 >= budget.elapsed_ms:
            return stop("elapsed_limit")
        recording = recordings.get(index)
        if recording is None:
            return stop("missing_recording")
        age = (as_of - utc_timestamp(recording.fetched_at)).total_seconds()
        if not 0 <= age <= max_age_seconds:
            return stop("stale_cache")
        if simulated_ms + recording.latency_ms > budget.elapsed_ms:
            return stop("elapsed_limit")

        attempt = {
            **asdict(request), "run_id": f"scrapier-{len(state['attempts']) + 1}", "source": "Scrapier",
            "locale": locale, "origin": recording.origin, "fetched_at": recording.fetched_at,
            "status": "reserved", "upstream_pages": None, "retained_pages": 0,
        }
        state["attempts"].append(attempt)
        state["status"] = "reserved"
        state["remaining_credits"] -= budget.credits_per_page
        state["reserved_credits"] = budget.credits_per_page
        state["remaining_pages"] -= 1
        if detail:
            state["remaining_detail_requests"] -= 1
        commit(state)

        attempt.update(http_status=recording.http_status, latency_ms=recording.latency_ms,
                       body_sha256=hashlib.sha256(recording.body).hexdigest(),
                       next_cursor=recording.next_cursor)
        simulated_ms += recording.latency_ms
        state["elapsed_ms"] = simulated_ms
        billed = recording.billed_pages
        if type(billed) is not int or billed not in {0, 1}:
            attempt["status"] = state["status"] = "billing_uncertain"
            commit(state)
            return state

        attempt["upstream_pages"] = billed
        state["paid_upstream_pages"] += billed
        state["remaining_credits"] += (1 - billed) * budget.credits_per_page
        state["confirmed_credits"] += billed * budget.credits_per_page
        state["reserved_credits"] = 0
        if recording.http_status in {401, 403}:
            attempt["status"] = "missing_credentials"
        elif recording.http_status == 429:
            attempt["status"] = "rate_limited"
        elif recording.http_status != 200:
            attempt["status"] = "provider_failure"
        else:
            try:
                attempt.update(parse_recording(request, recording.body))
            except (ValueError, TypeError, KeyError):
                attempt["status"] = "malformed_response"
            else:
                attempt["retained_pages"] = 1
                state["retained_pages"] += 1
                attempt["status"] = "ok" if attempt.get("items") or attempt.get("suggestions") else "empty"
                if not continuation_matches(requests, index, recording.next_cursor):
                    attempt["status"] = "cursor_mismatch"

        if attempt["status"] not in {"ok", "empty"}:
            state["status"] = attempt["status"]
            commit(state)
            return state
        state["next_index"] += 1
        state["next_request"] = next_request(requests, state["next_index"])
        state["status"] = "pending"
        if state["next_request"] is None:
            state["status"] = "sampled" if recording.next_cursor else "complete"
        commit(state)
    return state
