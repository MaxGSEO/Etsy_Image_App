"""Validate local print masters and prepare a manual Studio simulation."""

import hashlib
import io
import json
import warnings
import zipfile
from contextlib import closing
from decimal import Decimal
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

import db
import listings
from .concepts import describe, read_version, require_latest
from .library import Text, canonical, transaction

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_PIXELS = 40_000_000
Hex = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Text
    reference: Text
    revision: Text
    target_blank: Text
    placement: Text
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    safe_area: tuple[int, int, int, int]
    file_type: Literal["PNG", "JPEG"]
    background: Literal["transparent", "opaque"]
    background_color: Hex | None = None
    variant_colors: list[Text] = Field(min_length=1, max_length=20)
    confirmed_from_provider_template: Literal[True]

    @model_validator(mode="after")
    def check_bounds(self):
        x0, y0, x1, y1 = self.safe_area
        if self.width * self.height > MAX_PIXELS or not (
            0 <= x0 < x1 <= self.width and 0 <= y0 < y1 <= self.height
        ):
            raise ValueError("Template pixel dimensions or safe-area bounds are invalid.")
        if self.background == "transparent" and self.file_type != "PNG":
            raise ValueError("Transparent print masters require PNG.")
        if self.background == "opaque" and not self.background_color and (
            self.safe_area != (0, 0, self.width, self.height)
        ):
            raise ValueError("Enter the flat background color to check a smaller opaque safe area.")
        return self


class Mockup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: Text
    alt: Text
    seller_owned_and_approved: Literal[True]


class Production(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artwork_version: int = Field(ge=1)
    sku_plan: Text
    unit_cost: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
    partner: Text
    print_method: Text
    size_options: list[Text] = Field(min_length=1, max_length=30)
    color_options: list[Text] = Field(min_length=1, max_length=20)
    shipping_profile: Text
    unresolved: list[Text] = Field(max_length=12)
    mockups: list[Mockup] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def check_mockups(self):
        if len({item.image_id for item in self.mockups}) != len(self.mockups):
            raise ValueError("Select each mockup only once.")
        return self


def validate(template, artwork):
    issues = []
    details = {}
    if not artwork or len(artwork) > MAX_FILE_BYTES:
        raise HTTPException(413, "Use a non-empty print master of at most 16 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(artwork)) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise HTTPException(413, "Print masters are limited to 40 million pixels.")
                if image.format not in ("PNG", "JPEG"):
                    raise HTTPException(422, "Upload a PNG or JPEG print master.")
                image.load()
                details.update(format=image.format, dimensions=list(image.size), content_bounds=None)
                if image.format != template.file_type:
                    issues.append("File type differs from the template.")
                if image.size != (template.width, template.height):
                    issues.append("Pixel dimensions differ from the template.")
                if getattr(image, "n_frames", 1) != 1 or image.getexif().get(274, 1) != 1:
                    issues.append("Use a single frame with standard pixel orientation.")
                if template.background == "transparent":
                    alpha = image.convert("RGBA").getchannel("A")
                    bounds = alpha.getbbox()
                    if alpha.getextrema()[0] == 255:
                        issues.append("Template requires transparent pixels.")
                else:
                    if image.convert("RGBA").getchannel("A").getextrema()[0] < 255:
                        issues.append("Template requires a fully opaque background.")
                    if template.background_color:
                        rgb = image.convert("RGB")
                        background = Image.new("RGB", image.size, template.background_color)
                        bounds = ImageChops.difference(rgb, background).getbbox()
                    else:
                        bounds = (0, 0, image.width, image.height)
                details["content_bounds"] = bounds
                x0, y0, x1, y1 = template.safe_area
                if not bounds:
                    issues.append("No printable artwork was found.")
                elif not (x0 <= bounds[0] and y0 <= bounds[1] and bounds[2] <= x1 and bounds[3] <= y1):
                    issues.append("Artwork extends beyond the safe area.")
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(422, "The print master could not be decoded safely.") from exc
    return dict(details, issues=issues, status="failed" if issues else "passed",
                sha256=hashlib.sha256(artwork).hexdigest())


def research_digests(conn):
    ocr_images = {row[0] for row in conn.execute("""
        SELECT DISTINCT json_extract(item.value, '$.research_sha256')
        FROM pod_searches, json_each(pod_searches.body, '$.products') AS item
        WHERE json_extract(item.value, '$.research_sha256') IS NOT NULL
    """)}
    return ocr_images | {
        digest.casefold()
        for row in conn.execute("SELECT body FROM pod_scans")
        for media in json.loads(row["body"])["snapshot"]["media"]
        for digest in (media.get("sha256"), media.get("digest"))
        if isinstance(digest, str)
    }


def record_artwork(concept_id, version, template, artwork):
    report = validate(template, artwork)
    with transaction() as conn:
        body = read_version(conn, concept_id, version)
        require_latest(conn, concept_id, version)
        if report["sha256"] in research_digests(conn):
            raise HTTPException(422, "Research media cannot be stored as a print master.")
        if (template.target_blank, template.placement) != (body["target_blank"], body["placement"]):
            raise HTTPException(422, "The provider template must match the concept blank and placement.")
        key = (str(concept_id), version)
        latest = conn.execute("SELECT MAX(artwork_version) FROM pod_artwork WHERE concept_id=? AND version=?",
                              key).fetchone()[0]
        number = (latest or 0) + 1
        result = dict(artwork_version=number, template=template.model_dump(mode="json"), validation=report)
        conn.execute("INSERT INTO pod_artwork VALUES (?,?,?,?,?)", (*key, number, canonical(result), artwork))
    return result


def approved_mockups(conn, production, blocked_digests):
    photos = []
    for item in production.mockups:
        meta = conn.execute("SELECT operation, review_status FROM images WHERE id=?", (item.image_id,)).fetchone()
        if not meta or meta["operation"] != "upload" or meta["review_status"] != "approved":
            raise HTTPException(422, "Select a seller-owned mockup uploaded and approved in Studio.")
        path = listings.buyer_file(item.image_id)
        with path.open("rb") as file:
            content = file.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(413, "Each mockup must be at most 16 MiB.")
        digest = hashlib.sha256(content).hexdigest()
        if digest in blocked_digests:
            raise HTTPException(422, "Research media cannot enter the buyer gallery.")
        photos.append((item, digest, path.suffix.lower(), content))
    return photos


def prepare(conn, concept_id, version, production):
    brief = describe(conn, read_version(conn, concept_id, version))
    brief["suggested_claims"] = []
    description = f"{brief['art_direction']} {brief['composition']}"
    if brief["wording"]:
        description += f" Print wording: {brief['wording']}"
    brief["proposed_copy"] = {
        "title": f"{brief['name']} {brief['target_blank']}"[:140],
        "description": description,
        "tags": [],
    }
    brief["artwork_version"] = None
    brief["template"] = None
    brief["validation"] = {"status": "missing_template"}
    brief["mockup_ids"] = []
    latest_upload = conn.execute("""SELECT body FROM pod_artwork WHERE concept_id=? AND version=?
                                 ORDER BY artwork_version DESC LIMIT 1""", (str(concept_id), version)).fetchone()
    if latest_upload:
        brief.update(json.loads(latest_upload["body"]))
    if production is None:
        return brief, None, []
    require_latest(conn, concept_id, version)
    if not brief["production_reviewed"]:
        raise HTTPException(409, "Seller approval of this concept version is required.")
    if brief["artwork_version"] != production.artwork_version or brief["validation"]["status"] != "passed":
        raise HTTPException(409, "Validate the current print master against a provider template first.")
    if production.partner.casefold() != brief["template"]["provider"].casefold():
        raise HTTPException(422, "The production partner must match the template provider.")
    if not set(production.color_options) <= set(brief["template"]["variant_colors"]):
        raise HTTPException(422, "Use colors checked against this provider template.")
    artwork = conn.execute("SELECT print_bytes FROM pod_artwork WHERE concept_id=? AND version=? AND artwork_version=?",
                           (str(concept_id), version, production.artwork_version)).fetchone()[0]
    blocked_digests = research_digests(conn)
    if brief["validation"]["sha256"] in blocked_digests:
        raise HTTPException(422, "Research media cannot be exported as a print master.")
    photos = approved_mockups(conn, production, blocked_digests)
    brief["mockup_ids"] = [item.image_id for item, _, _, _ in photos]
    brief["production"] = production.model_dump(mode="json")
    brief["production"]["mockups"] = [
        dict(item.model_dump(), sha256=digest) for item, digest, _, _ in photos
    ]
    brief["production_status"] = "review_required" if production.unresolved else "seller_reviewed"
    return brief, artwork, photos


def manual_zip(concept_id, version, production=None):
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN")
        brief, artwork, photos = prepare(conn, concept_id, version, production)
    # Keep references to flagged research wording without recirculating its transcript.
    for match in brief["wording_flags"]:
        match.pop("matched_text", None)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("design-brief.json", json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
        archive.writestr("print-validation.json", json.dumps(brief["validation"], indent=2) + "\n")
        mode = "Concept review only." if artwork is None else "Compare the saved master to the provider template."
        archive.writestr("README.txt", mode + "\nManual POD review. No order, listing submission or publication.\n")
        if artwork is not None:
            ext = "png" if brief["template"]["file_type"] == "PNG" else "jpg"
            archive.writestr(f"print/print-master-v{production.artwork_version}.{ext}", artwork)
            for position, (_, _, suffix, content) in enumerate(photos, 1):
                archive.writestr(f"mockups/{position:02d}{suffix}", content)
    return output.getvalue()


def handoff(concept_id, version, production):
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN")
        brief, _, photos = prepare(conn, concept_id, version, production)
    # Derive a stable newly created Studio ID from the full reviewed transfer.
    key = {field: brief[field] for field in ("concept_id", "version", "production", "artwork_version")}
    draft_id = uuid5(NAMESPACE_URL, "etsy-image-studio/pod/" + canonical(key))
    sku = db.sanitize_product_id(production.sku_plan)
    if not sku:
        raise HTTPException(422, "Enter a SKU plan with at least one letter or number.")
    title = brief["proposed_copy"]["title"]
    draft = listings.Draft(
        name=f"POD simulation / {title}"[:140], simulation=True, sku=sku,
        contents="unsure", fields=listings.Copy(**brief["proposed_copy"]),
        fact_sheet=[listings.SheetEntry(field="Product", value=brief["target_blank"]),
                    listings.SheetEntry(field="Production", value=production.partner),
                    listings.SheetEntry(field="Shipping", value=production.shipping_profile)],
        questions=production.unresolved, offer=listings.Offer(currency=production.currency),
        buyer_photos=[listings.BuyerPhoto(image_id=item.image_id, alt=item.alt, digest=digest)
                      for item, digest, _, _ in photos],
    )
    with transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO pod_handoffs VALUES (?,?,?,?)",
                     (str(draft_id), str(concept_id), version, canonical(key["production"])))
    try:
        saved = listings.save_draft(draft_id, draft)
    except HTTPException as exc:
        if exc.status_code != 409 or not isinstance(exc.detail, dict) or exc.detail.get("code") != "revision_conflict":
            raise
        existing = listings.get_draft(draft_id, revision=1)
        if not existing.get("simulation") or existing["sku"] != sku or existing["fields"] != draft.fields.model_dump():
            raise
        saved = {"id": str(draft_id), "revision": existing["revision"]}
    return dict(saved, simulation=True, artwork_version=production.artwork_version)


def handoffs(conn, concept_id, version):
    return [{"id": row["id"], "production": json.loads(row["body"])} for row in conn.execute("""
        SELECT h.id, h.body FROM pod_handoffs h
        WHERE h.concept_id=? AND h.version=? AND EXISTS (
            SELECT 1 FROM listing_versions v WHERE v.id=h.id AND v.revision=1
        ) ORDER BY h.id
    """, (str(concept_id), version))]
