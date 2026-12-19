"""Owner-only private Etsy draft workflow, enabled only with a simulated transport."""

import base64
import hashlib
import json
import os
import re
import secrets
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from threading import RLock
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

import db
import listings

router = APIRouter(prefix="/api/etsy")
COOKIE = "__Host-studio-etsy"
PENDING_COOKIE = "__Host-studio-etsy-pending"
API = "https://api.etsy.com/v3/application/"
TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"
# A browser must never navigate to Etsy during the offline rehearsal.
AUTHORIZE_URL = "https://etsy.invalid/oauth/connect"
READ_SCOPES = {"shops_r", "listings_r"}
SCOPES = READ_SCOPES | {"listings_w"}
LEASE_SECONDS = 180
PREVIEW_SECONDS = 300
ID = re.compile(r"[1-9][0-9]{0,18}", re.ASCII)
PROFILE_FIELDS = {
    "category": "taxonomy_id", "shipping": "shipping_profile_id",
    "processing": "readiness_state_id", "returns": "return_policy_id",
}
EDIT_FIELDS = {
    "title", "description", "tags", "taxonomy_id", "shipping_profile_id",
    "return_policy_id", "who_made", "when_made", "should_auto_renew",
}
CHECK_FIELDS = EDIT_FIELDS | {"price", "quantity", "type", "is_supply", "readiness_state_id"}
SAFE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
sessions = {}
pending_grants = {}
session_lock = RLock()
# The application has no configuration switch that installs a network transport.
transport: httpx.MockTransport | None = None


def origin():
    return os.getenv("ETSY_ORIGIN", "https://" + os.getenv("RAILWAY_PUBLIC_DOMAIN", "")).rstrip("/")


def identifier(value):
    value = str(value)
    if not ID.fullmatch(value) or int(value) > 9223372036854775807:
        raise HTTPException(502, "Etsy returned an invalid identifier.")
    return value


def configured():
    try:
        url = urlsplit(origin())
        valid_origin = url.scheme == "https" and url.hostname and not (
            url.path or url.query or url.fragment or url.username or url.password
        )
    except ValueError:
        return False
    return bool(isinstance(transport, httpx.MockTransport) and valid_origin
                and all(os.getenv(k, "").strip() for k in (
                    "APP_PASSWORD", "ETSY_KEYSTRING", "ETSY_SHARED_SECRET",
                    "ETSY_EXPECTED_CURRENCY", "ETSY_EXPECTED_LANGUAGE"))
                and all(ID.fullmatch(os.getenv(k, "")) for k in ("ETSY_SHOP_ID", "ETSY_OWNER_USER_ID")))


def writing():
    return configured() and os.getenv("ETSY_DRAFT_WRITES") == "true"


def iso_time(when=None):
    return datetime.fromtimestamp(when if when is not None else time.time(), timezone.utc).isoformat(
        timespec="seconds"
    )


def same_origin(request):
    if not configured() or request.headers.get("origin") != origin():
        raise HTTPException(403, "Use the configured Studio domain.")


def prune_sessions():
    now = time.time()
    for records in (sessions, pending_grants):
        for key, value in list(records.items()):
            if value["expires"] <= now:
                records.pop(key)


def grant_scope():
    return (origin(), os.getenv("ETSY_SHOP_ID"), os.getenv("ETSY_OWNER_USER_ID"),
            os.getenv("ETSY_EXPECTED_LANGUAGE"), os.getenv("ETSY_EXPECTED_CURRENCY"))


def session(request):
    with session_lock:
        prune_sessions()
        current = sessions.get(request.cookies.get(COOKIE))
        if configured() and current and current["binding"] == grant_scope():
            return current
        return None


def owner(request, *, mutation=True):
    if mutation:
        same_origin(request)
    current = session(request)
    if not current:
        raise HTTPException(403, "Sign in as the Etsy shop owner.")
    if mutation and not secrets.compare_digest(
        request.headers.get("x-etsy-csrf", "").encode(), current["csrf"].encode()
    ):
        raise HTTPException(403, "Reload the Etsy connection before continuing.")
    return current


def require_owner(request, grant, *, write=False):
    if owner(request) is not grant:
        raise HTTPException(403, "The Etsy owner session changed.")
    if write and not (writing() and SCOPES <= grant["scopes"]):
        with session_lock:
            grant["previews"].clear()
        raise HTTPException(403, "Private draft access is unavailable. Check the Etsy connection.")


@router.get("/status")
def status(request: Request, response: Response):
    response.headers.update(SAFE_HEADERS)
    current = session(request)
    data = dict(configured=configured(), connected=bool(current), writable=False, offline=True)
    if current:
        data.update({k: current[k] for k in ("shop", "name", "language", "currency", "checked_at", "csrf")})
        data.update(writable=writing() and SCOPES <= current["scopes"], scopes=sorted(current["scopes"]))
    return data


def set_cookie(response, name, value, age):
    response.set_cookie(name, value, secure=True, httponly=True, samesite="lax", path="/", max_age=age)


def clear_cookie(response, name):
    response.delete_cookie(name, secure=True, httponly=True, samesite="lax", path="/")


@router.post("/connect")
def connect(request: Request):
    # This native form only starts consent. The existing grant is retained until successful exchange.
    same_origin(request)
    state, verifier, handle = (secrets.token_urlsafe(size) for size in (32, 48, 32))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    scopes = SCOPES if writing() else READ_SCOPES
    callback_uri = origin() + "/api/etsy/callback"
    parent = request.cookies.get(COOKIE) if session(request) else None
    with session_lock:
        prune_sessions()
        pending_grants.pop(request.cookies.get(PENDING_COOKIE), None)
        pending_grants[handle] = dict(
            state=state, verifier=verifier, expires=time.time()+600, scopes=scopes,
            callback=callback_uri, parent=parent, binding=grant_scope(),
        )
    params = dict(response_type="code", client_id=os.environ["ETSY_KEYSTRING"],
                  redirect_uri=callback_uri, scope=" ".join(sorted(scopes)),
                  state=state, code_challenge=challenge, code_challenge_method="S256")
    response = RedirectResponse(AUTHORIZE_URL + "?" + urlencode(params), 303, headers=SAFE_HEADERS)
    set_cookie(response, PENDING_COOKIE, handle, 600)
    return response


class ProviderError(HTTPException):
    def __init__(self, code=None, retry_at=None):
        self.code = code
        self.retry_at = retry_at
        self.rejected = code in {400, 401, 403, 404, 422}
        if code in {401, 403}:
            status, detail = 403, "Etsy access changed. Reconnect before continuing."
        elif code == 429:
            status, detail = 429, "Etsy rate limit reached. Check the receipt before continuing."
        else:
            status, detail = 502, "Etsy response could not be verified. Check the receipt."
        headers = {"Retry-After": str(max(1, int(retry_at-time.time()+1)))} if retry_at else None
        super().__init__(status, detail, headers)


def retry_time(value, default):
    now = time.time()
    try:
        if value and value.isascii() and value.isdigit():
            return now + min(int(value), 86400)
        if value:
            return min(now + 86400, max(now, parsedate_to_datetime(value).timestamp()))
    except (ValueError, TypeError, OverflowError):
        pass
    return now + default


def exchange(method, url, *, headers=None, token_exchange=False, **kwargs):
    mock = transport
    if not isinstance(mock, httpx.MockTransport):
        raise HTTPException(503, "Etsy offline transport is unavailable.")
    read = method == "GET"
    with httpx.Client(transport=mock, timeout=20, follow_redirects=False, trust_env=False) as client:
        for attempt in range(2 if read else 1):
            try:
                response = client.request(method, url, headers=headers, **kwargs)
                if response.is_success:
                    data = response.json()
                    if isinstance(data, dict):
                        return data
                    raise ProviderError()
                code = response.status_code
                retry_at = (retry_time(response.headers.get("Retry-After"), 30 if code == 429 else 0.1)
                            if code == 429 or code >= 500 else None)
                error = ProviderError(code, retry_at)
            except httpx.RequestError:
                error = ProviderError(retry_at=time.time()+0.1 if read else None)
            except ValueError:
                error = ProviderError()
            if not (read and attempt == 0 and error.retry_at
                    and error.retry_at-time.time() <= 1):
                if token_exchange:
                    raise HTTPException(502, "Etsy sign-in could not be verified.") from None
                raise error from None
            time.sleep(max(0, error.retry_at-time.time()))
    raise error from None


def call(token, path, *, method="GET", **kwargs):
    headers = {"Authorization": "Bearer " + token,
               "x-api-key": os.environ["ETSY_KEYSTRING"] + ":" + os.environ["ETSY_SHARED_SECRET"]}
    return exchange(method, API + path, headers=headers, **kwargs)


def identity(token):
    shop, actor = os.environ["ETSY_SHOP_ID"], os.environ["ETSY_OWNER_USER_ID"]
    me = call(token, "users/me")
    if str(me.get("shop_id")) != shop:
        raise HTTPException(403, "Wrong Etsy shop.")
    info = call(token, "shops/" + shop)
    if str(info.get("shop_id")) != shop or str(me.get("user_id")) != actor or str(info.get("user_id")) != actor:
        raise HTTPException(403, "Etsy shop owner verification failed.")
    languages = info.get("languages")
    if (not isinstance(languages, list) or not languages
            or languages[0] != os.environ["ETSY_EXPECTED_LANGUAGE"]
            or info.get("currency_code") != os.environ["ETSY_EXPECTED_CURRENCY"]):
        raise HTTPException(403, "Etsy shop currency or primary language differs from the configured destination.")
    if not isinstance(info.get("shop_name"), str) or not info["shop_name"].strip():
        raise ProviderError()
    return dict(shop=shop, actor=actor, name=info["shop_name"],
                language=languages[0], currency=info["currency_code"], checked_at=iso_time())


def revoke(grant):
    with session_lock:
        for sid, current in list(sessions.items()):
            if current is grant:
                forget(sid)


def forget(sid, pending_handle=None):
    with session_lock:
        sessions.pop(sid, None)
        pending_grants.pop(pending_handle, None)
        for key, pending in list(pending_grants.items()):
            if sid and pending["parent"] == sid:
                pending_grants.pop(key)


def checked_shop(grant):
    try:
        info = identity(grant["token"])
    except HTTPException as exc:
        if exc.status_code == 403:
            revoke(grant)
        raise
    with session_lock:
        grant.update(info)
    return info


@router.get("/callback")
def callback(request: Request):
    with session_lock:
        prune_sessions()
        pending = pending_grants.pop(request.cookies.get(PENDING_COOKIE), None)
    supplied = request.query_params.getlist("state")
    codes = request.query_params.getlist("code")
    try:
        if not (configured() and str(request.base_url).rstrip("/") == origin()
                and pending and pending["binding"] == grant_scope()
                and pending["callback"] == origin() + request.url.path and len(supplied) == 1
                and secrets.compare_digest(supplied[0].encode(), pending["state"].encode())):
            raise HTTPException(403, "Invalid or expired authorization. Start again.")
        if request.query_params.getlist("error") or len(codes) != 1 or not 0 < len(codes[0]) <= 2048:
            raise HTTPException(403, "Etsy consent was declined or incomplete.")
        data = exchange("POST", TOKEN_URL, token_exchange=True, data=dict(
            grant_type="authorization_code", client_id=os.environ["ETSY_KEYSTRING"],
            redirect_uri=pending["callback"], code=codes[0], code_verifier=pending["verifier"],
        ))
        token = data.get("access_token")
        ttl = data.get("expires_in")
        scope_text = data.get("scope")
        if (not isinstance(token, str) or not token or not token.isascii()
                or any(c.isspace() for c in token) or type(ttl) is not int or ttl <= 60
                or str(data.get("token_type", "")).lower() != "bearer"
                or (scope_text is not None and (
                    not isinstance(scope_text, str) or set(scope_text.split()) != pending["scopes"]))):
            raise HTTPException(502, "Etsy sign-in could not be verified.")
        info = identity(token)
        sid, now = secrets.token_urlsafe(32), time.time()
        ttl = min(ttl - 60, 3300)
        with session_lock:
            parent = pending["parent"]
            if parent and (parent not in sessions or request.cookies.get(COOKIE) != parent):
                raise HTTPException(403, "The previous Etsy session changed. Start again.")
            forget(parent)
            sessions[sid] = dict(info, token=token, binding=pending["binding"],
                                 scopes=pending["scopes"], expires=now+ttl,
                                 csrf=secrets.token_urlsafe(32), previews={})
        response = RedirectResponse("/#products", 303, headers=SAFE_HEADERS)
        set_cookie(response, COOKIE, sid, ttl)
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=SAFE_HEADERS)
    clear_cookie(response, PENDING_COOKIE)
    return response


@router.post("/disconnect")
def disconnect(request: Request, response: Response):
    owner(request)
    forget(request.cookies.get(COOKIE), request.cookies.get(PENDING_COOKIE))
    response.headers.update(SAFE_HEADERS)
    clear_cookie(response, COOKIE)
    clear_cookie(response, PENDING_COOKIE)
    return {"connected": False}


def get_resource(grant, path, **kwargs):
    try:
        return call(grant["token"], path, **kwargs)
    except ProviderError as exc:
        exc.write_response = kwargs.get("method", "GET") != "GET"
        if exc.code in {401, 403}:
            revoke(grant)
        raise


def results(data):
    rows = data.get("results")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ProviderError()
    return rows


def paginated(grant, path, **params):
    for offset in range(0, 10000, 100):
        page = get_resource(grant, path, params=dict(params, limit=100, offset=offset))
        rows = results(page)
        yield from rows
        if len(rows) < 100 or (type(page.get("count")) is int and offset+len(rows) >= page["count"]):
            return
    raise HTTPException(502, "Etsy returned more pages than can be safely verified.")


def taxonomy_leaves(nodes, prefix=""):
    for node in nodes:
        label = prefix + node["name"]
        if node.get("children"):
            yield from taxonomy_leaves(node["children"], label + " / ")
        else:
            yield identifier(node["id"]), label


def choices(grant):
    info = checked_shop(grant)
    base = "shops/" + info["shop"] + "/"
    # OpenAPI lists limit/offset for readiness only among these four endpoints.
    def all_options(path, key, label, *, pages=False):
        response = paginated(grant, base + path) if pages else results(get_resource(grant, base + path))
        options = {}
        for item in response:
            if not item.get("is_deleted"):
                rid = identifier(item[key])
                if rid in options:
                    raise ProviderError()
                options[rid] = label(item)
        return options

    return dict(
        shop=info["shop"], language=info["language"], currency=info["currency"],
        category=dict(taxonomy_leaves(results(get_resource(grant, "seller-taxonomy/nodes")))),
        shipping=all_options("shipping-profiles", "shipping_profile_id", lambda row: row["title"]),
        processing=all_options("readiness-state-definitions", "readiness_state_id",
                               lambda row: row["processing_days_display_label"], pages=True),
        returns=all_options("policies/return", "return_policy_id", lambda row:
                           f"Returns or exchanges within {row['return_deadline']} days"
                           if row["accepts_returns"] or row.get("accepts_exchanges") else "No returns or exchanges"),
        partners=all_options("production-partners", "production_partner_id", lambda row: row["partner_name"]),
    )


def taxonomy_properties(grant, category):
    if not category:
        return {}
    rows = results(get_resource(grant, "seller-taxonomy/nodes/" + identifier(category) + "/properties"))
    properties = {}
    for row in rows:
        key = identifier(row["property_id"])
        if key in properties or type(row.get("is_required")) is not bool:
            raise ProviderError()
        properties[key] = dict(
            label=row["display_name"], required=row["is_required"],
            attribute=row.get("supports_attributes") is True,
            multiple=row.get("is_multivalued") is True, maximum=row.get("max_values_allowed"),
            values={identifier(v["value_id"]): dict(label=v["name"],
                        scale_id=identifier(v["scale_id"]) if v.get("scale_id") else None)
                    for v in row.get("possible_values", [])},
        )
    return properties


class ProfileQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str | None = Field(default=None, pattern=ID.pattern)


@router.post("/profiles")
def profiles(request: Request, response: Response, query: ProfileQuery):
    grant = owner(request)
    options = choices(grant)
    if query.category and query.category not in options["category"]:
        raise HTTPException(422, "Select a current Etsy leaf category.")
    response.headers.update(SAFE_HEADERS)
    return dict(options, properties=taxonomy_properties(grant, query.category), checked_at=iso_time())


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def money(value):
    if (not isinstance(value, dict) or type(value.get("amount")) is not int
            or type(value.get("divisor")) is not int or value["divisor"] <= 0
            or not isinstance(value.get("currency_code"), str)):
        raise ProviderError()
    return [value["currency_code"], decimal_text(Decimal(value["amount"])/value["divisor"])]


def decimal_text(value):
    return format(value.normalize(), "f")


def make_desired(listing_id, revision, grant):
    # inspect_plan checks the binding and rejects zero stock for new drafts.
    draft, issues = listings.inspect_revision(listing_id, revision, allow_zero=True)
    if (draft.get("simulation") or draft.get("archived") or draft["sku"].strip().upper().startswith("TEST-")
            or "simulation" in draft["name"].casefold() or any(
                (p["image_id"] or "").upper().startswith("TEST-") for p in draft["buyer_photos"])):
        raise HTTPException(409, "Archived or simulated products cannot be sent.")
    if issues:
        raise HTTPException(422, " ".join(issues))
    offer = draft["offer"]
    profile = offer.get("etsy") or {}
    if (any(profile.get(k) != grant[k] for k in ("shop", "currency", "language"))
            or offer["currency"] != grant["currency"] or grant["language"].split("-")[0] != "en"):
        raise HTTPException(422, "Save Etsy profile IDs for the connected shop, currency and primary language.")
    if offer["maker"] not in ("i_did", "collective") or offer["made"] not in ("2020_2026", "made_to_order"):
        raise HTTPException(422, "Only current seller-made physical items are supported.")
    if profile.get("partners"):
        raise HTTPException(422, "Production partner selections require manual Etsy completion and readback.")
    sku = draft["sku"].strip()
    fields = draft["fields"]
    form = dict(title=fields["title"], description=fields["description"], tags=",".join(fields["tags"]),
                price=offer["price"], quantity=offer["quantity"], type="physical", is_supply="false",
                who_made=offer["maker"], when_made=offer["made"],
                should_auto_renew=str(offer["renewal"] == "Automatic").lower())
    for field, target in PROFILE_FIELDS.items():
        form[target] = identifier(profile[field]["id"])
    price = Decimal(form["price"])
    inventory = dict(
        products=[dict(sku=sku, property_values=[], offerings=[dict(
            price=float(price), quantity=int(form["quantity"]), is_enabled=True,
            readiness_state_id=int(form["readiness_state_id"]),
        )])], price_on_property=[], quantity_on_property=[], sku_on_property=[], readiness_state_on_property=[],
    )
    if Decimal(str(inventory["products"][0]["offerings"][0]["price"])) != price:
        raise HTTPException(422, "The inventory price cannot be represented exactly.")
    photos = [dict(id=p["image_id"], digest=p["digest"], alt=p["alt"]) for p in draft["buyer_photos"]]
    if len({p["digest"] for p in photos}) != len(photos):
        raise HTTPException(422, "Choose buyer photos with distinct source files.")
    for photo in draft["buyer_photos"]:
        listings.photo_bytes(photo)
    return dict(form=form, inventory=inventory, photos=photos,
                attributes=profile.get("attributes", []), sku=sku.casefold(),
                digest=fingerprint([form, inventory, photos, profile, draft["name"], draft["contents"]]))


def validate_options(desired, grant):
    options = choices(grant)
    form = desired["form"]
    for field, target in PROFILE_FIELDS.items():
        if form[target] not in options[field]:
            raise HTTPException(422, "Choose a current Etsy " + field + " option.")
    available = taxonomy_properties(grant, form["taxonomy_id"])
    selected = {}
    for item in desired["attributes"]:
        prop = item["id"]
        schema = available.get(prop)
        ids = [v["id"] for v in item["values"]]
        scale = item.get("scale_id")
        if (not schema or not schema["attribute"] or not ids or len(ids) != len(set(ids))
                or prop in selected or (not schema["multiple"] and len(ids) != 1)
                or (schema["maximum"] and len(ids) > schema["maximum"])
                or any(v not in schema["values"] or schema["values"][v]["scale_id"] != scale for v in ids)):
            raise HTTPException(422, "Recheck the saved Etsy attribute values and scale.")
        selected[prop] = dict(value_ids=ids, values=[schema["values"][v]["label"] for v in ids])
        if scale:
            selected[prop]["scale_id"] = scale
    if any(item["required"] and key not in selected for key, item in available.items()):
        raise HTTPException(422, "A required Etsy attribute has no supported saved value.")
    return selected


def desired_fields(desired, grant):
    form = desired["form"]
    fields = {k: fingerprint(form[k]) for k in CHECK_FIELDS}
    fields["tags"] = fingerprint(sorted(form["tags"].split(",")) if form["tags"] else [])
    fields["price"] = fingerprint([grant["currency"], decimal_text(Decimal(form["price"]))])
    return fields


def read_fields(row):
    fields = {}
    for key in CHECK_FIELDS:
        value = row.get("listing_type" if key == "type" else key)
        if key == "price":
            value = money(value)
        elif key == "tags":
            if not isinstance(value, list) or any(not isinstance(tag, str) for tag in value):
                raise ProviderError()
            value = sorted(value)
        elif key in {"is_supply", "should_auto_renew"}:
            if type(value) is not bool:
                raise ProviderError()
            value = str(value).lower()
        elif key in PROFILE_FIELDS.values():
            value = identifier(value)
        elif key == "quantity":
            if type(value) is not int or value < 0:
                raise ProviderError()
            value = str(value)
        elif not isinstance(value, str):
            raise ProviderError()
        fields[key] = fingerprint(value)
    return fields


def property_view(row):
    values, labels = row.get("value_ids"), row.get("values")
    if not isinstance(values, list) or not isinstance(labels, list) or len(values) != len(labels):
        raise ProviderError()
    if any(not isinstance(label, str) for label in labels):
        raise ProviderError()
    return fingerprint([str(row.get("scale_id") or ""), sorted(
        (identifier(value), label) for value, label in zip(values, labels)
    )])


def inventory_view(data):
    products = data.get("products")
    if not isinstance(products, list) or any(not isinstance(row, dict) for row in products):
        raise ProviderError()
    for field in ("price_on_property", "quantity_on_property", "sku_on_property", "readiness_state_on_property"):
        if data.get(field) != []:
            raise HTTPException(409, "Inventory dependencies require manual Etsy review.")
    if not products:
        return None
    if len(products) != 1 or products[0].get("property_values") != []:
        raise HTTPException(409, "Only single-SKU Etsy inventory can be verified.")
    product = products[0]
    rows = product.get("offerings")
    if (product.get("is_deleted") is not False or not isinstance(product.get("sku"), str)
            or not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
            or rows[0].get("is_deleted") is not False or rows[0].get("is_enabled") is not True
            or type(rows[0].get("quantity")) is not int or rows[0]["quantity"] < 0):
        raise HTTPException(409, "Etsy inventory is unsupported or could not be verified.")
    row = rows[0]
    return dict(sku=fingerprint(product["sku"]), price=money(row.get("price")),
                quantity=row["quantity"], readiness=identifier(row.get("readiness_state_id")))


def desired_inventory(desired, grant, sku=None):
    product = desired["inventory"]["products"][0]
    row = product["offerings"][0]
    return dict(sku=fingerprint(product["sku"] if sku is None else sku),
                price=[grant["currency"], decimal_text(Decimal(desired["form"]["price"]))],
                quantity=row["quantity"], readiness=str(row["readiness_state_id"]))


def remote_snapshot(grant, remote):
    listing = "listings/" + identifier(remote)
    shop_listing = "shops/" + grant["shop"] + "/" + listing
    data = get_resource(grant, listing)
    if (str(data.get("shop_id")) != grant["shop"] or str(data.get("listing_id")) != remote
            or str(data.get("user_id")) != grant["actor"] or data.get("state") != "draft"):
        raise HTTPException(409, "The binding could not be verified as the owner's private Etsy draft.")
    if (data.get("language") != grant["language"] or data.get("listing_type") != "physical"
            or any(data.get(k) is not False for k in ("has_variations", "is_personalizable", "is_customizable"))):
        raise HTTPException(409, "The draft has unsupported language or listing features.")
    fields = read_fields(data)
    guarded = fingerprint({k: data.get(k) for k in (
        "materials", "style", "shop_section_id", "is_taxable", "item_weight", "item_weight_unit",
        "item_length", "item_width", "item_height", "item_dimensions_unit",
        "gpsr_manufacturer_type", "gpsr_manufacturer_id", "gpsr_responsible_person_type",
        "gpsr_responsible_person_id", "gpsr_serial_number", "gpsr_safety_warnings",
        "ecgt_commercial_guarantee_enabled", "ecgt_garan_brand", "ecgt_garan_years", "ecgt_garan_model",
        "ecgt_garan_guarantee_details", "ecgt_other_commercial_guarantee_details",
        "ecgt_after_sales_service_info", "ecgt_software_update_details", "file_data",
    )})
    rows = results(get_resource(grant, listing + "/images"))
    images = []
    for row in rows:
        rank, alt = row.get("rank"), row.get("alt_text")
        if (str(row.get("listing_id")) != remote or type(rank) is not int or rank < 1
                or (alt is not None and not isinstance(alt, str))):
            raise ProviderError()
        images.append(dict(id=identifier(row.get("listing_image_id")), rank=rank, alt=fingerprint(alt or "")))
    images.sort(key=lambda row: row["rank"])
    if (len({r["id"] for r in images}) != len(images)
            or len({r["rank"] for r in images}) != len(images)):
        raise HTTPException(409, "Etsy returned conflicting photo ranks or identities.")
    inventory = inventory_view(get_resource(grant, listing + "/inventory"))
    property_rows = results(get_resource(grant, shop_listing + "/properties"))
    attributes = {identifier(row.get("property_id")): property_view(row) for row in property_rows}
    if len(attributes) != len(property_rows):
        raise ProviderError()
    return dict(fields=fields, images=images, inventory=inventory, attributes=attributes, guarded=guarded)


def differences(before, after):
    if not before or not after:
        return []
    changes = [k for k in sorted(CHECK_FIELDS) if before["fields"].get(k) != after["fields"].get(k)]
    return changes + [k for k in ("images", "inventory", "attributes", "guarded") if before[k] != after[k]]


@contextmanager
def transaction():
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def operation_row(row):
    if not row:
        return None
    return dict(row) | {"journal": json.loads(row["journal"])}


def current_rows(conn, shop, key):
    binding = conn.execute("SELECT * FROM etsy_attempts WHERE shop=? AND id=?", (shop, key)).fetchone()
    latest = conn.execute("""SELECT * FROM etsy_operations WHERE shop=? AND id=?
                          ORDER BY rowid DESC LIMIT 1""", (shop, key)).fetchone()
    verified = conn.execute("""SELECT * FROM etsy_operations WHERE shop=? AND id=? AND status='verified'
                            ORDER BY rowid DESC LIMIT 1""", (shop, key)).fetchone()
    return (dict(binding) if binding else None, operation_row(latest), operation_row(verified))


def journal_rows(shop, key):
    with closing(db.get_conn()) as conn:
        conn.execute("BEGIN")
        return current_rows(conn, shop, key)


def receipt(binding, latest, verified):
    if not binding:
        return {}
    journal = latest["journal"] if latest else {}
    status = latest["status"] if latest else "legacy_review"
    if status == "running" and latest["lease_until"] <= time.time():
        status = "unknown" if journal.get("step") else "partial"
    step = journal.get("step") if status != "verified" else None
    can_inspect = bool(binding["remote_id"] and latest)
    can_scan = bool(latest and not binding["remote_id"])
    return dict(
        shop=binding["shop"], remote_id=binding["remote_id"], revision=latest["revision"] if latest else binding["revision"],
        actor=latest["actor"] if latest else None, operation=latest["operation_id"] if latest else None,
        action=latest["action"] if latest else None, status=status, step=step,
        started_at=latest["started_at"] if latest else binding["started_at"],
        checked_at=verified["checked_at"] if verified else None,
        verified_revision=verified["revision"] if verified else None,
        source="stored", next_eligible_at=iso_time(latest["retry_at"]) if latest and latest["retry_at"] else None,
        differences=journal.get("differences", []), intent=journal.get("intent"),
        candidate_bound_at=journal.get("candidate_bound_at"), photos=sorted(
            journal.get("photos", {}).values(), key=lambda row: row["rank"]),
        next_action=("wait" if status == "running" else "reconcile" if can_inspect or can_scan else "manual_review"),
    )


@router.post("/{listing_id}/receipt")
def read_receipt(request: Request, response: Response, listing_id: UUID):
    grant = owner(request)
    response.headers.update(SAFE_HEADERS)
    return receipt(*journal_rows(grant["shop"], str(listing_id)))


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: PositiveInt
    resume: bool = False
    resolve_drift: bool = False


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: PositiveInt
    confirm_shop: str = Field(pattern=ID.pattern)
    confirm_draft: bool
    request_id: UUID
    fingerprint: str = Field(min_length=40, max_length=60)


def assert_available(latest):
    if latest:
        if latest["status"] == "running" and latest["lease_until"] > time.time():
            raise HTTPException(409, "An Etsy draft operation is in progress.")
        if latest["retry_at"] and latest["retry_at"] > time.time():
            seconds = max(1, int(latest["retry_at"]-time.time()+1))
            raise HTTPException(429, "Wait for the Etsy retry window.", {"Retry-After": str(seconds)})


def safe_images(photos, snapshot, desired):
    by_id = {row["id"]: digest for digest, row in photos.items()}
    kept = {p["digest"] for p in desired["photos"]}
    for row in snapshot["images"]:
        if row["id"] not in by_id:
            raise HTTPException(409, "An unverified or external Etsy image requires manual review.")
        if by_id[row["id"]] not in kept:
            raise HTTPException(409, "Remove the replaced Etsy image manually before syncing.")
    return {by_id[row["id"]]: row for row in snapshot["images"]}


def verify_seed(snapshot, desired, grant):
    if (snapshot["fields"] != desired_fields(desired, grant) or snapshot["images"] or snapshot["attributes"]
            or snapshot["inventory"] not in (None, desired_inventory(desired, grant, sku=""))):
        raise HTTPException(409, "The new private draft differs from the intended product.")


def resume_snapshot(latest, snapshot, desired, grant):
    state = latest["journal"]
    if state.get("step"):
        if state["step"] == "create" and not state.get("snapshot"):
            verify_seed(snapshot, desired, grant)
        elif state.get("expected") is None or snapshot != state["expected"]:
            raise HTTPException(409, "The previous write is unresolved. Review it manually in Etsy.")
    elif snapshot != state.get("snapshot"):
        raise HTTPException(409, "The partial Etsy draft changed. Review it manually in Etsy.")
    return snapshot


def inspect_plan(request, grant, listing_id, preview):
    key = str(listing_id)
    binding, latest, verified = journal_rows(grant["shop"], key)
    assert_available(latest)
    if binding and not latest:
        raise HTTPException(409, "A legacy Etsy attempt needs manual review.")
    if latest and (latest["status"] != "verified") != preview.resume:
        raise HTTPException(409, "Inspect the recorded attempt and select the matching action.")
    if preview.resume and not latest:
        raise HTTPException(409, "There is no partial draft to resume.")
    if binding and not binding["remote_id"]:
        raise HTTPException(409, "The create outcome is unknown. Another create is locked.")
    desired = make_desired(listing_id, preview.revision, grant)
    if not binding and desired["form"]["quantity"] == "0":
        raise HTTPException(422, "Creating an Etsy draft requires positive quantity.")
    if binding and (binding["sku"] != desired["sku"] or latest["actor"] != grant["actor"]):
        raise HTTPException(409, "The bound SKU or owner changed. Review the Etsy binding.")
    if preview.resume and (preview.revision != latest["revision"] or desired["digest"] != latest["digest"]):
        raise HTTPException(409, "The partial attempt belongs to a different saved revision.")
    attributes = validate_options(desired, grant)
    if preview.resume and fingerprint(attributes) != latest["journal"]["attributes"]:
        raise HTTPException(409, "The saved Etsy attribute contract changed. Review the partial draft.")
    snapshot, diff, photos = None, [], {}
    if binding:
        snapshot = remote_snapshot(grant, binding["remote_id"])
        photos = latest["journal"]["photos"]
        if preview.resume:
            resume_snapshot(latest, snapshot, desired, grant)
        else:
            diff = differences(verified["journal"]["snapshot"], snapshot)
            if set(diff) - EDIT_FIELDS - {"images"}:
                raise HTTPException(409, "Etsy inventory, attributes or protected fields changed. Review them manually.")
        safe_images(photos, snapshot, desired)
        if set(snapshot["attributes"]) - set(attributes):
            raise HTTPException(409, "Removing Etsy properties requires manual review.")
        if snapshot["fields"]["taxonomy_id"] != desired_fields(desired, grant)["taxonomy_id"] and snapshot["attributes"]:
            raise HTTPException(409, "Changing taxonomy with existing attributes requires manual review.")
    require_owner(request, grant)
    plan = dict(
        preview=preview, desired=desired, attributes=attributes, snapshot=snapshot, differences=diff,
        latest=latest, binding=binding, photos=photos,
    )
    return plan


def plan_hash(plan):
    latest = plan["latest"]
    return fingerprint([
        plan["preview"].model_dump(), plan["desired"]["digest"], plan["attributes"], plan["snapshot"],
        latest["operation_id"] if latest else None, latest["journal"] if latest else None,
    ])


@router.post("/{listing_id}/preflight")
def preflight(request: Request, response: Response, listing_id: UUID, payload: Preview):
    grant = owner(request)
    plan = inspect_plan(request, grant, listing_id, payload)
    token = None
    if (not plan["differences"] or payload.resolve_drift) and writing() and SCOPES <= grant["scopes"]:
        token = secrets.token_urlsafe(32)
        with session_lock:
            previous = grant["previews"]
            for old, saved in list(previous.items()):
                if saved["expires"] <= time.time() or saved["key"] == str(listing_id):
                    previous.pop(old)
            if len(previous) >= 32:
                previous.pop(next(iter(previous)))
            previous[token] = dict(key=str(listing_id), payload=payload, digest=plan_hash(plan),
                                   expires=time.time()+PREVIEW_SECONDS)
    binding = plan["binding"]
    response.headers.update(SAFE_HEADERS)
    return dict(fingerprint=token, revision=payload.revision, shop=grant["shop"],
                action="resume" if payload.resume else "update" if binding else "create",
                remote_id=binding["remote_id"] if binding else None, differences=plan["differences"],
                checked_at=iso_time(), photo_count=len(plan["desired"]["photos"]),
                currency=grant["currency"], quantity=plan["desired"]["form"]["quantity"],
                price=plan["desired"]["form"]["price"])


def check_revision(conn, key, revision):
    current = conn.execute("SELECT MAX(revision) FROM listing_versions WHERE id=?", (key,)).fetchone()[0]
    if current != revision:
        raise HTTPException(409, "Review the latest draft first.")
    if conn.execute("""SELECT 1 FROM buyer_photos b LEFT JOIN images i ON i.id=b.image_id
                       WHERE b.id=? AND b.revision=? AND (i.id IS NULL OR i.review_status!='approved')""",
                    (key, revision)).fetchone():
        raise HTTPException(409, "Photo approval changed.")


def prior_command(conn, shop, key, payload, actor):
    command = str(payload.request_id)
    row = conn.execute("""SELECT o.* FROM etsy_operations o, json_each(o.journal,'$.requests') r
                          WHERE o.shop=? AND r.key=?""", (shop, command)).fetchone()
    if not row:
        return None
    operation = operation_row(row)
    if (operation["id"] != key or operation["revision"] != payload.revision
            or operation["actor"] != actor
            or operation["journal"]["requests"][command] != fingerprint(payload.fingerprint)):
        raise HTTPException(409, "That request ID was already used for a different Etsy action.")
    binding, _, verified = current_rows(conn, shop, key)
    return receipt(binding, operation, operation if operation["status"] == "verified" else verified)


def claim(grant, key, payload, plan):
    shop, actor = grant["shop"], grant["actor"]
    desired, latest = plan["desired"], plan["latest"]
    lease = secrets.token_urlsafe(24)
    with transaction() as conn:
        repeated = prior_command(conn, shop, key, payload, actor)
        if repeated:
            return repeated, None
        binding, current, verified = current_rows(conn, shop, key)
        if binding != plan["binding"] or current != latest:
            raise HTTPException(409, "The Etsy journal changed. Reopen the preview.")
        assert_available(current)
        check_revision(conn, key, payload.revision)
        if not binding:
            locked = conn.execute("""INSERT OR IGNORE INTO etsy_attempts
                                  (shop,id,revision,sku,remote_id,status,started_at) VALUES (?,?,?,?,?,?,?)""",
                                  (shop, key, payload.revision, desired["sku"], None, "pending", iso_time()))
            if locked.rowcount != 1:
                raise HTTPException(409, "An Etsy attempt already owns this product or SKU.")
        action = "update" if binding else "create"
        same_revision = (
            latest and latest["status"] == "verified" and latest["revision"] == payload.revision
            and latest["digest"] == desired["digest"] and not plan["differences"]
        )
        if same_revision or plan["preview"].resume:
            operation = latest
        else:
            journal = dict(snapshot=plan["snapshot"], step=None, expected=None, photos=plan["photos"],
                           fields=desired_fields(desired, grant), attributes=fingerprint(plan["attributes"]),
                           differences=plan["differences"], requests={})
            operation = dict(shop=shop, id=key, operation_id=str(payload.request_id), actor=actor,
                             revision=payload.revision, digest=desired["digest"], action=action, journal=journal,
                             started_at=iso_time(), checked_at=None, retry_at=None, status="running")
            conn.execute("""INSERT INTO etsy_operations
                         (shop,id,operation_id,actor,revision,digest,action,started_at,status,journal,lease_until)
                         VALUES (?,?,?,?,?,?,?,?,?,?,0)""", (
                shop, key, operation["operation_id"], actor, payload.revision, desired["digest"],
                action, operation["started_at"], "running", "{}",
            ))
        journal = operation["journal"]
        journal["requests"][str(payload.request_id)] = fingerprint(payload.fingerprint)
        journal["snapshot"] = plan["snapshot"]
        journal.update(step=None, expected=None, intent=None, differences=plan["differences"])
        if same_revision:
            conn.execute("UPDATE etsy_operations SET journal=? WHERE shop=? AND operation_id=?",
                         (json.dumps(journal), shop, operation["operation_id"]))
            return receipt(binding, operation, verified), None
        conn.execute("""UPDATE etsy_operations SET status='running', lease=?, lease_until=?, retry_at=NULL, journal=?
                     WHERE shop=? AND operation_id=?""",
                     (lease, time.time()+LEASE_SECONDS, json.dumps(journal), shop, operation["operation_id"]))
    operation["lease"] = lease
    operation["remote_id"] = binding["remote_id"] if binding else None
    return None, operation


def checkpoint(operation, *, status="running", retry_at=None, checked_at=None, before_write=False):
    with transaction() as conn:
        if before_write:
            check_revision(conn, operation["id"], operation["revision"])
        row = conn.execute("""UPDATE etsy_operations SET status=?, retry_at=?, checked_at=?, journal=?,
                              lease_until=? WHERE shop=? AND operation_id=? AND lease=? AND lease_until>?""", (
            status, retry_at, checked_at, json.dumps(operation["journal"]),
            time.time()+LEASE_SECONDS if status == "running" else 0,
            operation["shop"], operation["operation_id"], operation["lease"], time.time(),
        ))
        if row.rowcount != 1:
            raise HTTPException(409, "The Etsy operation lease expired. Inspect the receipt.")
        if operation["remote_id"] or status != "running":
            conn.execute("""UPDATE etsy_attempts SET remote_id=?,status=?,revision=?
                         WHERE shop=? AND id=?""", (
                operation["remote_id"], status if status != "running" else "partial",
                operation["revision"], operation["shop"], operation["id"],
            ))


def before_mutation(request, grant, listing_id, operation, desired, *, step, expected, intent=None):
    if make_desired(listing_id, operation["revision"], grant)["digest"] != desired["digest"]:
        raise HTTPException(409, "The approved Etsy payload changed.")
    require_owner(request, grant, write=True)
    operation["journal"].update(step=step, expected=expected, intent=intent)
    try:
        checkpoint(operation, before_write=True)
    except HTTPException:
        operation["journal"].update(step=None, expected=None, intent=None)
        raise


def settle(operation, observed):
    operation["journal"].update(snapshot=observed, step=None, expected=None, intent=None)
    checkpoint(operation)


def product_path(operation):
    return "shops/" + operation["shop"] + "/listings/" + operation["remote_id"]


def send_mutation(request, grant, operation, path, **kwargs):
    try:
        require_owner(request, grant, write=True)
    except HTTPException:
        operation["journal"].update(step=None, expected=None, intent=None)
        raise
    return get_resource(grant, path, **kwargs)


def next_mutation(operation, desired, attributes, grant):
    journal = operation["journal"]
    snapshot = journal["snapshot"]
    fields = desired_fields(desired, grant)
    base = product_path(operation)
    actual = snapshot["fields"]
    patch = {k: desired["form"][k] for k in sorted(EDIT_FIELDS) if fields[k] != actual[k]}
    if patch:
        expected = dict(snapshot, fields=actual | {k: fields[k] for k in patch})
        return "listing", "PATCH", base, {"data": patch}, expected
    wanted_inventory = desired_inventory(desired, grant)
    if snapshot["inventory"] != wanted_inventory or any(
        actual[k] != fields[k] for k in ("quantity", "price", "readiness_state_id")
    ):
        expected = dict(snapshot, inventory=wanted_inventory, fields=actual | {
            k: fields[k] for k in ("quantity", "price", "readiness_state_id")
        })
        return "inventory", "PUT", "listings/" + operation["remote_id"] + "/inventory", {
            "json": desired["inventory"],
        }, expected
    for key, attribute in attributes.items():
        projected = property_view(attribute)
        if snapshot["attributes"].get(key) != projected:
            expected = dict(snapshot, attributes=snapshot["attributes"] | {key: projected})
            return "attribute", "PUT", base + "/properties/" + key, {"data": attribute}, expected
    observed_photos = safe_images(journal["photos"], snapshot, desired)
    for photo in desired["photos"]:
        seen = observed_photos.get(photo["digest"])
        if not seen:
            rank = max((row["rank"] for row in snapshot["images"]), default=0) + 1
            if rank > 20:
                raise HTTPException(409, "Review the existing Etsy gallery ranks before adding a photo.")
            return "photo", "POST", base + "/images", dict(
                data=dict(rank=str(rank), overwrite="false", alt_text=photo["alt"]),
                photo=photo,
            ), None
        if seen["alt"] != fingerprint(photo["alt"]):
            expected = dict(snapshot, images=[
                dict(row, alt=fingerprint(photo["alt"])) if row["id"] == seen["id"] else row
                for row in snapshot["images"]
            ])
            return "photo_alt", "POST", base + "/images", {"data": dict(
                listing_image_id=seen["id"], alt_text=photo["alt"], rank=str(seen["rank"]), overwrite="false",
            )}, expected
    ordered = [dict(observed_photos[p["digest"]], rank=rank) for rank, p in enumerate(desired["photos"], 1)]
    if ordered != snapshot["images"]:
        expected = dict(snapshot, images=ordered)
        return "reorder", "PATCH", base, {"data": {"image_ids": [r["id"] for r in ordered]}}, expected
    if actual != fields or len(snapshot["attributes"]) != len(attributes):
        raise HTTPException(409, "The private draft differs from the desired listing.")
    return None


def advance(request, grant, listing_id, operation, plan):
    desired = plan["desired"]
    journal = operation["journal"]
    if not operation["remote_id"]:
        # Checkpoint a create intent before sending a request Etsy may accept without returning an ID.
        checked_shop(grant)
        before_mutation(request, grant, listing_id, operation, desired, step="create", expected=None)
        created = send_mutation(request, grant, operation, "shops/" + operation["shop"] + "/listings",
                                method="POST", data=desired["form"])
        operation["remote_id"] = identifier(created.get("listing_id"))
        checkpoint(operation)
        snapshot = remote_snapshot(grant, operation["remote_id"])
        verify_seed(snapshot, desired, grant)
        settle(operation, snapshot)
    for _ in range(2 * len(desired["photos"]) + len(plan["attributes"]) + 5):
        # A second read also fences edits between preview and claim, and between successful writes.
        checked_shop(grant)
        observed = remote_snapshot(grant, operation["remote_id"])
        if observed != journal["snapshot"]:
            journal["differences"] = differences(journal["snapshot"], observed)
            raise HTTPException(409, "Etsy changed during the operation. Inspect the draft before continuing.")
        action = next_mutation(operation, desired, plan["attributes"], grant)
        if not action:
            require_owner(request, grant, write=True)
            if make_desired(listing_id, operation["revision"], grant)["digest"] != desired["digest"]:
                raise HTTPException(409, "The approved Etsy payload changed.")
            for digest, known in safe_images(journal["photos"], observed, desired).items():
                journal["photos"][digest] = known
            checkpoint(operation, status="verified", checked_at=iso_time(), before_write=True)
            return
        step, method, path, params, expected = action
        photo = params.pop("photo", None)
        intent = None
        if photo:
            blob = listings.photo_bytes({"image_id": photo["id"], "digest": photo["digest"]})
            params["files"] = {"image": (photo["id"], blob)}
            intent = dict(digest=photo["digest"], rank=int(params["data"]["rank"]))
        before_mutation(request, grant, listing_id, operation, desired, step=step, expected=expected, intent=intent)
        result = send_mutation(request, grant, operation, path, method=method, **params)
        if photo:
            image_id = identifier(result.get("listing_image_id"))
            if (str(result.get("listing_id")) != operation["remote_id"]
                    or result.get("rank") != int(params["data"]["rank"])
                    or image_id in {r["id"] for r in journal["photos"].values()}):
                raise ProviderError()
            image = dict(id=image_id, rank=int(params["data"]["rank"]), alt=fingerprint(photo["alt"]))
            journal["photos"][photo["digest"]] = image
            expected = dict(observed, images=observed["images"] + [image])
            journal["expected"] = expected
            checkpoint(operation)
        readback = remote_snapshot(grant, operation["remote_id"])
        if readback != expected:
            journal["differences"] = differences(expected, readback)
            raise HTTPException(409, "The Etsy write could not be verified. Inspect the receipt.")
        settle(operation, readback)
    raise HTTPException(409, "Etsy did not converge to the approved private draft.")


@router.post("/{listing_id}/draft")
def create(request: Request, response: Response, listing_id: UUID, payload: Create):
    grant = owner(request)
    require_owner(request, grant, write=True)
    if not payload.confirm_draft or payload.confirm_shop != grant["shop"]:
        raise HTTPException(403, "Confirm the destination and private draft action.")
    shop, key = grant["shop"], str(listing_id)
    response.headers.update(SAFE_HEADERS)
    with closing(db.get_conn()) as conn:
        repeated = prior_command(conn, shop, key, payload, grant["actor"])
    if repeated:
        return repeated
    with session_lock:
        saved = grant["previews"].get(payload.fingerprint)
    if not saved or saved["key"] != key or saved["expires"] <= time.time() or saved["payload"].revision != payload.revision:
        raise HTTPException(409, "Open a fresh preview of this saved revision.")
    plan = inspect_plan(request, grant, listing_id, saved["payload"])
    if saved["digest"] != plan_hash(plan):
        raise HTTPException(409, "The draft or Etsy readback changed. Open a fresh preview.")
    if plan["differences"] and not saved["payload"].resolve_drift:
        raise HTTPException(409, "Review the Etsy changes before replacing them.")
    require_owner(request, grant, write=True)
    repeated, operation = claim(grant, key, payload, plan)
    if repeated:
        return repeated
    with session_lock:
        grant["previews"].pop(payload.fingerprint, None)
    try:
        advance(request, grant, listing_id, operation, plan)
    except HTTPException as exc:
        state = operation["journal"]
        if isinstance(exc, ProviderError) and exc.rejected and operation["remote_id"] and state["step"]:
            # A rejection of a readback does not rule out the preceding write.
            if getattr(exc, "write_response", False):
                state.update(step=None, expected=None, intent=None)
        status = "unknown" if state["step"] else "conflict" if exc.status_code == 409 else "partial"
        checkpoint(operation, status=status, retry_at=getattr(exc, "retry_at", None))
        raise
    return receipt(*journal_rows(shop, key))


def candidates(grant, latest):
    started = datetime.fromisoformat(latest["started_at"]).timestamp()
    hits = []
    for row in paginated(grant, "shops/" + grant["shop"] + "/listings", state="draft"):
        stamp = row.get("created_timestamp")
        if (row.get("state") != "draft" or str(row.get("shop_id")) != grant["shop"]
                or str(row.get("user_id")) != grant["actor"] or type(stamp) is not int
                or not started-60 <= stamp <= started+LEASE_SECONDS):
            continue
        try:
            if read_fields(row) == latest["journal"]["fields"]:
                hits.append(identifier(row.get("listing_id")))
        except ProviderError:
            continue
    return hits


@router.post("/{listing_id}/reconcile")
def reconcile(request: Request, response: Response, listing_id: UUID):
    grant = owner(request)
    binding, latest, verified = journal_rows(grant["shop"], str(listing_id))
    if not latest:
        raise HTTPException(409, "There is no journaled Etsy operation to inspect.")
    assert_available(latest)
    checked_shop(grant)
    result = receipt(binding, latest, verified)
    result.update(source="fresh_read", observed_at=iso_time(), resume_possible=False)
    if not binding["remote_id"]:
        found = candidates(grant, latest)
        result.update(candidates=found, next_action="review_binding" if found else "manual_review")
    else:
        try:
            snapshot = remote_snapshot(grant, binding["remote_id"])
            journal = latest["journal"]
            result["differences"] = differences(journal.get("expected") or journal.get("snapshot"), snapshot)
            if latest["status"] == "verified":
                result["next_action"] = "review_update" if result["differences"] else "verified"
            else:
                desired = make_desired(listing_id, latest["revision"], grant)
                resume_snapshot(latest, snapshot, desired, grant)
                safe_images(journal["photos"], snapshot, desired)
                result.update(next_action="review_resume", resume_possible=True)
        except HTTPException as exc:
            if exc.status_code not in {409, 422}:
                raise
            result.update(next_action="manual_review", reason=exc.detail)
    require_owner(request, grant)
    response.headers.update(SAFE_HEADERS)
    return result


class BindCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: PositiveInt
    remote_id: str = Field(pattern=ID.pattern)
    confirm_shop: str = Field(pattern=ID.pattern)
    confirm_binding: bool


@router.post("/{listing_id}/bind")
def bind_candidate(request: Request, response: Response, listing_id: UUID, payload: BindCandidate):
    """Record an owner-selected candidate after a lost create response. Etsy receives reads only."""
    grant = owner(request)
    require_owner(request, grant)
    if payload.confirm_shop != grant["shop"] or not payload.confirm_binding:
        raise HTTPException(403, "Confirm the destination and reviewed Etsy draft identity.")
    shop, key = grant["shop"], str(listing_id)
    binding, latest, _ = journal_rows(shop, key)
    assert_available(latest)
    if (not latest or not binding or binding["remote_id"] or latest["action"] != "create"
            or latest["actor"] != grant["actor"] or latest["revision"] != payload.revision
            or latest["journal"]["step"] != "create"):
        raise HTTPException(409, "This attempt cannot accept an Etsy draft candidate.")
    desired = make_desired(listing_id, payload.revision, grant)
    if desired["digest"] != latest["digest"]:
        raise HTTPException(409, "The candidate belongs to a different approved draft.")
    checked_shop(grant)
    if payload.remote_id not in candidates(grant, latest):
        raise HTTPException(409, "The selected Etsy draft does not match the create attempt.")
    snapshot = remote_snapshot(grant, payload.remote_id)
    verify_seed(snapshot, desired, grant)
    require_owner(request, grant)
    with transaction() as conn:
        current_binding, current, _ = current_rows(conn, shop, key)
        if current_binding != binding or current != latest:
            raise HTTPException(409, "Another request changed the Etsy attempt.")
        check_revision(conn, key, payload.revision)
        if conn.execute("SELECT 1 FROM etsy_attempts WHERE shop=? AND remote_id=?",
                        (shop, payload.remote_id)).fetchone():
            raise HTTPException(409, "This Etsy draft already belongs to a Studio product.")
        latest["journal"].update(snapshot=snapshot, step=None, expected=None, candidate_bound_at=iso_time())
        conn.execute("""UPDATE etsy_attempts SET remote_id=?, status='partial' WHERE shop=? AND id=?""",
                     (payload.remote_id, shop, key))
        conn.execute("""UPDATE etsy_operations SET status='partial',journal=?,lease=NULL,lease_until=0
                     WHERE shop=? AND operation_id=?""",
                     (json.dumps(latest["journal"]), shop, latest["operation_id"]))
    response.headers.update(SAFE_HEADERS)
    return receipt(*journal_rows(shop, key))
