"""Start the selected Studio snapshot on loopback with historical fixture inputs."""
import argparse
import csv
import hashlib
import json
import os
import socket
import sys
import tempfile
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
SOURCE = Path("D:/Etsy + Pinterest Project")
FAMILIES = ("elephant", "ganesha", "bell", "gong", "frame")
TEST_SHOP = "7011"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed(app, project):
    hashes = {}
    ids = {family: str(UUID(int=i + 1)) for i, family in enumerate(FAMILIES)}
    gallery_ids = {}
    db, listings = app.db, app.listings
    for family, draft_id in ids.items():
        elephant = family == "elephant"
        sku = "TEST-ELEPHANT" if elephant else "TEST-V5-" + family.upper()
        baseline = "1 before.json" if family == "bell" else "B saved.json"
        source = (project / "Railway elephant 2026-12-19" / "revision3.json" if elephant else
                  project / "Listing benchmark 2026-12-19 V5" / family / baseline)
        archive = (project / "Daow builder QA" / "railway" / "rehearsal.zip" if elephant else
                   project / "Railway four categories QA" / family / (sku + "-SIMULATION.zip"))
        hashes[family] = {str(source.relative_to(project)): digest(source),
                          str(archive.relative_to(project)): digest(archive)}
        raw = json.loads(source.read_text(encoding="utf-8-sig"))
        gallery_ids[family] = raw["photo_ids"]
        with ZipFile(archive) as pack:
            manifest = json.loads(pack.read("manifest.json"))
            offer = next(csv.DictReader(pack.read("offer.csv").decode("utf-8-sig").splitlines()))
            offer.pop("sku")
            offer["reviewed"] = offer["reviewed"] == "True" and family != "gong"
            order = raw["photo_ids"]
            if elephant:
                order = [order[2], order[0], order[1]]
            buyer = []
            for image_id, photo in zip(order, manifest["photos"], strict=True):
                data = pack.read("photos/" + photo["file"])
                assert hashlib.sha256(data).hexdigest() == photo["sha256"]
                (db.OUTPUTS_DIR / image_id).write_bytes(data)
                db.create_image_record(image_id, 400, 400, family, "upload", product_id=sku)
                db.update_review(image_id, review_status="approved")
                buyer.append(dict(image_id=image_id, original=True, alt=photo["alt"]))
        raw.update(sku=sku, simulation=True, offer=offer, buyer_photos=buyer)
        for revision in range(3 if elephant else 1):
            listings.save_draft(UUID(draft_id), listings.Draft(**{**raw, "revision": revision}))
        if elephant:
            with db.get_conn() as conn:
                conn.execute("UPDATE listing_versions SET body=json_set(body, '$.simulation', json('false')) "
                             "WHERE id=? AND revision=3", (draft_id,))

    stock = {}
    for i in range(1, 108):
        name = f"Catalog item {i:03}"
        sku = f"CAT-{i:03}"
        if i in (1, 2):
            name = ("ช้างทอง Stock elephant" if i == 1 else "Elephant matching draft")
            sku = "COLLISION-01"
        if i == 3:
            name, sku = "Zero stock", "CAT-ZERO"
        if i == 4:
            name, sku = "Missing SKU", ""
        key = str(UUID(int=100 + i))
        listings.save_draft(UUID(key), listings.Draft(name=name, sku=sku, facts="Synthetic catalog fixture",
            contents="unsure", offer={"quantity": "0" if i == 3 and hasattr(listings, "catalog_row") else "1"},
            fields={"title": f"Fixture item {i}", "tags": ["fixture tag"], "description": "Fixture copy"}))
        if i <= 6:
            stock[str(i)] = key
    with db.get_conn() as conn:
        conn.execute("UPDATE images SET product_id=? WHERE id=?", ("COLLISION-01", gallery_ids["elephant"][0]))
        conn.execute("UPDATE images SET product_id='' WHERE id=?", (gallery_ids["elephant"][1],))
        if hasattr(listings, "catalog_row"):
            conn.executemany("INSERT INTO etsy_attempts VALUES (?,?,?,?,?,?,?)", [
                (TEST_SHOP, stock["5"], 1, "cat-005", "900000000000000001", "verified", db._now_iso()),
                (TEST_SHOP, stock["6"], 1, "cat-006", None, "partial", db._now_iso()),
                ("7012", stock["4"], 1, "unrelated", "98765", "verified", db._now_iso()),
            ])
    return dict(families=ids, stock=stock, gallery=gallery_ids, origins=hashes)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=("before", "candidate"))
    cli.add_argument("--source", type=Path)
    args = cli.parse_args()
    if args.source is None:
        args.source = SOURCE if (SOURCE / "Railway elephant 2026-12-19").is_dir() else SOURCE / "RESEARCH"
    snapshot = ROOT / "_runtime" / args.mode
    sys.path.insert(0, str(snapshot))
    data = tempfile.mkdtemp(prefix="isolated-data-", dir=snapshot)
    os.environ.update(DATA_DIR=str(data), APP_PASSWORD="", ETSY_SHOP_ID=TEST_SHOP)
    for name in list(os.environ):
        if name.startswith(("ERANK_", "SCRAPIER_", "GOOGLE_", "GEMINI_", "RAILWAY_", "ETSY_")) and name != "ETSY_SHOP_ID":
            del os.environ[name]
    import app
    import uvicorn

    @app.app.middleware("http")
    async def deny_provider_routes(request, call_next):
        path = request.url.path
        denied_prefixes = ("/api/listings/research", "/api/listings/generate", "/api/listings/connect",
                           "/api/listings/connections", "/api/generate", "/api/enhance", "/api/analyze",
                           "/api/edit-", "/api/refine-", "/api/extract-")
        if path.startswith(denied_prefixes) or (path.startswith("/api/etsy/") and path != "/api/etsy/status"):
            raise AssertionError(f"Provider route disabled during offline replay: {path}")
        return await call_next(request)

    def loopback_only(connect):
        def restricted(sock, address):
            if address[0] not in ("127.0.0.1", "::1"):
                raise AssertionError("Outbound sockets are disabled")
            return connect(sock, address)
        return restricted

    socket.socket.connect = loopback_only(socket.socket.connect)
    socket.socket.connect_ex = loopback_only(socket.socket.connect_ex)
    fixture = seed(app, args.source)
    (snapshot / "fixture-map.json").write_text(json.dumps(fixture, indent=2), encoding="utf-8")
    uvicorn.run(app.app, host="127.0.0.1", port=8911, access_log=False)


if __name__ == "__main__":
    main()
