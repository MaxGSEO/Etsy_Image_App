"""Mount inside Studio to inherit its password and same-origin checks."""

import json
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

import db
from . import concepts, library, production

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
    return FileResponse(STATIC / "pod.html", headers={"Cache-Control": "private, no-store"})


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


router.include_router(api)
