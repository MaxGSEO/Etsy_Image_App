"""Wire-level tests of the offline Studio Etsy workflow."""

import base64
import gc
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app
import db
import etsy_drafts as etsy
from fake_etsy import ACTOR, CODE, KEY, ORIGIN, REFRESH, SECRET, SHOP, TOKEN, FakeEtsy


ENV = dict(APP_PASSWORD="offline-password", SESSION_SECRET="offline-session-secret",
           ETSY_ORIGIN=ORIGIN, ETSY_KEYSTRING=KEY, ETSY_SHARED_SECRET=SECRET, ETSY_SHOP_ID=SHOP,
           ETSY_OWNER_USER_ID=ACTOR, ETSY_EXPECTED_LANGUAGE="en", ETSY_EXPECTED_CURRENCY="USD",
           ETSY_DRAFT_WRITES="true", ERANK_ACCESS_TOKEN="", ERANK_VIA_CHATGPT="", ERANK_REDIRECT_URI="",
           RAILWAY_PUBLIC_DOMAIN="")


class DraftTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.callback(gc.collect)
        stack.enter_context(patch.dict(os.environ, ENV | {"DATA_DIR": str(directory)}))
        for key, value in dict(DB_PATH=directory/"studio.db", OUTPUTS_DIR=directory/"outputs", DATA_DIR=directory).items():
            stack.enter_context(patch.object(db, key, value))
        db.init_db()
        stack.enter_context(patch.object(etsy, "sessions", {}))
        stack.enter_context(patch.object(etsy, "pending_grants", {}))
        stack.enter_context(patch.object(httpx.HTTPTransport, "handle_request",
                                         side_effect=AssertionError("Unexpected synchronous outbound transport")))
        stack.enter_context(patch.object(httpx.AsyncHTTPTransport, "handle_async_request",
                                         side_effect=AssertionError("Unexpected asynchronous outbound transport")))
        self.fake = FakeEtsy()
        stack.enter_context(patch.object(etsy, "transport", self.fake.transport))
        self.client = stack.enter_context(TestClient(app.app, base_url=ORIGIN, headers={"Origin": ORIGIN}))
        self.assertEqual(self.client.post("/api/auth/login", json={"password": ENV["APP_PASSWORD"]}).status_code, 200)
        self.csrf = None
        self.id = str(uuid4())

    def begin(self):
        start = self.client.post("/api/etsy/connect", follow_redirects=False)
        self.assertEqual(start.status_code, 303, start.text)
        location = urlsplit(start.headers["location"])
        self.assertEqual((location.hostname, location.path), ("etsy.invalid", "/oauth/connect"))
        query = {k: v[0] for k, v in parse_qs(location.query).items()}
        self.assertEqual(query["redirect_uri"], ORIGIN + "/api/etsy/callback")
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertIn("HttpOnly", start.headers["set-cookie"])
        self.assertIn("Secure", start.headers["set-cookie"])
        self.assertIn("SameSite=lax", start.headers["set-cookie"])
        return query

    def callback(self, query, **extra):
        return self.client.get("/api/etsy/callback", params={"state": query["state"]} | extra,
                               follow_redirects=False)

    def login(self):
        query = self.begin()
        result = self.callback(query, code=CODE)
        self.assertEqual(result.status_code, 303, result.text)
        proof = hashlib.sha256(self.fake.token_form["code_verifier"].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(proof).decode().rstrip("="), query["code_challenge"])
        status = self.client.get("/api/etsy/status").json()
        self.assertTrue(status["connected"])
        self.csrf = status["csrf"]
        return status

    def save(self, *, revision=0, count=2, **changes):
        if revision:
            draft = self.client.get("/api/listings/"+self.id).json()
            for key in ("missing",):
                draft.pop(key, None)
        else:
            photos = []
            for i in range(count):
                name = str(uuid4()) + ".png"
                (db.OUTPUTS_DIR/name).write_bytes(("synthetic photo " + name).encode())
                db.create_image_record(name, 50, 50, "mock", "upload")
                db.update_review(name, review_status="approved")
                photos.append(dict(image_id=name, alt=f"Seller photo {i+1}", original=True))
            draft = dict(name="Geometric sculpture", facts="Geometric tabletop sculpture.", sku="SKU-" + uuid4().hex, buyer_photos=photos,
                         contents="item", fields=dict(title="Small geometric sculpture", description="Hand-finished shape.",
                                                      tags=["sculpture","table decor"]),
                         offer=dict(price="25.50", currency="USD", quantity="3",
                                    maker="i_did", made="2020_2026", renewal="Manual", reviewed=True,
                                    etsy=dict(shop=SHOP, currency="USD", language="en",
                                              category=dict(id="11",label="Decor / Figurines"),
                                              shipping=dict(id="12",label="Original label"),
                                              processing=dict(id="13",label="2 days"),
                                              returns=dict(id="14",label="No returns"),
                                              attributes=[dict(id="31",label="Color",values=[dict(id="32",label="Brown")])])))
        for key, value in changes.items():
            if isinstance(value, dict) and key in {"offer", "fields"}:
                draft[key].update(value)
            else:
                draft[key] = value
        result = self.client.put("/api/listings/"+self.id, json=draft)
        self.assertEqual(result.status_code, 200, result.text)
        return draft

    def call(self, path, body=None, client=None, **headers):
        client = client or self.client
        path = path if path in {"profiles", "disconnect"} else self.id + "/" + path
        return client.post("/api/etsy/" + path, json=body or {},
                           headers={"X-Etsy-CSRF": self.csrf or ""} | headers)

    def preflight(self, revision=1, **extra):
        result = self.call("preflight", {"revision": revision} | extra)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def command(self, revision=1, **preview):
        return dict(revision=revision, confirm_shop=SHOP, confirm_draft=True, request_id=str(uuid4()),
                    fingerprint=self.preflight(revision, **preview)["fingerprint"])

    def created(self):
        self.login()
        self.save()
        command = self.command()
        result = self.call("draft", command)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json(), command

    def test_wire_serialization_profile_pagination_money_and_idempotency(self):
        self.login()
        self.save()
        data = self.call("profiles", {"category":"11"}).json()
        self.assertEqual(set(data["category"]), {"11", "15"})
        self.assertIn("13", data["processing"])
        self.assertIn("910000000000000011", data["partners"])
        command = self.command()
        self.assertEqual(self.call("draft", command | {"state":"active"}).status_code, 422)
        self.assertEqual(self.call("draft", command | {"confirm_shop":"123"}).status_code, 403)
        self.assertEqual(self.call("draft", command, Origin="https://other.test").status_code, 403)
        self.assertEqual(self.call("draft", command, **{"X-Etsy-CSRF":""}).status_code, 403)
        self.assertFalse(self.fake.writes)
        result = self.call("draft", command)
        self.assertEqual(result.status_code, 200, result.text)
        receipt = result.json()
        self.assertEqual(receipt["status"], "verified")
        self.assertEqual(receipt["verified_revision"], 1)
        self.assertEqual(receipt["source"], "stored")
        self.assertTrue(receipt["checked_at"])
        remote = receipt["remote_id"]
        self.assertIsInstance(remote, str)
        self.assertGreater(int(remote), 2**53)
        product, = self.fake.inventory[remote]["products"]
        self.assertEqual(product["offerings"][0]["price"], dict(amount=2550, divisor=100,currency_code="USD"))
        self.assertEqual(product["offerings"][0]["quantity"], 3)
        self.assertTrue(product["sku"].startswith("SKU-"))
        self.assertEqual([r["alt_text"] for r in self.fake.images[remote]], ["Seller photo 1","Seller photo 2"])
        self.assertEqual([r["rank"] for r in receipt["photos"]], [1,2])
        self.assertEqual(self.fake.attributes[remote]["31"]["value_ids"], [32])
        writes = self.fake.writes[:]
        self.assertEqual(self.call("draft", command).json(), receipt)
        self.assertEqual(self.call("draft", command | {"revision":2}).status_code, 409)
        repeat = self.call("draft", self.command()).json()
        self.assertEqual(repeat["remote_id"], remote)
        self.assertEqual(repeat["status"], "verified")
        self.assertEqual(self.fake.writes, writes)
        fresh = self.call("reconcile").json()
        self.assertEqual(fresh["source"], "fresh_read")
        self.assertTrue(fresh["observed_at"])
        self.assertEqual(fresh["checked_at"], receipt["checked_at"])

    def test_read_only_oauth_reenable_requires_new_consent(self):
        with patch.dict(os.environ, ETSY_DRAFT_WRITES="false"):
            status = self.login()
            self.assertFalse(status["writable"])
            self.assertEqual(set(status["scopes"]), etsy.READ_SCOPES)
        self.assertFalse(self.client.get("/api/etsy/status").json()["writable"])
        self.save()
        self.assertIsNone(self.preflight()["fingerprint"])
        self.assertTrue(self.login()["writable"])
        self.assertFalse(self.fake.writes)

    def test_oauth_expiry_bad_state_denial_replay_and_wrong_destination(self):
        first = self.begin()
        denial = self.callback(first, error="access_denied", error_description=CODE)
        self.assertEqual(denial.status_code, 403)
        self.assertNotIn(CODE, denial.text)
        self.assertEqual(self.callback(first, code=CODE).status_code, 403)
        self.assertEqual(self.callback(self.begin() | {"state":"wrong"}, code=CODE).status_code, 403)
        expired = self.begin()
        next(iter(etsy.pending_grants.values()))["expires"] = time.time()-1
        self.assertEqual(self.callback(expired, code=CODE).status_code, 403)
        self.assertIsNone(self.fake.token_form)
        self.login()
        for field,value in [("get_me_shop", "43"), ("owner", "84"), ("currency", "THB"), ("language", "th")]:
            with self.subTest(field=field), patch.object(self.fake, field, value):
                self.assertEqual(self.callback(self.begin(), code=CODE).status_code, 403)
        self.assertTrue(self.client.get("/api/etsy/status").json()["connected"])
        self.fake.scope = "shops_r listings_r listings_w listings_d"
        self.assertEqual(self.callback(self.begin(), code=CODE).status_code, 502)
        self.assertFalse(self.fake.writes)

    def test_disconnect_logout_expiry_and_shared_gate(self):
        self.login()
        pending = self.begin()
        public = TestClient(app.app, base_url=ORIGIN, headers={"Origin": ORIGIN})
        self.assertEqual(public.get("/api/etsy/status").status_code, 401)
        self.assertEqual(public.post("/api/auth/login",json={"password":ENV["APP_PASSWORD"]}).status_code, 200)
        self.assertFalse(public.get("/api/etsy/status").json()["connected"])
        self.assertEqual(public.post("/api/etsy/profiles",json={}).status_code, 403)
        self.assertEqual(self.call("disconnect").status_code, 200)
        self.assertEqual(self.callback(pending, code=CODE).status_code, 403)
        self.assertFalse(self.client.get("/api/etsy/status").json()["connected"])
        self.login()
        next(iter(etsy.sessions.values()))["expires"] = time.time()-1
        self.assertFalse(self.client.get("/api/etsy/status").json()["connected"])
        self.login()
        pending = self.begin()
        self.client.post("/api/auth/logout")
        self.client.post("/api/auth/login",json={"password":ENV["APP_PASSWORD"]})
        self.assertEqual(self.callback(pending, code=CODE).status_code, 403)
        self.assertFalse(self.client.get("/api/etsy/status").json()["connected"])
        self.assertFalse(self.fake.writes)

    def test_token_session_and_receipt_secrecy(self):
        log = logging.getLogger("httpx")
        with self.assertLogs(log, "DEBUG") as captured:
            result, _ = self.created()
        status = self.client.get("/api/etsy/status")
        self.assertNotIn("authorization", status.json())
        self.assertNotIn("verifier", status.json())
        self.assertNotIn("token", status.json())
        self.assertEqual(status.headers["cache-control"], "no-store")
        self.assertEqual(status.headers["referrer-policy"], "no-referrer")
        storage = b"".join(p.read_bytes() for p in db.DB_PATH.parent.glob("studio.db*"))
        logged = "\n".join(captured.output)
        for sentinel in (CODE, TOKEN, REFRESH, KEY, SECRET, self.fake.token_form["code_verifier"], self.csrf):
            self.assertNotIn(sentinel, status.text if sentinel != self.csrf else json.dumps(result))
            self.assertNotIn(sentinel, json.dumps(result))
            self.assertNotIn(sentinel, logged)
            self.assertNotIn(sentinel.encode(), storage)

    def test_duplicate_tabs_and_same_sku_are_locked_before_remote_write(self):
        self.login()
        draft = self.save()
        command = self.command()
        entered, release = threading.Event(), threading.Event()

        def pause(phase, request, path):
            if phase == "before" and path == "shops/42/listings":
                entered.set()
                self.assertTrue(release.wait(8))

        self.fake.hook = pause
        with ThreadPoolExecutor(max_workers=2) as pool:
            primary = pool.submit(self.call, "draft", command)
            try:
                self.assertTrue(entered.wait(8))
                repeated = self.call("draft", command)
                self.assertEqual(repeated.json()["status"], "running", repeated.text)
                self.assertEqual(self.call("draft", command | {"request_id":str(uuid4())}).status_code, 409)
                original = self.id
                self.id = str(uuid4())
                self.save(sku=draft["sku"])
                with self.subTest("same SKU, distinct product"):
                    self.assertEqual(self.call("draft", self.command()).status_code, 409)
                self.id = original
            finally:
                release.set()
            self.assertEqual(primary.result().json()["status"], "verified")
        self.assertEqual(self.fake.writes.count(("POST","shops/42/listings")), 1)

    def test_delayed_create_unknown_recovers_candidates_without_a_second_post(self):
        self.login()
        self.save()
        command = self.command()

        def timeout(phase, request, path):
            if phase == "after" and path == "shops/42/listings":
                raise httpx.ReadTimeout("synthetic failure details", request=request)

        self.fake.hook = timeout
        failure = self.call("draft", command)
        self.assertEqual(failure.status_code, 502, failure.text)
        self.assertNotIn("synthetic failure details", failure.text)
        self.assertEqual(self.call("receipt").json()["status"], "unknown")
        found = self.call("reconcile").json()
        self.assertEqual(found["candidates"], list(self.fake.listings))
        self.assertFalse(found["resume_possible"])
        self.assertEqual(self.call("preflight",{"revision":1,"resume":True}).status_code, 409)
        self.assertEqual(self.call("draft", command).json()["remote_id"], None)
        self.assertEqual(self.fake.writes, [("POST","shops/42/listings")])

    def test_429_create_is_not_replayed_and_has_a_retry_window(self):
        self.login()
        self.save()
        command = self.command()
        self.fake.hook = lambda phase,req,path: (
            httpx.Response(429, headers={"Retry-After":"60"}, text=TOKEN)
            if phase == "before" and path == "shops/42/listings" else None
        )
        failed = self.call("draft", command)
        self.assertEqual(failed.status_code, 429, failed.text)
        self.assertNotIn(TOKEN, failed.text)
        self.assertTrue(self.call("receipt").json()["next_eligible_at"])
        self.assertEqual(self.call("reconcile").status_code, 429)
        self.assertEqual(self.fake.writes, [("POST","shops/42/listings")])

    def test_crash_after_durable_id_then_reconnect_and_resume(self):
        self.login()
        self.save()
        command = self.command()

        class Crash(RuntimeError):
            pass

        def fail_read(phase, request, path):
            if phase == "read" and path.startswith("listings/"):
                raise Crash()

        self.fake.hook = fail_read
        with self.assertRaises(Crash):
            self.call("draft", command)
        persisted = self.call("receipt").json()
        self.assertEqual(persisted["remote_id"], next(iter(self.fake.listings)))
        self.assertEqual(persisted["status"], "running")
        self.fake.hook = None
        with closing(db.get_conn()) as conn, conn:
            conn.execute("UPDATE etsy_operations SET lease_until=0")
        etsy.sessions.clear()
        etsy.pending_grants.clear()
        self.assertEqual(self.call("reconcile").status_code, 403)
        self.login()
        self.assertTrue(self.call("reconcile").json()["resume_possible"])
        restored = self.call("draft", self.command(resume=True))
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["remote_id"], persisted["remote_id"])
        self.assertEqual(self.fake.writes.count(("POST","shops/42/listings")), 1)

    def test_second_photo_rejection_then_resume_only_missing(self):
        self.login()
        self.save()
        command = self.command()
        count = 0

        def reject(phase, request, path):
            nonlocal count
            if phase == "before" and path.endswith("/images"):
                count += 1
                if count == 2:
                    return httpx.Response(400, json={"error":"synthetic photo rejection"})
            return None

        self.fake.hook = reject
        failure = self.call("draft", command)
        self.assertEqual(failure.status_code, 502, failure.text)
        receipt = self.call("receipt").json()
        self.assertEqual(receipt["status"], "partial")
        self.assertEqual(len(receipt["photos"]), 1)
        first_image = receipt["photos"][0]["id"]
        self.assertTrue(self.call("reconcile").json()["resume_possible"])
        continued = self.call("draft", self.command(resume=True))
        self.assertEqual(continued.status_code, 200, continued.text)
        self.assertEqual(continued.json()["photos"][0]["id"], first_image)
        self.assertEqual(count, 3)
        self.assertEqual(self.fake.writes.count(("POST","shops/42/listings")), 1)

    def test_lost_image_response_with_unverified_identity_blocks_resume(self):
        self.login()
        self.save()
        command = self.command()

        def lost(phase, request, path):
            if phase == "after" and path.endswith("/images"):
                raise httpx.ReadTimeout("photo accepted, answer lost", request=request)

        self.fake.hook = lost
        self.assertEqual(self.call("draft", command).status_code, 502)
        self.assertEqual(self.call("receipt").json()["step"], "photo")
        diff = self.call("reconcile").json()
        self.assertEqual(diff["next_action"], "manual_review")
        self.assertFalse(diff["resume_possible"])
        self.assertEqual(len([item for item in self.fake.writes if item[1].endswith("/images")]), 1)

    def test_lost_inventory_response_after_acceptance_is_reconciled(self):
        self.login()
        self.save()
        command = self.command()

        def lost(phase, request, path):
            if phase == "after" and path.endswith("/inventory"):
                raise httpx.ReadTimeout("response lost", request=request)

        self.fake.hook = lost
        self.assertEqual(self.call("draft", command).status_code, 502)
        self.assertTrue(self.call("reconcile").json()["resume_possible"])
        self.fake.hook = None
        complete = self.call("draft", self.command(resume=True))
        self.assertEqual(complete.status_code, 200, complete.text)
        self.assertEqual(len([item for item in self.fake.writes if item[1].endswith("/inventory")]), 1)


    def test_private_update_inventory_attributes_alt_and_reorder(self):
        receipt, _ = self.created()
        lid = receipt["remote_id"]
        before = [p["listing_image_id"] for p in self.fake.images[lid]]
        local = self.client.get("/api/listings/"+self.id).json()
        photos = list(reversed(local["buyer_photos"]))
        photos[0]["alt"] = "New cover"
        profile = local["offer"]["etsy"]
        profile["attributes"][0]["values"] = [{"id":"33","label":"Black"}]
        self.save(revision=1, buyer_photos=photos, fields={"title":"Revised sculpture"},
                  offer={"price":"31.25","quantity":"7","etsy":profile})
        result = self.call("draft", self.command(2))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["remote_id"], lid)
        self.assertEqual(result.json()["verified_revision"], 2)
        self.assertEqual(self.fake.listings[lid]["title"], "Revised sculpture")
        self.assertEqual(self.fake.listings[lid]["quantity"], 7)
        self.assertEqual(self.fake.listings[lid]["price"]["amount"], 3125)
        self.assertEqual(self.fake.attributes[lid]["31"]["value_ids"], [33])
        self.assertEqual([row["listing_image_id"] for row in self.fake.images[lid]], before[::-1])
        self.assertEqual(self.fake.images[lid][0]["alt_text"], "New cover")
        self.assertEqual(self.fake.writes.count(("POST","shops/42/listings")), 1)

    def test_drift_review_is_bound_to_the_fresh_remote_read_and_active_items_are_immutable(self):
        receipt, _ = self.created()
        remote = self.fake.listings[receipt["remote_id"]]
        writes = self.fake.writes[:]
        remote["title"] = "External edit"
        check = self.call("reconcile").json()
        self.assertEqual(check["differences"], ["title"])
        self.assertEqual(check["source"], "fresh_read")
        self.assertEqual(check["checked_at"], receipt["checked_at"])
        read = self.preflight()
        self.assertIsNone(read["fingerprint"])
        stale = self.command(resolve_drift=True)
        remote["title"] = "Second external edit"
        self.assertEqual(self.call("draft", stale).status_code, 409)
        self.assertEqual(self.fake.writes, writes)
        resolved = self.call("draft",self.command(resolve_drift=True))
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(remote["title"], "Small geometric sculpture")
        writes = self.fake.writes[:]
        remote["state"] = "active"
        self.assertEqual(self.call("preflight", {"revision":1,"resolve_drift":True}).status_code, 409)
        self.assertEqual(self.fake.writes, writes)

    def test_deleted_photo_restore_reuses_other_id_and_preserves_external_photos(self):
        receipt, _ = self.created()
        lid = receipt["remote_id"]
        old_cover = self.fake.images[lid].pop(0)
        kept = self.fake.images[lid][0]["listing_image_id"]
        self.assertEqual(self.preflight()["differences"], ["images"])
        repaired = self.call("draft",self.command(resolve_drift=True))
        self.assertEqual(repaired.status_code, 200, repaired.text)
        current = self.fake.images[lid]
        self.assertNotEqual(current[0]["listing_image_id"], old_cover["listing_image_id"])
        self.assertEqual(current[1]["listing_image_id"], kept)
        current.append(dict(listing_id=int(lid), listing_image_id=9001, rank=3, alt_text="External"))
        writes = self.fake.writes[:]
        self.assertEqual(self.call("preflight", {"revision":1,"resolve_drift":True}).status_code, 409)
        self.assertEqual(self.fake.writes, writes)
        self.assertEqual(current[-1]["listing_image_id"], 9001)

    def test_stale_offer_retired_ids_and_owner_change_stop_before_writes(self):
        self.login()
        self.save()
        stale = self.command()
        self.save(revision=1, offer={"price":"30.10"})
        self.assertEqual(self.call("draft", stale).status_code, 409)
        with patch.object(self.fake,"shipping_id",42):
            self.assertEqual(self.call("preflight", {"revision":2}).status_code, 422)
        with patch.object(self.fake,"owner","84"):
            self.assertEqual(self.call("preflight", {"revision":2}).status_code, 403)
        self.assertFalse(self.client.get("/api/etsy/status").json()["connected"])
        self.assertFalse(self.fake.writes)

    def test_sticky_simulation_and_test_sku_cannot_send(self):
        self.login()
        self.save(simulation=True)
        self.save(revision=1, simulation=False)
        self.assertEqual(self.call("preflight", {"revision":2}).status_code, 409)
        self.id = str(uuid4())
        self.save(sku="TEST-DRAFT-2", simulation=False)
        self.assertEqual(self.call("preflight", {"revision":1}).status_code, 409)
        self.assertFalse(self.fake.writes)

    def test_access_revoked_after_first_photo_stops_writes_and_preserves_receipt(self):
        self.login()
        self.save()
        command = self.command()

        def revoked(phase, request, path):
            if phase == "read" and self.fake.images and any(self.fake.images.values()):
                return httpx.Response(401, text=TOKEN)

        self.fake.hook = revoked
        failed = self.call("draft", command)
        self.assertEqual(failed.status_code, 403, failed.text)
        self.assertFalse(self.client.get("/api/etsy/status").json()["connected"])
        self.assertEqual(len([p for p in self.fake.writes if p[1].endswith("/images")]),1)
        self.fake.hook = None
        self.login()
        self.assertTrue(self.call("reconcile").json()["resume_possible"])
        done = self.call("draft", self.command(resume=True))
        self.assertEqual(done.status_code, 200, done.text)

    def test_approval_and_digest_rechecked_before_next_write(self):
        self.login()
        draft = self.save()
        command = self.command()

        def review_changed(phase, request, path):
            if phase == "after" and path.endswith("/inventory"):
                db.update_review(draft["buyer_photos"][0]["image_id"], review_status="rejected")

        self.fake.hook = review_changed
        failed = self.call("draft", command)
        self.assertEqual(failed.status_code, 422, failed.text)
        self.assertEqual(self.call("receipt").json()["status"], "partial")
        self.assertEqual(len(self.fake.writes), 2)
        db.update_review(draft["buyer_photos"][0]["image_id"], review_status="approved")
        (db.OUTPUTS_DIR/draft["buyer_photos"][0]["image_id"]).write_bytes(b"Changed")
        self.assertEqual(self.call("preflight", {"revision":1,"resume":True}).status_code, 409)
        self.assertEqual(len(self.fake.writes), 2)

    def test_live_transport_cannot_be_enabled_by_config(self):
        with patch.object(etsy,"transport",None):
            status = self.client.get("/api/etsy/status").json()
            self.assertEqual((status["configured"],status["writable"]),(False,False))
            self.assertEqual(self.client.post("/api/etsy/connect", follow_redirects=False).status_code, 403)
        self.assertFalse(self.fake.writes)

    def test_legacy_lock_survives_schema_migration_and_needs_manual_review(self):
        self.login()
        self.save()
        with closing(db.get_conn()) as conn, conn:
            conn.execute("DROP TABLE etsy_operations")
            conn.execute("DROP INDEX idx_etsy_attempts_remote")
            conn.execute("INSERT INTO etsy_attempts VALUES (?,?,?,?,?,?,?)",
                         (SHOP,self.id,1,"legacy-sku","891","verified",etsy.iso_time()))
        db.init_db()
        db.init_db()
        status = self.call("receipt").json()
        self.assertEqual(status["status"], "legacy_review")
        self.assertEqual(status["remote_id"], "891")
        self.assertEqual(self.call("preflight", {"revision":1}).status_code, 409)
        self.assertFalse(self.fake.writes)

    def test_reads_retry_once_and_no_get_route_mutates(self):
        self.login()
        self.save()
        tries = 0

        def retry(phase, request, path):
            nonlocal tries
            if phase == "read" and path == "users/me":
                tries += 1
                if tries == 1:
                    return httpx.Response(429, headers={"Retry-After":"0"})
            return None

        self.fake.hook = retry
        self.assertEqual(self.call("profiles").status_code, 200)
        self.assertEqual(tries, 2)
        self.assertEqual(self.client.get("/api/etsy/"+self.id+"/draft").status_code, 405)
        self.assertFalse(self.fake.writes)


    def test_owner_selected_candidate_binds_with_reads_only_then_resumes(self):
        self.login()
        self.save()
        command = self.command()

        def lost(phase, request, path):
            if phase == "after" and path == "shops/42/listings":
                raise httpx.ReadTimeout("accepted, answer lost", request=request)

        self.fake.hook = lost
        self.assertEqual(self.call("draft", command).status_code, 502)
        candidate, = self.call("reconcile").json()["candidates"]
        payload = dict(revision=1, remote_id=candidate, confirm_shop=SHOP, confirm_binding=True)
        self.assertEqual(self.call("bind", payload | {"confirm_binding":False}).status_code, 403)
        self.assertEqual(self.call("bind", payload | {"remote_id":"911"}).status_code, 409)
        self.fake.listings[candidate]["state"] = "active"
        self.assertEqual(self.call("bind", payload).status_code, 409)
        self.fake.listings[candidate]["state"] = "draft"
        bound = self.call("bind",payload)
        self.assertEqual(bound.status_code, 200, bound.text)
        self.assertEqual(bound.json()["status"], "partial")
        self.assertTrue(bound.json()["candidate_bound_at"])
        self.assertEqual(self.fake.writes, [("POST","shops/42/listings")])
        self.assertEqual(self.call("bind",payload).status_code, 409)
        self.assertTrue(self.call("reconcile").json()["resume_possible"])
        resumed = self.call("draft",self.command(resume=True))
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(resumed.json()["remote_id"], candidate)
        self.assertEqual(self.fake.writes.count(("POST","shops/42/listings")), 1)

    def test_unsupported_required_taxonomy_and_partner_selections_are_blocked(self):
        self.login()
        draft = self.save()
        profile = draft["offer"]["etsy"]
        profile["attributes"] = []
        self.save(revision=1, offer={"etsy":profile})
        self.assertEqual(self.call("preflight", {"revision":2}).status_code, 422)
        profile["partners"] = [{"id":"910000000000000011","label":"Mock Partner"}]
        self.save(revision=2, offer={"etsy":profile})
        self.assertEqual(self.call("preflight", {"revision":3}).status_code, 422)
        self.assertFalse(self.fake.writes)


    def test_write_flag_pause_invalidates_preview_and_zero_stock_is_update_only(self):
        self.login()
        self.save(offer={"quantity":"0"})
        self.assertEqual(self.call("preflight", {"revision":1}).status_code, 422)
        self.save(revision=1, offer={"quantity":"2"})
        paused = self.command(2)
        with patch.dict(os.environ, ETSY_DRAFT_WRITES="false"):
            self.assertEqual(self.call("draft", paused).status_code, 403)
        self.assertEqual(self.call("draft", paused).status_code, 409)
        self.assertFalse(self.fake.writes)
        created = self.call("draft",self.command(2))
        self.assertEqual(created.status_code, 200, created.text)
        lid = created.json()["remote_id"]
        self.save(revision=2, offer={"quantity":"0"})
        updated = self.call("draft",self.command(3))
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["remote_id"], lid)
        self.assertEqual(self.fake.listings[lid]["quantity"], 0)
        self.assertEqual(self.fake.listings[lid]["state"], "draft")
