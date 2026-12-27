"""R1 workspace adapter for the single-shop Studio database."""

from datetime import datetime, timezone, timedelta
from collections import Counter
from uuid import UUID, uuid4
import json
import re
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
import db
import listings
import studio_generation as gen
import chatgpt_plan


class Strict(BaseModel, extra="forbid"):
    pass


# R1 backend/listings.py
Currency = Literal["USD", "EUR", "GBP", "CAD", "AUD", "THB"]


class Settings(Strict):
    name: str = Field(min_length=1, max_length=60)
    currency: Currency
    look: Literal["Neutral", "Warm"]
    settings_version: int


class Create(Strict):
    name: str = Field(min_length=1, max_length=160)
    sku: str = Field(default="", max_length=64)


DETAILS = ("visual", "use", "finish", "production", "condition", "care", "components")


class Facts(Strict):
    material: str
    color: str
    size: str = ""
    includes: str
    excludes: str = ""
    notes: str = ""
    visual: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_visual: str = Field(default="", max_length=240)
    use: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_use: str = Field(default="", max_length=240)
    finish: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_finish: str = Field(default="", max_length=240)
    production: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_production: str = Field(default="", max_length=240)
    condition: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_condition: str = Field(default="", max_length=240)
    care: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_care: str = Field(default="", max_length=240)
    components: str = Field(default="", max_length=240, pattern=r"^[^\r\n]*$")
    approved_components: str = Field(default="", max_length=240)

    confirmed: bool


steps = ["photos", "facts", "gallery", "listing", "review", "export"]

# Require a measurement next to a number. The x in "10 x 20" is a separator.
SIZE_UNIT = re.compile(
    r"""\d\s*(?:["'″′]|(?:mm|cm|dm|m|km|in|ft|yd|fl\.?\s*oz|oz|lb[s]?|mg|g|kg|ml|cl|l|gal|qt|pt|px|ct|carats?|
    (?:milli|centi|kilo)?met(?:er|re)s?|inch(?:es)?|foot|feet|yards?|ounces?|pounds?|
    (?:milli|kilo)?grams?|(?:milli|centi)?lit(?:er|re)s?|gallons?|quarts?|pints?|cups?|pixels?)
    (?![a-z]))""",
    re.IGNORECASE | re.VERBOSE,
)


def assess(d, reviewed=False):
    issues = []

    def add(step, field, message):
        issues.append(dict(step=step, field=field, message=message))

    f = d["facts"]
    if not any(s["role"] != "setting" for s in d["sources"]):
        add("photos", "sources", "Add an original product photo.")
    for k in ("material", "color", "includes"):
        if not f[k]:
            add("facts", k, "Complete " + k + ".")
    if re.search(r"\d", f["size"]) and not SIZE_UNIT.search(f["size"]):
        add("facts", "size", "Include a unit.")
    if not f["confirmed"]:
        add("facts", "confirmed", "Confirm the facts.")
    for i, x in enumerate(d["buyer_photos"]):
        if not x["alt"]:
            add("gallery", f"buyer_photos.{i}.alt", "Add alt text.")
    if d["buyer_photos"] and not d["buyer_photos"][0]["original"]:
        add("gallery", "cover", "Confirm an unedited upload as cover.")
    for issue in listings.draft_blockers(
        {**d, "facts": f["includes"], "offer": dict(d["offer"], reviewed=True)}
    ):
        add(
            "gallery" if issue["group"] == "images" else "listing",
            issue["field"],
            issue["message"],
        )
    if not d["fields"]["tags"]:
        add("listing", "fields.tags", "Add at least one tag.")
    if d.get("copy_reconfirm"):
        add(
            "listing",
            "copy_reconfirm",
            "Check the listing text against the updated facts and photos.",
        )
    if not reviewed:
        add("review", "accepted", "Review the listing and photo rights.")
    stage = min((steps.index(x["step"]) for x in issues), default=5)
    return dict(
        issues=issues,
        next_step=steps[stage],
        lane="in_progress"
        if stage < 4
        else "needs_review"
        if stage == 4
        else "ready_to_export",
    )


def check(ok, msg="Reload the latest version.", status=422):
    if not ok:
        raise HTTPException(status, msg)


def now():
    return datetime.now(timezone.utc)


def settings():
    with db.get_conn() as c:
        row = c.execute("SELECT data FROM shared_records WHERE id='shop'").fetchone()
    return (
        json.loads(row[0])
        if row
        else dict(
            name="Cosmovisions", currency="USD", look="Neutral", settings_version=2
        )
    )


def fact_values(f):
    return {
        k: v.strip()
        for k, v in f.items()
        if k in ("includes", "excludes", "material", "color", "size", *DETAILS)
        and v.strip()
        and (k not in DETAILS or f.get("approved_" + k) == v)
    }


def read(lid, revision=None, expected=None):
    d = listings.get_draft(lid, revision)
    if expected is not None:
        check(d["revision"] == expected, status=409)
    meta = d.get("studio") or {}
    facts = Facts(material="", color="", includes="", confirmed=False).model_dump()
    facts.update(meta.get("facts", {}))
    if not meta:
        for line in d.get("facts", "").splitlines():
            key, sep, value = line.partition(":")
            key = key.strip().lower()
            if (
                sep
                and key
                in ("material", "color", "size", "includes", "excludes", *DETAILS)
                and len(value.strip()) <= 240
            ):
                facts[key] = value.strip()
    sources = [
        dict(image_id=x, role=meta.get("roles", {}).get(x, "product"), digest=x)
        for x in d["photo_ids"]
    ]
    slots = d["buyer_photos"]
    for x in slots:
        if (
            meta.get("approved", {}).get(x["image_id"]) == x["digest"]
            and x["review_status"] != "rejected"
        ):
            x["review_status"] = "approved"
        else:
            x.update(original=False, review_status="pending")
    offer = listings.Offer(**d.get("offer", {})).model_dump(
        exclude={"etsy", "reviewed"}
    )
    ui = dict(
        id=str(lid),
        listing_id=str(lid),
        revision=d["revision"],
        name=d["name"],
        sku=d.get("sku", ""),
        facts=facts,
        sources=sources,
        fields=d["fields"],
        offer=offer,
        buyer_photos=slots,
        simulation=bool(
            d.get("simulation") or d["name"].upper().startswith("SIMULATION")
        ),
        archived_at=d["saved_at"] if d.get("archived") else None,
        legacy=meta.get("legacy", d.get("facts", "")),
        copy_reconfirm=meta.get("copy_reconfirm", False),
    )
    # Assess with real review status even on practice drafts.
    ui.update(
        assess(dict(ui, simulation=False), d.get("offer", {}).get("reviewed", False))
    )
    return ui


def save(lid, d):
    try:
        draft = listings.Draft(**d)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"]) from None
    result = listings.save_draft(lid, draft)
    return read(lid, result["revision"])


def recheck_description(job):
    """Revisit a blocked, unapplied opening with its original citations only.

    Never replace stored text, broaden the source list or clear another field.
    Both review and acceptance read through history().
    """
    result = job.get("result") or {}
    warnings = result.get("warnings", {}).get("description")
    if not warnings or job.get("decision") or job.get("state") != "succeeded":
        return
    opening = next((x for x in result.get("parts", []) if x["id"] == "opening"), None)
    if not opening or opening.get("warnings") != warnings:
        return
    if not all(
        w == "Confirm the contents and accessories."
        or w.startswith("Check terms absent from the cited facts: ")
        for w in warnings
    ):
        return
    facts = job["evidence"]
    full = result["changes"]["description"]
    if not full.startswith(opening["text"]):
        return
    # Run the complete field rules, including repetition, rather than just
    # suppressing an individual warning based on its label.
    for value, sources in [
        (opening["text"], opening["sources"]),
        (full, result["sources"]["description"]),
    ]:
        try:
            checked = gen.writer.proposal(
                dict(
                    evidence=facts,
                    revision=job["revision"],
                    options=dict(target="description"),
                ),
                dict(description=dict(value=value, sources=sources), questions=[]),
                complete_tags=False,
            )
        except (ValueError, KeyError, TypeError):
            return
        if checked["warnings"]:
            return
    opening["warnings"] = []
    del result["warnings"]["description"]


def history(lid, kind):
    with db.get_conn() as c:
        rows = [
            json.loads(r[0])
            for r in c.execute(
                "SELECT data FROM shared_records WHERE listing=? AND kind=? ORDER BY rowid DESC",
                (str(lid), kind),
            )
        ]
    if kind == "job":
        for job in rows:
            recheck_description(job)
    return rows


def record(key, kind, lid, data):
    with db.get_conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO shared_records VALUES(?,?,?,?)",
            (str(key), kind, str(lid), json.dumps(data)),
        )


def install(app, generate, models, upload, static, file):
    router = APIRouter(prefix="/api/shared")
    with db.get_conn() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS shared_records(id TEXT PRIMARY KEY,kind TEXT,listing TEXT,data TEXT)"
        )

    @router.get("/api/me")
    def me():
        return {"workspace": dict(settings(), id="shop")}

    @router.patch("/settings")
    def change(item: Settings):
        check(settings()["settings_version"] == item.settings_version, status=409)
        value = dict(item.model_dump(), settings_version=item.settings_version + 1)
        record("shop", "settings", "", value)
        return dict(value, id="shop")

    @router.get("/listings")
    def board(
        lane: str,
        q: str = "",
        archived: bool = False,
        cursor: int = 0,
        practice: bool = True,
    ):
        with db.get_conn() as c:
            ids = c.execute(
                "SELECT id,MAX(revision) AS v FROM listing_versions GROUP BY id ORDER BY saved_at DESC"
            ).fetchall()
        rows = []
        for lid, v in ids:
            d = read(lid, v)
            if (
                (not practice and d["simulation"])
                or bool(d["archived_at"]) != archived
                or q.casefold() not in (d["name"] + " " + d["sku"]).casefold()
            ):
                continue
            rows.append(
                dict(
                    id=lid,
                    name=d["name"],
                    next_step=d["next_step"],
                    lane=d["lane"],
                    simulation=d["simulation"],
                    cover=next(
                        (x["image_id"] for x in d["buyer_photos"] + d["sources"]), None
                    ),
                )
            )
        matches = sorted(
            [x for x in rows if x["lane"] == lane], key=lambda x: x["simulation"]
        )
        return dict(
            counts=Counter(x["lane"] for x in rows),
            rows=matches[cursor : cursor + 18],
            next_cursor=cursor + 18 if len(matches) > cursor + 18 else None,
        )

    @router.post("/listings")
    def create(item: Create, request: Request):
        lid = UUID(request.headers["Idempotency-Key"])
        try:
            return read(lid)
        except HTTPException as e:
            if e.status_code != 404:
                raise
        return save(
            lid,
            dict(
                **item.model_dump(),
                offer=dict(currency=settings()["currency"]),
                fields=dict(title="", description="", tags=[]),
            ),
        )

    @router.get("/listings/{lid}")
    def get(lid: UUID, revision: int | None = None):
        return read(lid, revision)

    @router.post("/listings/{lid}/duplicate")
    def duplicate(lid: UUID, item: Create, request: Request):
        source = listings.get_draft(lid)
        check(item.sku.strip() and item.sku != source["sku"], "Choose a new SKU.")
        # Carry over existing work, never prior prices, credentials, approvals or publication state.
        data = dict(
            **item.model_dump(),
            fields=source["fields"],
            facts=source["facts"],
            photo_ids=source["photo_ids"],
            buyer_photos=[dict(x, original=False) for x in source["buyer_photos"]],
        )
        if source.get("studio"):
            m = source["studio"]
            data["studio"] = dict(
                roles=m["roles"],
                facts=dict(m["facts"], confirmed=False),
                legacy=m["legacy"],
                copy_reconfirm=True,
            )
        return save(UUID(request.headers["Idempotency-Key"]), data)

    @router.put("/listings/{lid}")
    def update(lid: UUID, b: dict):
        ui = read(lid, expected=b["expected_revision"])
        d = listings.get_draft(lid, ui["revision"])
        check(not d.get("archived"), "Restore first.")
        meta = d.get("studio") or dict(legacy=d["facts"])
        check(
            not d.get("missing"),
            "A source is missing. Recover it in the photo library before saving.",
        )
        job = None
        if b.get("proposal_id"):
            job = next(
                (j for j in history(lid, "job") if j["id"] == b["proposal_id"]), None
            )
            check(
                job and job["revision"] == ui["revision"] and not job.get("decision"),
                "Proposal expired.",
            )
            result = job["result"]
            for k in b["fields"]:
                check(not result["warnings"].get(k), "Review warnings first.")
                ui["fields"][k] = result["changes"][k]
            if b.get("sections"):
                ui["fields"]["description"] = gen.writer.selected_description(
                    result, b["sections"], job["evidence"], d["fields"]["description"]
                )
            b = {**ui, "confirm_copy": False}
        try:
            facts = Facts(**b["facts"]).model_dump()
        except ValidationError as e:
            raise HTTPException(422, e.errors()[0]["msg"]) from None
        roles = {x["image_id"]: x["role"] for x in b["sources"]}
        check(
            all(
                x in ("product", "setting", "overhead", "complete_set")
                for x in roles.values()
            ),
            "Check roles.",
        )
        changed = roles != {x["image_id"]: x["role"] for x in ui["sources"]} or any(
            facts[k] != ui["facts"][k] for k in facts if k != "confirmed"
        )
        check(
            not set(roles).difference(
                ui_source["image_id"] for ui_source in ui["sources"]
            )
            or all(
                (db.get_image_record(key) or {}).get("operation") == "upload"
                for key in roles
            ),
            "Use original uploads.",
        )
        check(
            not any(roles.get(x["image_id"]) == "setting" for x in b["buyer_photos"]),
            "Remove the setting reference from the gallery.",
        )
        if changed:
            meta["approved"] = {}
            meta["copy_reconfirm"] = bool(any(d["fields"].values()))
        if b.get("confirm_copy"):
            meta["copy_reconfirm"] = False
        meta.update(roles=roles, facts=facts)
        prev = {x["image_id"]: x for x in ui["buyer_photos"]}
        slots = []
        for x in b["buyer_photos"]:
            old = prev.get(x["image_id"], {})
            slots.append(
                dict(
                    image_id=x["image_id"],
                    alt=x["alt"],
                    digest=old.get("digest", ""),
                    original=bool(old.get("original") and not changed),
                )
            )
        if b["fields"] != d["fields"] or changed:
            d.update(accepted_review=None, description_sections=[])
        d.update(
            name=b["name"],
            sku=b["sku"],
            studio=meta,
            fields=b["fields"],
            photo_ids=list(roles),
            buyer_photos=slots,
            offer={**d.get("offer", {}), **b["offer"], "reviewed": False},
        )
        if changed:
            d["facts"] = ""
        if facts["confirmed"]:
            d["facts"] = "\n".join(
                k.title() + ": " + v for k, v in fact_values(facts).items()
            )
        saved = save(lid, d)
        if job:
            record(job["id"], "job", lid, dict(job, decision="accepted"))
        return saved

    @router.post("/listings/{lid}/gallery/approve")
    def approve(lid: UUID, b: dict):
        ui = read(lid, expected=b["expected_revision"])
        d = listings.get_draft(lid, ui["revision"])
        approvals = d["studio"].setdefault("approved", {})
        for x in d["buyer_photos"]:
            key = x["image_id"]
            if key in b.get("asset_ids", []):
                listings.photo_bytes(x)
                approvals[key] = x["digest"]
                x["original"] = x["operation"] == "upload" and bool(b.get("unedited"))
                check(
                    x["review_status"] != "rejected",
                    "This photo was rejected in the library. Choose another.",
                )
            if key in b.get("revoke_ids", []):
                approvals.pop(key, None)
                x["original"] = False
        d["offer"]["reviewed"] = False
        return save(lid, d)

    @router.post("/listings/{lid}/review")
    def review(lid: UUID, b: dict):
        ui = read(lid, expected=b["expected_revision"])
        check(
            ui["next_step"] == "review" and b.get("accepted") is True,
            "Complete all steps first.",
        )
        d = listings.get_draft(lid, ui["revision"])
        d["offer"]["reviewed"] = True
        return save(lid, d)

    @router.post("/listings/{lid}/exports")
    def export(lid: UUID, b: dict):
        ui = read(lid, expected=b["expected_revision"])
        check(ui["next_step"] == "export", "Review first.")
        return dict(download_path=f"/pack/{lid}?revision={ui['revision']}")

    @router.get("/pack/{lid}")
    def download(lid: UUID, revision: int):
        ui = read(lid, revision)
        check(ui["next_step"] == "export", "Review first.")
        d = listings.get_draft(lid, revision)
        d["buyer_photos"] = ui["buyer_photos"]
        problems = listings.draft_blockers(d)
        check(not problems, problems[0]["message"] if problems else "")
        res = listings.render_pack(lid, revision, d, [])
        key = str(uuid4())
        record(
            key,
            "export",
            "",
            dict(
                id=key,
                listing_id=str(lid),
                name=ui["name"],
                revision=revision,
                requested_at=now().isoformat(),
                status="Practice" if ui["simulation"] else "ZIP requested",
            ),
        )
        return res

    @router.get("/exports")
    def exports():
        return dict(rows=history("", "export"), next_cursor=None)

    @router.get("/images")
    def images(listing_id: str = "", gallery: bool = False):
        with db.get_conn() as c:
            rows = c.execute(
                """SELECT i.id,i.operation, i.label, (SELECT id FROM listing_photos WHERE image_id=i.id ORDER BY rowid DESC LIMIT 1) AS lid FROM images i ORDER BY i.rowid DESC"""
            ).fetchall()
        return dict(
            rows=[
                dict(id=x[0], name=x[2] or x[0], listing_id=x[3])
                for x in rows
                if gallery or not listing_id or x[1] == "upload"
            ],
            next_cursor=None,
        )

    @router.post("/listings/{lid}/images")
    async def add(lid: UUID, file: UploadFile):
        return await upload(file, True, read(lid)["sku"])

    @router.get("/images/{image}/preview")
    def preview(image: str, mask_quote: UUID | None = None):
        if mask_quote:
            with db.get_conn() as c:
                row = c.execute(
                    "SELECT data FROM shared_records WHERE id=? AND kind='quote'",
                    (str(mask_quote),),
                ).fetchone()
            check(row, "Check the price again.")
            opt = json.loads(row[0])["options"]
            check(image == opt["inputs"][0]["image_id"], "Choose the original.")
            try:
                mask = gen.photos.foreground_mask(
                    gen.photos.oriented(file(image).read_bytes()), opt
                )
                return Response(gen.photos.encode(mask), media_type="image/png")
            except ValueError:
                raise HTTPException(422, "Adjust the box.") from None
        path = file(image)
        check(path.is_file(), "Photo unavailable.", 404)
        return FileResponse(path)

    @router.get("/listings/{lid}/observations/{image}")
    def observe(lid: UUID, image: str):
        check(image in listings.get_draft(lid)["photo_ids"], "Choose an original.")
        try:
            return dict(
                gen.photos.visual_observations(file(image).read_bytes()), image_id=image
            )
        except ValueError:
            raise HTTPException(422, "Choose a clearer original.") from None

    @router.get("/presets")
    def catalog(request: Request):
        cfg = models(request)
        routes = []
        if cfg["direct_available"]:
            routes.append(
                dict(
                    provider="gemini",
                    model="gemini-4-hydrogen",
                    label="Gemini · Google",
                )
            )
        if cfg["router_available"]:
            routes.append(
                dict(
                    provider="openrouter",
                    model="google/gemini-helium",
                    label="Gemini Helium",
                )
            )
        for spec in cfg["presets"]:
            remote = spec["operation"] == "background"
            spec.update(
                enabled=not remote or cfg["direct_available"],
                mode="gemini" if remote else "local",
                reason="Image generation is not connected. Local shots still work.",
            )
        with db.get_conn() as c:
            reusable = [
                dict(image_id=row[0], source_id=row[1])
                for row in c.execute(
                    """SELECT i.id, i.parent_id FROM images i JOIN images p ON p.id=i.parent_id
                   WHERE i.operation='generate' AND i.prompt LIKE ? AND i.review_status!='rejected'
                   AND i.width=p.width AND i.height=p.height ORDER BY i.rowid DESC""",
                    (gen.photos.LEGACY_STUDIO + "%",),
                )
            ]
        return dict(
            saved_studio=reusable,
            presets=cfg["presets"],
            looks=["Neutral", "Warm"],
            look=settings()["look"],
            plan=dict(available=False),
            preference_scope="shop",
            routes=routes,
        )

    @router.get("/listings/{lid}/jobs")
    def jobs(lid: UUID):
        return dict(rows=history(lid, "job"))

    @router.post("/listings/{lid}/quote")
    def quote(lid: UUID, b: dict, request: Request):
        ui = read(lid, expected=b["expected_revision"])
        opt = b["options"]
        cfg = models(request)
        info = catalog(request)
        if b["kind"] == "photo":
            spec = next(
                (s for s in info["presets"] if s["id"] == opt["preset_id"]), None
            )
            saved = opt.get("saved_studio")
            if saved:
                check(
                    spec
                    and spec["id"] == "clean_studio"
                    and opt.get("inputs")
                    and dict(image_id=saved, source_id=opt["inputs"][0]["image_id"])
                    in info["saved_studio"],
                    "Choose a saved studio photo of this original.",
                )
            else:
                check(spec and spec["enabled"], "Preset unavailable.")
            check(
                all(opt.get(k) is True for k in spec["required_checks"]),
                "Confirm shot details.",
            )
            mode = "local" if saved else spec["mode"]
            model = cfg["image_model"] if mode == "gemini" else "local"
            price = (
                f"Estimated USD {cfg['image_estimate']} · variable"
                if mode == "gemini"
                else "Free"
            )
        else:
            mode, model = opt["provider"], opt["model"]
            check(
                any(
                    (r["provider"], r["model"]) == (mode, model) for r in info["routes"]
                ),
                "Choose an available model.",
            )
            price = "Paid · variable cost, no fixed maximum"
        qid = str(uuid4())
        data = dict(
            quote_id=qid,
            revision=ui["revision"],
            mode=mode,
            model=model,
            price=price,
            expires_at=(now() + timedelta(minutes=5)).isoformat(),
        )
        record(qid, "quote", lid, {**data, **b})
        return data

    @router.post("/listings/{lid}/jobs")
    def dispatch(lid: UUID, b: dict, request: Request, response: Response):
        qid = str(UUID(b["quote_id"]))
        ui = read(lid, expected=b["expected_revision"])
        with db.get_conn() as c:
            row = c.execute(
                "SELECT data FROM shared_records WHERE listing=? AND id=? AND kind='quote'",
                (str(lid), qid),
            ).fetchone()
            check(row, "Check the price again.")
            q = json.loads(row[0])
            check(
                q["revision"] == ui["revision"]
                and datetime.fromisoformat(q["expires_at"]) > now()
                and q["options"] == b["options"]
                and q["kind"] == b["kind"],
                "Quote expired.",
            )
            check(
                c.execute(
                    "DELETE FROM shared_records WHERE id=? AND kind='quote'", (qid,)
                ).rowcount
                == 1,
                "Already submitted.",
            )
        opt = q["options"]
        target = opt.get("target", "photo")
        spec = opt.get("preset_id")
        ids = (
            [x["image_id"] for x in opt.get("inputs", [])]
            if spec
            else opt.get("photo_ids", [])
        )
        roles = {x["image_id"]: x["role"] for x in ui["sources"]}
        check(
            set(ids) <= set(roles) and len(set(ids)) == len(ids),
            "Choose distinct originals.",
        )
        if spec:
            need = gen.photos.SHOTS[spec]["roles"]
            check(
                len(ids) == len(need)
                and all(
                    roles[i] == r or (r == "original" and roles[i] != "setting")
                    for i, r in zip(ids, need)
                ),
                "Check the photo roles.",
            )
        else:
            check(all(roles[i] != "setting" for i in ids), "Choose a product photo.")
        check(
            target == "vision" or ui["facts"]["confirmed"], "Confirm the facts first."
        )
        facts = fact_values(ui["facts"])
        data = dict(
            model=q["model"],
            confirmed=True,
            paid=q["mode"] != "local",
            sku=ui["sku"],
            photo_ids=ids,
        )
        if spec:
            data.update(
                target="preset",
                preset=spec,
                saved_studio=opt.get("saved_studio", ""),
                look=opt["look"],
                framing=opt["framing"],
                facts=facts,
                context=opt.get("context", ""),
                rect=opt.get("crop") or opt.get("protection"),
            )
        else:
            chatgpt_plan.bind(
                request, "google-direct" if q["mode"] == "gemini" else q["model"]
            )
            if target == "vision":
                data.update(target="observe")
            else:
                data.update(target="quick", field=target, facts=facts)
        try:
            req = gen.Request(**data)
        except ValidationError as e:
            raise HTTPException(422, e.errors()[0]["msg"]) from None
        job = dict(
            id=qid,
            revision=ui["revision"],
            kind=q["kind"],
            target=target,
            preset_id=spec,
            source_id=ids[0] if ids else None,
            model=q["model"],
            mode=q["mode"],
            name=gen.photos.SHOTS[spec]["name"] if spec else None,
            state="needs_reconciliation",
            evidence={"facts." + k: v for k, v in facts.items()},
        )
        record(qid, "job", lid, job)
        try:
            result = generate(req, response)
        except HTTPException as exc:
            if exc.status_code in (400, 402, 422):
                job.update(
                    state="failed",
                    failure_code="provider_payment"
                    if exc.status_code == 402
                    else "invalid_input",
                )
                record(qid, "job", lid, job)
            raise
        job.update(
            state="succeeded",
            result=dict(
                image_id=result["id"], width=result["width"], height=result["height"]
            )
            if spec
            else result,
        )
        record(qid, "job", lid, job)
        return job

    @router.post("/jobs/{jid}/feedback")
    def feedback(jid: UUID, b: dict):
        with db.get_conn() as c:
            row = c.execute(
                "SELECT listing,data FROM shared_records WHERE id=? AND kind='job'",
                (str(jid),),
            ).fetchone()
        check(row, "Unknown proposal.")
        record(jid, "job", row[0], dict(json.loads(row[1]), decision=b["decision"]))
        return {"ok": True}

    @router.post("/listings/{lid}/{action}")
    def archive(lid: UUID, action: str, b: dict):
        check(action in ("archive", "restore"), "Unknown action.")
        ui = read(lid, expected=b["expected_revision"])
        return save(
            lid,
            dict(listings.get_draft(lid, ui["revision"]), archived=action == "archive"),
        )

    app.include_router(router)

    def workspace():
        return FileResponse(
            static / "studio" / "index.html",
            headers={"Cache-Control": "private, no-store"},
        )

    for route in (
        "/",
        "/board",
        "/archive",
        "/looks",
        "/library",
        "/exports",
        "/settings",
        "/products/{rest:path}",
        "/sign-in",
    ):
        app.add_api_route(route, workspace, methods=["GET"], include_in_schema=False)
    for n in ("6.png", "7.png"):
        app.add_api_route(
            "/" + n,
            (lambda name: lambda: FileResponse(static / "studio" / name))(n),
            include_in_schema=False,
        )
