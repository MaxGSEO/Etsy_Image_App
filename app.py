import base64
import hashlib
import hmac
import io
import json
import os
import re
import time
import uuid
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple, get_args

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from PIL import Image, ImageDraw, ImageFilter, ImageOps
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))
import db
import listings
import studio_generation
import chatgpt_plan
import etsy_drafts

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
OUTPUTS_DIR = db.OUTPUTS_DIR
TOKEN_FILE = BASE_DIR / "gemini_token.txt"

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
db.init_db()
POD_ENABLED = os.getenv("POD_ENABLED", "1") == "1"
if POD_ENABLED:
    from pod import library as pod_library, routes as pod_routes
    pod_library.init()

IMAGE_MODEL = "gemini-nano-banana-3"
VISION_MODEL = "gemini-4-hydrogen"
AUTH_COOKIE_NAME = "etsy_studio_session"

# Approximate official PayGo USD cost reference per image tier
ESTIMATED_IMAGE_COST_USD = {
    "512": 0.025,
    "1K": 0.038,
    "2K": 0.055,
    "4K": 0.118,
}
ESTIMATED_SELECT_COST_USD = 0.005
ESTIMATED_ENHANCE_COST_USD = 0.003

app = FastAPI(title="Etsy Image Studio — Nano Banana 3", version="1.0.0")

app.include_router(chatgpt_plan.router)


@app.get("/api/listings/model-options")
def model_options(request: Request):
    return {"provider": listings.listing_provider(), "local": bool(chatgpt_plan.local(request)),
            "router_available": bool(os.getenv("OPENROUTER_API_KEY","").strip()),
            "direct_available": TOKEN_FILE.is_file() or bool(os.getenv("GEMINI_API_KEY","").strip()),
            "image_model": IMAGE_MODEL, "image_estimate": ESTIMATED_IMAGE_COST_USD["1K"],
            "presets": [studio_generation.photos.shot(k) for k in studio_generation.photos.SHOTS]}


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Optional Team Password Gate (enabled when APP_PASSWORD env var is set) ---

def _get_app_password() -> str:
    return os.environ.get("APP_PASSWORD", "").strip()


def _expected_session_token(password: str) -> str:
    secret = os.environ.get("SESSION_SECRET", password).encode("utf-8")
    return hmac.new(secret, b"etsy-image-studio-v1", hashlib.sha256).hexdigest()


def _is_authenticated(request: Request) -> bool:
    password = _get_app_password()
    if not password:
        return True
    cookie = request.cookies.get(AUTH_COOKIE_NAME, "")
    return bool(cookie) and hmac.compare_digest(cookie, _expected_session_token(password))


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    model_request = request.url.path in {"/api/listings/generate", "/api/enhance-prompt",
                                         "/api/refine-edit-prompt", "/api/analyze-components"}
    if model_request:
        model = request.headers.get("x-studio-model", "")
        if model and model != "google-direct" and model not in get_args(listings.Writer) and not model.startswith("chatgpt/"):
            return JSONResponse(status_code=422, content={"detail":"Unknown Studio model."})
        try:
            chatgpt_plan.bind(request, model)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail":exc.detail})
    if model_request or request.url.path.startswith(("/api/listings", "/api/etsy", "/api/shared")):
        origin = request.headers.get("origin")
        allowed = {str(request.base_url).rstrip("/")}
        domain = os.getenv("RAILWAY_PUBLIC_DOMAIN")
        if domain:
            allowed.add("https://" + domain)
        if origin and origin not in allowed:
            return JSONResponse(status_code=403, content={"detail": "Open Listing Assistant in Studio."})
    password = _get_app_password()
    if not password:
        return await call_next(request)

    path = request.url.path
    public_paths = {"/api/health", "/login", "/api/auth/login", "/api/auth/logout"}
    if path in public_paths or _is_authenticated(request):
        return await call_next(request)

    if path.startswith("/api/"):
        return JSONResponse(status_code=401, content={"detail": "Authentication required."})
    return RedirectResponse(url="/login", status_code=302)


@app.middleware("http")
async def etsy_response_privacy(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/etsy/"):
        response.headers.update(etsy_drafts.SAFE_HEADERS)
    return response


LOGIN_PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Sign In — Etsy Image Studio</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      min-height: 100vh; display: flex; align-items: center; justify-content: center;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, sans-serif;
      background: radial-gradient(ellipse at 60% 40%, #3a2b1c 0%, #16110d 72%);
      color: #f5f1eb; padding: 20px;
    }
    .card {
      width: 100%; max-width: 380px; padding: 30px 26px; border-radius: 20px;
      background: rgba(255, 248, 238, 0.065); border: 1px solid rgba(255, 244, 230, 0.14);
      backdrop-filter: blur(16px); display: flex; flex-direction: column; gap: 16px;
    }
    h1 { font-size: 20px; font-weight: 600; }
    p { font-size: 13px; color: rgba(245, 241, 235, 0.65); line-height: 1.5; }
    input {
      width: 100%; padding: 11px 13px; border-radius: 12px;
      border: 1px solid rgba(255, 244, 230, 0.16); background: rgba(12, 9, 6, 0.6);
      color: #fff; font-size: 14px; outline: none;
    }
    input:focus { border-color: #f3c88b; }
    button {
      width: 100%; padding: 11px; border: none; border-radius: 12px; cursor: pointer;
      background: linear-gradient(135deg, #f7d5a3 0%, #e7ae5c 100%);
      color: #1c140c; font-size: 14px; font-weight: 600;
    }
    .err { color: #ffaba0; font-size: 12.5px; display: none; }
  </style>
</head>
<body>
  <form class="card" id="loginForm">
    <h1>Etsy Image Studio</h1>
    <p>Enter the team password to access Nano Banana 3 studio and gallery.</p>
    <input id="pw" type="password" placeholder="Team password" autocomplete="current-password" required autofocus />
    <div id="err" class="err">Invalid password. Please try again.</div>
    <button type="submit">Sign In</button>
  </form>
  <script>
    document.getElementById('loginForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = document.getElementById('err');
      err.style.display = 'none';
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: document.getElementById('pw').value })
      });
      if (res.ok) window.location.href = '/';
      else err.style.display = 'block';
    });
  </script>
</body>
</html>"""


class LoginRequest(BaseModel):
    password: str


@app.get("/login")
def login_page():
    if not _get_app_password():
        return RedirectResponse(url="/", status_code=302)
    return HTMLResponse(LOGIN_PAGE_HTML)


@app.post("/api/auth/login")
def login_submit(req: LoginRequest):
    password = _get_app_password()
    if not password or hmac.compare_digest(req.password, password):
        resp = JSONResponse({"ok": True})
        if password:
            resp.set_cookie(
                key=AUTH_COOKIE_NAME,
                value=_expected_session_token(password),
                httponly=True,
                samesite="lax",
                max_age=60 * 60 * 24 * 30,
            )
        return resp
    raise HTTPException(status_code=401, detail="Invalid password.")


@app.post("/api/auth/logout")
def logout_submit(request: Request):
    etsy_drafts.forget(request.cookies.get(etsy_drafts.COOKIE), request.cookies.get(etsy_drafts.PENDING_COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(etsy_drafts.COOKIE, secure=True, httponly=True, samesite="lax")
    resp.delete_cookie(etsy_drafts.PENDING_COOKIE, secure=True, httponly=True, samesite="lax")
    resp.delete_cookie(AUTH_COOKIE_NAME)
    return resp


def load_api_key() -> str:
    if TOKEN_FILE.exists():
        raw = TOKEN_FILE.read_text(encoding="utf-8").strip()
        # Support either raw key or KEY=VALUE format
        if "=" in raw and not raw.startswith("AIza"):
            raw = raw.split("=", 1)[1].strip().strip('"').strip("'")
        if raw:
            return raw
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    raise HTTPException(
        status_code=500,
        detail="API key not found. Please place your Gemini API key in d:\\python\\Etsy_image_App\\gemini_token.txt.",
    )


def get_genai_client(api_version: str = "v1beta", timeout_ms: int = 300_000, *, single_attempt=False) -> genai.Client:
    api_key = load_api_key()
    return genai.Client(
        api_key=api_key,
        http_options={"api_version": api_version, "timeout": timeout_ms,
                      **({"headers": {"Api-Revision": "2026-05-20"}}
                         if single_attempt and api_version == "v1beta" else {}),
                      **({"retry_options": {"attempts": 1}} if single_attempt else {})},
    )


def _safe_filename(image_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", image_id):
        raise HTTPException(status_code=400, detail="Invalid image identifier.")
    path = OUTPUTS_DIR / image_id
    if not path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")
    return path


def _save_pil_image(
    img: Image.Image,
    prefix: str = "img",
    preserve_alpha: bool = False,
    product_id: str = "",
) -> dict:
    clean_pid = db.sanitize_product_id(product_id)
    if clean_pid:
        image_id = db.next_product_filename(clean_pid, ext=".png")
    else:
        image_id = f"{prefix}_{int(time.time())}_{uuid.uuid4().hex[:6]}.png"

    out_path = OUTPUTS_DIR / image_id
    if preserve_alpha and img.mode in ("RGBA", "LA"):
        img.save(out_path, format="PNG")
    else:
        img.convert("RGB").save(out_path, format="PNG")
    w, h = img.size
    return {
        "image_id": image_id,
        "product_id": clean_pid,
        "url": f"/api/outputs/{image_id}",
        "width": w,
        "height": h,
    }


def _normalize_image_bytes(raw_bytes: bytes, max_side: int = 2048, preserve_alpha: bool = False) -> Tuple[Image.Image, bytes]:
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    if preserve_alpha and img.mode in ("RGBA", "LA"):
        img = img.convert("RGBA")
    else:
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.LANCZOS)
    # Nano Banana 3 hard mask requires base_image >= 512 on long side ideally; upscale tiny inputs gracefully
    w, h = img.size
    if min(w, h) < 512:
        scale = 512 / float(min(w, h))
        if max(w, h) * scale <= max_side:
            img = img.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return img, buf.getvalue()


def _extract_image_from_interaction(interaction) -> Tuple[Optional[bytes], Optional[str], str]:
    text_notes: List[str] = []
    if getattr(interaction, "output_text", None):
        text_notes.append(interaction.output_text)

    out_img = getattr(interaction, "output_image", None)
    if out_img and getattr(out_img, "data", None):
        raw = out_img.data
        img_bytes = base64.b64decode(raw) if isinstance(raw, str) else raw
        mime = getattr(out_img, "mime_type", "image/png") or "image/png"
        return img_bytes, mime, "\n".join(text_notes).strip()

    steps = getattr(interaction, "steps", None) or []
    for step in reversed(steps):
        if getattr(step, "type", None) in ("user_input", "user", "input", "thought"):
            continue
        contents = getattr(step, "content", None) or []
        for item in contents:
            if getattr(item, "type", None) == "image" and getattr(item, "data", None):
                raw = item.data
                img_bytes = base64.b64decode(raw) if isinstance(raw, str) else raw
                mime = getattr(item, "mime_type", "image/png") or "image/png"
                return img_bytes, mime, "\n".join(text_notes).strip()
            if getattr(item, "type", None) == "text" and getattr(item, "text", None):
                text_notes.append(item.text)

    return None, None, "\n".join(text_notes).strip()


def _sample_dominant_hex_colors(img: Image.Image, box_2d: List[int], max_colors: int = 3) -> List[str]:
    try:
        w, h = img.size
        ymin, xmin, ymax, xmax = box_2d
        x0 = max(0, min(w - 1, int(xmin * w / 1000)))
        y0 = max(0, min(h - 1, int(ymin * h / 1000)))
        x1 = max(x0 + 1, min(w, int(xmax * w / 1000)))
        y1 = max(y0 + 1, min(h, int(ymax * h / 1000)))
        crop = img.convert("RGB").crop((x0, y0, x1, y1)).resize((64, 64))
        pal = crop.quantize(colors=max_colors, method=Image.Quantize.MEDIANCUT)
        palette_data = pal.getpalette() or []
        color_counts = pal.getcolors() or []
        color_counts.sort(reverse=True, key=lambda x: x[0])
        hexes: List[str] = []
        for _, idx in color_counts[:max_colors]:
            r = palette_data[idx * 3]
            g = palette_data[idx * 3 + 1]
            b = palette_data[idx * 3 + 2]
            hexes.append(f"#{r:02x}{g:02x}{b:02x}")
        return hexes
    except Exception:
        return ["#b8a99a", "#6e5a47"]


def _rasterize_polygon_mask(
    width: int,
    height: int,
    polygon: List[List[int]],
    box_2d: Optional[List[int]] = None,
    dilate_px: int = 12,
) -> bytes:
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    if polygon and len(polygon) >= 3:
        pts = [
            (
                max(0, min(width - 1, int(round(pt[0] * width / 1000.0)))),
                max(0, min(height - 1, int(round(pt[1] * height / 1000.0)))),
            )
            for pt in polygon
            if isinstance(pt, (list, tuple)) and len(pt) >= 2
        ]
        if len(pts) >= 3:
            draw.polygon(pts, fill=255)
    elif box_2d and len(box_2d) == 4:
        ymin, xmin, ymax, xmax = box_2d
        x0 = max(0, min(width - 1, int(xmin * width / 1000)))
        y0 = max(0, min(height - 1, int(ymin * height / 1000)))
        x1 = max(x0 + 1, min(width - 1, int(xmax * width / 1000)))
        y1 = max(y0 + 1, min(height - 1, int(ymax * height / 1000)))
        draw.rectangle([x0, y0, x1, y1], fill=255)

    if dilate_px > 0:
        # Odd kernel size >= 3
        k = max(3, int(dilate_px) * 2 + 1)
        if k > 101:
            k = 101
        mask = mask.filter(ImageFilter.MaxFilter(size=k))

    # Strict binary thresholding (>127 -> 255, <=127 -> 0)
    mask = mask.point(lambda p: 255 if p > 127 else 0, mode="L")
    if mask.getbbox() is None:
        raise HTTPException(status_code=400, detail="Selected mask is empty. Select a component or paint an area first.")

    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    return buf.getvalue()


def _prepare_client_mask(mask_b64: str, target_w: int, target_h: int, dilate_px: int = 0) -> bytes:
    if "," in mask_b64:
        mask_b64 = mask_b64.split(",", 1)[1]
    raw = base64.b64decode(mask_b64)
    m = Image.open(io.BytesIO(raw))
    if m.mode == "RGBA":
        # If alpha channel was drawn on transparent canvas, use alpha OR luminance
        alpha = m.split()[-1]
        luma = m.convert("L")
        # White strokes on black canvas vs colored strokes on transparent canvas
        # Check if alpha has transparent pixels
        amin, amax = alpha.getextrema()
        if amin < 250 and amax > 0:
            m = alpha
        else:
            m = luma
    else:
        m = m.convert("L")

    if m.size != (target_w, target_h):
        m = m.resize((target_w, target_h), Image.Resampling.NEAREST)

    if dilate_px > 0:
        k = max(3, int(dilate_px) * 2 + 1)
        if k > 101:
            k = 101
        m = m.filter(ImageFilter.MaxFilter(size=k))

    m = m.point(lambda p: 255 if p > 127 else 0, mode="L")
    if m.getbbox() is None:
        raise HTTPException(status_code=400, detail="Mask is empty. Paint an area or select a component before applying edits.")

    buf = io.BytesIO()
    m.save(buf, format="PNG")
    return buf.getvalue()


# --- Pydantic Schemas ---

class DetectedComponent(BaseModel):
    id: str = Field(description="Short lowercase slug identifier, e.g. 'espresso_cup', 'ganesha_figurine'.")
    title: str = Field(description="Concise English title of the visual component (1-4 words), e.g. 'Espresso Cup', 'Wooden Windowsill'.")
    description: str = Field(description="Brief English visual description of material, color, and form (6-14 words).")
    box_2d: List[int] = Field(description="2D bounding box [ymin, xmin, ymax, xmax] normalized 0-1000.")
    anchor: List[int] = Field(description="Visual center point [x, y] normalized 0-1000 lying firmly inside the object.")
    polygon: List[List[int]] = Field(description="Detailed closed contour polygon of 12 to 28 [x, y] points normalized 0-1000 tightly tracing the object silhouette.")
    colors: List[str] = Field(description="2 to 4 dominant hex colors of this component, e.g. ['#e8e2d5', '#c9bda8'].")


class SceneComponentsResponse(BaseModel):
    components: List[DetectedComponent]


class AnalyzeRequest(BaseModel):
    image_id: str
    force: bool = False


class ReviewUpdateRequest(BaseModel):
    flagged: Optional[bool] = None
    review_status: Optional[str] = None  # "pending" | "approved" | "rejected"
    rating: Optional[int] = Field(default=None, ge=0, le=3)
    review_note: Optional[str] = None
    label: Optional[str] = None
    product_id: Optional[str] = None


class RenameRequest(BaseModel):
    new_name: str


class BatchIdsRequest(BaseModel):
    image_ids: List[str]
    zip_name: Optional[str] = None


class RefineEditPromptRequest(BaseModel):
    image_id: str
    prompt: str
    component_title: str = ""
    component_description: str = ""
    mode: str = "smart_select"


class MaskEditRequest(BaseModel):
    image_id: str
    prompt: str
    mode: str = "smart_select"  # "smart_select" | "hard_mask" | "global_edit"
    mask_data_url: Optional[str] = None
    polygon: Optional[List[List[int]]] = None
    box_2d: Optional[List[int]] = None
    dilate_px: int = 10
    component_title: Optional[str] = None
    component_description: Optional[str] = None
    reference_data_url: Optional[str] = None
    product_id: Optional[str] = None
    image_size: str = "1K"  # "1K" | "2K" | "4K"
    thinking_level: str = "medium"  # "minimal" | "medium" | "high"
    aspect_ratio: Optional[str] = None


class CutoutRequest(BaseModel):
    image_id: str
    component_title: str
    component_description: Optional[str] = ""
    image_size: str = "1K"


# --- API Endpoints ---

@app.get("/api/health")
def health():
    token_ok = False
    token_source = None
    if TOKEN_FILE.exists() and TOKEN_FILE.read_text(encoding="utf-8").strip():
        token_ok = True
        token_source = "gemini_token.txt"
    elif os.environ.get("GEMINI_API_KEY", "").strip():
        token_ok = True
        token_source = "GEMINI_API_KEY"

    return {
        "status": "ok",
        "listing_release": "studio-integration-1",
        "generation_release": "studio-rc2.2",
        "pod_enabled": POD_ENABLED,
        "token_configured": token_ok,
        "token_source": token_source,
        "image_model": IMAGE_MODEL,
        "vision_model": VISION_MODEL if listings.listing_provider() == "google" else listings.DEFAULT_WRITER,
    }


@app.post("/api/upload")
async def upload_image(
    file: UploadFile = File(...),
    preserve_alpha: bool = Form(False),
    product_id: str = Form(""),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        img, _ = _normalize_image_bytes(raw, max_side=2048, preserve_alpha=preserve_alpha)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to read image: {exc}")

    saved = _save_pil_image(img, prefix="upload", product_id=product_id, preserve_alpha=preserve_alpha)
    record = db.create_image_record(
        image_id=saved["image_id"],
        width=saved["width"],
        height=saved["height"],
        label=f"Uploaded: {file.filename or saved['image_id']}",
        operation="upload",
        transparent=img.mode == "RGBA",
        product_id=saved["product_id"],
    )
    return record


@app.post("/api/generate")
async def generate_image(
    prompt: str = Form(...),
    aspect_ratio: str = Form("1:1"),
    image_size: str = Form("1K"),
    thinking_level: str = Form("medium"),
    product_id: str = Form(""),
    reference_meta: str = Form("[]"),
    references: List[UploadFile] = File(default=[]),
):
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Please enter a prompt to generate an image.")

    try:
        meta_list = json.loads(reference_meta) if reference_meta else []
        if not isinstance(meta_list, list):
            meta_list = []
    except Exception:
        meta_list = []

    # Build ordered reference images combining uploaded files and existing server image_ids
    ordered_refs: List[Tuple[bytes, str]] = []
    upload_idx = 0

    if meta_list:
        for entry in meta_list:
            role = (entry.get("role") or "").strip()
            source = entry.get("source")
            if source == "existing" and entry.get("image_id"):
                ref_path = _safe_filename(entry["image_id"])
                _, norm_bytes = _normalize_image_bytes(ref_path.read_bytes(), max_side=2048, preserve_alpha=False)
                ordered_refs.append((norm_bytes, role))
            elif source == "upload" and upload_idx < len(references):
                raw = await references[upload_idx].read()
                upload_idx += 1
                if raw:
                    _, norm_bytes = _normalize_image_bytes(raw, max_side=2048, preserve_alpha=False)
                    ordered_refs.append((norm_bytes, role))
    else:
        for ref in references:
            raw = await ref.read()
            if not raw:
                continue
            _, norm_bytes = _normalize_image_bytes(raw, max_side=2048, preserve_alpha=False)
            ordered_refs.append((norm_bytes, ""))

    input_items: List[dict] = []
    for idx, (norm_bytes, role) in enumerate(ordered_refs, start=1):
        label = f"Image {idx} ({role}):" if role else f"Image {idx}:"
        input_items.append({"type": "text", "text": label})
        input_items.append(
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base64.b64encode(norm_bytes).decode("utf-8"),
            }
        )

    input_items.append({"type": "text", "text": prompt})

    response_format = {
        "type": "image",
        "mime_type": "image/png",
        "image_size": image_size,
    }
    if aspect_ratio and aspect_ratio != "auto":
        response_format["aspect_ratio"] = aspect_ratio

    client = get_genai_client(api_version="v1beta", timeout_ms=300_000)
    try:
        interaction = client.interactions.create(
            model=IMAGE_MODEL,
            input=input_items if ordered_refs else prompt,
            response_modalities=["text", "image"],
            response_format=response_format,
            generation_config={"thinking_level": thinking_level},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini API error: {exc}")

    img_bytes, _, note = _extract_image_from_interaction(interaction)
    if not img_bytes:
        raise HTTPException(
            status_code=502,
            detail=f"The model did not return an image. {note}",
        )

    img = Image.open(io.BytesIO(img_bytes))
    saved = _save_pil_image(img, prefix="gen", product_id=product_id)
    cost = ESTIMATED_IMAGE_COST_USD.get(image_size, 0.038)
    ref_suffix = f" ({len(ordered_refs)} ref{'s' if len(ordered_refs) != 1 else ''})" if ordered_refs else ""
    record = db.create_image_record(
        image_id=saved["image_id"],
        width=saved["width"],
        height=saved["height"],
        label=f"Generated {image_size}{ref_suffix}",
        operation="generate",
        product_id=saved["product_id"],
        prompt=prompt,
        model=IMAGE_MODEL,
        image_size=image_size,
        estimated_cost_usd=cost,
    )
    record["interaction_id"] = getattr(interaction, "id", None)
    record["references_used"] = len(ordered_refs)
    record["note"] = note
    return record


def vision_text(parts, schema=None, timeout=90):
    if listings.listing_provider() != "google":
        return listings.routed_text(chatgpt_plan.selection.get() or listings.DEFAULT_WRITER, parts, schema, timeout)
    client = get_genai_client(api_version="v1", timeout_ms=timeout*1000)
    options = {}
    if schema:
        options["response_format"] = {"type":"text", "mime_type":"application/json", "schema":schema}
    try:
        result = client.interactions.create(model=VISION_MODEL, input=parts,
                    generation_config={"thinking_level":"low"}, **options)
        return (result.output_text or "").strip()
    except Exception:
        raise HTTPException(502, "Gemini analysis failed.") from None


@app.post("/api/enhance-prompt")
async def enhance_prompt(
    prompt: str = Form(...),
    style: str = Form("auto"),
    aspect_ratio: str = Form("1:1"),
    reference_meta: str = Form("[]"),
    references: List[UploadFile] = File(default=[]),
):
    """Expand a brief user idea (any language) into a studio-grade English Nano Banana 3 prompt,
    inspecting any attached numbered reference images (Image 1, Image 2, ...)."""
    raw_prompt = prompt.strip()
    if not raw_prompt:
        raise HTTPException(status_code=400, detail="Enter a brief idea first before enhancing.")

    try:
        meta_list = json.loads(reference_meta) if reference_meta else []
        if not isinstance(meta_list, list):
            meta_list = []
    except Exception:
        meta_list = []

    ordered_refs: List[Tuple[bytes, str]] = []
    upload_idx = 0
    if meta_list:
        for entry in meta_list:
            role = (entry.get("role") or "").strip()
            source = entry.get("source")
            if source == "existing" and entry.get("image_id"):
                ref_path = _safe_filename(entry["image_id"])
                _, norm_bytes = _normalize_image_bytes(ref_path.read_bytes(), max_side=1024, preserve_alpha=False)
                ordered_refs.append((norm_bytes, role))
            elif source == "upload" and upload_idx < len(references):
                raw = await references[upload_idx].read()
                upload_idx += 1
                if raw:
                    _, norm_bytes = _normalize_image_bytes(raw, max_side=1024, preserve_alpha=False)
                    ordered_refs.append((norm_bytes, role))
    else:
        for ref in references:
            raw = await ref.read()
            if not raw:
                continue
            _, norm_bytes = _normalize_image_bytes(raw, max_side=1024, preserve_alpha=False)
            ordered_refs.append((norm_bytes, ""))

    style_hints = {
        "auto": "Choose the most natural, authentic Etsy product photography style matching the user's idea and references.",
        "etsy_studio": "Bright, clean high-end Etsy studio product photography with soft diffused daylight, clean stone/linen surface, subtle contact shadows, and uncluttered neutral backdrop.",
        "scale_reference": "Honest, photorealistic scale-reference Etsy product shot showing true real-world size next to a familiar everyday object or hand, with both objects on the exact same focal plane and baseline.",
        "warm_lifestyle": "Warm artisan lifestyle product photography with natural directional window light, organic wood or ceramic textures, authentic shallow depth of field, and inviting natural color grading.",
        "flatlay": "Clean overhead flat-lay product photography with balanced negative space, soft diffused window light, crisp shadows, and cohesive tactile props.",
    }
    style_desc = style_hints.get(style, style_hints["auto"])

    aspect_label = {
        "1:1": "square (1:1)",
        "4:5": "vertical portrait (4:5)",
        "4:3": "classic (4:3)",
        "3:4": "tall portrait (3:4)",
        "16:9": "wide banner (16:9)",
        "9:16": "vertical story (9:16)",
    }.get(aspect_ratio, aspect_ratio)

    instruction = (
        "You are an expert commercial Etsy product photography director writing prompts for Google Gemini Nano Banana 3.\n"
        f"Target format: {aspect_label} photorealistic product photograph.\n"
        f"Style guidance: {style_desc}\n\n"
        f"User's rough idea (may be in Italian, English, or shorthand): \"{raw_prompt}\"\n\n"
        "Rewrite this into ONE polished, production-ready English prompt for Nano Banana 3:\n"
        "1. If reference images are provided above, explicitly refer to them as 'Image 1', 'Image 2', etc. matching their roles. "
        "Inspect the product reference closely and explicitly name its key physical details to preserve (silhouette, pose, material, finish/patina, intricate details, base).\n"
        "2. Preserve every measurement, scale comparison, prop, placement, or color requirement mentioned by the user (and make spatial alignment explicit, e.g., resting on the same surface at the same distance from the camera).\n"
        "3. Specify crisp photographic craft: natural lighting direction, realistic contact shadows, camera angle, sharp focus on the hero product, authentic textures, and softly separated background.\n"
        "4. End by stating: 'Render as a single natural photograph with no text or graphics.'\n"
        "5. Output ONLY the final prompt text in 2-3 concise paragraphs (90-170 words). No markdown, no titles, no quotes, no preamble."
    )

    input_items: List[dict] = []
    for idx, (norm_bytes, role) in enumerate(ordered_refs, start=1):
        label = f"Image {idx} ({role}):" if role else f"Image {idx}:"
        input_items.append({"type": "text", "text": label})
        input_items.append(
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base64.b64encode(norm_bytes).decode("utf-8"),
            }
        )
    input_items.append({"type": "text", "text": instruction})

    enhanced = vision_text(input_items)
    if not enhanced:
        raise HTTPException(status_code=502, detail="Magic Prompt returned an empty response.")

    return {
        "enhanced_prompt": enhanced,
        "references_inspected": len(ordered_refs),
        "estimated_cost_usd": ESTIMATED_ENHANCE_COST_USD if listings.listing_provider() == "google" else None,
    }


@app.post("/api/refine-edit-prompt")
def refine_edit_prompt(req: RefineEditPromptRequest):
    """Refine a brief component edit note into a precise English Nano Banana 3 edit instruction."""
    raw_prompt = req.prompt.strip()
    if not raw_prompt:
        raise HTTPException(status_code=400, detail="Enter a brief edit note first before refining.")

    img_path = _safe_filename(req.image_id)
    _, norm_bytes = _normalize_image_bytes(img_path.read_bytes(), max_side=768, preserve_alpha=False)
    b64_img = base64.b64encode(norm_bytes).decode("utf-8")

    mode_guidance = (
        "Edit mode is SMART CONTEXT (full-scene aware): the selected object CAN be rotated, laid flat, tilted, moved, resized, or reposed in relation to surrounding objects/hands/surfaces. "
        "Describe exact spatial alignment, orientation, resting contact points, realistic shadows, and seamless reconstruction of any newly exposed surface behind it."
        if req.mode == "smart_select"
        else "Edit mode is STRICT MASK LOCK (pixel-locked in place): the object stays inside its exact silhouette. "
        "Describe exact material, glaze/color, finish, texture, specular highlights, and lighting match within the existing shape."
    )

    instruction = (
        "You are an expert retouching director writing a concise, crystal-clear English edit instruction for Google Gemini Nano Banana 3.\n"
        f"Selected component: '{req.component_title}' ({req.component_description}).\n"
        f"{mode_guidance}\n"
        f"User's brief edit idea (may be in Italian or English): \"{raw_prompt}\"\n\n"
        "Rewrite this into ONE clear, specific English edit instruction (35-85 words) that maximizes fidelity to the rest of the scene and product identity. "
        "Output ONLY the final instruction text with no quotes, no markdown, and no preamble."
    )

    enhanced = vision_text([{"type":"image", "mime_type":"image/png", "data":b64_img},
                            {"type":"text", "text":instruction}])
    if not enhanced:
        raise HTTPException(status_code=502, detail="Prompt refine returned an empty response.")

    return {
        "enhanced_prompt": enhanced,
        "estimated_cost_usd": 0.002 if listings.listing_provider() == "google" else None,
    }


@app.post("/api/analyze-components")
def analyze_components(req: AnalyzeRequest):
    img_path = _safe_filename(req.image_id)
    if not req.force:
        cached = db.get_cached_components(req.image_id)
        if cached:
            return {
                "image_id": req.image_id,
                "components": cached,
                "cached": True,
                "estimated_cost_usd": 0.0,
            }

    img_bytes = img_path.read_bytes()
    pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    b64_img = base64.b64encode(img_bytes).decode("utf-8")

    prompt = (
        "Analyze this photograph and identify the 4 to 7 primary distinct visual components in the scene "
        "(foreground objects, resting surfaces, architectural elements, or notable background elements — "
        "e.g., figurine, ceramic cup, wooden windowsill, window frame, wall). "
        "Order the components from most prominent foreground subject to background. "
        "For each component return in English:\n"
        "- id: short unique lowercase slug\n"
        "- title: clear, concise name (1-4 words)\n"
        "- description: brief visual description of material, shape, and color (6-14 words)\n"
        "- box_2d: [ymin, xmin, ymax, xmax] normalized 0..1000\n"
        "- anchor: [x, y] normalized 0..1000, a point centered firmly inside the object\n"
        "- polygon: accurate contour of 16-26 [x, y] points normalized 0..1000 closely tracing the outer silhouette of the object without overlapping neighboring objects\n"
        "- colors: 2-3 dominant hex colors in #RRGGBB format\n"
        "Be highly accurate on polygon and anchor coordinates so they align tightly with the object pixels."
    )

    raw_json = vision_text([{"type":"text", "text":prompt},
                            {"type":"image", "mime_type":"image/png", "data":b64_img}],
                           SceneComponentsResponse.model_json_schema(), 120)
    if not raw_json:
        raise HTTPException(status_code=502, detail="Empty response from component analysis.")

    try:
        parsed = SceneComponentsResponse.model_validate_json(raw_json)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Invalid component JSON: {exc}")

    enriched = []
    for idx, comp in enumerate(parsed.components):
        # Validate anchor inside box_2d
        ymin, xmin, ymax, xmax = comp.box_2d if len(comp.box_2d) == 4 else [0, 0, 1000, 1000]
        ax, ay = (
            (comp.anchor[0], comp.anchor[1])
            if len(comp.anchor) == 2
            else (int((xmin + xmax) / 2), int((ymin + ymax) / 2))
        )
        # Prefer actual sampled palette if model returned invalid hexes
        valid_colors = [c for c in comp.colors if re.fullmatch(r"#[0-9a-fA-F]{6}", c)]
        if len(valid_colors) < 2:
            valid_colors = _sample_dominant_hex_colors(pil_img, [ymin, xmin, ymax, xmax], max_colors=3)

        enriched.append(
            {
                "id": comp.id or f"comp_{idx}",
                "title": comp.title,
                "description": comp.description,
                "box_2d": [ymin, xmin, ymax, xmax],
                "anchor": [max(0, min(1000, ax)), max(0, min(1000, ay))],
                "polygon": comp.polygon,
                "colors": valid_colors[:4],
            }
        )

    db.save_cached_components(req.image_id, enriched)
    return {
        "image_id": req.image_id,
        "components": enriched,
        "cached": False,
        "estimated_cost_usd": ESTIMATED_SELECT_COST_USD if listings.listing_provider() == "google" else None,
    }


@app.post("/api/edit-mask")
def edit_image(req: MaskEditRequest):
    prompt = req.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Please enter a prompt for the edit.")

    img_path = _safe_filename(req.image_id)
    base_img, base_png_bytes = _normalize_image_bytes(img_path.read_bytes(), max_side=2048, preserve_alpha=False)
    w, h = base_img.size
    base_b64 = base64.b64encode(base_png_bytes).decode("utf-8")

    client = get_genai_client(api_version="v1beta", timeout_ms=300_000)

    if req.mode == "hard_mask":
        if req.mask_data_url:
            mask_png_bytes = _prepare_client_mask(req.mask_data_url, w, h, dilate_px=req.dilate_px)
        elif req.polygon or req.box_2d:
            mask_png_bytes = _rasterize_polygon_mask(w, h, req.polygon or [], req.box_2d, dilate_px=req.dilate_px)
        else:
            raise HTTPException(
                status_code=400,
                detail="No mask provided. Select a component or paint the area to edit.",
            )

        mask_b64 = base64.b64encode(mask_png_bytes).decode("utf-8")
        target_ctx = f" (selected component: {req.component_title})" if req.component_title else ""
        full_prompt = (
            f"Edit ONLY inside the white masked area{target_ctx}: {prompt}. "
            "Match the exact natural lighting, camera focus, perspective, color grading, and contact shadows "
            "of the surrounding scene seamlessly. Preserve all unmasked areas untouched."
        )

        input_payload = [
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base_b64,
                "annotations": [{"type": "image_metadata", "reference_type": "base_image"}],
            },
            {
                "type": "image",
                "mime_type": "image/png",
                "data": mask_b64,
                "annotations": [{"type": "image_metadata", "reference_type": "mask"}],
            },
        ]
        if req.reference_data_url:
            ref_raw_b64 = req.reference_data_url.split(",", 1)[1] if "," in req.reference_data_url else req.reference_data_url
            _, ref_norm = _normalize_image_bytes(base64.b64decode(ref_raw_b64), max_side=2048, preserve_alpha=False)
            input_payload.append({"type": "text", "text": "Reference image for the masked edit:"})
            input_payload.append(
                {
                    "type": "image",
                    "mime_type": "image/png",
                    "data": base64.b64encode(ref_norm).decode("utf-8"),
                }
            )
        input_payload.append({"type": "text", "text": full_prompt})
    elif req.mode == "smart_select":
        # Full-scene context-aware component editing (Gemini Select style):
        # Does NOT pixel-lock surrounding areas so the selected object can be rotated,
        # laid flat, moved, resized, or reposed in relation to the full scene.
        comp_name = req.component_title or "the selected object"
        comp_desc = f" ({req.component_description})" if req.component_description else ""
        region_hint = ""
        if req.box_2d and len(req.box_2d) == 4:
            ymin, xmin, ymax, xmax = req.box_2d
            region_hint = f" currently located around normalized region [ymin={ymin}, xmin={xmin}, ymax={ymax}, xmax={xmax}]"

        smart_prompt = (
            f"Target component to edit: '{comp_name}'{comp_desc}{region_hint}.\n"
            f"Requested edit on this component: {prompt}\n\n"
            "Instructions:\n"
            "1. Apply the requested edit to the target component in full spatial relation to the rest of the scene "
            "(you may freely rotate, lay flat, tilt, reposition, resize, or repose it naturally relative to surrounding surfaces, hands, fingers, or objects).\n"
            "2. Strictly preserve the target object's exact identity, intricate details, proportions, texture, and finish (unless the request explicitly asks to change them).\n"
            "3. Seamlessly reconstruct any surface, skin, or background newly revealed behind its previous position, and render physically accurate contact shadows and lighting in its new position.\n"
            "4. Keep the rest of the scene (other objects, hand/fingers pose, background, camera angle, framing, and lighting) consistent and unchanged."
        )

        input_payload = [
            {"type": "text", "text": "Original full scene photograph:"},
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base_b64,
            },
        ]
        if req.reference_data_url:
            ref_raw_b64 = req.reference_data_url.split(",", 1)[1] if "," in req.reference_data_url else req.reference_data_url
            _, ref_norm = _normalize_image_bytes(base64.b64decode(ref_raw_b64), max_side=2048, preserve_alpha=False)
            input_payload.append({"type": "text", "text": "Additional reference image for the requested edit:"})
            input_payload.append(
                {
                    "type": "image",
                    "mime_type": "image/png",
                    "data": base64.b64encode(ref_norm).decode("utf-8"),
                }
            )
        input_payload.append({"type": "text", "text": smart_prompt})
    else:
        input_payload = [
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base_b64,
            },
        ]
        if req.reference_data_url:
            ref_raw_b64 = req.reference_data_url.split(",", 1)[1] if "," in req.reference_data_url else req.reference_data_url
            _, ref_norm = _normalize_image_bytes(base64.b64decode(ref_raw_b64), max_side=2048, preserve_alpha=False)
            input_payload.append({"type": "text", "text": "Reference image:"})
            input_payload.append(
                {
                    "type": "image",
                    "mime_type": "image/png",
                    "data": base64.b64encode(ref_norm).decode("utf-8"),
                }
            )
        input_payload.append({"type": "text", "text": prompt})

    response_format = {
        "type": "image",
        "mime_type": "image/png",
        "image_size": req.image_size,
    }
    if req.mode != "hard_mask" and req.aspect_ratio and req.aspect_ratio != "auto":
        response_format["aspect_ratio"] = req.aspect_ratio

    try:
        interaction = client.interactions.create(
            model=IMAGE_MODEL,
            input=input_payload,
            response_modalities=["text", "image"],
            response_format=response_format,
            generation_config={"thinking_level": req.thinking_level},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini Nano Banana 3 error: {exc}")

    out_bytes, _, note = _extract_image_from_interaction(interaction)
    if not out_bytes:
        raise HTTPException(
            status_code=502,
            detail=f"The model did not generate an edited image. {note}",
        )

    out_img = Image.open(io.BytesIO(out_bytes))
    parent_rec = db.get_image_record(req.image_id)
    inherited_pid = req.product_id or (parent_rec.get("product_id", "") if parent_rec else "")
    saved = _save_pil_image(out_img, prefix="edit", product_id=inherited_pid)
    cost = ESTIMATED_IMAGE_COST_USD.get(req.image_size, 0.038)
    if req.mode in ("smart_select", "hard_mask"):
        prefix = "Select" if req.mode == "smart_select" else "Mask"
        lbl = f"{prefix}: {req.component_title}" if req.component_title else f"Brush ({req.image_size})"
    else:
        lbl = f"Global ({req.image_size})"

    record = db.create_image_record(
        image_id=saved["image_id"],
        width=saved["width"],
        height=saved["height"],
        label=lbl,
        operation=req.mode,
        parent_id=req.image_id,
        product_id=saved["product_id"],
        prompt=prompt,
        component_title=req.component_title or "",
        model=IMAGE_MODEL,
        image_size=req.image_size,
        estimated_cost_usd=cost,
    )
    record["interaction_id"] = getattr(interaction, "id", None)
    record["mode"] = req.mode
    record["note"] = note
    return record


@app.post("/api/extract-cutout")
def extract_cutout(req: CutoutRequest):
    img_path = _safe_filename(req.image_id)
    _, base_png_bytes = _normalize_image_bytes(img_path.read_bytes(), max_side=2048, preserve_alpha=False)
    base_b64 = base64.b64encode(base_png_bytes).decode("utf-8")

    desc_part = f" ({req.component_description})" if req.component_description else ""
    prompt = (
        f"Segment and extract only '{req.component_title}'{desc_part} onto a clean transparent background. "
        "Preserve its exact original canvas position, scale, lighting, fine edges, and material detail. "
        "Remove all other objects, cast shadows on other surfaces, and background completely."
    )

    client = get_genai_client(api_version="v1beta", timeout_ms=300_000)
    try:
        interaction = client.interactions.create(
            model=IMAGE_MODEL,
            input=[
                {"type": "image", "mime_type": "image/png", "data": base_b64},
                {"type": "text", "text": prompt},
            ],
            response_format={
                "type": "image",
                "background": "transparent",
                "mime_type": "image/png",
                "image_size": req.image_size,
            },
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"RGBA cutout error: {exc}")

    out_bytes, _, note = _extract_image_from_interaction(interaction)
    if not out_bytes:
        raise HTTPException(status_code=502, detail=f"Cutout failed. {note}")

    out_img = Image.open(io.BytesIO(out_bytes))
    parent_rec = db.get_image_record(req.image_id)
    inherited_pid = parent_rec.get("product_id", "") if parent_rec else ""
    saved = _save_pil_image(out_img, prefix="cutout", preserve_alpha=True, product_id=inherited_pid)
    cost = ESTIMATED_IMAGE_COST_USD.get(req.image_size, 0.038)
    record = db.create_image_record(
        image_id=saved["image_id"],
        width=saved["width"],
        height=saved["height"],
        label=f"Cutout RGBA: {req.component_title}",
        operation="cutout",
        parent_id=req.image_id,
        product_id=saved["product_id"],
        prompt=prompt,
        component_title=req.component_title,
        model=IMAGE_MODEL,
        image_size=req.image_size,
        transparent=True,
        estimated_cost_usd=cost,
    )
    return record


# --- Versioning, Gallery & Team Review Endpoints ---

@app.get("/api/images")
def get_images(
    flagged: bool = Query(default=False),
    review_status: str = Query(default="all"),
    min_rating: int = Query(default=0, ge=0, le=3),
    root_id: Optional[str] = Query(default=None),
    product_id: Optional[str] = Query(default=None),
    search: str = Query(default=""),
    latest_per_group: bool = Query(default=False),
):
    return db.list_images(
        flagged_only=flagged,
        review_status=review_status,
        min_rating=min_rating,
        root_id=root_id,
        product_id=product_id,
        search=search,
        latest_per_group=latest_per_group,
    )


@app.get("/api/images/{image_id}/versions")
def get_versions(image_id: str):
    _safe_filename(image_id)
    versions = db.get_version_lineage(image_id)
    return {"image_id": image_id, "versions": versions}


@app.patch("/api/images/{image_id}/review")
def patch_review(image_id: str, req: ReviewUpdateRequest):
    _safe_filename(image_id)
    try:
        updated = db.update_review(
            image_id=image_id,
            flagged=req.flagged,
            review_status=req.review_status,
            rating=req.rating,
            review_note=req.review_note,
            label=req.label,
            product_id=req.product_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not updated:
        raise HTTPException(status_code=404, detail="Image not found in database.")
    return updated


@app.patch("/api/images/{image_id}/rename")
def rename_image(image_id: str, req: RenameRequest):
    _safe_filename(image_id)
    try:
        updated = db.rename_image_record(image_id, req.new_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return updated


@app.post("/api/images/batch-download")
def batch_download(req: BatchIdsRequest):
    if not req.image_ids:
        raise HTTPException(status_code=400, detail="Select at least one image to download.")

    paths: List[Path] = []
    seen = set()
    for img_id in req.image_ids:
        if img_id in seen:
            continue
        seen.add(img_id)
        paths.append(_safe_filename(img_id))

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in paths:
            zf.write(p, arcname=p.name)
    zip_buffer.seek(0)

    clean_zip_stem = db.sanitize_filename_stem(req.zip_name) or "etsy_studio_selection"
    zip_filename = f"{clean_zip_stem}.zip"
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_filename}"'},
    )


@app.post("/api/images/batch-delete")
def batch_delete(req: BatchIdsRequest):
    if not req.image_ids:
        raise HTTPException(status_code=400, detail="Select at least one image to delete.")
    deleted_ids: List[str] = []
    protected_ids: List[str] = []
    for img_id in req.image_ids:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", img_id):
            continue
        try:
            if db.delete_image_record(img_id):
                deleted_ids.append(img_id)
        except db.ListingPhotoInUse:
            protected_ids.append(img_id)
    return {"deleted_count": len(deleted_ids), "deleted_ids": deleted_ids, "protected_ids": protected_ids}


@app.delete("/api/images/{image_id}")
def delete_image(image_id: str):
    _safe_filename(image_id)
    try:
        ok = db.delete_image_record(image_id)
    except db.ListingPhotoInUse:
        raise HTTPException(409, "Photo in use. Remove it from the product gallery and analysis photos, then save the draft first.") from None
    if not ok:
        raise HTTPException(status_code=404, detail="Image not found.")
    return {"deleted": True, "image_id": image_id}


@app.get("/api/outputs/{filename}")
def get_output(filename: str):
    path = _safe_filename(filename)
    return FileResponse(path, media_type="image/png")


app.include_router(listings.router)
app.include_router(etsy_drafts.router)
if POD_ENABLED:
    app.include_router(pod_routes.router)


@app.post("/api/listings/generate")
def generate_listing(req: studio_generation.Request | listings.DiscoveryRequest | listings.EditorialRequest | listings.WriteRequest, response: Response):
    if isinstance(req, studio_generation.Request):
        return studio_generation.generate(req, response, _safe_filename, get_genai_client,
            _save_pil_image, _extract_image_from_interaction, IMAGE_MODEL, ESTIMATED_IMAGE_COST_USD["1K"])
    timeout = 150_000 if req.pipeline == "hydrogen" else 90_000
    provider = listings.listing_provider()
    response.headers["X-Listing-Provider"] = provider
    response.headers["X-Listing-Model"] = listings.selected_writer(req)
    needs_decisions = req.target == "editorial" or (req.target == "review" and req.pipeline == "hydrogen")
    client = get_genai_client(api_version="v1", timeout_ms=timeout) if provider == "google" or needs_decisions else None
    return listings.write_copy(req, client)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


from shared import install
install(app, generate_listing, model_options, upload_image, STATIC_DIR, _safe_filename)

@app.get("/classic")
def serve_index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "private, no-store"})
