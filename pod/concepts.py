"""Offline concept recipes, originality screening and seller decisions."""

import json
import re
from difflib import SequenceMatcher
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

import db
from .library import Text, canonical, load_library, normalize, transaction

# Original starting points. Only the normalized research theme selects a recipe.
RECIPES = {
    "gardening": (
        ("Morning rounds", "Dew Before The Doorbell", "Draw a watering can with three dew rings.",
         "Offset type above the handle.", ["#204B3B", "#F4D487", "#EDF3DB"]),
        ("Seed atlas", "", "Make a collection of invented seed shapes, including one split seed.",
         "Arrange the forms in a loose diagonal with generous negative space.", ["#835145", "#DB9377", "#FAEADF"]),
        ("Pocket weather", "My Forecast Is Potting Soil", "Draw a cloud of falling soil over a shallow bowl.",
         "Set the lettering in two arcs around the bowl.", ["#373750", "#ADA7DD", "#F5E9C9"]),
    ),
    "stargazing": (
        ("Late shift", "Keeping Hours With Saturn", "Draw an imagined planet with discontinuous orbital rings.",
         "Stack two lines of type below the rings.", ["#182847", "#F2CC8F", "#E1E8F4"]),
        ("Night transit", "", "Draw a small observation window and a cluster of invented stars.",
         "Place the window above a quiet, dark horizon.", ["#162233", "#7A94BE", "#FFE4AD"]),
        ("Horizon notes", "Nightfall Has A Mezzanine", "Draw the horizon as a set of offset ink terraces.",
         "Set the text flush left beside the terraces.", ["#371F43", "#CDA9EF", "#F3E9C8"]),
    ),
}
GENERAL = (
    ("Field record", "Good Things Take A Detour", "Sketch a new emblem for the chosen theme from three geometric shapes.",
     "Place the lettering in a left-aligned block beneath the emblem.", ["#1D4653", "#EADCAD", "#D96A4A"]),
    ("Study in shapes", "", "Draw an object associated with the theme from memory, cropped into four silhouettes.",
     "Arrange the silhouettes in a stepped grid with one open corner.", ["#37275A", "#BB98D5", "#F2B880"]),
    ("Small discovery", "Look Twice For The Small Things", "Draw an exploded view of an object the buyer group uses.",
     "Let a single vertical line connect the pieces with narrow lettering to one side.", ["#254737", "#9AC1A2", "#F7ECCB"]),
)
CHECKS = ["Check wording and artwork rights for the target market.",
          "Review contrast on the chosen variant colors.",
          "Confirm the partner, blank, fulfillment terms and print placement."]


class Ideation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Text
    buyer_group: Text
    target_blank: Text
    placement: Text
    source_opportunity: Text | None = None


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wording: str = Field(max_length=400)
    art_direction: Text
    placement: Text


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["saved", "approved", "rejected"]
    note: Text


def words(text):
    return " ".join(re.findall(r"[^\W_]+", normalize(text)))


def wording_flags(wording, observations):
    key = words(wording)
    if not key:
        return []
    matches = []
    for row in observations:
        if row["source"] == "inferred_theme":
            continue
        for raw in {row["text"], row["corrected_text"]} - {None}:
            candidate = words(raw)
            if key == candidate:
                level = "exact"
            elif min(len(key), len(candidate)) >= 8 and (
                SequenceMatcher(None, key, candidate, autojunk=False).ratio() >= 0.82
                or f" {key} " in f" {candidate} " or f" {candidate} " in f" {key} "
            ):
                level = "near"
            else:
                continue
            matches.append({"level": level, "snapshot_id": row["snapshot_id"], "position": row["position"],
                            "source": row["source"], "review": row["review"], "matched_text": raw})
    return sorted(matches, key=lambda match: (match["snapshot_id"], match["position"], match["matched_text"]))


def generate(request):
    with transaction() as conn:
        _, observations = load_library(conn)
        evidence = [row for row in observations if normalize(row["theme"]) == normalize(request.theme)
                    and row["included"] and not row["hidden"] and row["review"] != "rejected"]
        if request.source_opportunity and request.source_opportunity.startswith("opp-"):
            evidence = [row for row in evidence if row["snapshot_id"] == request.source_opportunity]
        if not evidence:
            raise HTTPException(422, "Choose a theme with visible, included research observations.")
        concepts = []
        for title, wording, art, composition, palette in RECIPES.get(normalize(request.theme), GENERAL):
            body = dict(request.model_dump(), concept_id=str(uuid4()), version=1, name=title, wording=wording,
                        art_direction=art, composition=composition, palette=palette, checks=CHECKS,
                        source_rationale=f"Explore {request.theme} for {request.buyer_group} through {title.lower()}. "
                                         "Research supports the theme selection. It does not establish demand.",
                        snapshot_ids=sorted({row["snapshot_id"] for row in evidence}),
                        evidence_links=[{"snapshot_id": row["snapshot_id"], "position": row["position"]}
                                        for row in evidence], created_at=db._now_iso())
            save_version(conn, body)
            concepts.append(describe(conn, body, observations))
        return concepts


def save_version(conn, body):
    conn.execute("INSERT INTO pod_concepts VALUES (?,?,?)",
                 (body["concept_id"], body["version"], canonical(body)))


def read_version(conn, concept_id, version):
    row = conn.execute("SELECT body FROM pod_concepts WHERE id=? AND version=?",
                       (str(concept_id), version)).fetchone()
    if not row:
        raise HTTPException(404, "Concept version not found.")
    return json.loads(row["body"])


def require_latest(conn, concept_id, version):
    latest = conn.execute("SELECT MAX(version) FROM pod_concepts WHERE id=?", (str(concept_id),)).fetchone()[0]
    if version != latest:
        raise HTTPException(409, "Open the current concept version before making changes.")


def describe(conn, body, observations=None):
    if observations is None:
        _, observations = load_library(conn)
    history = [dict(row) for row in conn.execute("""
        SELECT version, decision, note, recorded_at FROM pod_decisions
        WHERE concept_id=? ORDER BY event_id
    """, (body["concept_id"],))]
    decisions = [row for row in history if row["version"] == body["version"]]
    flags = wording_flags(body["wording"], observations)
    return dict(body, decision=decisions[-1]["decision"] if decisions else "proposed", history=history,
                wording_flags=flags, production_reviewed=bool(
                    decisions and decisions[-1]["decision"] == "approved" and not flags))


def revise(concept_id, version, change):
    with transaction() as conn:
        body = read_version(conn, concept_id, version)
        require_latest(conn, concept_id, version)
        body.update(change.model_dump(), version=version + 1, created_at=db._now_iso())
        save_version(conn, body)
        return describe(conn, body)


def decide(concept_id, version, change):
    with transaction() as conn:
        body = read_version(conn, concept_id, version)
        require_latest(conn, concept_id, version)
        current = describe(conn, body)
        if change.decision == "approved" and (current["wording_flags"] or current["decision"] != "saved"):
            raise HTTPException(409, "Save this version and revise flagged wording before approving it.")
        conn.execute("""INSERT INTO pod_decisions (concept_id, version, decision, note, recorded_at)
                        VALUES (?,?,?,?,?)""", (str(concept_id), version, change.decision, change.note, db._now_iso()))
        return describe(conn, body)
