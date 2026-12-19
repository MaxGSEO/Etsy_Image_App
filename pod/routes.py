"""Mount inside Studio to inherit its password and same-origin checks."""

import os
import hashlib
import json
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

import db
import research
from market.acquisition import Plan, acquire
from market.snapshot import capture_snapshot
from market.storage import SnapshotStore
from . import concepts, explore, library, ocr, production

router = APIRouter()
api = APIRouter(prefix="/api/listings/pod")
STATIC = Path(__file__).resolve().parents[1] / "static"
Filter = Annotated[str, Query(max_length=200)]


def parse(model, payload):
    try:
        return model.model_validate_json(payload)
    except ValidationError as exc:
        issues = [".".join(map(str, issue["loc"])) + " - " + issue["msg"]
                  for issue in exc.errors(include_input=False, include_context=False)]
        raise HTTPException(422, issues) from exc


@router.get("/pod-lab", include_in_schema=False)
def lab():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "private, no-store"})


@api.post("/scans")
async def import_scan(request: Request):
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 2 * 1024 * 1024:
            raise HTTPException(413, "Use a snapshot replay of at most 2 MiB.")
        payload.extend(chunk)
    scan = parse(library.Scan, payload)
    return await run_in_threadpool(library.store_scan, scan)


@api.get("/library")
def browse(search: Filter = "", product_type: Filter = "", season: Filter = "", language: Filter = "",
           strength: Filter = "", view: Literal["active", "saved", "hidden"] = "active"):
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN")
        return library.board(conn, search=search, product_type=product_type, season=season,
                             language=language, strength=strength, view=view)


@api.post("/scans/{snapshot_id}/observations/{position}")
def review_observation(snapshot_id: library.Identifier, position: int, payload: library.Curation):
    return library.curate(snapshot_id, position, payload)


@api.get("/concepts")
def list_concepts():
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN")
        _, observations = library.load_library(conn)
        rows = conn.execute("""SELECT c.body FROM pod_concepts c JOIN (
            SELECT id, MAX(version) AS version FROM pod_concepts GROUP BY id
        ) latest USING(id, version) ORDER BY c.rowid DESC""")
        return [concepts.describe(conn, json.loads(row["body"]), observations) for row in rows]


@api.post("/concepts")
def generate(payload: concepts.Ideation):
    return concepts.generate(payload)


@api.get("/concepts/{concept_id}/{version}")
def get_concept(concept_id: UUID, version: int):
    with closing(db.get_conn()) as conn, conn:
        conn.execute("BEGIN")
        brief, _, _ = production.prepare(conn, concept_id, version, None)
        brief["handoffs"] = production.handoffs(conn, concept_id, version)
        return brief


@api.put("/concepts/{concept_id}/{version}")
def revise(concept_id: UUID, version: int, payload: concepts.Revision):
    return concepts.revise(concept_id, version, payload)


@api.post("/concepts/{concept_id}/{version}/decision")
def decision(concept_id: UUID, version: int, payload: concepts.Decision):
    return concepts.decide(concept_id, version, payload)


@api.post("/concepts/{concept_id}/{version}/print")
def upload_print(concept_id: UUID, version: int, template: Annotated[str, Form()],
                 print_master: Annotated[UploadFile, File()],
                 seller_owned_print: Annotated[Literal["yes"], Form()]):
    provider_template = parse(production.Template, template)
    data = print_master.file.read(production.MAX_FILE_BYTES + 1)
    return production.record_artwork(concept_id, version, provider_template, data)


@api.post("/concepts/{concept_id}/{version}/pack")
def download(concept_id: UUID, version: int, payload: production.Production | None = None):
    return Response(production.manual_zip(concept_id, version, payload), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="pod-{concept_id}-v{version}.zip"',
                             "Cache-Control": "private, no-store"})


@api.post("/concepts/{concept_id}/{version}/handoff")
def handoff(concept_id: UUID, version: int, payload: production.Production):
    return production.handoff(concept_id, version, payload)



@api.post("/explore")
async def explore_keyword(payload: explore.Search, request: Request):
    warnings = []
    if payload.source in ("apify", "scrapier"):
        raise HTTPException(422, "Confirm the provider limit before requesting a new search.")
    if payload.source == "erank":
        if payload.market != "US":
            raise HTTPException(422, "Studio eRank search currently covers the US.")
        evidence = await research.research(research.Search(seed=payload.keyword), request)
        snapshot = capture_snapshot("erank-" + uuid4().hex, seed=payload.keyword, market="US",
                                    locale="en-US", captured_at=db._now_iso(), evidence=evidence,
                                    evidence_origin="POD keyword search")
        await run_in_threadpool(SnapshotStore(db.DATA_DIR).save, snapshot)
        sources = [(snapshot, [])]
        warnings.extend(evidence.warnings)
    elif payload.source == "example":
        sample = json.loads(Path(__file__).with_name("example.json").read_text(encoding="utf-8"))
        sources = [(sample["snapshot"], sample["occurrences"])]
        warnings.append("Synthetic example. Excluded from market estimates.")
    else:
        sources = explore.saved_sources(warnings)
    return await run_in_threadpool(explore.search, payload, sources, warnings)


@api.post("/provider-search")
def provider_search(plan: Plan):
    snapshot = acquire(plan)
    run = snapshot["source_runs"][0]
    query = explore.Search(keyword=snapshot["seed"], source=plan.provider)
    warnings = [f"{run['source']} / {run['status']} / {run['run_id']}", *snapshot["limitations"]]
    cost = snapshot["cost"]
    if cost.get("usd") is not None:
        warnings.append(f"Reported usage USD {cost['usd']:.5f}")
    elif cost.get("estimated_credits") is not None:
        warnings.append(f"Estimated credits used {cost['estimated_credits']}")
    return explore.search(query, [(snapshot, [])], warnings)


@api.get("/explore/{search_id}")
def reopen_search(search_id: library.Identifier):
    with closing(db.get_conn()) as conn:
        return explore.lookup(conn, search_id)


@api.get("/opportunities")
def opportunities():
    with closing(db.get_conn()) as conn:
        return {"erank": research.status()["erank"],
                "apify": bool(os.getenv("APIFY_TOKEN")), "scrapier": research.status()["scrapier"],
                "items": [json.loads(row["body"]) for row in conn.execute(
                    "SELECT body FROM pod_opportunities ORDER BY rowid DESC")]}


@api.post("/opportunities")
def save_opportunity(payload: explore.Selection):
    return explore.select(payload)


@api.post("/artwork-review")
def artwork_review(search_id: Annotated[library.Identifier, Form()],
                   remote_id: Annotated[library.Identifier, Form()],
                   mode: Annotated[Literal["ocr", "text-free", "transcript"], Form()],
                   artwork: Annotated[UploadFile | None, File()] = None,
                   transcript: Annotated[str, Form(max_length=200)] = ""):
    with closing(db.get_conn()) as conn:
        result = explore.lookup(conn, search_id)
    item = next((row for row in result["products"] if row["remote_id"] == remote_id), None)
    if not item or item["excluded"]:
        raise HTTPException(422, "Select an eligible listing.")
    if mode == "ocr":
        if not artwork:
            raise HTTPException(422, "Choose a local research image to read.")
        data = artwork.file.read(8 * 1024 * 1024 + 1)
        transcript = ocr.read(data)
        item["research_sha256"] = hashlib.sha256(data).hexdigest()
        if not transcript:
            raise HTTPException(422, "No words detected. Review the artwork before marking it text-free.")
    if mode == "transcript" and not transcript.strip():
        raise HTTPException(422, "Enter the visible artwork wording.")
    item["annotations"] = [row for row in item["annotations"] if not row["source"].startswith("artwork_")]
    item["annotations"].append(dict(remote_id=remote_id, text=None if mode == "text-free" else transcript.strip(),
                                    source="artwork_text_free" if mode == "text-free" else "artwork_ocr",
                                    strength="uncertain" if mode == "ocr" else "direct", observed_at=db._now_iso(),
                                    origin="Local OCR" if mode == "ocr" else "Seller artwork inspection",
                                    product_type=item["product_type"], language="und", season="Unknown",
                                    theme=result["query"]["keyword"]))
    result["search_id"] = "search-" + uuid4().hex
    with library.transaction() as conn:
        conn.execute("INSERT INTO pod_searches VALUES (?,?)", (result["search_id"], library.canonical(result)))
    return result


router.include_router(api)
