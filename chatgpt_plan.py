"""Local, single-user ChatGPT plan connection. OAuth secrets live only in process memory."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from contextvars import ContextVar
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import db

AUTH = "https://auth.openai.com"
API = "https://api.openai.com/v1"
DYNAMIC = "dynamic_agent_client"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
COOKIE = "studio_plan"
router = APIRouter(prefix="/api/listings/chatgpt")
_lock = threading.Lock()
_pending = {}
_active = {}
selection = ContextVar("studio_model", default="")
_session = ContextVar("studio_session", default="")


def local(request):
    return (os.getenv("STUDIO_LOCAL_CHATGPT") == "1" and not os.getenv("RAILWAY_ENVIRONMENT")
            and request.client and request.client.host == request.url.hostname == "127.0.0.1"
            and request.url.scheme == "http" and "x-forwarded-for" not in request.headers)


def require_local(request):
    if not local(request) or request.headers.get("origin") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Open the local Studio on 127.0.0.1.")


def bind(request, model):
    if model.startswith("chatgpt/"):
        require_local(request)
        sid = request.cookies.get(COOKIE, "")
        with _lock:
            if not sid or sid != _active.get("sid") or model[8:] not in _active["models"]:
                raise HTTPException(403, "Reconnect ChatGPT and choose an available model.")
        _session.set(sid)
    selection.set(model)


def registration():
    path = db.DATA_DIR / ".studio-chatgpt.json"
    if not path.exists():
        with path.open("x") as f:
            json.dump({"host": uuid.uuid4().urn}, f)
    record = json.loads(path.read_text())
    # Preserve the installation ID from early builds that stored a bare UUID.
    if not record["host"].startswith("urn:"):
        record["host"] = uuid.UUID(record["host"]).urn
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record))
        tmp.replace(path)
    return record


@router.post("/session")
def status(request: Request):
    require_local(request)
    with _lock:
        connected = bool(_active and request.cookies.get(COOKIE) == _active["sid"])
        return {"connected": connected, "models": _active["models"] if connected else {}}


@router.post("/start")
def start(request: Request):
    require_local(request)
    with _lock:
        reg = registration()
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        sid = secrets.token_urlsafe()
        params = dict(client_id=reg.get("client", DYNAMIC), ext_agent_host_id=reg["host"],
                      response_type="code", redirect_uri=str(request.url_for("plan_callback")),
                      scope=SCOPES, resource=API, state=secrets.token_urlsafe(), nonce=secrets.token_urlsafe(),
                      code_challenge=challenge, code_challenge_method="S256")
        if "client" not in reg:
            params["agent_name_hint"] = "Etsy Image Studio"
        _pending.clear()
        _pending.update(params, verifier=verifier, sid=sid, expires=time.time()+600)
    response = JSONResponse({"url": AUTH + "/api/accounts/authorize?" + urlencode(params)},
                            headers={"Cache-Control":"no-store"})
    response.set_cookie("studio_login", sid, httponly=True, samesite="lax", max_age=600)
    return response


def exchange(**fields):
    reply = httpx.post(AUTH + "/api/accounts/oauth/token", data=dict(fields, resource=API), timeout=20)
    reply.raise_for_status()
    data = reply.json()
    if "chatgpt.tokens.use.direct" not in data.get("scope", SCOPES if fields["grant_type"] == "refresh_token" else "").split():
        raise ValueError
    return data


@router.get("/callback")
def plan_callback(request: Request):
    fail = HTMLResponse("ChatGPT connection failed. Close this tab and try again in Studio.", 400,
                        headers={"Cache-Control":"no-store", "Referrer-Policy":"no-referrer"})
    q = request.query_params
    with _lock:
        if (not local(request) or not _pending or _pending["expires"] < time.time()
                or request.cookies.get("studio_login") != _pending["sid"]
                or q.get("state") != _pending["state"]):
            return fail
        p = _pending.copy()
        _pending.clear()
        client = q.get("client_id", p["client_id"])
        if ("error" in q or not q.get("code") or not client or client == DYNAMIC
                or p["client_id"] not in (DYNAMIC, client)):
            return fail
        try:
            data = exchange(client_id=client, grant_type="authorization_code", code=q["code"],
                            code_verifier=p["verifier"], redirect_uri=p["redirect_uri"])
            key = jwt.PyJWKClient(AUTH + "/.well-known/jwks.json", timeout=10).get_signing_key_from_jwt(data["id_token"])
            claims = jwt.decode(data["id_token"], key.key, algorithms=["RS256"], issuer=AUTH,
                                audience=client, options={"require":["exp","sub","nonce"]})
            reg = registration()
            subject = hashlib.sha256(claims["sub"].encode()).hexdigest()
            if claims["nonce"] != p["nonce"] or reg.get("subject", subject) != subject:
                return fail
            models = httpx.get(API + "/models", headers={"Authorization":"Bearer " + data["access_token"]}, timeout=20)
            models.raise_for_status()
            choices = {m["slug"]:m["display_name"] for m in models.json()["models"] if m["visibility"] == "list"}
            if not choices:
                return fail
            path = db.DATA_DIR / ".studio-chatgpt.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(reg, client=client, subject=subject)))
            tmp.replace(path)
            sid = secrets.token_urlsafe()
            _active.update(sid=sid, models=choices, client=client, access=data["access_token"],
                           refresh=data.get("refresh_token"), expires=time.time()+int(data["expires_in"]))
        except (jwt.PyJWTError, httpx.HTTPError, ValueError, TypeError, KeyError, OSError):
            return fail
    response = HTMLResponse("ChatGPT connected. Close this tab and select a plan model in Studio.",
                            headers={"Cache-Control":"no-store", "Referrer-Policy":"no-referrer"})
    response.delete_cookie("studio_login")
    response.set_cookie(COOKIE, sid, httponly=True, samesite="strict")
    return response


@router.post("/disconnect")
def disconnect(request: Request):
    require_local(request)
    with _lock:
        if not _active or request.cookies.get(COOKIE) != _active["sid"]:
            raise HTTPException(403, "No active connection.")
        if _active["refresh"]:
            try:
                httpx.post(AUTH + "/api/accounts/oauth/revoke", data=dict(token=_active["refresh"],
                           token_type_hint="refresh_token", client_id=_active["client"]), timeout=15).raise_for_status()
            except httpx.HTTPError:
                raise HTTPException(502, "Revocation failed. Retry or revoke in ChatGPT settings.") from None
        _active.clear()
        _pending.clear()
    response = JSONResponse({"connected":False, "models":{}})
    response.delete_cookie(COOKIE)
    return response


def access_token():
    with _lock:
        if _session.get() != _active.get("sid"):
            raise HTTPException(403, "Reconnect ChatGPT.")
        if time.time() >= _active["expires"] - 30:
            if not _active["refresh"]:
                raise HTTPException(401, "Reconnect ChatGPT.")
            data = exchange(client_id=_active["client"], grant_type="refresh_token", refresh_token=_active["refresh"])
            _active.update(access=data["access_token"], expires=time.time()+int(data["expires_in"]),
                           refresh=data.get("refresh_token", _active["refresh"]))
        return _active["access"]


def generate(model, content, schema):
    parts = [{"type":"input_text", "text":p["text"]} if p["type"] == "text" else
             {"type":"input_image", "image_url":p["image_url"]["url"]} for p in content]
    payload = dict(model=model[8:], stream=True, store=False, input=[dict(role="user", content=parts)])
    if schema:
        payload["text"] = {"format":dict(type="json_schema", name="studio", strict=True, schema=schema)}
    try:
        with httpx.stream("POST", API + "/responses", json=payload, timeout=150,
                          headers={"Authorization":"Bearer " + access_token()}) as response:
            response.raise_for_status()
            chunks = []
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                if event["type"] == "response.output_text.delta":
                    chunks.append(event["delta"])
                elif event["type"] == "response.completed" and chunks:
                    return "".join(chunks)
                elif event["type"] in {"response.failed", "response.incomplete", "error"}:
                    break
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        pass
    raise HTTPException(502, "ChatGPT request failed. Check plan limits or reconnect. No paid fallback.")
