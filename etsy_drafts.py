"""Owner-only Etsy Open API v3 sessions. A restart requires a new sign-in."""
import base64
import hashlib
import os
import secrets
import time
from decimal import Decimal
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, PositiveInt

import db
import listings

router = APIRouter(prefix="/api/etsy")
COOKIE = "__Host-studio-etsy"
API = "https://api.etsy.com/v3/application/"
SCOPES = {"shops_r", "listings_r", "listings_w"}
# Single-worker Studio keeps short-lived grants in memory only, never refresh tokens.
sessions = {}


def origin():
    return os.getenv("ETSY_ORIGIN", "https://" + os.getenv("RAILWAY_PUBLIC_DOMAIN", "")).rstrip("/")


def configured():
    url = urlsplit(origin())
    return bool(url.scheme == "https" and url.hostname and not url.path and
                os.getenv("APP_PASSWORD", "").strip() and os.getenv("ETSY_KEYSTRING") and
                os.getenv("ETSY_SHARED_SECRET") and os.getenv("ETSY_SHOP_ID", "").isdigit())


def writing():
    return configured() and os.getenv("ETSY_DRAFT_WRITES") == "true"


def same_origin(request):
    if not configured() or request.headers.get("origin") != origin():
        raise HTTPException(403, "Use the configured Studio domain.")


def session(request):
    for key, value in list(sessions.items()):
        if value["expires"] <= time.time():
            sessions.pop(key, None)
    return sessions.get(request.cookies.get(COOKIE))


def owner(request):
    same_origin(request)
    current = session(request)
    if not current or current.get("shop") != os.getenv("ETSY_SHOP_ID"):
        raise HTTPException(403, "Sign in as the Etsy shop owner.")
    return current


@router.get("/status")
def status(request: Request):
    current = session(request) or {}
    connected = configured() and current.get("shop") == os.getenv("ETSY_SHOP_ID")
    return dict(configured=configured(), connected=connected, writable=connected and writing(),
                name=current.get("name") if connected else None, shop=current.get("shop") if connected else None)


def bind(response, data):
    sid = secrets.token_urlsafe(32)
    sessions[sid] = data
    response.set_cookie(COOKIE, sid, secure=True, httponly=True, samesite="lax", path="/", max_age=3600)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/connect")
def connect(request: Request):
    same_origin(request)
    session(request)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    scopes = SCOPES if writing() else SCOPES - {"listings_w"}
    params = dict(response_type="code", client_id=os.environ["ETSY_KEYSTRING"],
                  redirect_uri=origin()+"/api/etsy/callback", scope=" ".join(sorted(scopes)),
                  state=state, code_challenge=challenge, code_challenge_method="S256")
    return bind(RedirectResponse("https://www.etsy.com/oauth/connect?" + urlencode(params), 303),
                dict(state=state, verifier=verifier, expires=time.time()+600, scopes=scopes))


def call(token, path, **kwargs):
    headers = {"Authorization": "Bearer " + token,
               "x-api-key": os.environ["ETSY_KEYSTRING"] + ":" + os.environ["ETSY_SHARED_SECRET"]}
    try:
        result = httpx.request("POST" if kwargs else "GET", API+path, headers=headers,
                               timeout=35, follow_redirects=False, **kwargs)
        result.raise_for_status()
        return result.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Etsy request failed. Check the shop before retrying.") from None


def identity(token):
    shop = os.environ["ETSY_SHOP_ID"]
    me = call(token, "users/me")
    if str(me.get("shop_id")) != shop:
        raise HTTPException(403, "Wrong Etsy shop.")
    info = call(token, "shops/" + shop)
    if (str(info.get("shop_id")) != shop or not me.get("user_id") or
            me["user_id"] != info.get("user_id")):
        raise HTTPException(403, "Owner verification failed.")
    return info


@router.get("/callback")
def callback(request: Request):
    pending = sessions.pop(request.cookies.get(COOKIE), None)
    state = request.query_params.get("state", "")
    code = request.query_params.get("code")
    if not (configured() and pending and "verifier" in pending and pending["expires"] > time.time()
            and secrets.compare_digest(state.encode(), pending["state"].encode()) and code):
        raise HTTPException(403, "Invalid or expired authorization. Start again.")
    try:
        res = httpx.post("https://api.etsy.com/v3/public/oauth/token", timeout=20, data=dict(
            grant_type="authorization_code", client_id=os.environ["ETSY_KEYSTRING"],
            redirect_uri=origin()+"/api/etsy/callback", code=code, code_verifier=pending["verifier"]))
        res.raise_for_status()
        data = res.json()
        token = data["access_token"]
        ttl = min(3300, int(data["expires_in"])-60)
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Etsy sign-in failed.") from None
    info = identity(token)
    return bind(RedirectResponse("/#products", 303),
                dict(token=token, shop=str(info["shop_id"]), name=info["shop_name"],
                     scopes=pending["scopes"], expires=time.time()+ttl))


@router.post("/disconnect")
def disconnect(request: Request, response: Response):
    same_origin(request)
    sessions.pop(request.cookies.get(COOKIE), None)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True)
    return {"connected": False}


def choices(token):
    info = identity(token)
    base = f"shops/{info['shop_id']}/"
    def fetch(endpoint):
        return call(token, base+endpoint)["results"]
    def leaves(nodes, prefix=""):
        for node in nodes:
            name = prefix + node["name"]
            if node.get("children"):
                yield from leaves(node["children"], name+" / ")
            else:
                yield node["id"], name
    processing = []
    for offset in range(0, 10000, 100):
        rows = fetch(f"readiness-state-definitions?limit=100&offset={offset}")
        processing.extend(rows)
        if len(rows) < 100:
            break
    return dict(currency=info["currency_code"], languages=info["languages"],
                category=dict(leaves(call(token, "seller-taxonomy/nodes")["results"])),
                shipping={r["shipping_profile_id"]:r["title"] for r in fetch("shipping-profiles") if not r.get("is_deleted")},
                processing={r["readiness_state_id"]:r["processing_days_display_label"] for r in processing},
                returns={r["return_policy_id"]:("Returns " + str(r.get("return_deadline")) + " days"
                         if r["accepts_returns"] else "No returns") for r in fetch("policies/return")})


@router.post("/profiles")
def profiles(request: Request):
    return choices(owner(request)["token"])


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: PositiveInt
    confirm_shop: str
    confirm_draft: bool


def serialize(draft, allowed):
    offer = draft["offer"]
    if (offer["currency"] != allowed["currency"] or not allowed["languages"]
            or allowed["languages"][0].split("-")[0] != "en"):
        raise HTTPException(422, "Check the shop currency and primary language.")
    if offer["maker"] not in ("i_did","collective") or offer["made"] not in ("2020_2026","made_to_order"):
        raise HTTPException(422, "Only current seller-made physical items are supported.")
    fields = draft["fields"]
    body = dict(title=fields["title"], description=fields["description"], tags=",".join(fields["tags"]),
                price=offer["price"], quantity=offer["quantity"], type="physical", is_supply="false",
                who_made=offer["maker"], when_made=offer["made"],
                should_auto_renew=str(offer["renewal"] == "Automatic").lower())
    for field, key in (("category","taxonomy_id"),("shipping","shipping_profile_id"),
                       ("processing","readiness_state_id"),("returns","return_policy_id")):
        match = [i for i, label in allowed[field].items() if f"{i} · {label}" == offer[field]]
        if len(match) != 1:
            raise HTTPException(422, "Choose the current Etsy " + field + " option.")
        body[key] = str(match[0])
    return body


def receipt(shop, key):
    with db.get_conn() as conn:
        row = conn.execute("SELECT revision,remote_id,status FROM etsy_attempts WHERE shop=? AND id=?",
                           (shop,key)).fetchone()
    return dict(row) if row else {}


@router.post("/{listing_id}/receipt")
def read_receipt(request: Request, listing_id: UUID):
    return receipt(owner(request)["shop"], str(listing_id))


def confirm_remote(token, remote, shop):
    listing = call(token, "listings/"+remote)
    if (listing.get("state") != "draft" or str(listing.get("shop_id")) != shop
            or str(listing.get("listing_id")) != remote):
        raise HTTPException(409, "Cannot verify private draft. Check Etsy.")
    return listing


@router.post("/{listing_id}/draft")
def create(request: Request, listing_id: UUID, payload: Create):
    grant = owner(request)
    shop, token, key = grant["shop"], grant["token"], str(listing_id)
    if not (writing() and SCOPES <= grant["scopes"] and payload.confirm_draft and payload.confirm_shop == shop):
        raise HTTPException(403, "Private draft access required.")
    previous = receipt(shop, key)
    if previous:
        if previous["revision"] == payload.revision and previous["status"] == "verified":
            return previous
        raise HTTPException(409, "Prior attempt recorded. Inspect the existing Etsy draft.")
    draft, issues = listings.inspect_revision(listing_id, payload.revision)
    if (draft.get("simulation") or draft.get("archived") or draft["sku"].upper().startswith("TEST-")
            or "simulation" in draft["name"].lower() or any(
                p["image_id"].upper().startswith("TEST-") for p in draft["buyer_photos"] if p["image_id"])):
        raise HTTPException(409, "Archived or simulated products cannot be sent.")
    if issues:
        raise HTTPException(422, " ".join(issues))
    form = serialize(draft, choices(token))
    for photo in draft["buyer_photos"]:
        listings.photo_bytes(photo)
    with db.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = conn.execute("SELECT MAX(revision) FROM listing_versions WHERE id=?", (key,)).fetchone()[0]
        if latest != payload.revision or owner(request) is not grant:
            raise HTTPException(409, "Review the latest draft first.")
        if conn.execute("""SELECT 1 FROM buyer_photos b LEFT JOIN images i ON i.id=b.image_id
                            WHERE b.id=? AND b.revision=? AND (i.id IS NULL OR i.review_status!='approved')""",
                        (key, latest)).fetchone():
            raise HTTPException(409, "Photo approval changed.")
        if not conn.execute("INSERT OR IGNORE INTO etsy_attempts VALUES (?,?,?,?,?,?,?)",
                            (shop, key, latest, draft["sku"].strip().casefold(), None, "pending", db._now_iso())).rowcount:
            raise HTTPException(409, "Existing draft attempt for this product or SKU.")
    # From here on all ambiguous outcomes require reconciliation. No automatic POST retries.
    base = "shops/"+shop+"/listings"
    created = call(token, base, data=form)
    remote = str(created.get("listing_id"))
    if not remote.isdigit():
        raise HTTPException(502, "Unknown result. Inspect the shop before continuing.")
    with db.get_conn() as conn:
        conn.execute("UPDATE etsy_attempts SET remote_id=?,status='partial' WHERE shop=? AND id=?", (remote,shop,key))
    ids = []
    for rank, photo in enumerate(draft["buyer_photos"], 1):
        if owner(request) is not grant or not writing():
            raise HTTPException(403, "Reconnect to inspect the partial draft.")
        confirm_remote(token, remote, shop)
        image = call(token, base+"/"+remote+"/images",
                     data=dict(rank=str(rank), overwrite="false", alt_text=photo["alt"]),
                     files={"image": (photo["image_id"], listings.photo_bytes(photo))})
        ids.append(image["listing_image_id"])
    result = confirm_remote(token, remote, shop)
    images = sorted(call(token, "listings/"+remote+"/images")["results"], key=lambda r:r["rank"])
    money = result["price"]
    exact = ("title","description","quantity","taxonomy_id","shipping_profile_id","return_policy_id",
             "readiness_state_id","who_made","when_made")
    if (any(str(result.get(k)) != form[k] for k in exact)
            or result.get("should_auto_renew") != (form["should_auto_renew"] == "true")
            or result.get("is_supply") is not False
            or sorted(result.get("tags", [])) != sorted(draft["fields"]["tags"])
            or money["currency_code"] != draft["offer"]["currency"]
            or Decimal(money["amount"])/money["divisor"] != Decimal(form["price"])
            or [i["listing_image_id"] for i in images] != ids
            or [i.get("alt_text") or "" for i in images] != [p["alt"] for p in draft["buyer_photos"]]):
        raise HTTPException(409, "Readback differs. Review the private draft on Etsy.")
    with db.get_conn() as conn:
        conn.execute("UPDATE etsy_attempts SET status='verified' WHERE shop=? AND id=?", (shop,key))
    return receipt(shop, key)

