"""Normalize saved Studio evidence and recorded marketplace observations."""

import hashlib
import re
from copy import deepcopy
from decimal import Decimal
from urllib.parse import urlsplit

from market.storage import safe_id, utc_timestamp
from research import offer_exclusion, phrase_key


METRICS = ("searches", "clicks", "ctr", "competition")
ITEM_TYPES = {"full product", "component", "digital", "supplies", "different package"}
RESEARCH_MEDIA_PREFIX = "research:"


def text(value):
    return value if isinstance(value, str) and value.strip() else None


def remote_id(value):
    if type(value) is int:
        value = str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,40}", value):
        return value.lstrip("0") or None
    return None


def decimal_string(value):
    if type(value) in (int, float):
        value = str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,12})?", value):
        return format(Decimal(value), "f")
    return None


def web_url(value):
    if not text(value) or any(ord(char) <= 32 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and parsed.username is None:
            return value
    except ValueError:
        pass
    return None


def term_row(keyword, run_id):
    row = {
        "phrase": keyword.phrase, "key": phrase_key(keyword.phrase), "source": "eRank",
        "source_label": keyword.source, "source_run_id": run_id, "intent": keyword.intent,
        "observed_date": keyword.checked_on or None,
        "measurement_basis": "Saved eRank estimates", "metric_note": keyword.reason or None,
        "missing_reason": {},
    }
    if not keyword.checked_on:
        row["missing_reason"]["observed_date"] = keyword.reason or "unrecorded"
    for key in METRICS:
        raw = getattr(keyword, key)
        amount = raw.strip()
        if key == "ctr":
            amount = amount.removesuffix("%")
        if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", amount):
            amount = amount.replace(",", "")
        parsed = decimal_string(amount)
        row["raw_" + key] = raw
        row[key] = None
        if parsed is not None:
            row[key] = float(parsed) if "." in parsed else int(parsed)
        if parsed is None:
            row["missing_reason"][key] = raw or keyword.reason or "unrecorded"
    return row


def legacy_offer(offer, date):
    query = re.fullmatch(r"(.+) · #([1-9][0-9]*)", offer.query)
    money = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?) ([A-Z]{3})", offer.price)
    return {
        "listing_id": offer.listing_id,
        "image_urls": [offer.research_image] if offer.research_image else None,
        "review_evidence": {"count": offer.research_reviews} if offer.research_reviews is not None else None,
        "title": offer.title if offer.title != "Untitled" else None,
        "shop": offer.shop if offer.shop != "Unknown" else None,
        "url": f"https://www.etsy.com/listing/{offer.listing_id}",
        "position": int(query[2]) if query else None,
        "raw_query": offer.query,
        "query": query[1] if query else None,
        "observed_date": date,
        "price": money[1] if money else None,
        "currency": money[2] if money else None,
        "raw_price": offer.price,
        "tags": offer.tags or None,
        "exclusion": offer.exclusion,
    }


def comparable(item, run, query_id, media, source_row):
    listing_id = remote_id(item.get("listing_id"))
    if listing_id is None:
        return None
    fetched_at = run.get("fetched_at")
    raw_basis = text(item.get("price_basis"))
    basis = raw_basis if raw_basis in {"variant range", "starting at", "single", "sale"} else "unknown"
    price = decimal_string(item.get("price"))
    upper = decimal_string(item.get("price_max"))
    price_issue = "unrecorded"
    if basis == "variant range" and (
            price is None or upper is None or Decimal(price) > Decimal(upper)):
        price = upper = None
        price_issue = "invalid_or_incomplete_range"
    currency = item.get("currency")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        currency = None
    tags = item.get("tags")
    if not isinstance(tags, list) or not all(text(tag) for tag in tags):
        tags = None
    position = item.get("position")
    if type(position) is not int or position < 1:
        position = None
    paid = item.get("is_paid")
    if type(paid) is not bool:
        paid = None
    item_type = text(item.get("item_type"))
    if item_type not in ITEM_TYPES:
        item_type = None
    media_ids = None
    image_urls = item.get("image_urls")
    if isinstance(image_urls, list):
        media_ids = []
        for url in filter(None, map(web_url, image_urls)):
            digest = hashlib.sha256(f"{run['run_id']}\n{listing_id}\n{url}".encode()).hexdigest()
            media_id = RESEARCH_MEDIA_PREFIX + digest
            if media_id not in media_ids:
                media_ids.append(media_id)
            media[media_id] = {
                "media_id": media_id, "namespace": "research", "source_url": url,
                "attribution": text(item.get("shop")), "captured_at": fetched_at,
                "usage_status": "research_only", "expiry": None, "source_run_id": run["run_id"],
                "missing_reason": {
                    field: "unrecorded" for field, value in (
                        ("attribution", text(item.get("shop"))), ("captured_at", fetched_at),
                        ("expiry", None)) if value is None
                },
            }
        if image_urls and not media_ids:
            media_ids = None
    reviews = item.get("review_evidence")
    if not isinstance(reviews, (dict, list)):
        reviews = None
    observed_date = item.get("observed_date") or (fetched_at[:10] if fetched_at else None)
    row = {
        "marketplace": "etsy", "remote_id": listing_id, "raw_listing_id": item["listing_id"],
        "url": web_url(item.get("url")),
        "title": text(item.get("title")), "shop": text(item.get("shop")),
        "source_run_id": run["run_id"], "source_row": source_row,
        "observed_at": fetched_at, "observed_date": observed_date,
        "matched_query_ids": [query_id] if query_id else [],
        "position": position, "placement": text(item.get("placement")), "is_paid": paid,
        "price": price, "price_max": upper, "price_basis": basis, "currency": currency,
        "raw_price": item.get("raw_price", item.get("price")), "raw_price_max": item.get("price_max"),
        "raw_query": text(item.get("raw_query")), "query": item.get("query") or run.get("query"),
        "item_type": item_type,
        "tags": tags, "review_evidence": reviews, "media_ids": media_ids,
    }
    gaps = {key: "unrecorded" for key in (
        "url", "title", "shop", "position", "placement", "is_paid", "currency",
        "item_type", "tags", "review_evidence", "media_ids", "observed_at", "observed_date",
    ) if row[key] is None}
    for key, wire_key in (("url", "url"), ("title", "title"), ("shop", "shop"),
                          ("position", "position"), ("placement", "placement"), ("is_paid", "is_paid"),
                          ("currency", "currency"), ("item_type", "item_type"), ("tags", "tags"),
                          ("review_evidence", "review_evidence"), ("media_ids", "image_urls")):
        if row[key] is None and item.get(wire_key) is not None:
            gaps[key] = "invalid_or_unsupported"
    if row["observed_at"] is None and observed_date:
        gaps["observed_at"] = "date_precision_only"
    if price is None:
        if price_issue == "unrecorded" and item.get("price") is not None:
            price_issue = "invalid_or_unsupported"
        gaps["price"] = price_issue
    if basis == "variant range" and upper is None:
        gaps["price_max"] = price_issue
    if basis == "unknown":
        gaps["price_basis"] = "unrecorded" if raw_basis is None else "unsupported_basis"
    if isinstance(image_urls, list) and any(web_url(url) is None for url in image_urls):
        gaps["media_ids"] = "one_or_more_invalid_urls"
    row["missing_reason"] = gaps
    return row


def capture_snapshot(snapshot_id, *, seed, market, locale, captured_at, evidence=None,
                     evidence_origin=None, replay=None, decisions=None, target_item_type="full product"):
    """Capture a detached v1 object from a saved eRank record and/or offline replay."""
    safe_id(snapshot_id)
    if captured_at is not None:
        utc_timestamp(captured_at)
    if evidence is not None and (evidence.source != "eRank" or not evidence_origin):
        raise ValueError("Saved eRank evidence requires an origin.")
    if evidence is None and replay is None:
        raise ValueError("Supply saved eRank evidence or a replay checkpoint.")
    if target_item_type not in ITEM_TYPES:
        raise ValueError("Unknown target item type.")

    runs, terms, queries, media, offers = [], [], {}, {}, {}
    limitations = []
    if evidence is not None:
        run = {
            "run_id": "saved-erank", "source": "eRank", "status": "historical",
            "locale": locale, "query": seed, "observed_date": evidence.date or None,
            "fetched_at": None, "origin": evidence_origin, "upstream_pages": None,
            "retained_pages": None,
        }
        runs.append(run)
        terms.extend(term_row(row, run["run_id"]) for row in evidence.measurements().values())
        limitations.extend(evidence.warnings)
        if evidence.needs_review:
            limitations.append("The saved eRank evidence is marked for review.")

    def query_id(query):
        if not text(query):
            return None
        key = phrase_key(query)
        if key not in queries:
            queries[key] = {"query_id": f"q{len(queries) + 1}", "phrase": query, "key": key}
        return queries[key]["query_id"]

    query_id(seed)

    def add_offers(items, run, query=None):
        rejected = 0
        for index, item in enumerate(items):
            row = comparable(item, run, query_id(item.get("query") or query), media, index)
            if row is None:
                rejected += 1
                continue
            key = row["marketplace"], row["remote_id"]
            if key not in offers:
                offers[key] = {"observations": [], "saved_exclusion": None}
            offers[key]["observations"].append(row)
            if item.get("exclusion"):
                offers[key]["saved_exclusion"] = item["exclusion"]
        if rejected:
            limitations.append(f"{run['run_id']}: {rejected} rows lacked a valid Etsy listing ID.")

    if evidence is not None:
        add_offers([legacy_offer(row, evidence.date or None) for row in evidence.offers], runs[0])

    if replay is not None:
        if (replay["market"], replay["locale"]) != (market, locale):
            raise ValueError("Replay market and locale must match the snapshot.")
        if replay["status"] == "reserved":
            limitations.append("A reservation has no reconciled response. Billing is uncertain.")
        elif replay["status"] != "complete":
            limitations.append(f"Scrapier replay stopped: {replay['status']}.")
        limitations.append("Scrapier results and billing are synthetic offline replay evidence.")
        for attempt in replay["attempts"]:
            run = {key: value for key, value in attempt.items() if key not in {"items", "suggestions"}}
            runs.append(run)
            query_id(run.get("query"))
            if run.get("next_cursor") and not any(
                    other["cursor"] == run["next_cursor"] and other["query"] == run["query"]
                    and other["operation"] == run["operation"] and other["listing_id"] == run["listing_id"]
                    and other["shop"] == run["shop"] and other["status"] in {"ok", "empty"}
                    for other in replay["attempts"]):
                limitations.append(f"{run['run_id']}: a continuation page was not retained.")
            add_offers(attempt.get("items", []), run, run.get("query"))
            for phrase in attempt.get("suggestions", []):
                row = {
                    "phrase": phrase, "key": phrase_key(phrase), "source": "Scrapier",
                    "source_run_id": run["run_id"], "intent": None,
                    "observed_date": run["fetched_at"][:10], "measurement_basis": "Autocomplete suggestion",
                    "missing_reason": dict.fromkeys(METRICS, "not_measured"),
                }
                row.update(dict.fromkeys(METRICS))
                terms.append(row)
    for key, detected in offers.items():
        observations = detected["observations"]
        primary = max(observations, key=lambda row: (row["position"] is not None, row["title"] is not None))
        row = {**primary, "missing_reason": dict(primary["missing_reason"]), "observations": observations}
        types = {seen["item_type"] for seen in observations if seen["item_type"] is not None}
        exclusion = detected["saved_exclusion"]
        reason = "Comparable fit requires analyst review."
        if len(types) > 1:
            exclusion = None
            reason = "Conflicting recorded item types require analyst review."
        elif types and target_item_type not in types:
            exclusion = f"Different item type: {next(iter(types))}."
        elif not exclusion and row["title"] and row["source_run_id"] != "saved-erank":
            target = row["query"] or seed
            ideas = evidence.ideas if evidence and phrase_key(target) == phrase_key(seed) else []
            exclusion = offer_exclusion(target, row["title"], ideas)
        row.update(
            inclusion="excluded" if exclusion else "pending review",
            reason=exclusion or reason,
            decision_source="title or item type screen" if exclusion else "pending",
            matched_query_ids=list(dict.fromkeys(
                query_id for seen in observations for query_id in seen["matched_query_ids"]
            )),
        )
        recorded_media = [seen["media_ids"] for seen in observations if seen["media_ids"] is not None]
        if recorded_media:
            row["media_ids"] = list(dict.fromkeys(media_id for ids in recorded_media for media_id in ids))
            row["missing_reason"].pop("media_ids", None)
            if any("media_ids" in seen["missing_reason"] for seen in observations):
                row["missing_reason"]["media_ids"] = "see_observation_gaps"
        offers[key] = row

    for key, decision in (decisions or {}).items():
        if ("etsy", key) not in offers:
            raise ValueError("Decision refers to an unobserved listing.")
        if decision["inclusion"] not in {"included", "excluded", "pending review"} or not (
                text(decision["note"]) and text(decision["analyst"])):
            raise ValueError("An analyst and explanatory note are required.")
        offers[("etsy", key)].update(
            inclusion=decision["inclusion"], reason=decision["note"],
            analyst=decision["analyst"], decision_source="analyst",
        )

    return deepcopy({
        "schema_version": 1, "snapshot_id": snapshot_id, "market": market, "locale": locale,
        "captured_at": captured_at, "seed": seed, "source_runs": runs, "queries": list(queries.values()),
        "terms": terms, "offers": list(offers.values()), "media": list(media.values()),
        "limitations": limitations,
        "cost": {"credits": 0, "usd": "0.00"} if evidence is None else None,
        "replay_cost": None if replay is None else {
            key: replay[key] for key in ("confirmed_credits", "remaining_credits", "reserved_credits")
        },
    })
