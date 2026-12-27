"""Adapt R1 evidence, validation and rendering to Studio's existing generation route."""

import base64
import logging
import re
from contextlib import closing, contextmanager, nullcontext
from uuid import uuid4
import json
from typing import Literal
import chatgpt_plan
from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool
import db
import listings
import studio_writer as writer
import studio_photos as photos


def _usage(receipt, reply):
    usage = getattr(reply, "usage", None)
    receipt.update(provider_id=getattr(reply, "id", None),
                   input_tokens=getattr(usage, "total_input_tokens", None),
                   output_tokens=getattr(usage, "total_output_tokens", None),
                   total_tokens=getattr(usage, "total_tokens", None))


@contextmanager
def attempt(response, target, provider, model, estimate=None):
    # One durable row per dispatch. A crash leaves a pending, never a free, operation.
    row = dict(id=uuid4().hex, operation=target, provider=provider, model=model,
               stage="provider", status="pending", estimate_usd=estimate)
    db.record_generation(row)
    error_headers = {"X-Studio-Request": row["id"]}
    try:
        yield row
        row.update(status="success", stage="complete")
    except Exception as exc:
        # Never persist provider messages, URLs, or exception arguments.
        if isinstance(exc, RuntimeError) and "client has been closed" in str(exc):
            row["failure_kind"] = "client_closed"
        else:
            row["failure_kind"] = type(exc).__name__[:80]
        code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        if not row.get("provider_id") and getattr(exc, "headers", None):
            row["provider_id"] = exc.headers.get("x-request-id")
        if type(code) is int and 400 <= code <= 599:
            row.setdefault("http_status", code)
        if row.get("http_status", 0) < 400 and type(code) is int and 400 <= code <= 599:
            row["error_status"] = code
        row["status"] = "failed"
        status = row.get("http_status")
        message = f"{target} failed during {row['stage']}"
        if status and status >= 400:
            message += f" (HTTP {status})"
        message += f". No automatic retry. Check usage before retrying. Reference {row['id']}."
        raise HTTPException(status if status in (402, 429, 503) else 502, message,
                            headers=error_headers) from None
    finally:
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            if type(row.get(key)) is not int or not 0 <= row[key] < 2**63:
                row[key] = None
        price = row.get("cost_usd")
        if type(price) not in (float, int) or not 0 <= price < 1e9:
            row["cost_usd"] = None
        if not isinstance(row.get("provider_id"), str) or not re.fullmatch(
            r"[A-Za-z0-9_.:/-]{1,256}", row["provider_id"]
        ):
            row["provider_id"] = None
        try:
            db.record_generation(row)
        except Exception:
            logging.error("Could not finalize generation %s", row["id"])
            row["persistence"] = "pending"
        response.headers["X-Studio-Request"] = row["id"]
        response.headers["X-Studio-Usage"] = json.dumps(row, allow_nan=False)
        error_headers["X-Studio-Usage"] = response.headers["X-Studio-Usage"]


class Rectangle(BaseModel):
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class Request(BaseModel):
    target: Literal["quick", "observe", "measure", "preset", "assemble"]
    parts: list[dict] = Field(default_factory=list, max_length=16)
    selected: list[str] = Field(default_factory=list, max_length=16)
    current_text: str = Field(default="", max_length=20000)
    field: Literal["all", "copy", "title", "description", "tags"] = "all"
    facts: dict[str, str] = Field(default_factory=dict, max_length=14)
    confirmed: StrictBool = False
    photo_ids: list[str] = Field(default_factory=list, max_length=3)
    model: str = ""
    paid: StrictBool = False
    preset: str = ""
    saved_studio: str = Field(default="", max_length=255)
    rect: Rectangle | None = None
    look: Literal["Neutral", "Warm"] = "Neutral"
    framing: Literal["square", "original"] = "original"
    context: str = Field(default="", max_length=300)
    sku: str = Field(default="", max_length=64)


def evidence(req):
    if not req.confirmed or set(req.facts) - {
        "includes",
        "excludes",
        "material",
        "color",
        "size",
        *writer.DETAILS,
    }:
        raise HTTPException(422, "Review and confirm the writer facts first.")
    data = {k: v.strip() for k, v in req.facts.items() if v.strip()}
    if any(len(value) > 500 or len(value.splitlines()) != 1 for value in data.values()):
        raise HTTPException(
            422, "Use a single line of up to 500 characters for each fact."
        )
    data.update({"approved_" + k: data[k] for k in writer.DETAILS if k in data})
    facts = writer.evidence({"facts": dict(data, confirmed=True)})
    if "facts.includes" not in facts or len(facts) != len(req.facts):
        raise HTTPException(
            422,
            "Specify the item supplied and remove uncertain or unsupported statements.",
        )
    return facts


def originals(ids, path):
    if not ids or len(set(ids)) != len(ids):
        raise HTTPException(422, "Choose distinct original photos.")
    images = []
    for name in ids:
        record = db.get_image_record(name)
        if not record or record["operation"] != "upload":
            raise HTTPException(409, "Choose original uploads as references.")
        raw = path(name).read_bytes()
        if raw in images:
            raise HTTPException(422, "Choose different reference photos.")
        images.append(raw)
    return images


def authorize(req, model, paid):
    if not model or model != req.model or paid != req.paid:
        raise HTTPException(
            409, "Model or billing route changed. Review the selection before retrying."
        )


def generate(req, response, path, client_for, save, extract, image_model, cost):
    if req.target == "assemble":
        facts = evidence(req)
        try:
            return {
                "description": writer.selected_description(
                    {"parts": req.parts}, req.selected, facts, req.current_text
                )
            }
        except (TypeError, KeyError, ValueError, IndexError, AttributeError):
            raise HTTPException(
                422, "Sections conflict or have changed. Review the selection."
            ) from None
    if req.target == "preset":
        return render(req, response, path, client_for, save, extract, image_model, cost)
    if req.target == "measure":
        rows = []
        palettes = []
        for i, raw in enumerate(originals(req.photo_ids, path), 1):
            try:
                result = photos.visual_observations(raw)
            except ValueError:
                raise HTTPException(
                    422, "Could not isolate the product. Choose a clearer original."
                ) from None
            palettes.append(result["colors"])
            rows.extend(
                dict(photo=i, detail=t, blocked=False) for t in result["observations"]
            )
        return dict(observations=rows, questions=[], model="Local", palettes=palettes)
    provider = listings.listing_provider()
    model = (
        chatgpt_plan.selection.get() if provider != "google" else "gemini-4-hydrogen"
    )
    authorize(req, model, provider != "chatgpt")
    if req.target == "quick":
        if req.photo_ids:
            raise HTTPException(422, "The text writer accepts confirmed facts only.")
        facts = evidence(req)
        spec = writer.request(req.field, facts)
    else:
        images = originals(req.photo_ids, path)
        spec = writer.vision_request(len(images))
        for raw in images:
            im = photos.oriented(raw)
            im.thumbnail((1280, 1280))
            spec["input"].append(
                dict(
                    type="image",
                    mime_type="image/png",
                    data=base64.b64encode(photos.encode(im)).decode(),
                )
            )
    response.headers["X-Listing-Provider"] = provider
    response.headers["X-Listing-Model"] = model
    with attempt(response, req.target, provider, model) as receipt:
        if provider == "google":
            with closing(client_for(api_version="v1", timeout_ms=120000, single_attempt=True)) as client:
                reply = client.interactions.create(model=model, **spec)
                _usage(receipt, reply)
                text = reply.output_text
        else:
            text = listings.routed_text(
                model, spec["input"], spec["response_format"]["schema"], 120, receipt=receipt,
                listing_copy=req.target == "quick",
            )
        receipt["stage"] = "validation"
        raw = json.loads(text)
        if req.target == "observe":
            result = writer.vision_result(
                dict(
                    options=dict(inputs=[dict(image_id=x) for x in req.photo_ids]),
                    revision=0,
                ),
                raw,
            )
        else:
            snap = dict(options=dict(target=req.field), revision=0, evidence=facts)
            result = writer.proposal(snap, raw)
        return dict(result, model=model, contract=writer.COPY_VERSION)


def render(req, response, path, client_for, save, extract, image_model, cost):
    if req.preset not in photos.SHOTS or not req.confirmed:
        raise HTTPException(
            422, "Select a preset and confirm photo roles and contents."
        )
    spec = photos.shot(req.preset)
    background = spec["operation"] == "background"
    remote = background and not req.saved_studio
    if req.saved_studio:
        saved = db.get_image_record(req.saved_studio)
        if (req.preset != "clean_studio" or not saved or not req.photo_ids
                or saved["operation"] != "generate" or saved["parent_id"] != req.photo_ids[0]
                or saved["review_status"] == "rejected"
                or not (saved.get("prompt") or "").startswith(photos.LEGACY_STUDIO)):
            raise HTTPException(422, "Choose a previous Clean Studio shot of this original.")
    authorize(req, image_model if remote else "local", remote)
    if len(req.photo_ids) != len(spec["roles"]):
        raise HTTPException(422, "Check the number and order of photos.")
    if spec["requires_context"] and (
        not req.context.strip() or writer.UNKNOWN.search(req.context)
    ):
        raise HTTPException(422, "Describe the intended setting.")
    if req.preset == "included":
        evidence(req)
    images = originals(req.photo_ids, path)
    original = photos.oriented(images[0])
    w, h = original.size
    if min(w, h) < 600 or max(w, h) ** 2 > 40000000:
        raise HTTPException(
            422,
            "Use an original at least 600 px per side and at most 6324 px on its longest side.",
        )
    options = dict(
        preset_id=req.preset,
        look=req.look,
        framing=req.framing,
        context=req.context if spec["requires_context"] else "",
        inputs=[dict(role=r) for r in spec["roles"]],
    )
    if req.rect:
        box = req.rect
        if box.x + box.width > 1.0000001 or box.y + box.height > 1.0000001:
            raise HTTPException(422, "Selection extends beyond the original.")
        area = (
            round(box.x * w),
            round(box.y * h),
            round((box.x + box.width) * w),
            round((box.y + box.height) * h),
        )
        if not background:
            if min(area[2] - area[0], area[3] - area[1]) < 600:
                raise HTTPException(422, "Select at least 600 pixels on each side.")
            original = original.crop(area)
    if not req.rect and spec["operation"] != "frame":
        raise HTTPException(422, "Select a crop or protected product area.")
    prompt = spec["instruction"]
    if background:
        options["protection"] = req.rect.model_dump()
        try:
            mask = photos.foreground_mask(original, options)
        except (ValueError, photos.cv2.error):
            raise HTTPException(
                422,
                "Cannot isolate the product. Adjust the box or use a transparent cutout.",
            ) from None
        prompt = photos.image_prompt(options)
        if remote:
            payload = photos.image_request(dict(options=options, prompt=prompt), images)
    with (attempt(response, req.preset, "google", image_model, cost) if remote else nullcontext()) as receipt:
        if remote:
            # The SDK closes its transport when the parent client is collected.
            # Keep it alive through dispatch, as in the original Studio generator.
            with closing(client_for(single_attempt=True)) as client:
                reply = client.interactions.create(model=image_model, **payload)
                _usage(receipt, reply)
            receipt["stage"] = "image extraction"
            status = getattr(reply, "status", None)
            if isinstance(status, str) and status.lower() != "completed":
                raise ValueError("Incomplete interaction")
            raw, _, _ = extract(reply)
            if not raw:
                raise ValueError
            receipt["stage"] = "compositing"
            plate = photos.oriented(raw)
            if min(plate.size) < 600:
                raise ValueError("Undersized plate")
            result = photos.composite(original, plate, options, mask)
            receipt["stage"] = "storage"
        elif req.saved_studio:
            previous = photos.oriented(path(req.saved_studio).read_bytes()).convert("RGB")
            if previous.size != original.size:
                raise HTTPException(422, "Use a shot with the original framing.")
            result = photos.contact_shadow(previous, mask)
            prompt = "Local contact shadow on " + req.saved_studio
        else:
            result = photos.frame(original, options) if spec["operation"] == "frame" else original
        result.info.clear()
        saved = save(result, prefix="preset", preserve_alpha=True, product_id=req.sku)
        return db.create_image_record(
            image_id=saved["image_id"],
            width=result.width,
            height=result.height,
            product_id=saved["product_id"],
            parent_id=req.photo_ids[0],
            operation="generate" if remote else "edit",
            transparent=result.mode == "RGBA",
            label="Clean Studio · contact shadow" if req.saved_studio else spec["name"],
            prompt=prompt,
            model=req.model,
            image_size="1K" if remote else "",
            estimated_cost_usd=cost if remote else 0,
        )
