"""Immutable snapshot intake and provenance-preserving library projection."""

import json
import re
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

import db

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")]
Source = Literal["artwork_ocr", "artwork_text_free", "seller_title", "listing_tag", "inferred_theme"]
Strength = Literal["direct", "uncertain", "inferred"]
Review = Literal["pending", "confirmed", "corrected", "rejected"]


class Snapshot(BaseModel):
    """Keep upstream additive fields and opaque term/run payloads on the original snapshot."""

    model_config = ConfigDict(extra="allow")

    schema_version: Literal[1]
    snapshot_id: Identifier
    market: Text
    locale: Text
    captured_at: datetime | None
    seed: Text | dict
    source_runs: list[dict] = Field(min_length=1, max_length=100)
    terms: list[dict] = Field(max_length=500)
    offers: list[dict] = Field(max_length=500)
    media: list[dict] = Field(max_length=2000)
    limitations: list[str]
    cost: dict | None

    @model_validator(mode="after")
    def validate_origin(self):
        if self.captured_at is not None and self.captured_at.utcoffset() != timedelta(0):
            raise ValueError("Snapshot capture time must use UTC.")
        seen = set()
        for offer in self.offers:
            if offer.get("marketplace") != "etsy":
                raise ValueError("Only Etsy POD replay is enabled.")
            remote_id = offer.get("remote_id")
            if not isinstance(remote_id, str) or not re.fullmatch(r"[0-9]{1,40}", remote_id):
                raise ValueError("Etsy offers need a numeric remote ID stored as a string.")
            if remote_id in seen:
                raise ValueError("Collapse duplicate offers within a snapshot and preserve matched query IDs.")
            seen.add(remote_id)
            for key in ("shop", "title", "url"):
                if offer.get(key) is not None and not isinstance(offer[key], str):
                    raise ValueError(f"Offer {key} must be text when present.")
        return self


class Occurrence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remote_id: Identifier
    source: Source
    text: Text | None = None
    strength: Strength
    observed_at: datetime
    origin: Text
    product_type: Text
    season: Text
    language: Text
    theme: Text

    @model_validator(mode="after")
    def validate_evidence(self):
        if self.observed_at.utcoffset() != timedelta(0):
            raise ValueError("Observation time must use UTC.")
        if (self.text is None) != (self.source == "artwork_text_free"):
            raise ValueError("Text-free observations have an empty transcript.")
        if self.source == "inferred_theme" and self.strength != "inferred":
            raise ValueError("Record an inferred theme with inferred evidence strength.")
        return self


class Scan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot: Snapshot
    query: Text
    collection_limits: dict[str, Annotated[int, Field(ge=0)]] = Field(min_length=1)
    remaining_budget: dict[str, Annotated[int, Field(ge=0)]] = Field(min_length=1)
    run_state: Literal["complete", "partial", "empty", "failed", "exhausted"]
    occurrences: list[Occurrence] = Field(max_length=2000)

    @model_validator(mode="after")
    def validate_links(self):
        if any(value > self.collection_limits.get(key, -1) for key, value in self.remaining_budget.items()):
            raise ValueError("Remaining budget must be within the recorded limits.")
        offers = {offer["remote_id"] for offer in self.snapshot.offers}
        if any(item.remote_id not in offers for item in self.occurrences):
            raise ValueError("Each observation must reference an offer from its snapshot.")
        keys = [canonical(item.model_dump(mode="json")) for item in self.occurrences]
        if len(keys) != len(set(keys)):
            raise ValueError("Identical observations must occur only once per scan.")
        return self


class Curation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["save", "hide", "restore", "confirm", "correct", "reject"]
    corrected_text: Text | None = None


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def inclusion(offer):
    decision = offer.get("inclusion")
    if isinstance(decision, dict):
        return decision.get("decision")
    return decision or offer.get("inclusion_decision")


def preview(offer):
    fields = ("remote_id", "title", "shop", "url", "price", "currency", "price_basis", "observed_at")
    decision = offer.get("inclusion")
    reason = decision.get("reason") if isinstance(decision, dict) else None
    return {field: offer.get(field) for field in fields} | {
        "inclusion": inclusion(offer), "reason": reason or offer.get("reason") or offer.get("inclusion_reason"),
    }


def is_included(offer):
    return inclusion(offer) in ("include", "included")


def init():
    with closing(db.get_conn()) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS pod_searches (id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pod_opportunities (id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pod_scans (
                id TEXT PRIMARY KEY, body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pod_curation (
                snapshot_id TEXT REFERENCES pod_scans(id), position INTEGER,
                saved INTEGER NOT NULL, hidden INTEGER NOT NULL, review TEXT NOT NULL,
                corrected_text TEXT, PRIMARY KEY (snapshot_id, position)
            );
            CREATE TABLE IF NOT EXISTS pod_concepts (
                id TEXT, version INTEGER, body TEXT NOT NULL,
                PRIMARY KEY (id, version)
            );
            CREATE TABLE IF NOT EXISTS pod_decisions (
                event_id INTEGER PRIMARY KEY, concept_id TEXT, version INTEGER,
                decision TEXT NOT NULL, note TEXT NOT NULL, recorded_at TEXT NOT NULL,
                FOREIGN KEY (concept_id, version) REFERENCES pod_concepts(id, version)
            );
            CREATE TABLE IF NOT EXISTS pod_handoffs (
                id TEXT PRIMARY KEY, concept_id TEXT, version INTEGER, body TEXT NOT NULL,
                FOREIGN KEY (concept_id, version) REFERENCES pod_concepts(id, version)
            );
            CREATE TABLE IF NOT EXISTS pod_artwork (
                concept_id TEXT, version INTEGER, artwork_version INTEGER,
                body TEXT NOT NULL, print_bytes BLOB NOT NULL,
                PRIMARY KEY (concept_id, version, artwork_version),
                FOREIGN KEY (concept_id, version) REFERENCES pod_concepts(id, version)
            );
        """)


@contextmanager
def transaction():
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def store_scan(scan):
    with transaction() as conn:
        return insert_scan(conn, scan)


def insert_scan(conn, scan):
    key = scan.snapshot.snapshot_id
    body = canonical(scan.model_dump(mode="json"))
    row = conn.execute("SELECT body FROM pod_scans WHERE id=?", (key,)).fetchone()
    if row and row["body"] != body:
        raise HTTPException(409, "Snapshot IDs are immutable. Capture a new observation with a new ID.")
    if not row:
        conn.execute("INSERT INTO pod_scans VALUES (?,?)", (key, body))
    return {"snapshot_id": key, "created": row is None}


def load_library(conn):
    scans, observations = [], []
    states = {(row["snapshot_id"], row["position"]): dict(row)
              for row in conn.execute("SELECT * FROM pod_curation")}
    for row in conn.execute("SELECT * FROM pod_scans ORDER BY id"):
        scan = json.loads(row["body"])
        snap = scan["snapshot"]
        key = snap["snapshot_id"]
        # Media URLs and bodies remain in the source record.
        offers = {offer["remote_id"]: offer for offer in snap["offers"]}
        scans.append({**{field: scan[field] for field in
                         ("query", "run_state", "collection_limits", "remaining_budget")},
                      **{field: snap[field] for field in ("market", "locale", "captured_at", "limitations", "cost")},
                      "snapshot_id": key, "offer_count": len(offers), "included_count": sum(
                          is_included(offer) for offer in offers.values()),
                      "offers": [preview(offer) for offer in offers.values()]})
        for position, evidence in enumerate(scan["occurrences"]):
            offer = offers[evidence["remote_id"]]
            state = states.get((key, position), {})
            observations.append(dict(evidence, snapshot_id=key, position=position, marketplace="etsy",
                                     shop=offer.get("shop"), included=is_included(offer),
                                     saved=bool(state.get("saved")), hidden=bool(state.get("hidden")),
                                     review=state.get("review", "pending"),
                                     corrected_text=state.get("corrected_text")))
    return scans, observations


def summarize(rows):
    return dict(unique_products=len({(row["marketplace"], row["remote_id"]) for row in rows}),
                unique_shops=len({normalize(row["shop"]) for row in rows if row["shop"]}),
                observations=len(rows), phrase_occurrences=sum(
                    row["text"] is not None and row["source"] != "inferred_theme" for row in rows))


def board(conn, *, search="", product_type="", season="", language="", strength="", view="active"):
    scans, observations = load_library(conn)
    selected = []
    for row in observations:
        if view == "hidden":
            visible = row["hidden"]
        else:
            visible = not row["hidden"] and (view != "saved" or row["saved"])
        searchable = normalize(" ".join(row[field] or "" for field in ("text", "corrected_text", "theme")))
        if visible and set(normalize(search).split()) <= set(searchable.split()) and all(
            not value or normalize(row[field]) == normalize(value)
            for field, value in (("product_type", product_type), ("season", season),
                                 ("language", language), ("strength", strength))
        ):
            selected.append(row)
    groups = {}
    relevant = [row for row in selected if row["included"] and row["review"] != "rejected"]
    for row in relevant:
        groups.setdefault(normalize(row["theme"]), []).append(row)
    phrases = {}
    for row in relevant:
        text = row["corrected_text"] or row["text"]
        if text and row["source"] != "inferred_theme":
            phrases.setdefault(normalize(text), []).append(row)
    phrase_clusters = [
        {"phrase": group[0]["corrected_text"] or group[0]["text"], **summarize(group),
         "sources": sorted({row["source"] for row in group})}
        for _, group in sorted(phrases.items())
    ]
    themes = [{"theme": group[0]["theme"], **summarize(group),
               "snapshot_ids": sorted({row["snapshot_id"] for row in group}),
               "seasons": sorted({row["season"] for row in group})}
              for _, group in sorted(groups.items())]
    return {"scans": scans, "observations": selected, "themes": themes, "phrases": phrase_clusters, "counts": summarize(relevant),
            "filters": {field: sorted({row[field] for row in observations})
                        for field in ("product_type", "season", "language", "strength")}}


def curate(snapshot_id, position, change):
    with transaction() as conn:
        _, observations = load_library(conn)
        row = next((item for item in observations if
                    (item["snapshot_id"], item["position"]) == (snapshot_id, position)), None)
        if not row:
            raise HTTPException(404, "Observation not found.")
        action = change.action
        if action in ("confirm", "correct", "reject"):
            if row["source"] != "artwork_ocr":
                raise HTTPException(422, "Only artwork OCR can be reviewed here.")
            if action == "correct" and not change.corrected_text:
                raise HTTPException(422, "Enter the observed wording before correcting OCR.")
            row["review"] = {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}[action]
            row["corrected_text"] = change.corrected_text if action == "correct" else None
        elif action == "save":
            row["saved"] = True
        else:
            row["hidden"] = action == "hide"
        conn.execute("INSERT OR REPLACE INTO pod_curation VALUES (?,?,?,?,?,?)",
                     (snapshot_id, position, row["saved"], row["hidden"], row["review"], row["corrected_text"]))
    return row
