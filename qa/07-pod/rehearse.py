"""Generate local QA evidence and ZIPs by replaying the loopback HTTP flow."""

import importlib.util
import json
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIXTURES = ROOT / "tests" / "pod" / "fixtures"
OUTPUT = HERE / "run" / "evidence"
BASE = "/api/listings/pod"

# Reuse the integration tests' synthetic image and provider-template inputs.
module = importlib.util.spec_from_file_location("pod_test_inputs", FIXTURES.parent / "test_pod.py")
fixtures = importlib.util.module_from_spec(module)
module.loader.exec_module(fixtures)


def save(name, value):
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def body(response):
    return response.raise_for_status().json()


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url="http://127.0.0.1:8917", trust_env=False) as client:
        for name in ("garden", "overlap", "empty", "failed", "exhausted"):
            fixture = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
            body(client.post(BASE + "/scans", json=fixture))
        body(client.post(BASE + "/scans/pod-garden-a/observations/0",
                         json={"action": "correct", "corrected_text": "Dew Before The Doorbell"}))
        body(client.post(BASE + "/scans/pod-garden-a/observations/0", json={"action": "save"}))
        board = body(client.get(BASE + "/library"))
        save("sample-board.json", board)
        assert board["counts"]["unique_products"] == 3

        ideas = body(client.post(BASE + "/concepts", json=dict(
            theme="Gardening", buyer_group="Weekend balcony gardeners", target_blank="Crew-neck T-shirt",
            placement="Front center", source_opportunity="synthetic-opportunity-07")))
        flagged, concept, _ = ideas
        assert {flag["level"] for flag in flagged["wording_flags"]} == {"exact", "near"}
        prefix = BASE + "/concepts/" + concept["concept_id"] + "/1"
        for decision in ("saved", "approved"):
            body(client.post(prefix + "/decision", json={"decision": decision,
                 "note": "Synthetic seller review for the offline rehearsal."}))
        reopened = body(client.get(prefix))
        assert reopened["wording"] == "" and reopened["production_reviewed"]
        assert reopened["validation"]["status"] == "missing_template"
        (OUTPUT / "concept-only.zip").write_bytes(client.post(prefix + "/pack").raise_for_status().content)

        template = fixtures.PodTest().template()
        cases = [("rejected", fixtures.png(size=(620, 800), opaque=True, outside=True)),
                 ("accepted", fixtures.png())]
        checks = {}
        for label, artwork in cases:
            checks[label] = body(client.post(prefix + "/print",
                                 data={"template": json.dumps(template), "seller_owned_print": "yes"},
                                 files={"print_master": ("fixture-master.png", artwork, "image/png")}))
        assert checks["rejected"]["validation"]["status"] == "failed"
        assert checks["accepted"]["validation"]["status"] == "passed"
        save("print-validation.json", checks)

        mockup = body(client.post("/api/upload", data={"product_id": "POD-QA-07"},
                                  files={"file": ("fixture-mockup.png", fixtures.png(opaque=True), "image/png")}))
        image_id = mockup["id"]
        body(client.patch(f"/api/images/{image_id}/review", json={"review_status": "approved"}))
        payload = dict(artwork_version=checks["accepted"]["artwork_version"],
                       sku_plan="POD-QA-07", currency="USD", unit_cost="9.75", partner="Fixture Print Co",
                       print_method="Screen print", size_options=["S", "M"], color_options=["Cream"],
                       shipping_profile="Pending domestic profile",
                       unresolved=["Confirm partner disclosure and shipping profile."],
                       mockups=[dict(image_id=image_id, alt="Synthetic QA mockup", seller_owned_and_approved=True)])
        foreign = {**payload, "mockups": [dict(image_id="research-garden-1", alt="Reference",
                                              seller_owned_and_approved=True)]}
        assert client.post(prefix + "/handoff", json=foreign).status_code == 422
        pack = client.post(prefix + "/pack", json=payload).raise_for_status().content
        (OUTPUT / "manual-pod.zip").write_bytes(pack)
        receipt = body(client.post(prefix + "/handoff", json=payload))
        assert receipt["id"] == body(client.post(prefix + "/handoff", json=payload))["id"]
        draft = body(client.get("/api/listings/" + receipt["id"]))
        assert draft["simulation"] and not draft["facts"] and draft["revision"] == 1
        assert len(draft["buyer_photos"]) == 1 and not draft["photo_ids"]
        save("concept-brief.json", body(client.get(prefix)))
        save("studio-handoff.json", {"receipt": receipt, "draft": draft})
        print(f"Loopback replay completed. Evidence at {OUTPUT}")
        print(f"Saved and reopened concept {concept['concept_id']}; simulation draft {receipt['id']}.")


if __name__ == "__main__":
    main()
