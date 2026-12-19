"""Bounded Etsy US research for one Studio team. Only read-only eRank tools are called."""

import asyncio
import base64
import hashlib
import json
import os
import re
from collections import Counter
import secrets
import shutil
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import UUID

import httpx
from cryptography.fernet import Fernet
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from mcp import ClientSession
from mcp.types import CallToolResult
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field, StringConstraints, computed_field, model_validator

import db

router = APIRouter()
MCP = "https://members.erank.com/mcp"
OAUTH = "https://members.erank.com/oauth/"
TOKEN_PATH = db.DATA_DIR / ".erank.enc"
token_lock = asyncio.Lock()
BATCH_SIZE = 20
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20,
                                      pattern=r"^[^,\r\n]+$")]


def phrase_key(text):
    return " ".join(text.lower().split())


def today():
    return datetime.now(timezone.utc).date().isoformat()


class Keyword(BaseModel):
    phrase: str = Field(min_length=1, max_length=160)
    source: str = "eRank"
    searches: str = "Unknown"
    competition: str = "Unknown"
    clicks: str = "Unknown"
    ctr: str = "Unknown"
    reason: str = ""
    intent: str = ""
    checked_on: str = ""


class Offer(BaseModel):
    # Transient research preview fields are kept out of seller draft serialization.
    research_image: str | None = Field(default=None, exclude=True)
    research_reviews: int | None = Field(default=None, exclude=True)
    exclusion: str = Field(default="", max_length=160)
    listing_id: int = Field(gt=0)
    shop: str
    title: str
    price: str
    query: str
    tags: list[str] = Field(default_factory=list, max_length=30)


class SearchIdea(BaseModel):
    cluster: Literal["Product", "Subject", "Detail", "Use", ""] = ""
    phrase: str = Field(min_length=1, max_length=40)
    basis: Literal["Seller", "Photo"]
    detail: str = Field(min_length=1, max_length=240)
    photo: int = Field(ge=0, le=3)


def offer_words(text):
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss","us","as","is")) else w
            for w in tokens if w not in {"the","a","an","of","for","and","in","on","with"}}


def offer_exclusion(seed, title, ideas):
    """Screen the actual item, not the tags we are trying to evaluate."""
    target, actual = offer_words(seed), offer_words(title)
    incompatible = [
        {"pdf","stl","digital","download","svg","template","blueprint","printable"},
        {"target","shooting","rifle","airgun"}, {"poster","canvas","print","painting","mural"},
        {"necklace","earring","pendant","bracelet","ring"}, {"tutorial","plan"},
    ]
    for group in incompatible:
        if actual & group and not target & group:
            return "Different format or use: " + sorted(actual & group)[0]
    if {"frame","framed"} & target and "display" in target:
        if {"photo", "frame"} <= actual and "photo" not in target:
            return "Photo frame rather than a display of figures"
        # A display of figures is different from a print, photo holder or flat frame.
        figures = {"figurine","figure","statue","sculpture","idol","murti"}
        if not (
                actual & (figures | {"shadowbox","diorama","relief"}) or {"shadow","box"} <= actual):
            return "No evidence of a three-dimensional display"
    if "gong" in target and "bell" in actual and ("double" in actual or "or gong" in title.lower()):
        return "Ambiguous bell or gong listing"
    if "bell" in target and "gong" in actual and "gong" not in target:
        return "Ambiguous bell or gong listing"
    if not target & actual:
        return "No product match in title"
    groups = [{"figurine","statue","sculpture","figure","murti"}, {"frame","framed","shadowbox"},
              {"gong"}, {"bell"}, {"case","box","display"}, {"journal","notebook"}]
    for group in groups:
        if group & target:
            if not group & actual and not ({"shadow","box"} <= actual and "framed" in target):
                return "Different product type"
            break
    # A shared accessory or medium is insufficient for a subject-specific product.
    subject = set().union(*(offer_words(i.phrase) for i in ideas if i.cluster == "Subject"))
    subject &= target - {"stand","frame","framed","display","set","wood"}
    if "ganesh" in actual:
        actual.add("ganesha")
    for motif in ("ganesha", "elephant"):
        if motif in target and motif not in actual:
            return "Missing product subject in title"
    if subject and not subject & actual:
        return "Missing subject in title"
    return ""


def shop_support(offers):
    shops = {}
    for offer in offers:
        shop = phrase_key(offer.shop)
        if offer.exclusion or shop in {"", "unknown"}:
            continue
        for tag in offer.tags:
            term = phrase_key(tag)
            if len(term.split()) > 1 and len(term) <= 20:
                shops.setdefault(term, set()).add(shop)
    return {term:len(names) for term,names in shops.items()}


class AdaptiveResult(BaseModel):
    click_count: int | None = Field(default=None, ge=0, le=13)
    competitors: list[Offer] = Field(default_factory=list, max_length=3)
    note: str = ""
    clusters: dict[str, str] = Field(default_factory=dict, max_length=4)
    secondary: str = ""
    demand_count: int | None = Field(default=None, ge=0, le=13)
    seed: str
    measured: int = Field(ge=0, le=13)
    rows: list[Keyword] = Field(default_factory=list, max_length=BATCH_SIZE)
    date: str


class Evidence(BaseModel):
    recovery_tags: list[Tag] = Field(default_factory=list, max_length=13)
    previous_sets: list[Annotated[list[Tag], Field(min_length=13, max_length=13)]] = Field(default_factory=list, max_length=2)
    history: list[Keyword] = Field(default_factory=list, max_length=40)
    adaptive: AdaptiveResult | None = None
    ideas: list[SearchIdea] = Field(default_factory=list, max_length=8)
    needs_review: bool = False
    source: Literal["Seller facts", "Imported dossier", "eRank"] = "Seller facts"
    date: str = ""
    autocomplete_seed: str = Field(default="", max_length=40)
    suggestions: list[str] = Field(default_factory=list, max_length=40)
    keywords: list[Keyword] = Field(default_factory=list, max_length=60)
    tag_checks: list[Keyword] = Field(default_factory=list, max_length=BATCH_SIZE)
    alternatives: list[Tag] = Field(default_factory=list, max_length=BATCH_SIZE)
    offers: list[Offer] = Field(default_factory=list, max_length=25)
    warnings: list[str] = Field(default_factory=list, max_length=10)

    @computed_field
    @property
    def shop_counts(self) -> dict[str, int]:
        return shop_support(self.offers + (self.adaptive.competitors if self.adaptive else []))

    def measurements(self, *, fresh=False):
        return {phrase_key(r.phrase):r for r in [
            *([] if fresh else self.history), *self.keywords, *(self.adaptive.rows if self.adaptive else []), *self.tag_checks]}


class AdaptiveSearch(BaseModel):
    # Explicit opt-in for a single isolated competitor sample in a paired comparison.
    comparison: bool = False
    reverse: bool = False
    scrapier: bool = False
    tags: list[Tag] = Field(min_length=13, max_length=13)
    evidence: Evidence
    model_config = {"extra": "forbid"}


def demand_level(value):
    value = value.strip().replace(",", "")
    if re.fullmatch(r"<\s*20", value):
        return 1
    if value.isdigit() and len(value) <= 12:
        return 2 if int(value) >= 20 else 1
    return 0


def adaptive_plan(req):
    e = req.evidence
    rows = e.measurements()
    tags = list(dict.fromkeys(phrase_key(t) for t in req.tags))
    if (e.source != "eRank" or e.needs_review or len(tags) != 13
            or any(t not in rows or rows[t].checked_on != today() for t in tags)):
        raise HTTPException(409, "Check 13 distinct tags with current eRank data first.")
    measured = sum(bool(demand_level(rows[t].searches)) for t in tags)
    demand_count = sum(demand_level(rows[t].searches) == 2 for t in tags)
    clicks = sum(demand_level(rows[t].clicks) == 2 for t in tags)
    if req.comparison:
        seed = next((phrase_key(r.phrase) for r in e.keywords if r.source == "Seller seed"), "")
        if not seed:
            raise HTTPException(409, "A seller seed is required for comparison.")
        return AdaptiveResult(seed=seed, measured=measured, demand_count=demand_count,
                              click_count=clicks, date=today())
    if (measured >= 7 and demand_count >= 3 and (not req.reverse or clicks >= 2)) or (e.adaptive and e.adaptive.date == today()):
        return None
    # Broaden the seller seed to its best-supported product word across the current tags.
    seed = next((phrase_key(r.phrase) for r in e.keywords if r.source == "Seller seed"), "")
    ignore = {"a","an","for","with","the","of","and","in","on","to","by","from"}
    counts = Counter(w for t in tags for w in set(t.split()) if w not in ignore)
    words = [w for w in seed.split() if w in counts and re.fullmatch("[a-z]{3,}",w)]
    anchor = max(words, key=counts.get) if words else max(tags, key=lambda t:demand_level(rows[t].searches))
    # Look for a complementary product type or subject, not a generic accessory.
    weak = {"gift", "gifts", "decor", "home", "stand", "set", "display", "collection", "lover"}
    other = [w for w in words if w != anchor and w not in weak | {"standing", "seated", "sitting"}]
    secondary = max(other, key=counts.get, default="")
    if secondary == "framed" and "frame" in counts:
        secondary = "frame"
    if not secondary:
        pairs = [t for t in tags if anchor in t.split() and len(t.split()) == 2
                 and not weak.intersection(t.split()) and t != seed and not re.search(r"\d", t)]
        secondary = max(pairs, key=lambda t:demand_level(rows[t].searches), default="")
    if req.reverse and clicks < 2:
        # Favor the subject over a generic product noun and reserve quota for the bulk check.
        nouns = weak | {"statue","figurine","figure","sculpture","wood","wooden","mini","small","tabletop"}
        anchor = max((w for w in words if w not in nouns), key=counts.get, default=anchor)
        secondary = ""
    return AdaptiveResult(click_count=clicks, seed=anchor, secondary=secondary, measured=measured,
                          demand_count=demand_count, date=today())


async def reverse_offers(session, req, result):
    evidence = req.evidence
    seed = next((phrase_key(r.phrase) for r in evidence.keywords if r.source == "Seller seed"), result.seed)
    items = []
    provider = "eRank"
    if req.scrapier:
        try:
            async with httpx.AsyncClient(timeout=18) as client:
                res = await client.get("https://api.scrapier.io/api/v2/etsy-search-by-keyword/",
                    headers={"X-API-Key": os.environ["SCRAPIER_API_KEY"]},
                    params={"queries": seed, "enable_fallback": "false"})
                res.raise_for_status()
                data = res.json()["data"]
                items = data.get("formatted", data).get("listings") or []
                if items:
                    provider = "Scrapier"
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
            result.note = "Scrapier unavailable. Using eRank. "
    if not items and req.scrapier and req.comparison:
        raise HTTPException(409, "No Scrapier sample. Comparison stopped without substituting eRank.")
    if not items:
        items = (await call(session, "list_keyword_top_listings", keyword=seed, country="usa", limit=15))["listings"]

    def number(x):
        try:
            return float(x or 0)
        except (ValueError, TypeError):
            return 0

    def priority(item):
        # Review counts and ratings are ranking signals only, never inferred sales.
        return (len(offer_words(seed) & offer_words(item["title"])),
                number(item.get("rating")) >= 4, number(item.get("review_count")),
                -number(item.get("position") or item.get("rank") or 999))

    subject = offer_words(seed) - {"statue","figurine","figure","sculpture","wood","wooden","tabletop","display"}
    valid = [i for i in items if isinstance(i, dict) and isinstance(i.get("title"), str)
             and not offer_exclusion(seed, i["title"], evidence.ideas)
             and (not subject or subject & offer_words(i["title"]))]
    shops = set()
    for item in sorted(valid, key=priority, reverse=True):
        shop = phrase_key(item.get("shop_name") or "")
        key = str(item.get("listing_id", ""))
        if not shop or shop in shops or not re.fullmatch("[1-9][0-9]{0,15}", key):
            continue
        shops.add(shop)
        try:
            details = await call(session, "get_listing_details", listing_id=int(key))
            tags = [t for t in (details.get("tags") or []) if isinstance(t, str) and 0 < len(t) <= 20]
            result.competitors.append(Offer(listing_id=int(key), shop=shop, title=item["title"],
                query=f"{provider} · {seed}", price=str(item.get("price") or "Unknown"), tags=tags[:30]))
        except Exception:
            result.note += "Competitor details unavailable. "
        if len(shops) == 3:
            break
    result.note += f"{provider} · {len(result.competitors)} comparable shops."


async def expand_keywords(session, req, result):
    e = req.evidence
    seen = set(e.measurements(fresh=True))
    anchors = [x for x in (result.seed, result.secondary) if x]
    # Retain broad coverage and add at most two distinct semantic queries.
    groups = {}
    for idea in e.ideas:
        if idea.cluster:
            groups.setdefault(idea.cluster, []).append(phrase_key(idea.phrase))
    focused = req.reverse and result.click_count is not None and result.click_count < 2
    if focused:
        try:
            await reverse_offers(session, req, result)
        except Exception:
            result.note += "Competitor search unavailable. Using related keywords."
    support = shop_support(e.offers + result.competitors)
    for group in ("Product", "Subject", "Use", "Detail"):
        options = [t for t in groups.get(group, []) if t not in anchors and re.fullmatch("[a-z][a-z '&-]*", t)]
        if focused or not options or len(result.clusters) >= 2:
            continue
        def strength(t):
            row = e.measurements().get(t)
            return (demand_level(row.searches) if row and row.checked_on else 0,
                    support.get(t, 0), -len(t))
        result.clusters[group] = max(options, key=strength)
        anchors.append(result.clusters[group])
    roots = set(" ".join([result.seed,result.secondary]).split())
    vocabulary = set(" ".join(phrase_key(t) for t in [*req.tags, *e.alternatives]).split())
    vocabulary.update(roots)
    if vocabulary & {"statue","figurine","sculpture","figure","statuette"}:
        vocabulary.update({"statue","figurine","sculpture","figure","statuette"})
    vocabulary.update(w for phrases in groups.values() for t in phrases for w in t.split())
    vocabulary.update("for of with decor gift gifts lover lovers collector collectible collection art sculpture display accent ornament home".split())
    # Admit regular plurals without allowing unrelated items into the pool.
    vocabulary.update({w+"s" for w in vocabulary if len(w) > 3 and not w.endswith("s")})
    roots.update({w+"s" for w in roots if len(w) > 3 and not w.endswith("s")})
    # Related stats order candidates only. The bulk check is authoritative.
    ranking, labels = {}, {}
    def add(term, item=None, fallback=False, origin=""):
        term = phrase_key(term)
        tokens = set(term.split())
        if (term in seen or len(term) > 20 or len(tokens) < 2 or
                not re.fullmatch(r"[a-z0-9][a-z0-9 '&-]*", term)):
            return
        level = demand_level(metric(item or {}, "avg_searches"))
        votes = support.get(term, 0)
        if not fallback and (not roots & tokens or (tokens - vocabulary and
                (len(tokens - vocabulary) > 1 or votes < (1 if focused else 2)))):
            return
        score = (demand_level(metric(item or {}, "avg_clicks")) == 2, level == 2, votes >= 2, len(tokens & roots), level, bool(item), not fallback, votes)
        if term not in ranking or score > ranking[term]:
            ranking[term] = score
            # Use the closest discovery phrase, with query provenance as a tie breaker.
            def affinity(group):
                overlap = max(len(tokens & set(t.split())) / len(tokens | set(t.split()))
                              for t in groups[group])
                return overlap, group == origin
            label = max(groups, key=affinity, default="")
            labels[term] = label if label and affinity(label)[0] else "Related"

    for anchor in anchors:
        related = await call(session, "list_related_keywords", keyword=anchor, limit=200, country="usa")
        for item in related.get("keywords", []):
            add(item["keyword"], item, origin=next((k for k,v in result.clusters.items() if v == anchor), ""))
    for term in e.suggestions:
        add(term)
    for term in support:
        add(term)
    for term in e.alternatives:
        add(term, fallback=True)
    for suffix in ("decor", "gift", "collector", "collection", "lovers", "ornament", "display"):
        if any(suffix in phrase_key(t).split() or suffix.rstrip("s") in phrase_key(t).split()
               for t in req.tags + e.alternatives):
            add(f"{result.seed} {suffix}", fallback=True)
    ordered = sorted(ranking, key=ranking.get, reverse=True)
    # Guarantee one check per populated semantic group, then fill on evidence.
    leaders = {}
    for term in ordered:
        if labels[term] in groups:
            leaders.setdefault(labels[term], term)
    chosen = list(dict.fromkeys([*leaders.values(), *ordered]))[:BATCH_SIZE]
    sources = {term:("Competitor tag" if term in support else "eRank adaptive") for term in chosen}
    if sources:
        result.rows = await keyword_rows(session, sources)
        for row in result.rows:
            row.intent = labels[row.phrase]
            if row.phrase in support:
                row.intent += f" · {support[row.phrase]} matching shop(s)"
    return result


class Search(BaseModel):
    product_id: UUID | None = None
    previous: Evidence | None = None
    previous_tags: list[Tag] = Field(default_factory=list, max_length=13)
    ideas: list[SearchIdea] = Field(default_factory=list, max_length=8)
    seed: str = Field(min_length=1, max_length=40, pattern=r"\S")
    listing_ids: list[int] = Field(default_factory=list, max_length=5)
    autocomplete: bool = False
    autocomplete_seed: str = Field(default="", max_length=40)


class TagCheck(BaseModel):
    tags: list[Tag] = Field(max_length=13)
    alternatives: list[Tag] = Field(default_factory=list, max_length=BATCH_SIZE)
    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def require_terms(self):
        if not self.tags and not self.alternatives:
            raise ValueError("Provide a tag or an alternative.")
        return self


def status():
    local = os.getenv("ERANK_VIA_CHATGPT") == "1"
    oauth = not local and bool(os.getenv("ERANK_REDIRECT_URI") and (os.getenv("ERANK_TOKEN_SECRET") or os.getenv("SESSION_SECRET")))
    return {"connect": oauth, "chatgpt": local,
            "erank": bool(shutil.which("codex")) if local else bool(os.getenv("ERANK_ACCESS_TOKEN") or (oauth and TOKEN_PATH.exists())),
            "scrapier": bool(os.getenv("SCRAPIER_API_KEY"))}


class ChatGPTeRank:
    """Serial, read-only calls to the signed-in ChatGPT connector. No model turn."""

    def __init__(self, process):
        self.process = process
        self.seq = 0

    def _rpc(self, method, params):
        self.seq += 1
        msg = {"method": method, "params": params}
        if method != "initialized":
            msg["id"] = self.seq
        self.process.stdin.write(json.dumps(msg).encode() + b"\n")
        self.process.stdin.flush()
        if "id" not in msg:
            return
        for line in self.process.stdout:
            reply = json.loads(line)
            if "id" not in reply:
                continue
            if "method" in reply or reply["id"] != self.seq or "error" in reply:
                raise RuntimeError("ChatGPT connector unavailable")
            return reply["result"]
        raise RuntimeError("Codex connection closed")

    def start(self):
        self._rpc("initialize", {"clientInfo": {"name": "cosmovisions_studio", "version": "1.0"},
                                 "capabilities": {"experimentalApi": True}})
        self._rpc("initialized", {})
        self.thread = self._rpc("thread/start", {"ephemeral": True, "sandbox": "read-only"})["thread"]["id"]

    async def call_tool(self, tool, params):
        if tool not in {"get_account_limits", "list_related_keywords", "list_keyword_top_listings",
                        "get_listing_details", "get_bulk_keyword_stats"}:
            raise ValueError("Unsupported research operation")
        result = await asyncio.to_thread(self._rpc, "mcpServer/tool/call", {
            "threadId": self.thread, "server": "codex_apps", "tool": "erank." + tool, "arguments": params})
        return CallToolResult.model_validate(result)


@asynccontextmanager
async def chatgpt_session():
    # Windows reload mode uses a selector loop without asyncio subprocess support.
    env = {k: v for k, v in os.environ.items() if k not in {
        "APIFY_TOKEN", "SCRAPIER_API_KEY", "ERANK_TOKEN_SECRET", "SESSION_SECRET", "GEMINI_API_KEY", "APP_PASSWORD", "ERANK_ACCESS_TOKEN"}}
    process = subprocess.Popen([shutil.which("codex"), "app-server"], env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        session = ChatGPTeRank(process)
        await asyncio.to_thread(session.start)
        yield session
    finally:
        def close():
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()
        await asyncio.to_thread(close)


def cipher():
    key = hashlib.sha256(("listing-oauth:" + (os.getenv("ERANK_TOKEN_SECRET") or os.environ["SESSION_SECRET"])).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


async def exchange(client, params, previous=None):
    res = await client.post(OAUTH + "token", data={**params, "resource": MCP})
    res.raise_for_status()
    data = res.json()
    record = {"client_id": params["client_id"], "access_token": data["access_token"],
              "refresh_token": data.get("refresh_token") or previous,
              "expires": time.time() + int(data.get("expires_in", 3600))}
    temp = TOKEN_PATH.with_suffix(".tmp")
    temp.write_bytes(cipher().encrypt(json.dumps(record).encode()))
    temp.replace(TOKEN_PATH)
    return record["access_token"]


@router.post("/connect")
async def connect(request: Request):
    if not status()["connect"]:
        raise HTTPException(409, "Configure the eRank callback and session secret first.")
    callback = os.environ["ERANK_REDIRECT_URI"]
    if request.headers.get("origin") != callback.split("/api/")[0]:
        raise HTTPException(403, "Open Studio at the configured callback origin.")
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    client_id = os.getenv("ERANK_CLIENT_ID", "").strip()
    if not client_id:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                reg = await client.post(OAUTH + "register", json={
                    "client_name": "Studio Listing Assistant", "redirect_uris": [callback],
                    "token_endpoint_auth_method": "none", "response_types": ["code"],
                    "grant_types": ["authorization_code", "refresh_token"], "scope": "mcp:use",
                })
                reg.raise_for_status()
                client_id = reg.json()["client_id"]
        except Exception:
            raise HTTPException(502, "eRank registration failed. Check the callback and provider availability.")
    query = urlencode(dict(client_id=client_id, redirect_uri=callback, state=state, response_type="code",
                           scope="mcp:use", resource=MCP, code_challenge=challenge, code_challenge_method="S256"))
    response = RedirectResponse(OAUTH + "authorize?" + query, status_code=303)
    cookie = cipher().encrypt(json.dumps([client_id, verifier, state]).encode()).decode()
    response.set_cookie("erank_flow", cookie, max_age=600, httponly=True, samesite="lax",
                        secure=callback.startswith("https://"), path="/api/listings/callback")
    return response


@router.get("/callback")
async def callback(request: Request, state: str = "", code: str = ""):
    try:
        client_id, verifier, expected = json.loads(cipher().decrypt(
            request.cookies["erank_flow"].encode(), ttl=600))
        if not code or not secrets.compare_digest(state, expected):
            raise ValueError()
        async with token_lock, httpx.AsyncClient(timeout=15) as client:
            await exchange(client, dict(client_id=client_id, code=code, code_verifier=verifier,
                           grant_type="authorization_code", redirect_uri=os.environ["ERANK_REDIRECT_URI"]))
    except Exception:
        raise HTTPException(400, "eRank sign-in did not complete. Return to Studio and reconnect.")
    response = RedirectResponse("/#listing", status_code=303)
    response.delete_cookie("erank_flow", path="/api/listings/callback")
    return response


async def access_token():
    if os.getenv("ERANK_ACCESS_TOKEN"):
        return os.environ["ERANK_ACCESS_TOKEN"]
    async with token_lock:
        record = json.loads(cipher().decrypt(TOKEN_PATH.read_bytes()))
        if record["expires"] > time.time() + 60:
            return record["access_token"]
        async with httpx.AsyncClient(timeout=15) as client:
            return await exchange(client, dict(client_id=record["client_id"], grant_type="refresh_token",
                                  refresh_token=record["refresh_token"]), record["refresh_token"])


async def call(session, tool, **params):
    result = await session.call_tool(tool, params)
    if result.isError:
        raise ValueError("Research tool unavailable")
    data = result.structuredContent or json.loads(result.content[0].text)
    if "content" in data and isinstance(data["content"], list):
        data = json.loads(data["content"][0]["text"])
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("Research data unavailable")
    return data


def metric(row, key):
    value = row.get(key)
    if isinstance(value, dict):
        label = value.get("competition_label")
        if label is None:
            label = value.get("value")
        if label is not None:
            return str(label) + (value.get("suffix") or "")
        value = value.get("error")
    return str(value) if value is not None else "Unknown"


def quota_message(quota):
    reset = quota.get("reset_at") or quota.get("resets_at")
    message = "Daily eRank allowance reached."
    if quota.get("used") is not None and quota.get("limit") is not None:
        message += f" Used {quota['used']} of {quota['limit']}."
    if reset:
        message += f" Resets at {reset}."
    return message


async def keyword_rows(session, sources):
    terms = list(sources)[:BATCH_SIZE]
    result = await call(session, "get_bulk_keyword_stats", keywords=terms, country="usa")
    restriction = result.get("restriction") or {}
    if not isinstance(restriction, dict):
        restriction = {}
    status = restriction.get("reason") or result.get("status")
    stats = result.get("keywords")
    if not stats and status in ("usage_limited", "plan_limited", "no_data"):
        stats = {term: {"status": status} for term in terms}
    if isinstance(stats, list):
        stats = {r["keyword"]: r for r in stats if isinstance(r, dict) and isinstance(r.get("keyword"), str)}
    if not isinstance(stats, dict):
        raise ValueError("Invalid eRank keyword response.")
    stats = {phrase_key(k): v for k, v in stats.items() if isinstance(v, dict)}
    rows = []
    for term in terms:
        row = stats.get(phrase_key(term), {})
        flags = str([row.get("status"), row.get("restriction"), row.get("restrictions"),
                     status if not row else None]).lower()
        note, checked = "", False
        if "usage_limited" in flags:
            note = quota_message(restriction)
        elif "plan_limited" in flags:
            note = "Metrics unavailable on the current plan."
        elif row.get("error") or phrase_key(row.get("keyword") or term) != phrase_key(term):
            row = {}
            note = "No matching eRank result."
        elif row.get("status") == "no_data":
            note, checked = "eRank returned no estimate for this phrase.", True
        elif any(row.get(k) is not None for k in ("avg_searches", "competition", "avg_clicks", "ctr")):
            checked = True
        else:
            note = "No matching eRank result."
        rows.append(Keyword(phrase=term, source=sources[term], searches=metric(row, "avg_searches"),
                            competition=metric(row, "competition"), ctr=metric(row, "ctr"),
                            clicks=metric(row, "avg_clicks"), reason=note, checked_on=today() if checked else ""))
    return rows


def historical_demand(product_id, portfolios=None):
    """Use the newest recorded observation per selected phrase in this product only."""
    with db.get_conn() as conn:
        records = conn.execute("SELECT body FROM listing_versions WHERE id=? ORDER BY revision DESC LIMIT 20",
                               (str(product_id),)).fetchall()
    found = {}
    for record in records:
        body = json.loads(record["body"])
        raw = body.get("evidence") or {}
        if raw.get("source") != "eRank" or raw.get("needs_review"):
            continue
        ordered = list(dict.fromkeys(phrase_key(t) for t in body.get("fields", {}).get("tags", [])))
        selected = set(ordered)
        if portfolios is not None and len(ordered) == 13:
            portfolios.append(ordered)
        for group in ("tag_checks", "adaptive", "keywords", "history"):
            items = (raw.get(group) or {}).get("rows") if group == "adaptive" else raw.get(group)
            for item in items or []:
                term = phrase_key(item["phrase"])
                if term in selected and term not in found and item.get("checked_on"):
                    found[term] = Keyword.model_validate(item)
    return found


def saturated(row):
    value = row.competition.replace(",", "").strip()
    return value.isdecimal() and len(value) <= 15 and int(value) >= 1_000_000


async def carry_history(session, evidence, previous, tags, product_id=None):
    """Carry only checked eRank phrases, never old seller claims or fit decisions."""
    if not previous or previous.source != "eRank" or previous.needs_review:
        return
    rows = previous.measurements()
    saved_sets = []
    archive = historical_demand(product_id, saved_sets) if product_id else {}
    for term, row in archive.items():
        if term not in rows or row.checked_on > rows[term].checked_on:
            rows[term] = row
    portfolios = []
    for portfolio in [tags, *previous.previous_sets, *saved_sets]:
        normalized = list(dict.fromkeys(phrase_key(t) for t in portfolio))
        if (len(normalized) == 13 and all(t in rows and rows[t].checked_on for t in normalized)
                and not any(set(normalized) == set(other) for other in portfolios)):
            portfolios.append(normalized)
    # Keep the actual last selection available even when older sets outrank it.
    if portfolios and portfolios[0] == [phrase_key(t) for t in tags]:
        evidence.recovery_tags = portfolios[0]
    # Shortlist the strongest distinct revisions before spending quota on rechecks.
    # These metrics never bypass today's eligibility, lock or fit checks.
    if saved_sets:
        observed = {**rows, **evidence.measurements(fresh=True)}
        def strength(group):
            return (sum(demand_level(observed[t].clicks) == 2 and not saturated(observed[t]) for t in group),
                    sum(demand_level(observed[t].searches) == 2 and not saturated(observed[t]) for t in group),
                    sum(bool(demand_level(observed[t].searches)) for t in group))
        portfolios.sort(key=strength, reverse=True)
    evidence.previous_sets = portfolios[:2]
    # Keep both complete sets ahead of high-demand alternatives, newest first.
    extra = [t for t,r in rows.items() if r.checked_on and (demand_level(r.searches) == 2 or demand_level(r.clicks) == 2)
             and 0 < len(t) <= 20 and not re.search(r"[,\r\n]",r.phrase)]
    extra.sort(key=lambda t: (not saturated(rows[t]), t in archive, demand_level(rows[t].clicks),
                              rows[t].checked_on), reverse=True)
    wanted = list(dict.fromkeys([t for group in evidence.previous_sets for t in group] + evidence.recovery_tags + extra))[:40]
    fresh = evidence.measurements(fresh=True)
    stale = [t for t in wanted if t not in fresh and rows[t].checked_on != today()]
    for start in range(0, len(stale), BATCH_SIZE):
        batch = stale[start:start+BATCH_SIZE]
        updates = await keyword_rows(session, dict.fromkeys(batch, "History check"))
        rows.update({phrase_key(r.phrase):r for r in updates})
    evidence.history = [Keyword(phrase=t, source="Previous research", checked_on=rows[t].checked_on,
                               searches=rows[t].searches, clicks=rows[t].clicks, ctr=rows[t].ctr,
                               competition=rows[t].competition)
                        for t in wanted if t not in fresh and rows[t].checked_on == today()]
    if any(t not in fresh and rows[t].checked_on != today() for t in wanted):
        evidence.warnings.append("Some previous phrases could not be verified today and were omitted.")


async def keyword_quota(session):
    limits = await call(session, "get_account_limits")
    quota = limits.get("capabilities", {}).get("keyword_research", {}).get("limits", {}).get("searches_per_day", {})
    result = {k: quota.get(k) for k in ("remaining", "used", "limit", "resets_at", "unlimited", "is_exhausted")}
    result["resets_at"] = result["resets_at"] or quota.get("reset_at")
    plan = (limits.get("plan") or {}).get("id")
    if plan in ("free", "basic", "pro", "expert"):
        result["plan"] = plan.title()
    if result["remaining"] == 0 and not result["unlimited"]:
        result["is_exhausted"] = True
    return result


def demand_anchor(seed, ideas):
    """Find the recurring product noun or subject in the original seed."""
    words = offer_words(seed) - {"set", "decor", "home", "gift", "display", "stand", "wood", "tabletop"}
    counts = Counter(word for idea in ideas for word in offer_words(idea.phrase)
                     if word in words and len(word) >= 3)
    return max(sorted(counts), key=counts.get, default="")


def reverse_demand(seed, related, ideas):
    """Rank observed demand before buyer-copy generation. Bulk checks remain authoritative."""
    anchors = offer_words(seed) - {"decor", "stand", "home", "gift", "display", "set", "wood", "tabletop"}
    context = anchors.union(*(offer_words(i.phrase) for i in ideas))
    vocabulary = context | {"gift","collector","collectible","collection","decor","accent","lover","art","display","home","ornament","stand"}
    if context & {"statue","figurine","sculpture","figure","statuette"}:
        vocabulary.update({"statue","figurine","sculpture","figure","statuette"})
    ranked = {}
    for item in related:
        term = phrase_key(item["keyword"])
        words = offer_words(term)
        if (len(term) > 20 or len(words) < 2 or not words & anchors
                or not re.fullmatch(r"[a-z0-9][a-z0-9 '&-]*", term)
                or demand_level(metric(item, "avg_searches")) != 2
                or not words <= vocabulary):
            continue
        ranked[term] = (len(words & anchors), len(words & context),
                        demand_level(metric(item, "avg_clicks")), -len(words - context))
    return sorted(ranked, key=ranked.get, reverse=True)


async def collect(session, req):
    if isinstance(req, AdaptiveSearch):
        plan = adaptive_plan(req)
        if not plan:
            return req.evidence.adaptive
    quota = await keyword_quota(session)
    if quota.get("is_exhausted"):
        raise HTTPException(429, quota_message(quota))
    if isinstance(req, AdaptiveSearch):
        if req.comparison:
            await reverse_offers(session, req, plan)
            return plan
        return await expand_keywords(session, req, plan)
    if isinstance(req, TagCheck):
        sources = {phrase_key(t): "eRank tag check" for t in req.tags}
        for term in req.alternatives:
            if len(sources) >= BATCH_SIZE:
                break
            sources.setdefault(phrase_key(term), "eRank alternative")
        return await keyword_rows(session, sources)
    seed = req.seed.strip().lower()
    evidence = Evidence(source="eRank", date=today())
    sources = {seed: "Seller seed"}
    for idea in req.ideas:
        term = phrase_key(idea.phrase)
        if not term or term in sources:
            continue
        sources[term] = "Photo observation" if idea.basis == "Photo" else "Seller facts"
        evidence.ideas.append(idea)
    related = await call(session, "list_related_keywords", keyword=seed, limit=200, country="usa")
    reverse = reverse_demand(seed, related.get("keywords", []), evidence.ideas)
    if len(reverse) < 3 and evidence.ideas:
        # One broader query can surface measured language absent from a long-tail seed.
        anchor = demand_anchor(seed, evidence.ideas)
        if anchor and anchor != seed:
            try:
                broader = await call(session, "list_related_keywords", keyword=anchor, limit=200, country="usa")
                reverse = reverse_demand(seed, related.get("keywords", []) + broader.get("keywords", []), evidence.ideas)
            except (ValueError, KeyError, RuntimeError):
                evidence.warnings.append("Broader demand search unavailable. Using seed results.")
    reverse = [term for term in reverse if term not in sources][:8]
    for term in reverse:
        sources[term] = "Reverse demand"
    for item in related.get("keywords", [])[:12]:
        sources.setdefault(item["keyword"].strip().lower(), "eRank related")
    if req.autocomplete:
        evidence.autocomplete_seed = req.autocomplete_seed.strip().lower() or seed
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                res = await client.get("https://api.scrapier.io/api/v2/etsy-search-suggestions/",
                                       headers={"X-API-Key": os.environ["SCRAPIER_API_KEY"]},
                                       params=dict(queries=evidence.autocomplete_seed, country="US", locale="en-US", expand="false"))
                res.raise_for_status()
                evidence.suggestions = [item["query"].strip() for item in res.json()["data"]["suggestions"][:40]]
                for phrase in evidence.suggestions:
                    sources.setdefault(phrase.lower(), "Scrapier autocomplete")
        except httpx.HTTPStatusError as exc:
            reason = {402: "Insufficient Scrapier credits", 401: "Missing Scrapier key",
                      403: "Invalid Scrapier key", 429: "Scrapier rate limited"}.get(exc.response.status_code, "Autocomplete unavailable")
            evidence.warnings.append(reason + ". Only eRank data was used.")
        except Exception:
            evidence.warnings.append("Autocomplete unavailable. Only eRank data was used.")
    ranked = await call(session, "list_keyword_top_listings", keyword=seed, country="usa", limit=15)
    items = {int(i["listing_id"]): i for i in ranked["listings"]}
    origins = dict.fromkeys(items, seed)
    selected = dict.fromkeys(req.listing_ids)
    shops = {items[i]["shop_name"] for i in selected if i in items}
    # Spend detail lookups on comparable shops first. Keep explicit links for audit.
    def exclusion(item):
        return offer_exclusion(seed, item.get("title") or "", evidence.ideas)
    seed_terms = offer_words(seed)
    comparable = {phrase_key(i["shop_name"]) for i in items.values() if not exclusion(i)}
    if len(comparable) < 5 and len(selected) < 5 and evidence.ideas:
        options = [*reverse, *(phrase_key(i.phrase) for i in evidence.ideas if i.cluster == "Product")]
        query = next((t for t in options if t != seed and not offer_exclusion(seed, t, evidence.ideas)), "")
        if query:
            try:
                more = await call(session, "list_keyword_top_listings", keyword=query, country="usa", limit=15)
                for item in more["listings"]:
                    key = int(item["listing_id"])
                    items.setdefault(key, item)
                    origins.setdefault(key, query)
            except (ValueError, KeyError, RuntimeError):
                evidence.warnings.append("Secondary competitor query unavailable. Using the initial results.")
    def closeness(pair):
        words = offer_words(pair[1].get("title") or "")
        return (bool(exclusion(pair[1])), -len(seed_terms & words), pair[1].get("rank") or 999)
    shops = {phrase_key(s) for s in shops}
    for key, item in sorted(items.items(), key=closeness):
        if len(selected) >= 5:
            break
        shop = phrase_key(item["shop_name"])
        if shop not in shops:
            selected[key] = None
            shops.add(shop)
    for key in selected:
        item = items.get(key, {})
        try:
            details = await call(session, "get_listing_details", listing_id=key)
        except Exception:
            evidence.warnings.append(f"Details unavailable for listing {key}.")
            details = {}
        if not item and not details:
            continue
        row = {**details, **item}
        evidence.offers.append(Offer(
            research_image=next((row[name] for name in ("image_url", "url_570xN", "thumbnail_url")
                                 if isinstance(row.get(name), str) and row[name].startswith("https://")), None),
            research_reviews=row["review_count"] if type(row.get("review_count")) is int else None,
            listing_id=key, exclusion=exclusion(row), title=row.get("title") or "Untitled", shop=row.get("shop_name") or "Unknown",
            price=f"{row.get('price', 'Unknown')} {row.get('currency_code') or ''}".strip(),
            query=f"{origins[key]} · #{item['rank']}" if item else "Supplied listing", tags=details.get("tags") or []))
    # A niche query can return only its seed. Include relevant competitor tags in the same batch.
    seed_words = set(seed.split()) - {"the", "for", "a", "and", "of", "in", "with"}
    counts = evidence.shop_counts
    for term in sorted(counts, key=lambda t:-counts[t]):
        if seed_words.intersection(term.split()):
            sources.setdefault(term, "Competitor tag")
    # Keep seller and photo ideas first. Reserve up to four slots for corroborated tags.
    recurring = [t for t,n in counts.items() if n >= 2 and t in sources
                 and seed_words.intersection(t.split())]
    head = [seed, *(phrase_key(i.phrase) for i in evidence.ideas)]
    sources = {t:sources[t] for t in [*head,*sorted(recurring,key=lambda t:-counts[t])[:4],*reverse[:8],*sources]}
    terms = [t for t in sources if 0 < len(t) <= 40][:BATCH_SIZE]
    try:
        evidence.keywords = await keyword_rows(session, {t: sources[t] for t in terms})
        if evidence.keywords[0].reason:
            evidence.warnings.append(evidence.keywords[0].reason)
    except (ValueError, KeyError):
        reason = "eRank keyword response unavailable. Retry when the provider is available."
        evidence.keywords = [Keyword(phrase=t, source=sources[t], reason=reason) for t in terms]
        evidence.warnings.append(reason)
    for row in evidence.keywords:
        if row.source == "Reverse demand":
            row.intent = "Discovered from related searches with 20+ searches. Use the exact bulk check for selection."
    for row, idea in zip(evidence.keywords[1:], evidence.ideas):
        row.intent = (f"Photo {idea.photo} · " if idea.photo else "Seller facts · ") + idea.detail
    evidence.keywords[0].intent = f"{len(items)} ranked results checked across {len({i['shop_name'] for i in items.values()})} shops. Review the sample for fit."
    await carry_history(session, evidence, req.previous, req.previous_tags, req.product_id)
    return evidence


def local_connector(request):
    local = status()["chatgpt"]
    if local and (request.url.hostname not in {"localhost", "127.0.0.1", "::1"} or
                  not request.client or request.client.host not in {"127.0.0.1", "::1"}):
        raise HTTPException(403, "Open Studio on this computer to use the ChatGPT connector.")
    return local


async def erank_request(local, req=None):
    async def execute(session):
        if req is None:
            return await keyword_quota(session)
        return await collect(session, req)

    if local:
        async with chatgpt_session() as session:
            return await execute(session)
    token = await access_token()
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=30) as client:
        # Leave the MCP task groups before propagating application errors.
        error = None
        async with streamable_http_client(MCP, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                try:
                    return await execute(session)
                except HTTPException as exc:
                    error = exc
        if error:
            raise error


@router.post("/connections")
async def connections(request: Request):
    config = status()
    local = local_connector(request)

    async def erank_check():
        if not config["erank"]:
            return {"status": "Sign in required" if config["connect"] else "Not configured"}
        try:
            async with asyncio.timeout(25):
                quota = await erank_request(local)
                if not quota["unlimited"] and quota["remaining"] is None and not quota["is_exhausted"]:
                    return {"status": "Connected · quota unknown"}
                return {"status": "Quota exhausted" if quota["is_exhausted"] else "Connected", "quota": quota}
        except Exception:
            return {"status": "Check failed. Verify access or reconnect."}

    async def scrapier_check():
        if not config["scrapier"]:
            return {"status": "Not configured"}
        try:
            async with asyncio.timeout(18), httpx.AsyncClient(headers={"X-API-Key": os.environ["SCRAPIER_API_KEY"]}) as client:
                async with streamable_http_client("https://mcp.scrapier.io/mcp", http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        balance = (await call(session, "get_account")).get("credit_balance")
                        if type(balance) not in (int, float):
                            return {"status": "Connected · balance unknown"}
                        return {"status": "Connected" if balance >= 10 else "Connected · insufficient credits",
                                "credits": balance}
        except Exception:
            return {"status": "Check failed. Verify API key or service."}

    erank, scrapier = await asyncio.gather(erank_check(), scrapier_check())
    return {"erank": erank, "scrapier": scrapier, "mode": "Local ChatGPT" if local else "Direct MCP"}


@router.post("/research")
async def research(req: AdaptiveSearch | TagCheck | Search, request: Request):
    if isinstance(req, AdaptiveSearch) and not adaptive_plan(req):
        return req.evidence.adaptive
    local = local_connector(request)
    if not status()["erank"]:
        raise HTTPException(409, "Connect eRank first or draft from seller facts.")
    if isinstance(req, Search) and req.autocomplete and not status()["scrapier"]:
        raise HTTPException(409, "Scrapier is not configured.")
    try:
        async with asyncio.timeout(100):
            return await erank_request(local, req)
    except HTTPException:
        raise
    except Exception:
        if local:
            raise HTTPException(502, "Research unavailable. Check Codex sign-in, the ChatGPT eRank connection and quota. Existing evidence was kept.")
        raise HTTPException(502, "Research unavailable. Check eRank sign-in and quota. Existing evidence was kept.")
