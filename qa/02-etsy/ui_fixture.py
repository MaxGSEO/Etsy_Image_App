"""Serve an isolated Etsy rehearsal for the local browser smoke test."""

import os
from pathlib import Path
import sys
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import uvicorn

qa = Path(__file__).resolve().parent
stage = Path(os.environ["ETSY_QA_STAGE"]).resolve()
data = Path(os.environ["DATA_DIR"]).resolve()
if stage.parent != qa or not stage.name.startswith("_verify-") or not data.is_relative_to(stage):
    raise RuntimeError("Use a disposable verification copy under the Etsy QA directory.")
sys.path.insert(0, str(stage))
sys.path.insert(0, str(qa.parent.parent / "tests" / "etsy"))

import fake_etsy

origin = "https://localhost:8912"
fake_etsy.ORIGIN = origin
os.environ.update(
    APP_PASSWORD="offline-password", SESSION_SECRET="offline-session-secret", ETSY_ORIGIN=origin,
    ETSY_KEYSTRING=fake_etsy.KEY, ETSY_SHARED_SECRET=fake_etsy.SECRET, ETSY_SHOP_ID=fake_etsy.SHOP,
    ETSY_OWNER_USER_ID=fake_etsy.ACTOR, ETSY_EXPECTED_LANGUAGE="en", ETSY_EXPECTED_CURRENCY="USD",
    ETSY_DRAFT_WRITES="true", ERANK_ACCESS_TOKEN="", ERANK_VIA_CHATGPT="", ERANK_REDIRECT_URI="",
    RAILWAY_PUBLIC_DOMAIN="",
)

import app
import db
import etsy_drafts

fixture = fake_etsy.FakeEtsy()
rejected_second_photo = False


def fail_second_photo_once(phase, request, path):
    global rejected_second_photo
    if phase == "before" and path.endswith("/images") and not rejected_second_photo:
        if fixture.images and any(fixture.images.values()):
            rejected_second_photo = True
            return httpx.Response(400, json={"error": "Synthetic second photo rejection."})
    return None


fixture.hook = fail_second_photo_once
etsy_drafts.transport = fixture.transport
product = "dd207044-2d0b-467a-a903-321131bd0200"
photos = []
for index in range(2):
    image_id = f"offline-sculpture-{index+1}.png"
    image = Image.new("RGB", (560, 560), "#eee6da" if index else "#e7dccd")
    drawer = ImageDraw.Draw(image)
    drawer.rectangle([0, 410, 559, 559], fill="#d3c4ae")
    drawer.ellipse([105, 398, 455, 455], fill="#a69481")
    drawer.polygon([(112, 408), (228, 103+index*16), (412, 420), (282, 435)], fill="#9a5b3f")
    drawer.polygon([(228, 103+index*16), (282, 435), (412, 420)], fill="#77452f")
    image.save(db.OUTPUTS_DIR / image_id)
    db.create_image_record(image_id, 560, 560, "fixture", "upload")
    db.update_review(image_id, review_status="approved")
    photos.append(dict(image_id=image_id, original=True, alt=f"Synthetic sculpture view {index+1}"))

with TestClient(app.app, base_url=origin) as client:
    client.post("/api/auth/login", json={"password":"offline-password"})
    saved = client.put("/api/listings/" + product, headers={"Origin":origin}, json=dict(
        name="Geometric sculpture", facts="Geometric tabletop sculpture.", sku="OFFLINE-SCULPTURE-02", buyer_photos=photos, contents="item",
        fields=dict(title="Small geometric sculpture", description="Hand-finished tabletop sculpture.",
                    tags=["sculpture", "table decor"]),
        offer=dict(price="25.50", quantity="3", currency="USD", maker="i_did", made="2020_2026",
                   renewal="Manual", reviewed=True),
    ))
    saved.raise_for_status()


def reject_outbound(*args, **kwargs):
    raise AssertionError("Unexpected outbound HTTP in the Etsy browser rehearsal")


with (
    patch.object(httpx.HTTPTransport, "handle_request", reject_outbound),
    patch.object(httpx.AsyncHTTPTransport, "handle_async_request", reject_outbound),
):
    uvicorn.run(app.app, host="127.0.0.1", port=8912, access_log=False,
                ssl_keyfile=str(stage/"localhost.key"), ssl_certfile=str(stage/"localhost.crt"))
