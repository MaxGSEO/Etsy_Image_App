"""Build reviewable Etsy cohorts from existing Studio evidence."""

import hashlib
import json
import re
from contextlib import closing
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

import db
import research
from market.snapshot import capture_snapshot
from market.storage import SnapshotStore
from . import library


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    keyword: str = Field(min_length=1, max_length=40, pattern=r"\w")
    source: Literal["saved", "erank", "example", "apify", "scrapier"] = "saved"
    market: str = Field(default="US", pattern="^[A-Z]{2}$")
    product_type: Literal["All", "T-shirt", "Hoodie", "Mug", "Tote", "Sticker", "Poster"] = "All"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_id: library.Identifier
    listings: list[library.Identifier] = Field(min_length=1, max_length=30)
    theme: library.Text
    buyer_group: library.Text
    test: library.Text


def tokens(text):
    return set(re.findall(r"[^\W_]+", library.normalize(text)))


def classify(title):
    for kind, pattern in (
        ("T-shirt", r"\b(t[ -]?shirts?|shirts?|tees?)\b"), ("Hoodie", r"\bhoodies?\b"),
        ("Mug", r"\bmugs?\b"), ("Tote", r"\btotes?\b"), ("Sticker", r"\bstickers?\b"),
        ("Poster", r"\bposters?\b"),
    ):
        if re.search(pattern, title, re.I):
            return kind
    return "Other"


def saved_sources(warnings):
    store = SnapshotStore(db.DATA_DIR)
    for file in sorted(store.directory.glob("*.json")):
        try:
            yield library.Snapshot.model_validate(store.load(file.stem)).model_dump(mode="json"), []
        except (ValueError, OSError):
            warnings.append("A stored market snapshot could not be read.")
    with closing(db.get_conn()) as conn:
        for row in conn.execute("SELECT body FROM pod_scans ORDER BY rowid DESC"):
            scan = json.loads(row["body"])
            if not scan["snapshot"].get("pod_selection"):
                yield scan["snapshot"], scan["occurrences"]
        for row in conn.execute("""
            SELECT id, revision, body FROM listing_versions AS v
            WHERE revision=(SELECT MAX(revision) FROM listing_versions WHERE id=v.id)
            ORDER BY saved_at DESC
        """):
            draft = json.loads(row["body"])
            data = draft.get("evidence") or {}
            if draft.get("archived") or draft.get("simulation") or data.get("source") != "eRank":
                continue
            try:
                evidence = research.Evidence.model_validate(data)
                if evidence.adaptive:
                    evidence.offers = [*evidence.offers, *evidence.adaptive.competitors]
                origin = f"listing-{row['id']}-{row['revision']}"
                seed = evidence.keywords[0].phrase if evidence.keywords else draft["name"]
                yield capture_snapshot(origin, seed=seed, market="US", locale="en-US", captured_at=None,
                                       evidence=evidence, evidence_origin=origin), []
            except ValueError:
                warnings.append("A saved listing has incompatible eRank evidence.")


def signals(title, tags, annotations):
    words = tokens(" ".join([title, *tags]))
    result = {}
    for name, vocabulary in {
        "Season": "spring summer fall autumn winter christmas halloween valentine easter",
        "Style": "botanical vintage retro minimalist minimal floral graphic typography watercolor",
        "Audience": "gardener gardeners teacher teachers mom dad nurse nurses kids women men",
    }.items():
        result[name] = sorted(words.intersection(vocabulary.split()))
    for annotation in annotations:
        if annotation["season"] != "Unknown":
            result["Season"].append(annotation["season"].lower())
    return result


def preview_url(snapshot, offer):
    for media in snapshot["media"]:
        if media.get("expiry") or media.get("expires_at"):
            continue
        if media.get("media_id") not in (offer.get("media_ids") or []) or media.get("usage_status") != "research_only":
            continue
        url = media.get("source_url")
        if isinstance(url, str) and re.fullmatch(r"https://(?:[a-z0-9-]+\.)*etsystatic\.com/[^\s]+", url):
            return url
    return None


def search(query, sources, warnings):
    matches = {}
    metrics = []
    for snapshot, evidence in sources:
        if snapshot["market"] != query.market:
            continue
        for term in snapshot["terms"]:
            if isinstance(term.get("phrase"), str) and library.normalize(term.get("phrase")) == library.normalize(query.keyword):
                metrics.append({key: term.get(key) for key in
                                ("source", "observed_date", "raw_searches", "raw_clicks", "raw_competition", "raw_ctr", "metric_note")})
        for offer in snapshot["offers"]:
            key = offer["remote_id"]
            title = offer.get("title") or ""
            annotations = [item for item in evidence if item["remote_id"] == key]
            tags = [tag for tag in offer.get("tags") or [] if isinstance(tag, str)]
            kind = annotations[0]["product_type"] if annotations else classify(title)
            if query.product_type not in ("All", kind):
                continue
            words = [title, str(offer.get("query") or ""), *tags, *(r["text"] or "" for r in annotations)]
            if isinstance(snapshot["seed"], str):
                words.append(snapshot["seed"])
            if not tokens(query.keyword) <= tokens(" ".join(words)):
                continue
            record = matches.setdefault(key, {"remote_id": key, "sources": [], "annotations": []})
            record["sources"].append(snapshot["snapshot_id"])
            record["annotations"].extend(a for a in annotations if a not in record["annotations"])
            date = str(offer.get("observed_at") or offer.get("observed_date") or snapshot.get("captured_at") or "")
            if "offer" in record and date <= record["date"]:
                continue
            record.update(offer=library.preview(offer), date=date, product_type=kind, tags=tags,
                          signals=signals(title, tags, annotations),
                          provider_fields=offer.get("provider_fields", {}),
                          provider=snapshot["source_runs"][0].get("source"), primary_source=snapshot["snapshot_id"],
                          reviews=offer.get("review_evidence", offer.get("reviews")),
                          image=preview_url(snapshot, offer), locale=snapshot["locale"],
                          excluded=library.inclusion(offer) in ("exclude", "excluded") or
                          bool(re.search(r"\b(digital download|svg|png file|instant download)\b", title, re.I)))
    rows = sorted(matches.values(), key=lambda item: item["date"], reverse=True)
    if len(rows) > 100:
        warnings.append("Showing the 100 most recent matches. Refine the keyword to narrow the sample.")
    metrics.sort(key=lambda item: item["observed_date"] or "", reverse=True)
    result = dict(query=query.model_dump(), products=rows[:100], metrics=metrics[:10],
                  warnings=list(dict.fromkeys(warnings)))
    key = "search-" + hashlib.sha256(library.canonical(result).encode()).hexdigest()[:32]
    result["search_id"] = key
    if rows:
        with library.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO pod_searches VALUES (?,?)", (key, library.canonical(result)))
    return result


def lookup(conn, key):
    row = conn.execute("SELECT body FROM pod_searches WHERE id=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, "Run this keyword search again.")
    return json.loads(row["body"])


def select(selection):
    with library.transaction() as conn:
        result = lookup(conn, selection.search_id)
        rows = [item for item in result["products"] if item["remote_id"] in selection.listings]
        if len(rows) != len(selection.listings) or any(item["excluded"] for item in rows):
            raise HTTPException(422, "Choose distinct eligible products from this search.")
        key = "opp-" + hashlib.sha256(library.canonical(selection.model_dump()).encode()).hexdigest()[:32]
        existing = conn.execute("SELECT body FROM pod_opportunities WHERE id=?", (key,)).fetchone()
        if existing:
            return json.loads(existing["body"])
        now = db._now_iso()
        query = result["query"]
        offers, observations = [], []
        for item in rows:
            product = item["remote_id"]
            offers.append(dict(item["offer"], marketplace="etsy", inclusion="included",
                               reason="Selected by seller for this opportunity", tags=item["tags"],
                               source_snapshot_ids=item["sources"]))
            origin = item["primary_source"]
            season = next(iter(item["signals"]["Season"]), "Unknown")
            for source, text in [("seller_title", item["offer"]["title"]),
                                 *(("listing_tag", tag) for tag in dict.fromkeys(item["tags"]))]:
                if text and text.strip():
                    observations.append(dict(remote_id=product, text=text[:200], source=source, origin=origin,
                                             theme=selection.theme, strength="direct", product_type=item["product_type"],
                                             language="und", season=season, observed_at=now))
            for annotation in item["annotations"]:
                if annotation["source"].startswith("artwork_"):
                    observations.append(dict(annotation, theme=selection.theme))
            observations.append(dict(remote_id=product, source="inferred_theme", text=selection.theme,
                                     strength="inferred", origin="Seller selection", theme=selection.theme,
                                     product_type=item["product_type"], language="und", season=season, observed_at=now))
        if query["source"] == "example":
            for observation in observations:
                observation["origin"] = "Example / " + observation["origin"]
        snapshot = dict(snapshot_id=key, schema_version=1, market=query["market"], locale=rows[0]["locale"],
                        captured_at=now, seed=query["keyword"], source_runs=[dict(source="POD selection",
                        search_id=selection.search_id, status="complete")], terms=[], media=[], offers=offers,
                        limitations=["Observation time records selection. See the search for original dates."],
                        cost=None, pod_selection=True, example=query["source"] == "example")
        scan = library.Scan(snapshot=snapshot, query=("Example / " if snapshot["example"] else "") + query["keyword"], collection_limits={"offers": 30},
                            remaining_budget={"offers": 30-len(rows)}, run_state="complete",
                            occurrences=list({library.canonical(item): item for item in observations}.values()))
        library.insert_scan(conn, scan)
        shop_ids = {item.get("provider_fields", {}).get("shop_id") for item in rows}
        shop_ids.discard(None)
        shop_names = {library.normalize(row["shop"]) for row in offers if row["shop"]}
        opportunity = dict(selection.model_dump(), opportunity_id=key, created_at=now, decision="selected",
                           method_version="seller-cohort-v1", query=query, metrics=result["metrics"],
                           snapshot_ids=sorted({source for item in rows for source in item["sources"]}),
                           products=len(rows), shops=max(len(shop_ids), len(shop_names)),
                           sensitivity="Counts describe selected listings. Search demand is keyword-level evidence.")
        conn.execute("INSERT INTO pod_opportunities VALUES (?,?)", (key, library.canonical(opportunity)))
        return opportunity
