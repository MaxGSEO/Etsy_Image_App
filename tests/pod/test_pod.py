"""Exercise POD from the Studio HTTP boundary with an isolated database."""

from fastapi import HTTPException
import gc
import hashlib
import io
import json
import os
import socket
import tempfile
import unittest
import uuid
import zipfile
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

FIXTURES = Path(__file__).parent / "fixtures"
RUN = Path(__file__).resolve().parents[2] / "qa" / "07-pod" / "run"
BASE = "/api/listings/pod"


def png(*, size=(600, 800), opaque=False, outside=False):
    with Image.new("RGBA", size, "white" if opaque else (0, 0, 0, 0)) as img:
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((12, 10, 250, 375) if outside else (120, 155, 475, 625), radius=60, fill="#835145")
        draw.ellipse((235, 220, 365, 360), fill="#DB9377")
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()


class PodTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        RUN.mkdir(parents=True, exist_ok=True)
        directory = cls.stack.enter_context(tempfile.TemporaryDirectory(dir=RUN))
        cls.stack.enter_context(patch.dict(os.environ, DATA_DIR=directory, APP_PASSWORD="",
                                          ETSY_WRITE_DRAFTS="", ERANK_ACCESS_TOKEN="", ERANK_VIA_CHATGPT=""))
        connect = socket.socket.connect

        def guarded_connect(sock, address):
            if address[0] not in ("127.0.0.1", "::1"):
                raise AssertionError("Network forbidden")
            return connect(sock, address)

        cls.stack.enter_context(patch.object(socket.socket, "connect", guarded_connect))
        cls.stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("DNS forbidden")))
        import app
        cls.app = app
        cls.client = cls.stack.enter_context(TestClient(app.app))
        cls.addClassCleanup(gc.collect)

    def setUp(self):
        with closing(self.app.db.get_conn()) as conn, conn:
            for table in ("pod_searches", "pod_opportunities", "pod_curation", "pod_handoffs", "pod_artwork", "pod_decisions", "pod_concepts", "pod_scans"):
                conn.execute(f"DELETE FROM {table}")

    def test_provider_search_resume_and_save(self):
        import httpx
        from market.acquisition import Plan, apify_input
        url = "https://www.etsy.com/listing/123/garden-shirt"
        body = dict(provider="apify", keyword="gardening shirt", urls=[url], max_usd="0.02")
        self.assertEqual(apify_input(Plan(**dict(body, urls=[], max_usd="0.06")))[1],
                         {"query": "gardening shirt", "maxItems": 5})
        endpoint = BASE + "/provider-search"
        for changes in (dict(urls=[url, url]), dict(urls=[url + "?a=1"]), dict(max_usd=None)):
            self.assertEqual(self.client.post(endpoint, json=dict(body, **changes)).status_code, 422)
        calls = []
        responses = iter([{"data": {"id": "run"}}, {"data": {"status": "RUNNING"}},
                          {"data": {"status": "SUCCEEDED", "defaultDatasetId": "data", "usageTotalUsd": 0.002,
                                    "finishedAt": "2026-12-19T19:44:29Z"}},
                          [{"product_id": "123", "product_url": url, "title": "Garden shirt",
                            "shop_name": "asset.css", "shop_id": "82", "reviews": "0", "price": "", "shop_reviews": "31"},
                           {"product_id": "124"}]])

        def send(request):
            calls.append(request)
            return httpx.Response(200, json=next(responses))

        client = httpx.Client
        with patch.dict(os.environ, APIFY_TOKEN="fake"), patch("market.acquisition.httpx.Client",
                side_effect=lambda **kw: client(transport=httpx.MockTransport(send), **kw)):
            self.assertEqual(self.client.post(endpoint, json=body).status_code, 409)
            result = self.value(self.client.post(endpoint, json=body))
            self.assertEqual(self.value(self.client.post(endpoint, json=body)), result)
        self.assertEqual([req.method for req in calls], ["POST", "GET", "GET", "GET"])
        self.assertEqual(json.loads(calls[0].content), {"directs": [url]})
        self.assertEqual(calls[0].url.params["maxTotalChargeUsd"], "0.02")
        row, = result["products"]
        self.assertIsNone(row["offer"]["shop"])
        self.assertIsNone(row["offer"]["price"])
        self.assertEqual(row["reviews"]["count"], 0)
        opportunity = self.value(self.client.post(BASE + "/opportunities", json=dict(
            search_id=result["search_id"], listings=["123"], buyer_group="Gardeners",
            theme="Gardening", test="Compare selected designs")))
        self.assertEqual(opportunity["shops"], 1)

    def test_scrapier_response_and_no_retry(self):
        import httpx
        client = httpx.Client
        calls = []

        def send(request):
            calls.append(request)
            if len(calls) > 1:
                return httpx.Response(429)
            return httpx.Response(200, json={"data": {"product": dict(
                listing_id="125", title="Garden Shirt", seller="GardenShop",
                price=dict(current=15, original=19, currency="USD"), reviews_count=0, favorites=0)}})

        body = dict(provider="scrapier", keyword="garden", max_credits=20,
                    urls=[f"https://www.etsy.com/listing/{i}" for i in (125, 126)])
        with patch.dict(os.environ, SCRAPIER_API_KEY="fake"), patch("market.acquisition.httpx.Client",
                side_effect=lambda **kw: client(transport=httpx.MockTransport(send), **kw)):
            result = self.value(self.client.post(BASE + "/provider-search", json=body))
            self.assertEqual(self.value(self.client.post(BASE + "/provider-search", json=body)), result)
        self.assertEqual(len(calls), 2)
        self.assertIn("partial", result["warnings"][0])
        saved = self.value(self.client.post(BASE + "/explore", json={"keyword": "garden"}))
        self.assertTrue(any(p["remote_id"] == "125" for p in saved["products"]))
        self.assertEqual(result["products"][0]["provider_fields"]["favorites"], 0)

    def test_quota_and_partial_erank(self):
        import asyncio
        import research
        from market.snapshot import term_row
        restriction = dict(reason="usage_limited", limit=200, used=200, reset_at="2026-12-20T00:00:00-05:00")

        def rows(response):
            with patch.object(research, "call", return_value=response):
                return asyncio.run(research.keyword_rows(None, {"garden": "seed", "tee": "tag"}))

        limited = rows(dict(restriction=restriction))[0]
        self.assertFalse(limited.checked_on)
        self.assertIn("200 of 200", term_row(limited, "run")["metric_note"])
        self.assertIn(restriction["reset_at"], limited.reason)
        first, second = rows(dict(restriction=restriction, keywords={"garden": {
            "avg_clicks": {"value": 0}, "ctr": {"value": 0, "suffix": "%"}}}))
        self.assertEqual((first.clicks, first.ctr, first.reason), ("0", "0%", ""))
        self.assertIn("allowance", second.reason)
        self.assertTrue(rows(dict(status="no_data"))[0].checked_on)
        self.assertFalse(rows(dict(status="plan_limited"))[0].checked_on)
        with self.assertRaises(ValueError):
            rows({})

    def test_meta_ad_is_research_only(self):
        from market.ads import AdObservation
        data = dict(source="meta_ads_library", source_run_id="offline", ad_id="12", page_id="42",
                    advertiser="Example", market="US", query="gardening shirt",
                    library_url="https://www.facebook.com/ads/library/?id=12",
                    captured_at="2026-12-19T10:00:00Z", opportunity_id="opp-" + "a" * 32)
        self.assertEqual(AdObservation(**data).status, "unknown")
        for change in (dict(ad_id="13"), dict(research_media_ids=["production:12"]),
                       dict(sales=5), dict(captured_at="2026-12-19T10:00:00")):
            with self.assertRaises(ValueError):
                AdObservation(**dict(data, **change))

    def replay(self, name):
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    def import_scan(self, name):
        return self.client.post(BASE + "/scans", json=self.replay(name))

    def value(self, response):
        self.assertEqual(response.status_code, 200, response.text if response.status_code != 200 else "")
        return response.json()

    def curate(self, position, action, **options):
        return self.client.post(BASE + f"/scans/pod-garden-a/observations/{position}", json=dict(action=action, **options))

    def concepts(self):
        self.value(self.import_scan("garden"))
        concepts = self.value(self.client.post(BASE + "/concepts", json=dict(
            theme="Gardening", buyer_group="Weekend balcony gardeners", target_blank="Crew-neck T-shirt",
            placement="Front center", source_opportunity="synthetic-opportunity-07")))
        self.assertEqual(len(concepts), 3)
        self.assertEqual(len({concept["palette"][0] for concept in concepts}), 3)
        self.assertTrue(concepts[0]["wording_flags"])
        self.assertEqual(concepts[1]["wording"], "")
        return concepts

    def path(self, concept):
        return BASE + "/concepts/" + concept["concept_id"] + "/" + str(concept["version"])

    def decide(self, path, decision):
        return self.client.post(path + "/decision", json={"decision": decision, "note": "Synthetic seller review."})

    def template(self):
        return dict(provider="Fixture Print Co", reference="fixture-template-not-a-provider-file", revision="fixture r1",
                    target_blank="Crew-neck T-shirt", placement="Front center", width=600, height=800,
                    safe_area=[90, 110, 510, 690], file_type="PNG", background="transparent",
                    variant_colors=["Cream", "Black"], confirmed_from_provider_template=True)

    def upload(self, path, data, template=None):
        return self.client.post(path + "/print", data={"template": json.dumps(template or self.template()),
                                                       "seller_owned_print": "yes"},
                                files={"print_master": ("fixture.png", data, "image/png")})

    def test_studio_auth_same_origin_and_ui_assets(self):
        self.assertEqual(self.client.get("/pod-lab").status_code, 200)
        for ext in ("css", "js"):
            self.assertEqual(self.client.get("/static/pod." + ext).status_code, 200)
        with patch.dict(os.environ, APP_PASSWORD="fixture-auth"):
            self.assertEqual(self.client.get(BASE + "/library").status_code, 401)
            self.assertEqual(self.client.get("/pod-lab", follow_redirects=False).status_code, 302)
        response = self.client.post(BASE + "/scans", headers={"origin": "https://outside.invalid"},
                                    json=self.replay("garden"))
        self.assertEqual(response.status_code, 403)

    def test_replay_library_provenance_review_and_filters(self):
        for name in ("garden", "overlap", "empty", "failed", "exhausted"):
            self.assertTrue(self.value(self.import_scan(name))["created"])
        self.assertFalse(self.value(self.import_scan("garden"))["created"])
        changed = self.replay("garden")
        changed["query"] = "Altered query"
        self.assertEqual(self.client.post(BASE + "/scans", json=changed).status_code, 409)
        library = self.value(self.client.get(BASE + "/library"))
        self.assertEqual(library["counts"], dict(unique_products=3, unique_shops=2, observations=8,
                                                 phrase_occurrences=6))
        self.assertEqual({scan["run_state"] for scan in library["scans"]}, {"complete", "exhausted", "empty", "failed"})
        self.assertEqual(sum(row["remote_id"] == "100001" and row["source"] == "artwork_ocr"
                             for row in library["observations"]), 2)
        with closing(self.app.db.get_conn()) as conn:
            saved = json.loads(conn.execute("SELECT body FROM pod_scans WHERE id='pod-garden-a'").fetchone()[0])
        self.assertEqual(saved["snapshot"]["terms"][0]["raw_searches"], "Unknown")
        self.assertEqual(saved["snapshot"]["offers"][0]["reviews"], {"count": 0})
        self.assertIn("research_only", json.dumps(saved))
        self.assertNotIn("cdn.invalid", json.dumps(library))
        self.assertTrue(any(not row["included"] for row in library["observations"]))
        filtered = self.value(self.client.get(BASE + "/library?season=Spring&language=en&strength=uncertain&product_type=T-shirt"))
        self.assertEqual(len(filtered["observations"]), 2)
        text_free = self.value(self.client.get(BASE + "/library?language=und"))
        self.assertEqual(text_free["counts"]["unique_products"], 1)
        self.assertEqual(text_free["counts"]["phrase_occurrences"], 0)
        self.assertEqual(len(self.value(self.client.get(BASE + "/library?search=roots+dawn"))["observations"]), 2)
        self.value(self.curate(0, "save"))
        self.value(self.curate(0, "correct", corrected_text="Dew Before The Doorbell"))
        self.value(self.curate(0, "hide"))
        row, = self.value(self.client.get(BASE + "/library?view=hidden"))["observations"]
        self.assertEqual(row["text"], "Dew Bef0re The Doorbell")
        self.assertEqual(row["corrected_text"], "Dew Before The Doorbell")
        self.value(self.curate(0, "restore"))
        row, = self.value(self.client.get(BASE + "/library?view=saved"))["observations"]
        self.assertEqual(row["review"], "corrected")
        self.assertEqual(self.curate(1, "confirm").status_code, 422)
        invalid = self.replay("garden")
        invalid["snapshot"]["offers"][0]["marketplace"] = "ebay"
        self.assertEqual(self.client.post(BASE + "/scans", json=invalid).status_code, 422)

    def test_save_reopen_reject_and_revive_with_new_revision(self):
        flagged, _, _ = self.concepts()
        original = self.path(flagged)
        self.assertEqual(flagged["wording_flags"][0]["level"], "near")
        self.value(self.curate(0, "correct", corrected_text="Dew Before The Doorbell"))
        reopened = self.value(self.client.get(original))
        self.assertEqual({flag["level"] for flag in reopened["wording_flags"]}, {"near", "exact"})
        self.value(self.decide(original, "saved"))
        self.assertEqual(self.decide(original, "approved").status_code, 409)
        self.value(self.decide(original, "rejected"))
        revised = self.value(self.client.put(original, json={
            "wording": "Orbiting My Seed Trays", "art_direction": flagged["art_direction"],
            "placement": flagged["placement"],
        }))
        new = self.path(revised)
        self.assertEqual(revised["version"], 2)
        self.assertEqual(self.decide(original, "saved").status_code, 409)
        self.assertEqual(self.value(self.client.get(original))["decision"], "rejected")
        self.value(self.decide(new, "saved"))
        approved = self.value(self.decide(new, "approved"))
        self.assertTrue(approved["production_reviewed"])
        self.assertEqual([event["decision"] for event in approved["history"]],
                         ["saved", "rejected", "saved", "approved"])

    def test_keyword_selection_reopen_and_concept_scope(self):
        self.assertTrue(self.client.get("/api/health").json()["pod_enabled"])
        self.assertIn('id="podWorkspace"', self.client.get("/").text)
        self.value(self.import_scan("garden"))
        self.value(self.import_scan("overlap"))
        result = self.value(self.client.post(BASE + "/explore", json=dict(keyword="gardening shirt")))
        self.assertEqual(len(result["products"]), 4)
        selection = dict(search_id=result["search_id"], listings=["100004"], buyer_group="Gardeners",
                         theme="Gardening", test="Compare the selected designs")
        self.assertEqual(self.client.post(BASE + "/opportunities", json=selection).status_code, 422)
        selection["listings"] = ["100001", "100002"]
        opportunity = self.value(self.client.post(BASE + "/opportunities", json=selection))
        self.assertEqual(opportunity["shops"], 1)
        self.assertEqual(self.value(self.client.post(BASE + "/opportunities", json=selection)), opportunity)
        self.assertIn(opportunity, self.value(self.client.get(BASE + "/opportunities"))["items"])
        self.assertEqual(self.value(self.client.get(BASE + "/explore/" + result["search_id"])), result)
        ideas = self.value(self.client.post(BASE + "/concepts", json=dict(
            theme="Gardening", buyer_group="Gardeners", target_blank="T-shirt", placement="Front",
            source_opportunity=opportunity["opportunity_id"])))
        self.assertEqual(ideas[0]["snapshot_ids"], [opportunity["opportunity_id"]])

    def test_erank_search_retains_evidence_offline(self):
        import research
        evidence = research.Evidence(source="eRank", date="2026-12-19", keywords=[
            research.Keyword(phrase="winter mug", searches="< 20", clicks="0")],
            offers=[research.Offer(listing_id=25123, title="Winter mug", shop="Snow", query="winter mug",
                                   price="17.75 USD", research_reviews=0,
                                   research_image="https://i.etsystatic.com/fixture.jpg")])
        with patch.object(research, "research", return_value=evidence) as call:
            search = dict(keyword="winter mug", product_type="Mug")
            result = self.value(self.client.post(BASE + "/explore", json=dict(search, source="erank")))
            cached = self.value(self.client.post(BASE + "/explore", json=search))
            call.assert_awaited_once()
        self.assertEqual(cached["products"], result["products"])
        self.assertEqual(cached["metrics"][0]["raw_searches"], "< 20")
        item, = cached["products"]
        self.assertEqual(item["reviews"]["count"], 0)
        self.assertEqual(item["image"], "https://i.etsystatic.com/fixture.jpg")
        self.assertEqual(item["signals"]["Season"], ["winter"])
        reviewed = self.value(self.client.post(BASE + "/artwork-review", data={
            "search_id": cached["search_id"], "remote_id": "25123", "mode": "text-free"}))
        self.assertEqual(reviewed["products"][0]["annotations"][0]["source"], "artwork_text_free")
        self.assertNotEqual(reviewed["search_id"], cached["search_id"])

    def test_ocr_research_digest_and_original_review(self):
        search = self.value(self.client.post(BASE + "/explore", json={
            "keyword": "gardening shirt", "source": "example"}))
        with patch("pod.ocr.read", return_value="Roots at dawn"):
            result = self.value(self.client.post(BASE + "/artwork-review",
                data=dict(search_id=search["search_id"], remote_id="100001", mode="ocr"),
                files={"artwork": ("local.png", png(), "image/png")}))
        row = next(item for item in result["products"] if item["remote_id"] == "100001")
        self.assertEqual(row["annotations"][-1]["strength"], "uncertain")
        self.assertEqual(row["annotations"][-1]["text"], "Roots at dawn")
        self.assertEqual(self.value(self.client.get(BASE + "/explore/" + search["search_id"])), search)
        _, design, _ = self.concepts()
        self.assertEqual(self.upload(self.path(design), png()).status_code, 422)

    def test_studio_draft_keyword_search(self):
        key = str(uuid.uuid4())
        body = dict(name="Winter", fields=dict(title="", tags=[], description=""),
                    evidence=dict(source="eRank", date="2026-12-19", keywords=[dict(phrase="winter shirt")],
                                  offers=[dict(listing_id=4367, title="Winter tee", shop="Snow",
                                               price="15 USD", query="winter shirt")]))
        self.value(self.client.put("/api/listings/" + key, json=body))
        data = self.value(self.client.post(BASE + "/explore", json={"keyword": "winter shirt"}))
        self.assertEqual(data["products"][0]["remote_id"], "4367")
        self.assertEqual(data["products"][0]["sources"], ["listing-" + key + "-1"])

    def test_known_research_bytes_cannot_become_artwork(self):
        _, selected, _ = self.concepts()
        duplicate = self.replay("garden")
        duplicate["snapshot"]["snapshot_id"] = "fixture-known-research-digest"
        duplicate["snapshot"]["media"][0]["sha256"] = hashlib.sha256(png()).hexdigest()
        self.value(self.client.post(BASE + "/scans", json=duplicate))
        rejected = self.upload(self.path(selected), png())
        self.assertEqual(rejected.status_code, 422)
        self.assertIn("Research media", rejected.json()["detail"])

    def test_print_zip_and_manual_handoff(self):
        _, selected, _ = self.concepts()
        path = self.path(selected)
        self.value(self.decide(path, "saved"))
        self.value(self.decide(path, "approved"))
        self.assertEqual(self.value(self.client.get(path))["validation"]["status"], "missing_template")
        mockup = f"upload_{uuid.uuid4().hex}.png"
        db = self.app.db
        (db.OUTPUTS_DIR / mockup).write_bytes(png(opaque=True))
        db.create_image_record(mockup, 600, 800, "synthetic mockup", "upload")
        production = dict(artwork_version=1, sku_plan="POD-FIXTURE-TEST", unit_cost="9.75", currency="USD",
                          partner="Fixture Print Co", print_method="Screen print", size_options=["S", "M"],
                          color_options=["Cream"], shipping_profile="Pending domestic profile",
                          unresolved=["Confirm partner disclosures."],
                          mockups=[dict(image_id=mockup, alt="Synthetic mockup", seller_owned_and_approved=True)])
        concept_zip = self.client.post(path + "/pack")
        with zipfile.ZipFile(io.BytesIO(concept_zip.content)) as archive:
            self.assertEqual(set(archive.namelist()), {"design-brief.json", "print-validation.json", "README.txt"})
        self.assertEqual(self.client.post(path + "/handoff", json=production).status_code, 409)
        bad = self.value(self.upload(path, png(size=(620, 800), opaque=True, outside=True)))
        self.assertEqual(bad["validation"]["status"], "failed")
        self.assertEqual(len(bad["validation"]["issues"]), 3)
        good = self.value(self.upload(path, png()))
        self.assertEqual(good["validation"]["status"], "passed")
        self.assertEqual(good["artwork_version"], 2)
        production["artwork_version"] = 2
        self.assertEqual(self.client.post(path + "/pack", json=production).status_code, 422)
        db.update_review(mockup, review_status="approved")
        foreign = dict(production, mockups=[
            dict(image_id="https://cdn.invalid/research-garden-1.png", alt="Research", seller_owned_and_approved=True)])
        self.assertEqual(self.client.post(path + "/handoff", json=foreign).status_code, 422)
        unreviewed = dict(production, mockups=[dict(production["mockups"][0], seller_owned_and_approved=False)])
        self.assertEqual(self.client.post(path + "/handoff", json=unreviewed).status_code, 422)
        archive_response = self.client.post(path + "/pack", json=production)
        self.assertEqual(archive_response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(archive_response.content)) as archive:
            self.assertEqual(archive.read("print/print-master-v2.png"), png())
            self.assertEqual(archive.read("mockups/01.png"), png(opaque=True))
            brief = json.loads(archive.read("design-brief.json"))
            self.assertEqual(brief["production_status"], "review_required")
            self.assertEqual(brief["suggested_claims"], [])
            self.assertNotIn("cdn.invalid", json.dumps(brief))
        transfer = self.value(self.client.post(path + "/handoff", json=production))
        duplicate = self.value(self.client.post(path + "/handoff", json=production))
        self.assertEqual(transfer["id"], duplicate["id"])
        draft_path = "/api/listings/" + transfer["id"]
        draft = self.value(self.client.get(draft_path))
        self.assertTrue(draft["simulation"])
        self.assertEqual(draft["revision"], 1)
        self.assertEqual(draft["facts"], "")
        self.assertFalse(any(row["status"] == "confirmed" for row in draft["fact_sheet"]))
        self.assertEqual(draft["offer"]["maker"], "")
        self.assertEqual(draft["offer"]["price"], "")
        self.assertEqual(draft["photo_ids"], [])
        self.assertEqual([photo["image_id"] for photo in draft["buyer_photos"]], [mockup])
        self.assertEqual(self.value(self.client.get(path))["handoffs"][0]["production"]["unit_cost"], "9.75")
        with patch.object(self.app.etsy_drafts, "call", side_effect=AssertionError("Etsy reached")):
            with self.assertRaises(HTTPException) as blocked:
                self.app.etsy_drafts.make_desired(uuid.UUID(transfer["id"]), 1, {})
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertIn("simulated", blocked.exception.detail)
