"""Exercise the single-shop build in a disposable process, without provider traffic."""

import os
import sys
import io
import json
import zipfile
import tempfile
import uuid
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient


def smoke():
    import app
    import db
    import listings

    client = TestClient(app.app)
    api = "/api/shared"
    assert client.get(api + "/api/me").status_code == 401
    assert client.get("/board", follow_redirects=False).status_code == 302
    assert (
        client.post(
            "/api/auth/login", json={"password": os.environ["APP_PASSWORD"]}
        ).status_code
        < 400
    )
    assert "static/studio" in client.get("/").text
    assert "static/studio" in client.get("/products/test/listing").text
    assert "listing.css" in client.get("/classic").text
    assert (
        client.get(
            api + "/api/me", headers={"Origin": "https://wrong.example"}
        ).status_code
        == 403
    )
    assert len(client.get(api + "/presets").json()["presets"]) == 6

    def req(path, body=None, method="POST", key=None, code=200):
        res = client.request(
            method,
            api + path,
            json=body,
            headers={"Idempotency-Key": key or str(uuid.uuid4())},
        )
        assert res.status_code == code, (path, res.status_code, res.text[:160])
        return res.json()

    key = str(uuid.uuid4())
    form = dict(name="Wood box", sku="BOX")
    d = req("/listings", form, key=key)
    assert d == req("/listings", form, key=key)
    path = "/listings/" + key
    im = io.BytesIO()
    Image.new("RGB", (950, 950), "brown").save(im, "PNG")
    img = client.post(
        api + path + "/images", files={"file": ("box.png", im.getvalue(), "image/png")}
    ).json()["id"]
    d["sources"] = [dict(image_id=img, role="product")]
    d["buyer_photos"] = [dict(image_id=img, alt="A brown box")]
    d["facts"].update(
        includes="Box",
        color="Brown",
        material="Wood",
        confirmed=True,
        notes="Do not share.",
    )
    d["expected_revision"] = 1
    ui = req(path, d, "PUT")
    req(path, d, "PUT", code=409)
    assert ui["next_step"] == "gallery"
    req(path + "/exports", dict(expected_revision=2), code=422)
    options = dict(
        preset_id="detail",
        look="Neutral",
        inputs=d["sources"],
        framing="original",
        crop=dict(x=0.1, y=0.1, width=0.8, height=0.8),
    )
    body = dict(expected_revision=2, kind="photo", options=options)
    q = req(path + "/quote", body)
    body["quote_id"] = q["quote_id"]
    assert req(path + "/jobs", body)["result"]["width"] == 760
    req(path + "/jobs", body, code=422)
    reviewed = req(
        path + "/gallery/approve",
        dict(expected_revision=2, asset_ids=[img], unedited=True),
    )
    assert (
        reviewed["next_step"] == "listing"
        and db.get_image_record(img)["review_status"] == "pending"
    )
    reviewed.update(
        expected_revision=3,
        fields=dict(title="Wood box", description="A brown box", tags=["wood box"]),
    )
    reviewed["offer"].update(
        price="10",
        quantity="1",
        category="Box",
        shipping="Test",
        processing="One day",
        returns="Test",
        maker="Test",
        made="2025",
        renewal="Manual",
    )
    ready = req(path, reviewed, "PUT")
    assert ready["next_step"] == "review"
    accepted = req(path + "/review", dict(expected_revision=4, accepted=True))
    assert accepted["next_step"] == "export"
    url = req(path + "/exports", dict(expected_revision=5))["download_path"]
    with zipfile.ZipFile(io.BytesIO(client.get(api + url).content)) as z:
        assert not z.testzip() and len(z.namelist()) == 4
        assert json.loads(z.read("manifest.json"))["issues"] == []
        assert b"Do not share" not in z.read("listing.txt")
    duplicate = req(path + "/duplicate", dict(name="Copy", sku="BOX2"))
    assert duplicate["fields"] == ready["fields"] and not duplicate["offer"]["price"]
    assert (
        not duplicate["facts"]["confirmed"]
        and not duplicate["buyer_photos"][0]["original"]
    )
    assert listings.get_draft(key)["revision"] == 5
    print(
        "OK: login, both UIs, origin, create, revision conflict, upload, local crop, single use, approval, review, ZIP, duplicate"
    )


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            DATA_DIR=d,
            APP_PASSWORD=str(uuid.uuid4()),
            ETSY_DRAFT_WRITES="false",
            OPENROUTER_API_KEY="",
            GEMINI_API_KEY="",
        )
        smoke()
