"""Offline tests. Use a temporary database and no external accounts."""
import gc
import json
import os
import tempfile
import unittest
import uuid
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient


class ListingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        directory = cls.stack.enter_context(tempfile.TemporaryDirectory())
        cls.stack.enter_context(patch.dict(os.environ, DATA_DIR=directory, LISTING_PROVIDER="google", APP_PASSWORD="", ERANK_ACCESS_TOKEN="", ERANK_VIA_CHATGPT="",
                                          SESSION_SECRET="test-only", ERANK_REDIRECT_URI="http://testserver/api/listings/callback"))
        import app
        cls.app = app
        cls.client = cls.stack.enter_context(TestClient(app.app))
        cls.addClassCleanup(gc.collect)

    def setUp(self):
        self.path = "/api/listings/" + str(uuid.uuid4())
        self.fields = dict(title="Teak Elephant Figurine", tags=["teak elephant", "wooden animal figure"],
                           description="A teak elephant.")
        self.data = dict(name="Teak elephant", facts="ไม้สัก", fields=self.fields)

    def test_keyword_history_paging_isolation_and_legacy_lock(self):
        locked = ["teak elephant"]
        data = dict(self.data, locked_tags=locked, evidence={"keywords":[
            {"phrase":"lost tag", "searches":"45", "checked_on":"2026-12-19"}]})
        put = lambda payload: self.client.put(self.path, json=payload)
        self.assertEqual(put(data).status_code, 200)
        self.assertEqual(put(dict(self.data,revision=1,fields=dict(self.fields,tags=["other"]))).status_code,409)
        for invalid in (["other"], locked*2):
            self.assertEqual(put(dict(data,revision=1,locked_tags=invalid)).status_code,422)
        for n in range(1,21):
            self.assertEqual(put(dict(self.data, revision=n)).status_code,200)
        current = self.client.get(self.path).json()
        self.assertEqual(current["locked_tags"], locked)
        self.assertEqual(put(dict(current, locked_tags=[],fields=dict(self.fields,tags=["other"]))).status_code,200)
        first = self.client.get(self.path+"/keywords").json()
        self.assertEqual(first["before"],3)
        self.assertEqual(first["revisions"][0]["tags"],["other"])
        self.assertEqual(first["revisions"][0]["locked"],[])
        second = self.client.get(self.path+"/keywords?before=3").json()
        self.assertIsNone(second["before"])
        self.assertEqual(second["revisions"][-1]["rows"][0]["searches"],"45")
        self.assertEqual(self.client.get("/api/listings/"+str(uuid.uuid4())+"/keywords").json()["revisions"],[])

    def test_suggest_tags_keeps_locks_when_model_omits_them(self):
        import listings
        client = Mock()
        proposed = dict(self.fields, tags=[f"option {i}" for i in range(13)],
                        questions=[], explanations=[])
        client.interactions.create.return_value.output_text = json.dumps(proposed)
        req = listings.WriteRequest(name="Elephant", facts="Teak", target="tags",
                                    current=self.fields, locked_tags=["teak elephant"])
        result = listings.write_copy(req, client)
        self.assertEqual(len(result.tags),13)
        self.assertIn("teak elephant", result.tags)

    def test_locked_selection_all_strategies(self):
        import listings, research
        choices = [listings.IntentChoice(phrase=f"animal {i}", intent="Product", family=str(i),
                   reason="Test", fit="Seller", decision="Core") for i in range(16)]
        rows = {c.phrase:research.Keyword(phrase=c.phrase) for c in choices}
        for strategy in ("Original","Demand","Commercial","Balanced","Breadth"):
            chosen = listings.select_intents(choices,set(rows),rows,strategy,locked=["Animal 15"])
            self.assertEqual(len(set(chosen)),13)
            self.assertIn("animal 15",chosen)
        self.assertEqual(listings.select_intents(choices,set(rows),locked=["unsupported"]),[])

    def buyer_draft(self):
        db = self.app.db
        files = [uuid.uuid4().hex + ".png" for _ in range(3)]
        for file in files:
            (db.OUTPUTS_DIR / file).write_bytes(file.encode())
            db.create_image_record(file, 100, 100, "test", "upload")
            db.update_review(file, review_status="approved")
        offer = dict(price="48.00", currency="USD", quantity="1", category="11 · Figurines",
                     shipping="12 · Thailand", processing="13 · Ready", returns="14 · No returns",
                     maker="i_did", made="2020_2026", renewal="Manual", reviewed=True)
        self.data.update(offer=offer, sku=uuid.uuid4().hex, photo_ids=files,
                         buyer_photos=[dict(image_id=f, original=True, alt="Photo "+str(i))
                                       for i, f in enumerate(reversed(files))])
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 200)
        return files

    def test_rc22_google_sdk_loopback(self):
        """Keep Client.send intact. A mocked send bypasses the closed-client check."""
        import base64
        import io
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from PIL import Image, ImageDraw

        def png(image):
            buf = io.BytesIO()
            image.save(buf, "PNG")
            return buf.getvalue()

        img = Image.new("RGBA", (800, 800))
        ImageDraw.Draw(img).ellipse((180, 180, 620, 620), fill="red")
        upload = self.client.post("/api/upload", data={"preserve_alpha": "true"},
                                  files={"file": ("circle.png", png(img), "image/png")})
        image_id = upload.json()["image_id"]
        plate = base64.b64encode(png(Image.new("RGB", img.size, "green"))).decode()
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, body["model"], self.headers.get("Api-Revision")))
                if status == 200:
                    if operation == "preset":
                        content = dict(type="image", mime_type="image/png", data=plate)
                    else:
                        raw = (dict(observations=[dict(photo=1, detail="Red circle")], question="Size?")
                               if operation == "observe" else
                               dict(title=dict(value="Blue cup", sources=["facts.includes"]), questions=[]))
                        content = dict(type="text", text=json.dumps(raw))
                    reply = dict(id="loopback", status="completed",
                                 steps=[dict(type="model_output", content=[content])])
                else:
                    reply = dict(error=dict(code=status, message="private test message", status="UNAVAILABLE"))
                payload = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        constructor = self.app.genai.Client

        def local(**kwargs):
            kwargs["http_options"]["base_url"] = f"http://127.0.0.1:{server.server_port}"
            return constructor(**kwargs)

        preset = dict(target="preset", preset="clean_studio", photo_ids=[image_id],
                      rect=dict(x=.1, y=.1, width=.8, height=.8), confirmed=True, model=self.app.IMAGE_MODEL)
        observe = dict(target="observe", photo_ids=[image_id], model="gemini-4-hydrogen")
        quick = dict(target="quick", field="title", facts=dict(includes="Blue cup"),
                     confirmed=True, model="gemini-4-hydrogen")
        # A Mock factory would hold a reference to its return value and hide the bug.
        with patch.object(self.app, "load_api_key", return_value="offline"), \
                patch.object(self.app.genai, "Client", new=local), \
                patch.dict(os.environ, NO_PROXY="127.0.0.1"):
            for spec, status in [(preset, 200), (observe, 200), (quick, 200), (preset, 503)]:
                operation = spec["target"]
                with self.subTest(operation=operation, status=status):
                    before = len(calls)
                    res = self.client.post("/api/listings/generate", json=dict(spec, paid=True))
                    self.assertEqual(len(calls), before + 1, res.text[:220])
                    self.assertEqual(res.status_code, status, res.text[:220])
                    receipt = self.receipt_for(res)
                    if status != 200:
                        self.assertEqual(receipt["http_status"], status)
                        self.assertNotIn("private test message", res.text)
                        continue
                    self.assertEqual(receipt["provider_id"], "loopback")
                    if operation == "preset":
                        self.assertEqual(calls[-1], ("/v1beta/interactions", self.app.IMAGE_MODEL, "2026-05-20"))
                        with Image.open(self.app.db.OUTPUTS_DIR/res.json()["image_id"]) as result:
                            self.assertEqual(result.getpixel((0, 0)), (0, 128, 0))
                            self.assertEqual(result.getpixel((400, 400)), (255, 0, 0))
                    elif operation == "quick":
                        self.assertEqual(res.json()["changes"]["title"], "Blue cup")
                    else:
                        self.assertEqual(res.json()["observations"][0]["detail"], "Red circle")

    def test_v13_helium_replay(self):
        import studio_writer as w
        case = json.loads(Path(__file__).with_name("qa").joinpath("r1/helium_v12.json").read_text())
        facts, raw = case["facts"], case["raw"]
        snap = dict(options=dict(target="all"), revision=7, evidence=facts)
        result = w.proposal(snap, raw)
        fields = result["changes"]
        self.assertFalse(result["warnings"])
        self.assertEqual(fields["title"], raw["title"]["value"])
        self.assertTrue(fields["description"].startswith("Between two pale tusks,"))
        self.assertEqual(fields["description"].count("curls inward"), 1)
        self.assertIn("at the tip", fields["description"])
        self.assertIn("medium and dark brown wood grain", fields["description"])
        self.assertEqual(len(set(map(w.semantic_terms, fields["tags"]))), 13)
        self.assertEqual(fields["description"], w.selected_description(
            result, [p["id"] for p in result["parts"]], facts, ""))
        self.assertFalse(w.warnings_for(fields["description"], facts))
        current = "The elephant stands on four legs."
        appended = w.selected_description(result, ["facts.visual"], facts, current)
        self.assertEqual(appended, current + "\n\nDetail: The surface shows medium and dark brown wood grain.")
        self.assertEqual(appended, w.selected_description(result, ["facts.visual"], facts, appended))
        self.assertIn("reason to choose", w.request("all", facts)["input"][0]["text"])
        raw["description"]["value"] += " Includes a brass base."
        unsafe = w.proposal(snap, raw)
        self.assertIn("description", unsafe["warnings"])
        self.assertIn("brass base", unsafe["changes"]["description"])

    def test_v13_feature_is_not_an_accessory(self):
        import studio_writer as w
        facts = {"facts.includes":"Carved wooden elephant",
                 "facts.visual":"The trunk curls inward."}
        title = "Carved wooden elephant with curled trunk"
        self.assertFalse(w.warnings_for(title, facts, title=True))
        for text in (title+" and a base", title.replace("with", "comes with"),
                     title.replace("trunk", "tail"), title.replace("with", "includes")):
            self.assertTrue(w.warnings_for(text, facts, title=True), text)
        for visual in ("The trunk hangs down.", "The trunk curls inward. No tusks."):
            self.assertTrue(w.warnings_for(title, {**facts,"facts.visual": visual}, title=True))
        facts.update({"facts.condition":"Unpainted.", "facts.finish":"Unpainted",
                      "facts.care":"Keep dry.", "facts.excludes":"Stand"})
        sections = w.description_sections("A carved wooden elephant.", facts)
        self.assertEqual(sum("Unpainted" in s for s in sections.values()), 1)
        self.assertIn("facts.care", sections)
        self.assertIn("facts.excludes", sections)

    def test_v13_reasoning_scope(self):
        import listings, httpx
        with patch.dict(os.environ, OPENROUTER_API_KEY="test-only"), patch.object(listings.httpx, "post") as send:
            send.return_value = httpx.Response(200, json={"choices":[
                {"finish_reason":"stop", "message":{"content":"OK"}}]})
            for model, copy in [("google/gemini-helium",False), ("google/gemini-4-neon",True)]:
                listings.routed_text(model, [{"type":"text","text":"test"}], None, 30, listing_copy=copy)
                self.assertNotIn("reasoning", send.call_args.kwargs["json"])

    def test_v12_grounded_copy_and_diversity(self):
        import studio_writer as w
        fixture = Path(__file__).parent / "qa/r1/rc21.json"
        facts = json.loads(fixture.read_text("utf8"))["facts"]
        refs = ["facts.color", "facts.includes", "facts.material", "facts.visual"]
        tags = ["wooden elephant", "elephant figurine", "carved elephant", "brown elephant",
                "trunk down elephant", "standing elephant", "tusked elephant", "wood grain elephant",
                "wood carving", "animal figurine", "carved animal", "elephant decor"]
        opening = ("Two pale tusks flank the hanging trunk on this carved wooden elephant, contrasting "
                   "with the medium and dark brown wood grain across the surface. Dark carved lines "
                   "outline the eye and ear, and diagonal grooves mark the front legs.")
        raw = dict(title=dict(value="Carved Wooden Elephant, Brown, Curled Trunk, 13.3 cm High",
                              sources=refs + ["facts.size"]),
                   description=dict(value=opening, sources=refs),
                   tags=dict(value=tags, sources=refs), questions=[])
        snap = dict(options={"target": "all"}, revision=1, evidence=facts)
        before = json.dumps(raw)
        result = w.proposal(snap, raw)
        self.assertEqual(before, json.dumps(raw))
        self.assertEqual(result, w.proposal(snap, raw))
        self.assertFalse(result["warnings"])
        fields = result["changes"]
        self.assertIn("Elephant Figurine", fields["title"])
        self.assertEqual(fields["description"].count("between two pale tusks"), 1)
        self.assertLess(len(fields["description"].split(". ")[0].split()), 19)
        self.assertEqual(fields["description"], w.selected_description(
            result, [p["id"] for p in result["parts"]], facts, ""))
        self.assertEqual(len(set(map(w.semantic_terms, fields["tags"]))), 13)
        self.assertEqual(tags[:2], fields["tags"][:2])
        self.assertLessEqual(sum("elephant" in t for t in fields["tags"]),5)
        self.assertTrue(all(len(t)<=20 for t in fields["tags"]))
        self.assertNotIn("brown wood decor", w.category_phrases(dict(facts, **{"facts.excludes":"brown"})))
        self.assertEqual(tags, w.diversify_tags(tags, {"facts.includes":"Unlisted item"}))
        self.assertEqual(tags, w.diversify_tags(tags, {"facts.includes":"Carved wooden elephant with a stand"}))
        raw["description"]["value"] += " Includes a brass base."
        unsafe = w.proposal(snap, raw)
        self.assertIn("description",unsafe["warnings"])
        self.assertIn("brass base",unsafe["changes"]["description"])

    def test_studio_shadow_supports_and_unchanged_subject(self):
        from PIL import Image, ImageDraw
        import studio_photos as ph
        mask = Image.new("L",(600,600),0)
        draw = ImageDraw.Draw(mask)
        draw.rectangle((100,80,499,330),fill=255)
        draw.rectangle((100,330,160,495),fill=255)
        draw.rectangle((439,330,499,455),fill=255)
        subject = Image.new("RGB",mask.size,"red")
        background = Image.new("RGB",mask.size,(200,200,200))
        studio = ph.composite(subject,background,dict(preset_id="clean_studio",framing="original"),mask)
        for x,y in [(130,495),(470,455)]:
            self.assertEqual(studio.getpixel((x,y)),(255,0,0))
            self.assertLess(studio.getpixel((x,y+2))[0],170)
            self.assertGreater(studio.getpixel((x,y+30))[0],studio.getpixel((x,y+2))[0])
        for pos in [(300,50),(92,199),(0,0)]:
            self.assertEqual(studio.getpixel(pos),(200,200,200))
        lifestyle = ph.composite(subject,background,dict(preset_id="lifestyle",framing="original"),mask)
        self.assertEqual(lifestyle.getpixel((130,497)),(200,200,200))
        self.assertEqual(background.getpixel((130,497)),(200,200,200))
        self.assertEqual(ph.contact_shadow(lifestyle.copy(),mask).tobytes(),studio.tobytes())

    def test_saved_studio_never_dispatches_paid_image(self):
        import studio_generation as gen
        from PIL import Image
        from fastapi import HTTPException, Response
        import io
        img = Image.new("RGBA",(600,600),(0,0,0,0))
        img.paste((255,0,0,255),(150,100,450,470))
        buf = io.BytesIO()
        img.save(buf,"PNG")
        previous = Mock()
        previous.read_bytes.return_value = buf.getvalue()
        rows = {"prev.png": dict(operation="generate",review_status="pending",
                                 parent_id="in.png", prompt=gen.photos.LEGACY_STUDIO),
                "in.png": dict(operation="upload")}
        req = gen.Request(target="preset",preset="clean_studio",saved_studio="prev.png",
                          photo_ids=["in.png"],model="local",paid=False,confirmed=True,
                          rect=dict(x=.1,y=.1,width=.8,height=.8))
        provider = Mock(side_effect=AssertionError("Unexpected dispatch"))
        save = Mock(return_value=dict(image_id="out.png",product_id="demo"))
        def run():
            return gen.generate(req,Response(),lambda _:previous,provider,save,Mock(),"remote",.04)
        with patch.object(gen.db,"get_image_record",side_effect=rows.get), patch.object(
                gen.db,"create_image_record",side_effect=lambda **kw:kw):
            result=run()
            self.assertEqual(result["estimated_cost_usd"],0)
            self.assertEqual(result["operation"],"edit")
            req.paid=True
            with self.assertRaises(HTTPException):
                run()
            req.paid=False
            rows["prev.png"]["parent_id"]="other.png"
            with self.assertRaises(HTTPException):
                run()
            req.preset="lifestyle"
            with self.assertRaises(HTTPException):
                run()
            provider.assert_not_called()

    def test_rc21_elephant_copy(self):
        import studio_writer as w
        row=json.loads((Path(__file__).parent/"qa/r1/rc21.json").read_text("utf8"))
        f=row["facts"]
        snap=dict(options={"target":"all"},revision=0,evidence=f)
        result=w.proposal(snap,row["raw"])
        self.assertEqual(result["warnings"],{})
        tags=result["changes"]["tags"]
        self.assertEqual(len(set(map(w.semantic_terms,tags))),13)
        self.assertTrue(all(len(t)<=20 for t in tags))
        self.assertEqual(result["tag_shortfall"],0)
        self.assertEqual(tags,w.proposal(snap,row["raw"])["changes"]["tags"])
        text=result["changes"]["description"]
        self.assertEqual(text.count("13.3 cm"),1)
        self.assertIn("5.24 in",text)
        self.assertEqual(text,w.selected_description(result,[part["id"] for part in result["parts"]],f,""))
        self.assertNotIn("facts.size",w.description_sections(text,f))
        self.assertNotIn("wood grain decor",w.category_phrases({k:v for k,v in f.items() if k!="facts.visual"}))
        for extra in (" with its own display stand.", " with two ivory tusks.", " with a gift box.", " crafted in teak.", " with its wood grain contrasting against a brass stand."):
            self.assertTrue(w.warnings_for(row["raw"]["description"]["value"]+extra,f),extra)
        row["raw"]["description"]["value"]+=" Made of teak."
        flagged=w.proposal(snap,row["raw"])
        self.assertIn("description",flagged["warnings"])
        self.assertIn("Dimensions:",flagged["changes"]["description"])
        self.assertTrue(flagged["parts"][0]["warnings"])
        self.assertFalse(next(p["warnings"] for p in flagged["parts"] if p["id"]=="facts.size"))
        short=w.proposal(dict(options=dict(target="tags"),revision=0,evidence={"facts.includes":"Blue cup"}),
                         dict(tags=dict(value=["blue cup"],sources=["facts.includes"]),questions=[]))
        self.assertGreater(short["tag_shortfall"],0)

    def receipt_for(self,r):
        from contextlib import closing
        with closing(self.app.db.get_conn()) as conn:
            row=conn.execute("select receipt from generation_receipts where id=?",
                             (r.headers["X-Studio-Request"],)).fetchone()
        return json.loads(row[0])

    def test_rc21_router_receipts(self):
        import listings, httpx
        model="google/gemini-helium"
        body=dict(target="quick",field="title",facts=dict(includes="Blue cup"),model=model,confirmed=True,paid=True)
        raw=json.dumps(dict(title=dict(value="Blue cup",sources=["facts.includes"]),questions=[]))
        obj=dict(id="gen-123",usage=dict(cost=.003,prompt_tokens=100,completion_tokens=25,total_tokens=125),
                 choices=[dict(message=dict(content=raw),finish_reason="stop")])
        def send():
            return self.client.post("/api/listings/generate",json=body,headers={"X-Studio-Model":model})
        with patch.dict(os.environ,OPENROUTER_API_KEY="qa-only"),patch.object(listings.httpx,"post") as remote:
            remote.return_value=httpx.Response(200,json=obj)
            res=send()
            self.assertEqual(res.status_code,200,res.text)
            self.assertEqual(remote.call_args.kwargs["json"]["reasoning"], {"effort":"minimal"})
            self.assertEqual(res.json()["contract"], 13)
            usage=self.receipt_for(res)
            self.assertEqual(usage,json.loads(res.headers["X-Studio-Usage"]))
            self.assertEqual([usage[k] for k in ("cost_usd","input_tokens","output_tokens","total_tokens","provider_id")],[.003,100,25,125,"gen-123"])
            self.assertNotIn("Blue cup",json.dumps(usage))
            obj["choices"][0]["message"]["content"]="not-json"
            remote.return_value=httpx.Response(200,json=obj)
            bad=send()
            self.assertEqual(bad.status_code,502)
            self.assertEqual(self.receipt_for(bad)["cost_usd"],.003)
            remote.return_value=httpx.Response(429,json={"error":"private upstream data"})
            denied=send()
            self.assertEqual(denied.status_code,429)
            self.assertNotIn("private",denied.text)
            self.assertIsNone(self.receipt_for(denied)["cost_usd"])
            self.assertEqual(remote.call_count,3)

    def test_rc21_clean_studio_contract_and_failures(self):
        import io
        from types import SimpleNamespace
        from PIL import Image,ImageDraw
        import studio_photos
        def png(im):
            buf=io.BytesIO()
            im.save(buf,"PNG")
            return buf.getvalue()
        source=Image.new("RGBA",(800,800))
        ImageDraw.Draw(source).ellipse((200,200,600,600),fill="red")
        original=self.client.post("/api/upload",data={"preserve_alpha":"true"},files={"file":("original.png",png(source),"image/png")}).json()
        req=dict(target="preset",preset="clean_studio",photo_ids=[original["image_id"]],model=self.app.IMAGE_MODEL,
                 paid=True,confirmed=True,rect=dict(x=.1,y=.1,width=.8,height=.8))
        def send():
            return self.client.post("/api/listings/generate",json=req)
        with patch.object(self.app,"get_genai_client") as client:
            remote=client.return_value.interactions.create
            reply=SimpleNamespace(output_image=SimpleNamespace(data=png(Image.new("RGB",(1024,1024),"green"))),
                id="google-123",usage=SimpleNamespace(total_input_tokens=12,total_output_tokens=100,total_tokens=112))
            remote.return_value=reply
            result=send()
            self.assertEqual(result.status_code,200,result.text)
            client.assert_called_once_with(single_attempt=True)
            kwargs=remote.call_args.kwargs
            self.assertEqual(kwargs["response_modalities"],["text","image"])
            self.assertEqual(kwargs["generation_config"],{"thinking_level":"medium"})
            self.assertEqual(kwargs["response_format"]["image_size"],"1K")
            receipt=self.receipt_for(result)
            self.assertEqual(receipt["total_tokens"],112)
            self.assertIsNone(receipt["cost_usd"])
            self.assertGreater(receipt["estimate_usd"],0)
            with Image.open(self.app.db.OUTPUTS_DIR/result.json()["image_id"]) as im:
                self.assertEqual(im.getpixel((400,400)),(255,0,0))
                self.assertEqual(im.getpixel((0,0)),(0,128,0))
            with patch.object(studio_photos,"composite",side_effect=ValueError("private")):
                self.assertEqual(self.receipt_for(send())["stage"],"compositing")
            reply.steps=[SimpleNamespace(type="user_input",content=[SimpleNamespace(type="image",data=png(source))])]
            reply.output_image=None
            self.assertEqual(self.receipt_for(send())["stage"],"image extraction")
            error=RuntimeError("private provider message")
            error.code=429
            remote.side_effect=error
            res=send()
            self.assertEqual(res.status_code,429)
            self.assertEqual(self.receipt_for(res)["stage"],"provider")
            self.assertEqual(json.loads(res.headers["X-Studio-Usage"])["status"],"failed")
            self.assertNotIn("private",res.text)
            self.assertEqual(remote.call_count,4)

    def test_r1_ten_drafts_to_archive(self):
        import io, zipfile, hashlib
        from PIL import Image, ImageDraw
        import listings
        rows=json.loads((Path(__file__).parent/"qa/r1/sol_v9_v10.json").read_text("utf8"))
        self.assertEqual(len(rows),10)
        data=io.BytesIO()
        im=Image.new("RGB",(900,800),"white")
        ImageDraw.Draw(im).ellipse((200,150,700,650),fill="red")
        im.save(data,"PNG")
        image=self.client.post("/api/upload",files={"file":("sample.png",data.getvalue(),"image/png")}).json()["image_id"]
        db=self.app.db
        db.update_review(image,review_status="approved")
        url="/api/listings/generate"
        crop=self.client.post(url,json=dict(target="preset",preset="detail",photo_ids=[image],
            rect=dict(x=.1,y=.1,width=.8,height=.8),confirmed=True,model="local"))
        self.assertEqual(crop.status_code,200,crop.text)
        detail=crop.json()["image_id"]
        db.update_review(detail,review_status="approved")
        self.assertEqual((crop.json()["width"],crop.json()["height"]),(720,640))
        for row in rows:
            path="/api/listings/"+str(uuid.uuid4())
            facts={k.split(".",1)[1]:v for k,v in row["facts"].items()}
            with patch.object(listings,"routed_text",return_value=json.dumps(row["raw"])) as route, patch.object(self.app,"get_genai_client",side_effect=AssertionError):
                model="google/gemini-helium"
                r=self.client.post(url,json=dict(target="quick",model=model,paid=True,confirmed=True,facts=facts),
                                   headers={"X-Studio-Model":model})
                self.assertEqual(r.status_code,200,r.text)
                route.assert_called_once()
                self.assertEqual(route.call_args.args[0],model)
                self.assertEqual(json.loads(route.call_args.args[1][0]["text"].splitlines()[-1])["evidence"],row["facts"])
            z=r.json()
            self.assertEqual(z["warnings"],{})
            assembly=dict(target="assemble",confirmed=True,facts=facts,parts=z["parts"],selected=[p["id"] for p in z["parts"]])
            answer=self.client.post(url,json=assembly)
            self.assertEqual(answer.status_code,200,answer.text)
            self.assertEqual(answer.json()["description"],z["changes"]["description"])
            assembly["parts"][0]["warnings"]=["tamper"]
            self.assertEqual(self.client.post(url,json=assembly).status_code,422)
            offer=dict(price="48.00",currency="USD",quantity="1",category="11 · Figurines",
                       shipping="12 · Thailand",processing="13 · Ready",returns="14 · No returns",
                       maker="i_did",made="2020_2026",renewal="Manual",reviewed=True)
            sku=row["sku"]+"-V"+str(row["version"])
            draft=dict(name=sku,sku=sku,fields=z["changes"],facts="PRIVATE BRIEF",photo_ids=[image],
                       buyer_photos=[dict(image_id=image,original=True,alt="Synthetic original"),
                                     dict(image_id=detail,original=False,alt="Test crop")],offer=offer)
            saved=self.client.put(path,json=draft)
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(self.client.get(path).json()["fields"],z["changes"])
            pack=self.client.get(path+"/pack?revision=1")
            self.assertEqual(pack.status_code,200)
            with zipfile.ZipFile(io.BytesIO(pack.content)) as archive:
                manifest=json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["status"],"MANUAL-REVIEW",manifest["issues"])
                self.assertEqual(len(manifest["photos"]),2)
                for item in manifest["photos"]:
                    self.assertEqual(hashlib.sha256(archive.read("photos/"+item["file"])).hexdigest(),item["sha256"])
                self.assertIn(sku,archive.read("offer.csv").decode("utf-8-sig"))
                actual=archive.read("listing.txt").decode()
                self.assertEqual(actual,"\n\n".join([z["changes"]["title"],", ".join(z["changes"]["tags"]),z["changes"]["description"]]))
                self.assertNotIn("PRIVATE",actual)
            if os.getenv("STUDIO_TEST_EXPORTS"):
                (Path(os.environ["STUDIO_TEST_EXPORTS"])/(sku+".zip")).write_bytes(pack.content)

    def test_r1_preset_and_vision_routes(self):
        import io
        from PIL import Image,ImageDraw
        url="/api/listings/generate"
        ids=[]
        for color in ("red","blue"):
            buf=io.BytesIO()
            im=Image.new("RGB",(900,800),"white")
            ImageDraw.Draw(im).rectangle((210,140,690,650),fill=color)
            im.save(buf,"PNG")
            ids.append(self.client.post("/api/upload",files={"file":("photo.png",buf.getvalue(),"image/png")}).json()["image_id"])
        options=self.client.get("/api/listings/model-options").json()
        self.assertEqual(len(options["presets"]),6)
        with patch.object(self.app,"get_genai_client") as factory:
            result=self.client.post(url,json=dict(target="measure",photo_ids=ids[:1]))
            self.assertEqual(result.status_code,200,result.text)
            self.assertTrue(result.json()["observations"])
            factory.assert_not_called()
            msg=dict(target="observe",model="gemini-4-hydrogen",photo_ids=ids,paid=True)
            reply=factory.return_value.interactions.create
            reply.return_value.output_text=json.dumps(dict(observations=[dict(photo=2,detail="A blue square")],question="What is included?"))
            result=self.client.post(url,json=msg)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["observations"][0]["image_id"],ids[1])
            reply.assert_called_once()
            reply.reset_mock()
            plate=io.BytesIO()
            Image.new("RGB",(900,800),"green").save(plate,"PNG")
            for spec in options["presets"]:
                paid=spec["operation"]=="background"
                req=dict(target="preset",preset=spec["id"],photo_ids=ids[:len(spec["roles"])],paid=paid,
                         model=options["image_model"] if paid else "local",facts={"includes":"Square"},
                         context="Office",confirmed=True,rect=dict(x=.05,y=.05,width=.9,height=.9))
                with patch.object(self.app,"_extract_image_from_interaction",return_value=(plate.getvalue(),"","")):
                    bad=self.client.post(url,json=dict(req,confirmed=False))
                    self.assertEqual(bad.status_code,422)
                    self.assertEqual(self.client.post(url,json=dict(req,paid=not paid)).status_code,409)
                    reply.assert_not_called()
                    res=self.client.post(url,json=req)
                    self.assertEqual(res.status_code,200,res.text)
                    self.assertEqual(reply.call_count,int(paid))
                    reply.reset_mock()
                    with Image.open(self.app.db.OUTPUTS_DIR/res.json()["image_id"]) as output:
                        self.assertEqual(output.getpixel((output.width//2,output.height//2)),(255,0,0))
                        if paid:self.assertEqual(output.getpixel((0,0)),(0,128,0))

    def test_r1_no_fallback_or_retry(self):
        import listings
        url="/api/listings/generate"
        choice="anthropic/claude-sonnet-5.6"
        body=dict(target="quick",model=choice,paid=True,confirmed=True,facts={"includes":"Ceramic cup"})
        with patch.object(listings,"routed_text",side_effect=RuntimeError) as router,patch.object(self.app,"get_genai_client") as direct:
            self.assertEqual(self.client.post(url,json=body).status_code,409)
            self.assertEqual(self.client.post(url,json=body,headers={"X-Studio-Model":"chatgpt/gpt-6.2-sol"}).status_code,403)
            for change in (dict(confirmed=False),dict(facts={"includes":"Unknown"}),dict(photo_ids=["x"])):
                self.assertEqual(self.client.post(url,json=dict(body,**change),headers={"X-Studio-Model":choice}).status_code,422)
            router.assert_not_called()
            self.assertEqual(self.client.post(url,json=body,headers={"X-Studio-Model":choice}).status_code,502)
            router.assert_called_once()
            direct.assert_not_called()

    def test_shop_confirmed_visual_comparison(self):
        import studio_writer as w
        import shared
        refs = {
            "facts.includes": "Carved wooden elephant",
            "facts.visual": "The trunk hangs down and curls inward at the tip between two pale tusks. The surface shows medium and dark brown wood grain.",
            "facts.size": "13.3 cm high, 8.1 cm wide, 12.8 cm deep",
        }
        text = ("Two pale tusks flank the hanging trunk on this carved wooden elephant, "
                "contrasting with the medium and dark brown wood grain across the surface.")
        self.assertFalse(w.warnings_for(text, refs))
        for invalid in (text.replace("pale", "gold"), text.replace("Two", "Three"),
                        text.replace("trunk", "chain"), text.replace("grain","stand"),
                        text + " Comes with a matching base.", text + " Handmade in Thailand."):
            self.assertTrue(w.warnings_for(invalid,refs),invalid)
        self.assertTrue(w.warnings_for(text, {"facts.includes": refs["facts.includes"]}))
        flags = ["Confirm the contents and accessories."]
        result = dict(warnings=dict(description=flags, tags=["Check tags."]),
                      changes=dict(description=text), sources=dict(description=list(refs)),
                      parts=[dict(id="opening",text=text,sources=list(refs),warnings=flags)])
        job = dict(state="succeeded",evidence=refs,result=result,revision=1)
        result["changes"]["description"] += " With a gift box."
        shared.recheck_description(job)
        self.assertIn("description",result["warnings"])
        result["changes"]["description"] = text
        shared.recheck_description(job)
        self.assertEqual(result["warnings"], {"tags":["Check tags."]})
        self.assertEqual(result["changes"]["description"],text)

    def test_r1_semantic_controls(self):
        import studio_writer
        cases=json.loads((Path(__file__).parent/"qa/r1/controls.json").read_text("utf8"))
        replies=json.loads((Path(__file__).parent/"qa/r1/sol_v9_v10.json").read_text("utf8"))
        self.assertEqual(len(cases),20)
        for case in cases:
            facts=next(row["facts"] for row in replies if row["sku"]==case["sku"])
            warnings=studio_writer.warnings_for(case["text"],facts)
            self.assertEqual(bool(warnings),case["unsupported"],case["text"])

    def test_r1_direct_and_mask_guards(self):
        import io, listings
        from PIL import Image, ImageDraw
        url="/api/listings/generate"
        with patch.dict(os.environ,LISTING_PROVIDER="openrouter"),patch.object(listings,"routed_text") as router,patch.object(self.app,"get_genai_client") as direct:
            reply=direct.return_value.interactions.create
            reply.return_value.output_text=json.dumps(dict(title=dict(value="Blue cup",sources=["facts.includes"]),questions=[]))
            message=dict(target="quick",field="title",facts=dict(includes="Blue cup"),model="gemini-4-hydrogen",confirmed=True,paid=True)
            result=self.client.post(url,json=message,headers={"X-Studio-Model":"google-direct"})
            self.assertEqual(result.status_code,200,result.text)
            self.assertTrue(direct.call_args.kwargs["single_attempt"])
            self.assertEqual(result.json()["changes"],{"title":"Blue cup"})
            reply.assert_called_once()
            router.assert_not_called()
            buf=io.BytesIO()
            im=Image.new("RGBA",(880,880),(0,0,0,0))
            ImageDraw.Draw(im).ellipse((220,190,580,600),fill="red")
            im.save(buf,"PNG")
            item=self.client.post("/api/upload",data={"preserve_alpha":"true"},files={"file":("alpha.png",buf.getvalue(),"image/png")}).json()
            with Image.open(self.app.db.OUTPUTS_DIR/item["image_id"]) as img:
                self.assertEqual(img.getpixel((0,0))[3],0)
            direct.reset_mock()
            req=dict(target="preset",photo_ids=[item["image_id"]],model=self.app.IMAGE_MODEL,paid=True,confirmed=True)
            for bad in (dict(preset="match_scene"), dict(preset="lifestyle"),dict(preset="clean_studio"),
                        dict(preset="clean_studio",rect=dict(x=.6,y=0,width=.9,height=.9))):
                self.assertEqual(self.client.post(url,json=dict(req,**bad)).status_code,422)
            direct.assert_not_called()

    def test_buyer_gallery_pack_and_pin(self):
        import io
        import zipfile
        files = self.buyer_draft()
        db = self.app.db
        db.rename_image_record(files[0], "new_name")
        current = self.client.get(self.path).json()
        self.assertEqual(current["photo_ids"][0], "new_name.png")
        self.assertEqual(current["buyer_photos"][2]["image_id"], "new_name.png")
        pack = self.client.get(self.path+"/pack?revision=1")
        with zipfile.ZipFile(io.BytesIO(pack.content)) as z:
            self.assertEqual(z.read("photos/01.png"), files[-1].encode())
            self.assertNotIn(self.data["facts"], z.read("listing.txt").decode())
            self.assertEqual(json.loads(z.read("manifest.json"))["photos"][2]["alt"], "Photo 2")
        uri = self.path+"/rehearse?revision=1"
        self.assertFalse(self.client.post(uri).json()["sent"])
        db.update_review(files[2], review_status="rejected")
        self.assertEqual(self.client.post(uri).status_code, 422)
        (db.OUTPUTS_DIR/files[1]).write_bytes(b"changed")
        self.assertEqual(self.client.get(self.path+"/pack?revision=1").status_code, 409)
        self.assertEqual(self.client.put(self.path, json=current).status_code, 409)
        self.assertEqual(self.client.get(self.path).json()["revision"], 1)

    def test_no_duplicate_or_deleted_photos(self):
        files = self.buyer_draft()
        self.data["revision"] = 1
        self.data["buyer_photos"] *= 2
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 409)
        self.assertEqual(self.client.delete("/api/images/" + files[0]).status_code, 409)
        self.assertTrue(self.client.get(self.path).json()["buyer_photos"][2]["available"])
        # Simulate a legacy deletion outside the protected routes.
        with self.app.db.get_conn() as conn:
            conn.execute("DELETE FROM images WHERE id=?", (files[0],))
        self.assertIsNone(self.client.get(self.path).json()["buyer_photos"][2]["image_id"])
        self.assertEqual(self.client.post(self.path+"/rehearse?revision=1").status_code, 409)

    def test_simulation_fork_and_approval(self):
        files = self.buyer_draft()
        self.data.update(revision=1, simulation=True)
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 200)
        self.data.update(revision=2, simulation=False)
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 200)
        self.assertTrue(self.client.get(self.path).json()["simulation"])
        self.assertEqual(self.client.post(self.path+"/rehearse?revision=1").status_code, 409)

    def test_revisions_conflict_and_preserved_notes(self):
        self.assertEqual(self.client.put(self.path, json=self.data).json()["revision"], 1)
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 409)
        row = next(d for d in self.client.get("/api/listings").json()["drafts"] if self.path.endswith(d["id"]))
        self.assertEqual(row["source"], "Seller facts")
        self.data["revision"] = 1
        self.fields["tags"] = ["wooden elephant"]
        self.assertEqual(self.client.put(self.path, json=self.data).json()["revision"], 2)
        self.assertEqual(self.client.get(self.path).json()["fields"], self.fields)
        old = self.client.get(self.path + "?revision=1").json()
        self.assertEqual(old["facts"], "ไม้สัก")
        self.assertEqual(len(old["fields"]["tags"]), 2)

    def test_limits_and_blank_draft(self):
        for invalid in [dict(title="x"*141), dict(tags=["x"*21]), dict(tags=["one", " ONE "]),
                        dict(tags=[str(i) for i in range(14)]), dict(tags=["one,two"])]:
            r = self.client.put(self.path, json={**self.data, "fields": {**self.fields, **invalid}})
            self.assertEqual(r.status_code, 422)
        self.assertEqual(self.client.put(self.path, json={**self.data, "fields": dict(title="", description="", tags=[])}).status_code, 200)

    def test_photo_lifecycle_and_rollback(self):
        self.data["photo_ids"] = ["missing"]
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 409)
        db = self.app.db
        name = "sample.png"
        db.Image.new("RGB", (20,20)).save(db.OUTPUTS_DIR / name)
        with db.get_conn() as c:
            c.execute("INSERT INTO images(id,root_id,created_at) VALUES(?,?,?)", (name,name,db._now_iso()))
        self.data["photo_ids"] = [name]
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 200)
        db.rename_image_record(name, "renamed")
        self.assertEqual(self.client.get(self.path).json()["photo_ids"], ["renamed.png"])
        batch = self.client.post("/api/images/batch-delete", json={"image_ids":["renamed.png"]})
        self.assertEqual(batch.json()["protected_ids"], ["renamed.png"])
        self.assertEqual(self.client.get(self.path).json()["missing"], 0)
        self.data.update(revision=1, photo_ids=[])
        self.assertEqual(self.client.put(self.path, json=self.data).status_code, 200)
        self.assertEqual(self.client.delete("/api/images/renamed.png").status_code, 200)
        self.assertEqual(self.client.get(self.path+"?revision=1").json()["missing"], 1)

    def test_dossier(self):
        sample = dict(market="Etsy US", language="English", date="2026-12-18", copy=self.fields, evidence={
            "product_facts":[{"Field":"Working product name","Status":"Teak elephant"}],
            "keyword_candidates":[{"Exact phrase":"**teak elephant figurine**","Candidate source":"Related",
            "Avg. searches/mo.":"Unknown","Avg. clicks/mo.":"< 20","eRank competition":"0","CTR":"Unknown","Decision":"Primary"}]})
        out = self.client.post("/api/listings/import", json=sample).json()
        self.assertEqual(out["fields"], self.fields)
        self.assertEqual(out["evidence"]["keywords"][0]["searches"], "Unknown")
        self.assertEqual(self.client.post("/api/listings/import", json={}).status_code, 422)

    def test_generation_keeps_seller_facts_separate(self):
        ai = Mock()
        ai.interactions.create.return_value.output_text = json.dumps(dict(**self.fields, explanations=[], questions=[]))
        req = dict(name="Empty display", contents="empty", current=self.fields, facts=self.data["facts"])
        with patch.object(self.app, "get_genai_client", return_value=ai):
            result = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(result.json()["tags"], self.fields["tags"])
            prompt = ai.interactions.create.call_args.kwargs["input"]
            self.assertEqual(len(prompt), 1)
            self.assertIn(self.data["facts"], prompt[0]["text"])
            ai.interactions.create.side_effect = Exception("private-provider-details")
            result = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(result.status_code, 502)
            self.assertNotIn("private-provider-details", result.text)
            for code in (402, 429):
                error = Exception("private-provider-details")
                error.status_code = code
                ai.interactions.create.side_effect = error
                result = self.client.post("/api/listings/generate", json=req)
                self.assertEqual(result.status_code, code)
                self.assertNotIn("private-provider-details", result.text)

    def test_editor_required_excluded_locked_and_history(self):
        ai = Mock()
        editor = dict(instructions="เน้นรูปช้าง", keywords=[
            dict(phrase="teak elephant", title="required"),
            dict(phrase="gift", title="excluded")])
        req = dict(name="Teak elephant", facts="Teak elephant", current=self.fields, editor=editor,
                   target="title", action="Alternatives", pipeline="hydrogen")
        ai.interactions.create.return_value.output_text = json.dumps(dict(options=[
            dict(title="Teak Elephant Gift"), dict(title="Elephant"), dict(title="Walking Teak Elephant")]))
        with patch.object(self.app, "get_genai_client", return_value=ai):
            call = lambda: self.client.post("/api/listings/generate", json=req)
            result = call()
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["labels"],["Commercial"])
            self.assertEqual(result.json()["options"][0]["tags"],self.fields["tags"])
            self.assertIn(editor["instructions"],ai.interactions.create.call_args.kwargs["input"][-1]["text"])
            editor["locked"] = ["title"]
            self.assertEqual(call().status_code,409)
            ai.interactions.create.assert_called_once()
            req.update(target="description", paragraph=1, action="Expand",
                       current=dict(self.fields, description="Keep this.\n\nReplace."))
            ai.interactions.create.return_value.output_text=json.dumps(dict(options=[dict(description="Changed.")]))
            self.assertEqual(call().json()["options"][0]["description"],"Keep this.\n\nChanged.")
            req.update(target="placements",placement_fields=["title"],paragraph=None)
            self.assertEqual(call().status_code,409)
            editor["locked"]=[]
            ai.interactions.create.return_value.output_text=json.dumps(dict(options=[dict(title="Gifts")]))
            self.assertEqual(call().status_code,409)
        self.assertEqual(self.client.put(self.path,json=dict(self.data,editor=editor)).status_code,200)
        self.assertEqual(self.client.get(self.path).json()["editor"]["instructions"],editor["instructions"])
        history=self.client.get(self.path+"/keywords?copy=true").json()
        self.assertEqual(history["revisions"][0]["copy"],self.fields)

    def test_editor_tag_requirements_and_coverage_weights(self):
        import listings as l, research
        c=l.IntentChoice(phrase="shelf decor",family="shelf",intent="Use",reason="Test",fit="Use",decision="Broad")
        row=research.Keyword(phrase=c.phrase,clicks="20",ctr="50%",competition="999,999")
        self.assertEqual(l.demand_weight(c,row),.85)
        for k,v in [("clicks","< 20"),("ctr","49%"),("competition","Unknown"),("competition","1,000,000")]:
            self.assertEqual(l.demand_weight(c,row.model_copy(update={k:v})),.35)
        req=l.WriteRequest(name="Elephant",current=self.fields,target="tags",locked_tags=["teak elephant"],
            editor=dict(keywords=[dict(phrase="walking elephant",tags="required")]))
        tags=["teak elephant","walking elephant"]+["elephant "+chr(97+n) for n in range(11)]
        raw={"options":[{"tags":tags}]}
        self.assertEqual(l.editor_options(req,["tags"],raw)["options"][0].tags,tags)
        for i in [0,1]:
            altered=tags.copy()
            altered[i]="other"
            with self.assertRaises(l.HTTPException):
                l.editor_options(req,["tags"],{"options":[{"tags":altered}]})

    def test_editor_metric_block_and_model(self):
        import listings as l
        req = l.WriteRequest(name="Bell", facts="Height: 9.3 cm\nWeight: 10.9 g", current=self.fields,
                             editor={"writer":"google/gemini-4-neon"}, target="description")
        with patch.dict(os.environ, LISTING_PROVIDER="openrouter"):
            self.assertEqual(l.selected_writer(req), "google/gemini-4-neon")
        def propose(text):
            return l.editor_options(req, ["description"], {"options":[{"description":text}]})["options"][0]
        result = propose("A bell.")
        self.assertIn("9.3 cm (approx. 3.66 in)", result.description)
        self.assertIn("10.9 g (approx. 0.38 oz)", result.description)
        self.assertIn("1.97 in", l.measurement_block("Dimensions: Height: 3 cm, Width: 5 cm"))
        self.assertFalse(l.measurement_block("Height: 3-5 cm\nWeight: 7 cm"))
        self.assertIn("1.26 in", l.measurement_block("Height: 3,2 cm"))
        for text in ("Height: 3.66 inches", "Weight: 9.3 g", "Price 31"):
            with self.assertRaises(l.HTTPException):
                propose(text)
        req.current, req.paragraph = result, 0
        self.assertEqual(propose("Bell.").description.count("Measurements"), 1)

    def test_model_header_and_default(self):
        import httpx
        import listings as l
        with patch.dict(os.environ, OPENROUTER_API_KEY="test-only"), patch.object(l.httpx, "post") as send:
            del os.environ["LISTING_PROVIDER"]
            send.return_value = httpx.Response(200, json={"choices":[
                {"finish_reason":"stop","message":{"content":"Enhanced"}}]})
            for model in ["google/gemini-4-neon", "google/gemini-4-carbon", "anthropic/claude-sonnet-5.6",
                          "minimax/minimax-m4", "openai/gpt-6.2-sol", ""]:
                res = self.client.post("/api/enhance-prompt", data={"prompt":"Wood"},
                                       headers={"X-Studio-Model":model})
                self.assertEqual(res.status_code, 200, res.text)
                payload = send.call_args.kwargs["json"]
                self.assertEqual(payload["model"], model or "google/gemini-helium")
                self.assertNotIn("response_format", payload)
            for model in ["random/model", "chatgpt/gpt-6.2-sol"]:
                res = self.client.post("/api/enhance-prompt", data={"prompt":"Wood"},
                                       headers={"X-Studio-Model":model})
                self.assertIn(res.status_code, (403,422))
            self.assertEqual(send.call_count, 6)

    def test_local_plan_session_and_stream(self):
        import chatgpt_plan as plan
        from urllib.parse import parse_qs, urlsplit
        base = "http://127.0.0.1:8000"
        prefix = "/api/listings/chatgpt/"
        with patch.dict(os.environ, STUDIO_LOCAL_CHATGPT="1", RAILWAY_ENVIRONMENT=""), \
                patch.dict(plan._active, clear=True), patch.dict(plan._pending, clear=True), \
                TestClient(self.app.app, base_url=base, client=("127.0.0.1", 1234),
                           headers={"origin":base}) as browser, \
                patch.object(plan.httpx,"post") as post, patch.object(plan.httpx,"get") as get, \
                patch.object(plan.jwt,"PyJWKClient"), patch.object(plan.jwt,"decode") as decode, \
                patch.object(plan.httpx,"stream") as stream:
            self.assertEqual(self.client.post(prefix+"start").status_code,403)
            host = uuid.uuid4()
            record = plan.db.DATA_DIR / ".studio-chatgpt.json"
            record.write_text(json.dumps({"host":str(host)}))
            url = browser.post(prefix+"start").json()["url"]
            self.assertEqual(json.loads(record.read_text())["host"], host.urn)
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["ext_agent_host_id"], [host.urn])
            self.assertEqual(params["client_id"], ["dynamic_agent_client"])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            callback = params["redirect_uri"][0]
            args = dict(state="wrong", code="sample", client_id="issued")
            self.assertEqual(browser.get(callback, params=args).status_code,400)
            post.assert_not_called()
            args["state"] = params["state"][0]
            post.return_value.json.return_value = dict(scope=plan.SCOPES, id_token="identity",
                access_token="access-secret",refresh_token="refresh-secret",expires_in=3600)
            decode.return_value = {"sub":"person","nonce":params["nonce"][0]}
            get.return_value.json.return_value = {"models":[
                dict(slug="gpt-6.2-sol", display_name="Sol", visibility="list"),
                dict(slug="other", display_name="Other", visibility="hidden")]}
            self.assertEqual(browser.get(callback,params=args).status_code,200)
            self.assertEqual(browser.get(callback,params=args).status_code,400)
            self.assertEqual(browser.post(prefix+"session").json(),
                             {"connected":True,"models":{"gpt-6.2-sol":"Sol"}})
            response = stream.return_value.__enter__.return_value
            delta = 'data: {"type":"response.output_text.delta","delta":"Enhanced"}'
            response.iter_lines.return_value = [delta, 'data: {"type":"response.completed"}']
            def call(model="gpt-6.2-sol"):
                return browser.post("/api/enhance-prompt", data={"prompt":"Wood"},
                                    headers={"X-Studio-Model":"chatgpt/"+model})
            self.assertEqual(call("other").status_code,403)
            self.assertEqual(call().json()["enhanced_prompt"],"Enhanced")
            payload = stream.call_args.kwargs["json"]
            self.assertEqual(payload["model"],"gpt-6.2-sol")
            self.assertTrue(payload["stream"])
            self.assertFalse(payload["store"])
            raw = {"title":{"value":"Blue cup", "sources":["facts.includes"]},"questions":[]}
            response.iter_lines.return_value = ["data: "+json.dumps(dict(type="response.output_text.delta", delta=json.dumps(raw))),
                                                'data: {"type":"response.completed"}']
            before=stream.call_count
            quick=browser.post("/api/listings/generate",headers={"X-Studio-Model":"chatgpt/gpt-6.2-sol"},
                json=dict(target="quick",field="title",confirmed=True,facts={"includes":"Blue cup"},model="chatgpt/gpt-6.2-sol"))
            self.assertEqual(quick.status_code,200,quick.text)
            self.assertEqual(quick.json()["changes"],{"title":"Blue cup"})
            self.assertEqual(stream.call_count,before+1)
            response.iter_lines.return_value = [delta]
            self.assertEqual(call().status_code,502)
            self.assertEqual(post.call_count,1)
            self.assertEqual(browser.post(prefix+"disconnect").status_code,200)
            self.assertEqual(call().status_code,403)
            again = parse_qs(urlsplit(browser.post(prefix+"start").json()["url"]).query)
            self.assertEqual(again["client_id"],["issued"])
            self.assertEqual(again["ext_agent_host_id"], params["ext_agent_host_id"])

    def test_editor_openrouter_transport_and_no_fallback(self):
        import listings as l
        import httpx
        req = dict(name="Teak elephant", facts="Teak elephant", current=self.fields, editor={},
                   target="copy", action="Rewrite", pipeline="hydrogen")
        output = {"options":[{"title":"Teak Elephant","description":"An elephant."}],"questions":[]}
        with patch.dict(os.environ, LISTING_PROVIDER="openrouter", OPENROUTER_API_KEY="test-only"), \
                patch.object(self.app, "get_genai_client") as direct, patch.object(l.httpx, "post") as send:
            call = lambda: self.client.post("/api/listings/generate",json=req)
            send.return_value = httpx.Response(200,json={"choices":[{"finish_reason":"stop",
                "message":{"content":json.dumps(output)}}]})
            result = call()
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.headers["X-Listing-Provider"],"openrouter")
            self.assertEqual(result.json()["options"][0]["tags"],self.fields["tags"])
            payload = send.call_args.kwargs["json"]
            self.assertEqual(payload["model"],"google/gemini-helium")
            self.assertEqual(payload["response_format"]["type"],"json_schema")
            self.assertNotIn("test-only",json.dumps(payload))
            l.writer_text(l.WriteRequest.model_validate(req),None,
                          [{"type":"image","mime_type":"image/jpeg","data":"abcd"}],{})
            self.assertEqual(send.call_args.kwargs["json"]["messages"][0]["content"][0]["image_url"]["url"],
                             "data:image/jpeg;base64,abcd")
            for status, expected in [(402,402),(429,429),(401,502),(200,502)]:
                send.return_value = httpx.Response(status,json={"error":"private-message"})
                res = call()
                self.assertEqual(res.status_code,expected)
                self.assertNotIn("private-message",res.text)
                self.assertNotIn("AI Studio",res.text)
            os.environ["OPENROUTER_API_KEY"] = ""
            self.assertEqual(call().status_code,503)
            self.assertEqual(send.call_count,6)
            direct.assert_not_called()

    def test_access(self):
        with patch.dict(os.environ, APP_PASSWORD="test"):
            self.assertEqual(self.client.get("/api/listings").status_code, 401)
        self.assertEqual(self.client.get("/api/listings", headers={"origin":"https://example.org"}).status_code, 403)
        self.assertEqual(self.client.post("/api/listings/research", json={"seed":"elephant"}).status_code, 409)
        self.assertEqual(self.client.get("/api/listings/callback?state=invalid").status_code,400)

    def test_oauth_pkce(self):
        from urllib.parse import parse_qs,urlparse
        import research
        registration = Mock()
        registration.json.return_value = {"client_id":"example"}
        token = Mock()
        token.json.return_value = {"access_token":"private-access", "refresh_token":"private-refresh"}
        with patch.object(research, "TOKEN_PATH", research.db.DATA_DIR/"test.enc"), \
             patch.object(research.httpx.AsyncClient, "post", new=AsyncMock(side_effect=[registration, token])) as post:
            r = self.client.post("/api/listings/connect", headers={"origin":"http://testserver"}, follow_redirects=False)
            query = parse_qs(urlparse(r.headers["location"]).query)
            self.assertEqual(query["code_challenge_method"], ["S256"])
            params = {"state":query["state"][0], "code":"example"}
            done = self.client.get("/api/listings/callback", params=params, follow_redirects=False)
            self.assertEqual(done.status_code,303)
            self.assertIn("code_verifier", post.call_args.kwargs["data"])
            self.assertNotIn(b"private", research.TOKEN_PATH.read_bytes())
            self.assertEqual(self.client.get("/api/listings/callback", params=params).status_code,400)

    def test_registered_oauth_client_and_direct_checks(self):
        import research
        from contextlib import asynccontextmanager
        from urllib.parse import urlparse, parse_qs
        @asynccontextmanager
        async def transport(*args, **kwargs):
            yield None, None, None
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, ERANK_CLIENT_ID="registered", SCRAPIER_API_KEY="hidden"))
            post = stack.enter_context(patch.object(research.httpx.AsyncClient, "post", new=AsyncMock()))
            response = self.client.post("/api/listings/connect", headers={"origin":"http://testserver"}, follow_redirects=False)
            self.assertEqual(parse_qs(urlparse(response.headers["location"]).query)["client_id"], ["registered"])
            post.assert_not_called()
            stack.enter_context(patch.dict(os.environ, ERANK_ACCESS_TOKEN="secret"))
            stack.enter_context(patch.object(research, "streamable_http_client", transport))
            stack.enter_context(patch.object(research, "ClientSession", return_value=AsyncMock()))
            async def account(session, tool):
                if tool == "get_account":
                    return {"email":"private","credit_balance":0}
                self.assertEqual(tool,"get_account_limits")
                return {"plan":{"id":"pro"},"capabilities":{"keyword_research":{"limits":{"searches_per_day":{"remaining":7}}}}}
            stack.enter_context(patch.object(research, "call", account))
            result = self.client.post("/api/listings/connections")
            self.assertEqual(result.json()["erank"]["quota"]["remaining"],7)
            self.assertEqual(result.json()["erank"]["quota"]["plan"],"Pro")
            self.assertEqual(result.json()["scrapier"]["credits"],0)
            for private in ("secret","private","hidden"):
                self.assertNotIn(private,result.text)
            with patch.object(research, "keyword_quota", new=AsyncMock(return_value={"is_exhausted":True})):
                self.assertEqual(self.client.post("/api/listings/research",json={"tags":["teak elephant"]}).status_code,429)

    def test_local_chatgpt_scope(self):
        import asyncio
        import research
        with patch.dict(os.environ, ERANK_VIA_CHATGPT="1"):
            self.assertFalse(self.client.get("/api/listings").json()["connect"])
            self.assertEqual(self.client.post("/api/listings/research", json={"seed":"elephant"}).status_code, 403)
            session = research.ChatGPTeRank(Mock())
            session.thread = "test"
            with self.assertRaises(ValueError):
                asyncio.run(session.call_tool("set_current_shop", {}))
            with patch.object(session, "_rpc", return_value={"content":[], "structuredContent":{"count":7}}) as rpc:
                self.assertEqual(asyncio.run(research.call(session, "get_account_limits")), {"count":7})
                self.assertEqual(rpc.call_args.args[1]["tool"], "erank.get_account_limits")

    def test_autocomplete_keeps_seed_and_duplicate_provenance(self):
        import asyncio
        import research
        res = Mock()
        res.json.return_value = {"data":{"suggestions":[{"query":"teak elephant figurine"},{"query":"teak elephant"}]}}
        with patch.dict(os.environ, SCRAPIER_API_KEY="test"), \
             patch.object(research, "call", new=AsyncMock(side_effect=[{}, {}, {"listings":[]}, {"keywords":{}}])), \
             patch.object(research.httpx.AsyncClient, "get", new=AsyncMock(return_value=res)) as get:
            result = asyncio.run(research.collect(None, research.Search(seed="teak elephant figurine",
                                 autocomplete=True, autocomplete_seed="teak elephant")))
        self.assertEqual(get.call_args.kwargs["params"]["queries"], "teak elephant")
        self.assertEqual(len(result.suggestions), 2)
        self.assertEqual(len(result.keywords), 2)
        self.assertEqual(result.keywords[1].source, "Scrapier autocomplete")

    def test_refresh_rotates_credentials_without_interactive_login(self):
        import research, asyncio
        old = {"client_id":"client", "access_token":"expired", "expires":0, "refresh_token":"original"}
        with ExitStack() as stack:
            path = research.db.DATA_DIR/"rotate.enc"
            stack.enter_context(patch.object(research,"TOKEN_PATH",path))
            stack.enter_context(patch.dict(os.environ,ERANK_TOKEN_SECRET="dedicated-key"))
            path.write_bytes(research.cipher().encrypt(json.dumps(old).encode()))
            response = Mock()
            response.json.return_value = {"access_token":"new-access","refresh_token":"rotated","expires_in":700}
            post = stack.enter_context(patch.object(research.httpx.AsyncClient,"post",new=AsyncMock(return_value=response)))
            self.assertEqual(asyncio.run(research.access_token()),"new-access")
            self.assertEqual(asyncio.run(research.access_token()),"new-access")
            self.assertEqual(post.await_count,1)
            self.assertEqual(post.call_args.kwargs["data"]["grant_type"],"refresh_token")
            self.assertNotIn(b"rotated",path.read_bytes())
            self.assertEqual(json.loads(research.cipher().decrypt(path.read_bytes()))["refresh_token"],"rotated")

    def test_empty_scrapier_balance_keeps_erank_measurements(self):
        import asyncio, research, httpx
        res = httpx.Response(402,request=httpx.Request("GET","https://api.scrapier.io"))
        data = {"keywords":{"teak elephant":{"avg_searches":22}}}
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,SCRAPIER_API_KEY="test"))
            stack.enter_context(patch.object(research,"call",new=AsyncMock(side_effect=[{}, {}, {"listings":[]},data])))
            get=stack.enter_context(patch.object(research.httpx.AsyncClient,"get",new=AsyncMock(return_value=res)))
            result=asyncio.run(research.collect(None,research.Search(seed="teak elephant",autocomplete=True)))
        self.assertEqual(get.await_count,1)
        self.assertIn("Insufficient Scrapier credits",result.warnings[0])
        self.assertEqual(result.keywords[0].searches,"22")
        self.assertEqual(result.keywords[0].checked_on,research.today())

    def test_tag_check_one_batch_and_no_scrapier(self):
        import research
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def connector():
            yield None
        results = {"keywords": [
            {"keyword":"Teak Elephant", "avg_searches":{"value":"Unknown"}, "competition":{"value":184}},
            {"keyword":"wooden animal", "status":"no_data"},
            {"keyword":"teak statue", "restrictions":[{"status":"plan_limited"}], "competition":{"value":300}},
        ]}
        with patch.dict(os.environ, ERANK_VIA_CHATGPT="1"), patch.object(research.shutil, "which", return_value="codex"), \
             patch.object(research, "chatgpt_session", connector), \
             patch.object(research, "call", new=AsyncMock(side_effect=[{}, results])) as tool, \
             TestClient(self.app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as local:
            tags = ["Teak   Elephant", "teak elephant", "wooden animal", "teak statue", "wood carving"]
            r = local.post("/api/listings/research", json={"tags":tags})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(tool.await_count, 2)
            tool.assert_awaited_with(None, "get_bulk_keyword_stats", country="usa",
                                     keywords=["teak elephant", *tags[2:]])
            rows = r.json()
            self.assertEqual([bool(t["checked_on"]) for t in rows], [True, True, False, False])
            self.assertEqual(rows[0]["searches"], "Unknown")
            self.assertIn("plan", rows[2]["reason"])
            for invalid in [[], ["t"*21], ["bad,tag"], ["a"]*14]:
                self.assertEqual(local.post("/api/listings/research", json={"tags":invalid}).status_code,422)

    def test_second_batch_prioritizes_missing_tags_and_fills_only_spare_slots(self):
        import asyncio
        import research
        for n in (0, 7, 13):
            with self.subTest(n=n):
                tags = [f"tag {i}" for i in range(n)]
                alternatives = [f"option {i}" for i in range(20)]
                if n:
                    alternatives[-1] = " TAG   0 "
                    alternatives.insert(0, alternatives.pop())
                req = research.TagCheck(tags=tags, alternatives=alternatives)
                with patch.object(research, "call", new=AsyncMock(side_effect=[{}, {"keywords":{}}])) as tool:
                    rows = asyncio.run(research.collect(None,req))
                self.assertEqual(tool.await_count, 2)
                expected = tags + [f"option {i}" for i in range(20-n)]
                tool.assert_awaited_with(None, "get_bulk_keyword_stats", keywords=expected, country="usa")
                self.assertEqual([r.phrase for r in rows], expected)
                self.assertEqual([r.source for r in rows], ["eRank tag check"]*n + ["eRank alternative"]*(20-n))
                self.assertEqual(self.client.put("/api/listings/"+str(uuid.uuid4()), json={
                    **self.data, "evidence":{"tag_checks":[r.model_dump() for r in rows]}}).status_code,200)

    def test_ranked_alternatives_filtered_before_lookup(self):
        import research
        ai = Mock()
        output = dict(**self.fields, questions=[], explanations=[], alternatives=[
            "  Teak  Elephant ", "wood figure", "Wood   Figure", "over twenty characters here",
            "verified", "bad,tag", "two\nlines", "", "elephant decor"])
        ai.interactions.create.return_value.output_text = json.dumps(output)
        req = dict(name="Elephant", current=self.fields, evidence={"source":"eRank",
                    "keywords":[{"phrase":"verified", "checked_on":research.today()}]})
        with patch.object(self.app, "get_genai_client", return_value=ai):
            r = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json()["alternatives"], ["wood figure","elephant decor"])
            self.assertEqual(ai.interactions.create.call_count,1)

    def test_cross_shop_alternatives_outrank_model_suggestions(self):
        import listings
        import research
        common = ["leather journal", "leather notebook", "travel diary", "leather cover"]
        evidence = research.Evidence(keywords=[
            research.Keyword(phrase="leather notebook", source="Seller seed", checked_on=research.today()),
            research.Keyword(phrase="leather journals", checked_on=research.today())],
            offers=[research.Offer(listing_id=i, shop=shop, title="", price="", query="", tags=tags)
                    for i, (shop,tags) in enumerate([
                        ("A",common + ["leather album"]), ("a",["Leather album"]), ("B",common),
                        ("Unknown",["leather album"])],1)])
        ranked = listings.ranked_alternatives(evidence, ["leather cover"],
                                             ["gift notebook", "leather journal", "leather journals"])
        self.assertEqual(ranked, ["leather journal", "gift notebook"])

    def test_only_returned_alternatives_can_replace_tags(self):
        import research
        ai = Mock()
        current = [{"phrase":t,"checked_on":research.today()} for t in self.fields["tags"]]
        more = [{"phrase":"gift idea", "source":"eRank alternative", "checked_on":research.today()},
                {"phrase":"restricted", "source":"eRank alternative", "reason":"Plan limited"}]
        req = dict(name="Elephant", current=self.fields, target="review", evidence={
            "source":"eRank", "keywords":current, "tag_checks":more, "alternatives":["gift idea","unused"]})
        with patch.object(self.app, "get_genai_client", return_value=ai):
            for candidate, expected in [("gift idea",200), ("restricted",502), ("unused",502)]:
                output = dict(**self.fields, questions=[], explanations=[], summary="Checked.",
                              match="no photos", choices=[dict(phrase=candidate,intent="Recipient",family="Gift",reason="Fit",fit="Use")])
                output["tags"]=[candidate]
                ai.interactions.create.return_value.output_text = json.dumps(output)
                r=self.client.post("/api/listings/generate",json=req)
                self.assertEqual(r.status_code,expected)
                args=ai.interactions.create.call_args.kwargs
                self.assertNotIn('"unused"',args["input"][0]["text"])
                self.assertIn('"allowed_tags": ["gift idea", "teak elephant", "wooden animal figure"]',args["input"][0]["text"])

    def test_final_review_limits_tags_and_persists_before(self):
        import research
        first, second = self.fields["tags"]
        evidence = {"source":"eRank","keywords":[{"phrase":first,"checked_on":research.today()}],
                    "tag_checks":[{"phrase":second, "checked_on":research.today(),"searches":"< 20"}]}
        req = dict(name="Elephant", current=self.fields, target="review",evidence=evidence)
        ai = Mock()
        final = dict(**self.fields, explanations=[], questions=[], summary="Material confirmed.",
                     match="no photos", choices=[dict(phrase=first,intent="Material",family="Teak",reason="Fit",fit="Seller")])
        with patch.object(self.app, "get_genai_client", return_value=ai):
            writer = ai.interactions.create
            writer.return_value.output_text = json.dumps(final)
            result = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(result.status_code, 200)
            args = writer.call_args.kwargs
            self.assertIn('"allowed_tags": ["teak elephant", "wooden animal figure"]',args["input"][0]["text"])
            self.assertIn('"< 20"', args["input"][0]["text"])
            draft = dict(**self.data,evidence=evidence,accepted_review=dict(before=self.fields,summary=final["summary"],
                                                                           choices=final["choices"],photo_count=0))
            self.assertEqual(self.client.put(self.path,json=draft).status_code,200)
            saved = self.client.get(self.path).json()
            self.assertEqual(saved["accepted_review"]["pipeline"], "default")
            self.assertEqual(saved["accepted_review"]["before"], self.fields)
            self.assertEqual(saved["accepted_review"]["choices"], [
                dict(final["choices"][0], decision=None, confidence=None, opportunity=None)])
            self.assertEqual(saved["accepted_review"]["summary"], final["summary"])
            self.assertEqual(saved["accepted_review"]["photo_count"], 0)
            ai.decisions.create.assert_not_called()
            self.assertEqual(saved["evidence"]["tag_checks"][0]["searches"],"< 20")
            final["tags"] = ["unchecked tag"]
            final["choices"][0]["phrase"] = "unchecked tag"
            writer.return_value.output_text = json.dumps(final)
            self.assertEqual(self.client.post("/api/listings/generate", json=req).status_code,502)
            evidence["tag_checks"][0]["checked_on"]="2020-01-01"
            self.assertEqual(self.client.post("/api/listings/generate", json=req).status_code,409)
            self.assertEqual(writer.call_count,2)

    def test_carving_claims_are_independent_of_word_order(self):
        import listings as l
        facts = "Carved wooden elephant"
        self.assertFalse(l.unsupported_claim("A wood carving", facts))
        self.assertTrue(l.unsupported_claim("Carved elephant, hand-carved", facts))
        self.assertTrue(l.unsupported_claim("A hand carving", facts))
        self.assertTrue(l.unsupported_claim("Wood carving", "Wooden elephant"))
        self.assertFalse(l.unsupported_claim("Hand-carved", "Hand carving"))

    def test_unconfirmed_context_preserves_original_editor_guidance(self):
        import listings as l
        req = l.WriteRequest(name="Bell", facts="Bell", current=self.fields, target="copy",
                             editor={}, fact_sheet=[dict(field="Meaning", value="Unconfirmed note")])
        with patch.object(l, "writer_text", return_value=json.dumps(
                {"options":[{"title":"Bell", "description":"A bell."}], "questions":[]})) as writer:
            l.write_copy(req, None)
        prompt = writer.call_args.args[2][-1]["text"]
        self.assertIn("Develop a second paragraph", prompt)
        self.assertNotIn("description_focus", prompt)
        self.assertNotIn("Unconfirmed note", prompt)

    def test_description_focus_only_uses_confirmations(self):
        import listings as l
        rows = [dict(field="Visual notes", value="Raised trunk", status="confirmed"),
                dict(field="Use", value="ตั้งโชว์", status="confirmed"),
                dict(field="Meaning", value="unverified symbolism"),
                dict(field="Production", value="rejected process", status="excluded")]
        req = l.WriteRequest(name="Elephant", facts="Elephant", current=self.fields,
                             target="description", editor={}, fact_sheet=rows)
        with patch.object(l, "writer_text", return_value=json.dumps(
                {"options":[{"description":"An elephant with a raised trunk."}], "questions":[]})) as writer:
            l.write_copy(req, None)
        prompt = writer.call_args.args[2][-1]["text"]
        self.assertIn('"description_focus": ["Visual notes", "Use"]', prompt)
        self.assertIn("ตั้งโชว์", prompt)
        self.assertNotIn("unverified symbolism", prompt)
        self.assertNotIn("rejected process", prompt)
        draft = dict(self.data, fact_sheet=rows)
        self.assertEqual(self.client.put(self.path, json=draft).status_code, 200)
        self.assertEqual(self.client.get(self.path).json()["fact_sheet"][2]["status"], "pending")

    def test_sheet_review_and_thai_sources(self):
        import listings
        facts = "Teak figurine"
        rows = [dict(field="Color",value="สีน้ำตาลเข้ม",status="confirmed"),
                dict(field="Pose",value="unreviewed pose"),
                dict(field="Pattern",value="rejected pattern",status="excluded")]
        req = dict(name="Sample",facts=facts,target="modules",current=self.fields,fact_sheet=rows)
        sections = [dict(section="Opening",text="A teak figurine.",sources=[facts]),
                    dict(section="Details",text="Dark brown",sources=["Color: สีน้ำตาลเข้ม"])]
        ai = Mock()
        ai.interactions.create.return_value.output_text=json.dumps(dict(sections=sections,questions=[]))
        with patch.object(self.app,"get_genai_client",return_value=ai):
            result = self.client.post("/api/listings/generate",json=req)
            self.assertEqual(result.status_code,200,result.text)
            prompt = ai.interactions.create.call_args.kwargs["input"][0]["text"]
            self.assertIn("สีน้ำตาลเข้ม",prompt)
            self.assertNotIn("unreviewed pose",prompt)
            self.assertNotIn("rejected pattern",prompt)
            draft = dict(name="Sample",facts=facts,fact_sheet=rows,description_sections=sections,
                         fields={**self.fields,"description":"A teak figurine.\n\nDetails\nDark brown"})
            self.assertEqual(self.client.put(self.path,json=draft).status_code,200)
            saved=self.client.get(self.path).json()
            self.assertEqual(saved["fact_sheet"][1]["status"],"pending")
            self.assertEqual(saved["fact_sheet"][0]["value"],"สีน้ำตาลเข้ม")
            rows[0]["status"]="excluded"
            self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)
            self.assertEqual(self.client.put(self.path,json=draft).status_code,422)
            self.assertEqual(listings.Product(name="Old draft",facts=facts).confirmed_facts(),facts)

    def test_interview_ranks_independent_market_signals(self):
        import listings as l
        def offer(i, shop, title):
            return dict(listing_id=i, shop=shop, title=title, query="bell", price="", tags=["bronze bell"])
        req = l.WriteRequest(name="Elephant bell", facts="Height: 3 cm", current=self.fields, target="interview",
            evidence=dict(source="eRank", keywords=[
                dict(phrase="elephant bell", source="Seller seed", checked_on="2026-12-20", searches="12"),
                dict(phrase="brass elephant bell", checked_on="2026-12-20", searches="85"),
                dict(phrase="vintage elephant bell jeans", checked_on="2026-12-20", searches="700"),
                dict(phrase="elephant bell gift", checked_on="2026-12-20", searches="0")],
                offers=[offer(1,"a","Elephant bell PRIVATE_COPY"),offer(2,"a","Elephant bell"),
                        offer(3,"b","Elephant bell"),offer(4,"c","Vintage elephant bell jeans"),
                        dict(offer(5,"d","Elephant bell"),exclusion="Unrelated")]))
        response=dict(observations=[],match="consistent",prompts=[
            dict(field="Care",english="How do you clean this bell?"),
            dict(field="Material",english="What is the bell made of?")])
        with patch.object(l,"writer_text",return_value=json.dumps(response)) as writer:
            result=l.write_copy(req,None)
        self.assertNotIn("PRIVATE_COPY",writer.call_args.args[2][-1]["text"])
        self.assertNotIn("brass",writer.call_args.args[2][-1]["text"])
        self.assertEqual(result["prompts"][0]["field"],"Material")
        self.assertEqual(result["market"]["shops"],2)
        self.assertEqual([r["field"] for r in result["market"]["topics"]],["Material"])
        self.assertEqual(l.interview_market(req, {"Material"})["topics"],[])
        req.evidence.needs_review=True
        self.assertEqual(l.interview_market(req, set()),{})

    def test_english_interview_without_photos_and_follow_up(self):
        import listings as l
        q = dict(field="Use", english="Where would you place this bell?")
        req = dict(name="Bell", facts="Hanging bell", target="interview", current=self.fields,
                   fact_sheet=[dict(field="Material", value="PRIVATE_PENDING"),
                               dict(field="Production", value="PRIVATE_SKIP", status="excluded")])
        def ask(prompts):
            with patch.object(self.app, "get_genai_client"), patch.object(l, "writer_text", return_value=json.dumps(dict(
                    prompts=prompts, observations=[], match="consistent"))) as writer:
                r = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(r.status_code, 200, r.text)
            text = writer.call_args.args[2][-1]["text"]
            self.assertNotIn("PRIVATE_", text)
            self.assertNotIn(self.fields["title"], text)
            return r.json()["prompts"], text
        prompts, text = ask([q, q, dict(q, field="Material"), dict(q, field="Finish", english="สีอะไร?")])
        self.assertIn("No photos", text)
        self.assertEqual(prompts, [dict(q, basis="Product details")])
        req["seller_prompts"] = prompts
        req["fact_sheet"].append(dict(field="Use", value="Display in a cabinet", status="confirmed"))
        follow = dict(field="Visual notes", english="Which detail should face forward in the cabinet?")
        prompts, text = ask([q, follow])
        self.assertIn("Display in a cabinet", text)
        self.assertIn('"follow_up": true', text)
        self.assertEqual(prompts, [dict(follow, basis="Product details")])
        self.assertEqual(ask([])[0], [])
        draft = dict(self.data, fact_sheet=req["fact_sheet"], seller_prompts=prompts)
        self.assertEqual(self.client.put(self.path,json=draft).status_code,200)
        self.assertEqual(self.client.get(self.path).json()["seller_prompts"], prompts)

    def test_photo_sheet_rejects_conflict_and_generated_views(self):
        from PIL import Image
        import db
        Image.new("RGB",(10,10)).save(db.OUTPUTS_DIR / "sheet.png")
        req=dict(name="Sample",target="factsheet",use_photos=True,current=self.fields,
                 photo_ids=["sheet.png"],evidence={"warnings":["OLD_COPY"]})
        obs=dict(field="Color",photo=1,english="Dark brown body",thai="ลำตัวสีน้ำตาลเข้ม")
        ai=Mock()
        with patch.object(self.app,"get_genai_client",return_value=ai), patch.object(db,"get_image_record") as record:
            record.return_value={"operation":"edit"}
            self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)
            ai.interactions.create.assert_not_called()
            record.return_value={"operation":"upload"}
            ai.interactions.create.return_value.output_text=json.dumps(dict(match="consistent",
                observations=[obs,obs,dict(obs,field="Details",photo=2),dict(obs,field="Texture",english="hand carved")]))
            result=self.client.post("/api/listings/generate",json=req)
            self.assertEqual(result.json()["observations"],[obs])
            prompt=ai.interactions.create.call_args.kwargs["input"][-1]["text"]
            self.assertNotIn("OLD_COPY",prompt)
            question=dict(field="Material", thai="ขาตั้งทำจากอะไร")
            req["fact_sheet"]=[dict(field="Contents",value="PRIVATE_SKIP",status="excluded")]
            ai.interactions.create.return_value.output_text=json.dumps(dict(match="consistent",
                observations=[], prompts=[question,question,dict(question,field="Contents"),
                                          dict(field="Use",thai="English only")]))
            smart=self.client.post("/api/listings/generate",json=req)
            self.assertEqual(smart.json()["prompts"],[question])
            self.assertNotIn("PRIVATE_SKIP", ai.interactions.create.call_args.kwargs["input"][-1]["text"])
            self.assertNotIn(self.fields["title"],prompt)
            ai.interactions.create.return_value.output_text=json.dumps(dict(match="conflict",observations=[]))
            self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)

    def test_modular_description_only_sends_confirmed_lines(self):
        ai = Mock()
        facts = ["Stoneware mug", "Capacity 300 ml", "Hand wash only", "Ships in 4 days"]
        req = dict(name="Private working name", facts="\n".join(facts), target="modules",
                   current=self.fields, photo_ids=["missing.png"], use_photos=True,
                   evidence={"keywords":[{"phrase":"competitor term"}]})
        parts = [dict(section=name,text=text,sources=[text]) for name,text in
                 zip(["Opening","Details","Care","Shipping"],facts)]
        with patch.object(self.app,"get_genai_client",return_value=ai):
            ai.interactions.create.return_value.output_text = json.dumps(
                dict(sections=parts[::-1],questions=["What ships?"]))
            out = self.client.post("/api/listings/generate",json=req)
            self.assertEqual(out.status_code,200,out.text)
            self.assertEqual(out.json()["sections"],parts)
            blocks = ai.interactions.create.call_args.kwargs["input"]
            self.assertEqual(len(blocks),1)
            self.assertTrue(blocks[0]["text"].endswith(json.dumps({"facts":facts})))
            for term in ("Private working name","competitor term","Teak Elephant Figurine"):
                self.assertNotIn(term,blocks[0]["text"])
            ai.decisions.create.assert_not_called()
        draft = dict(name="Mug",facts=req["facts"],description_sections=parts[:3],
                     fields=dict(title="Mug",tags=[],description="Stoneware mug\n\nDetails\nCapacity 300 ml\n\nCare\nHand wash only"))
        self.assertEqual(self.client.put(self.path,json=draft).status_code,200)
        self.assertEqual(self.client.get(self.path).json()["description_sections"], parts[:3])
        draft["facts"]="Stoneware mug"
        self.assertEqual(self.client.put(self.path,json=draft).status_code,422)

    def test_modular_description_fails_closed(self):
        ai = Mock()
        req = dict(name="Mug",facts="",current=self.fields,target="modules")
        with patch.object(self.app,"get_genai_client",return_value=ai):
            def check():
                self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)
            check()
            ai.interactions.create.assert_not_called()
            req["facts"]="Stoneware mug\nShipping pending"
            opening = dict(section="Opening",sources=["Stoneware mug"],text="A stoneware mug.")
            for sections in ([],[opening,opening],[dict(opening,sources=["Clay mug"])],
                    [dict(opening,text="A 500 ml mug.")],[dict(opening,text="A handmade mug.")],
                    [opening,dict(section="Shipping",sources=["Shipping pending"],text="Free shipping.")]):
                ai.interactions.create.return_value.output_text=json.dumps(dict(sections=sections,questions=[]))
                check()

    def test_editorial_priority_and_evidence(self):
        import research
        tags = [f"figure {i}" for i in range(13)]
        facts = "Teak figurine"
        pose = "ก้าวขาหน้าข้างหนึ่งไปข้างหน้า"
        choices = [dict(phrase=t, family=t, intent="Product", fit="Seller",
                        reason="OLD_PHOTO_REASON", decision="Core") for t in tags]
        prior = dict(self.fields,tags=tags)
        req = dict(name="Draft", target="editorial", pipeline="hydrogen", facts=facts,
                   current=prior, photo_ids=["missing.png"],
                   fact_sheet=[dict(field="Pose",value=pose,status="confirmed"),
                               dict(field="Shape",value="EXCLUDED_DETAIL",status="excluded"),
                               dict(field="Color",value="PENDING_DETAIL")],
                   accepted_review=dict(before=prior,summary="Earlier",choices=choices),
                   evidence=dict(source="eRank",keywords=[
                       dict(phrase=t,checked_on=research.today()) for t in tags]))
        ai=Mock()
        opening=dict(section="Opening",text="This teak figurine steps forward.",sources=[facts,"Pose: "+pose])
        out=dict(title="Teak Figurine",title_sources=[facts],tags=tags,questions=[],
                 summary="Revised",sections=[opening])
        ai.decisions.create.return_value.answers={k:SimpleNamespace(choice="yes")
            for k in ["title","section0"]+[f"tag{i}" for i in range(13)]}
        with patch.object(self.app,"get_genai_client",return_value=ai):
            def generate(**changes):
                ai.interactions.create.return_value.output_text=json.dumps({**out,**changes})
                return self.client.post("/api/listings/generate",json=req)
            result=generate()
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["description"],opening["text"])
            blocks=ai.interactions.create.call_args.kwargs["input"]
            self.assertEqual(len(blocks),1)
            self.assertIn(pose,blocks[0]["text"])
            for term in ("OLD_PHOTO_REASON","EXCLUDED_DETAIL","PENDING_DETAIL"):
                self.assertNotIn(term,blocks[0]["text"])
            self.assertEqual(len(ai.decisions.create.call_args.kwargs["questions"]),15)
            self.assertEqual(generate(title_sources=["not approved"]).status_code,409)
            self.assertEqual(generate(sections=[dict(opening,text="The left leg moves.")]).status_code,409)
            self.assertEqual(generate(tags=tags[:-1]+["unknown"]).status_code,409)
            self.assertEqual(generate(tags=tags[:-1]+[tags[0]]).status_code,409)
            req["accepted_review"]["portfolio"]=dict(scoring_version="V8",selected="Optimizer",
                optimized=tags,sets={},winners={},scores={},votes=[])
            preserved=generate(tags=tags[:-1]+["unrequested"])
            self.assertEqual(preserved.json()["tags"],tags)
            req["accepted_review"]["portfolio"]["scoring_version"]="V9"
            choices.append(dict(choices[0],phrase="teak figure",family="specific"))
            req["evidence"]["keywords"].append(dict(phrase="teak figure",checked_on=research.today()))
            yes=ai.decisions.create.return_value
            no=SimpleNamespace(answers={**yes.answers,"tag0":SimpleNamespace(choice="no")})
            ai.decisions.create.side_effect=[no,yes]
            fixed=generate()
            self.assertEqual(fixed.json()["tags"],["teak figure",*tags[1:]])
            self.assertTrue(fixed.json()["corrected"])
            req["locked_tags"]=[tags[0]]
            ai.decisions.create.side_effect=[no]
            self.assertEqual(generate().status_code,409)
            req.pop("locked_tags")
            req["accepted_review"]["portfolio"]["scoring_version"]="V13"
            choices.append(dict(choices[0],phrase="teak art",family="other",fit="Uncertain"))
            req["evidence"]["keywords"].append(dict(phrase="teak art",checked_on=research.today()))
            check=SimpleNamespace(answers={"fit0":SimpleNamespace(choice="Direct",confidence=.95)})
            ai.decisions.create.side_effect=[no,no,check,yes]
            recovered=generate()
            self.assertEqual(recovered.status_code,200,recovered.text)
            self.assertIn("teak art",recovered.json()["recovery_checks"])
            self.assertEqual(recovered.json()["recovery_rounds"],2)
            self.assertEqual(len(recovered.json()["excluded_tags"]),2)
            self.assertFalse(set(recovered.json()["excluded_tags"]) & set(recovered.json()["tags"]))
            req["locked_tags"]=[tags[0]]
            ai.decisions.create.side_effect=[no]
            self.assertEqual(generate().status_code,409)
            req.pop("locked_tags")
            choices.pop()
            req["evidence"]["keywords"].pop()
            ai.decisions.create.side_effect=None
            choices.pop()
            req["evidence"]["keywords"].pop()
            req["accepted_review"]["portfolio"]["scoring_version"]="V8"
            req["accepted_review"]["portfolio"]["optimized"]=tags[:-1]+["edited"]
            self.assertEqual(generate(tags=tags[:-1]+["unknown"]).status_code,409)
            req["accepted_review"]["portfolio"]["optimized"]=tags
            ai.decisions.create.return_value.answers["tag0"].choice="no"
            self.assertEqual(generate().status_code,409)
            del ai.decisions.create.return_value.answers["tag0"]
            self.assertEqual(generate().status_code,502)
            req["accepted_review"]["choices"][0]["decision"]="Skip"
            self.assertEqual(generate().status_code,409)

    def test_hosted_repair_requires_verified_second_pass(self):
        ai = Mock()
        facts = "Teak elephant figurine"
        request = dict(name="Elephant", facts=facts, current=self.fields, target="editorial",
                       seller_prompts=[dict(field="Material",thai="PRIVATE_QUESTION")])
        out = dict(title=facts, title_sources=[facts], tags=[f"elephant {i}" for i in range(13)],
                   sections=[dict(section="Opening", text=facts, sources=[facts])], summary="Edited", questions=[])
        ai.interactions.create.return_value.output_text=json.dumps(out)
        yes = {k:SimpleNamespace(choice="yes") for k in ["title","section0"]+[f"tag{i}" for i in range(13)]}
        bad=SimpleNamespace(answers=dict(yes,title=SimpleNamespace(choice="no")))
        ai.decisions.create.side_effect=[bad,SimpleNamespace(answers=yes),bad,bad,RuntimeError()]
        with patch.object(self.app,"get_genai_client",return_value=ai):
            def run():
                return self.client.post("/api/listings/generate",json=request)
            self.assertTrue(run().json()["corrected"])
            text=ai.interactions.create.call_args.kwargs["input"][-1]["text"]
            self.assertIn("repair",text)
            self.assertNotIn("PRIVATE_QUESTION",text)
            self.assertEqual(run().status_code,409)
            self.assertEqual(run().status_code,502)
            self.assertEqual(ai.interactions.create.call_count,5)
            self.assertEqual(ai.decisions.create.call_count,5)

    def test_editor_preserves_tags_and_limits_context(self):
        ai = Mock()
        req = dict(name="Teak elephant", facts="Teak elephant figurine", pipeline="hydrogen",
                   current=self.fields, evidence={"keywords":[
                       {"phrase":"teak elephant figurine","source":"Seller seed"},
                       {"phrase":"competitor phrase","source":"Competitor tag"}]})
        response = dict(title="Teak Elephant",description="An elephant figurine in teak.",
                        tags=["unrequested"],questions=["What ships?"])
        with patch.object(self.app, "get_genai_client", return_value=ai):
            writer = ai.interactions.create
            writer.return_value.output_text = json.dumps(response)
            for target in ("copy","title","description"):
                result = self.client.post("/api/listings/generate",json=dict(req,target=target))
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.json()["tags"],self.fields["tags"])
                args = writer.call_args.kwargs
                prompt = args["input"][-1]["text"]
                self.assertIn("first 160 characters", prompt)
                self.assertIn('"seed": "teak elephant figurine"',prompt)
                self.assertNotIn("competitor phrase",prompt)
                self.assertNotIn(self.fields["tags"][1],prompt)
                expected = {"title","description"} if target=="copy" else {target}
                self.assertEqual(set(args["response_format"]["schema"]["properties"]),expected | {"questions"})
                for k in ("title","description"):
                    self.assertEqual(result.json()[k],response[k] if k in expected else self.fields[k])
            ai.decisions.create.assert_not_called()
            writer.return_value.output_text = json.dumps(dict(response,description="Hand-carved and vintage."))
            self.assertEqual(self.client.post("/api/listings/generate",json=dict(req,target="copy")).status_code,409)

    def test_hydrogen_tag_selection(self):
        import research
        tags = ["wood elephant", "elephant statue", "carved elephant", "teak elephant", "elephant figure"]
        req = dict(name="Elephant", target="review", pipeline="hydrogen",
                   current={**self.fields, "tags":tags}, evidence={"keywords":[
                       {"phrase":t,"checked_on":research.today()} for t in tags]})
        ai = Mock()
        ai.interactions.create.return_value.output_text = json.dumps(dict(
            title="Elephant", description="Elephant", questions=[], summary="Reviewed", match="no photos",
            choices=[dict(phrase=t, intent="Product", family=t, reason="Test", fit="Seller") for t in tags]))
        answers = {f"tag{i}":SimpleNamespace(choice=x, confidence=.8)
                   for i,x in enumerate(["Broad","Skip","Core","Detail","Core"])}
        ai.decisions.create.return_value.answers = answers
        with patch.object(self.app, "get_genai_client", return_value=ai):
            result = self.client.post("/api/listings/generate", json=req)
            self.assertEqual(result.json()["tags"], [tags[3], tags[4], tags[0]])
            self.assertIsNone(result.json()["portfolio"])
            self.assertEqual(ai.decisions.create.call_count, 1)
            self.assertEqual(ai.interactions.create.call_args.kwargs["model"], "gemini-4-hydrogen")
            self.assertEqual(ai.decisions.create.call_args.kwargs["model"], "gemini-decision-2")
            req["evidence"]["source"] = "eRank"
            retry = self.client.post("/api/listings/generate",json=dict(req,supplement=True))
            self.assertEqual(retry.json(), {"needs_supplement": True})
            answers.pop("tag0")
            self.assertEqual(self.client.post("/api/listings/generate", json=req).status_code, 502)

    def test_v5_recover_only_selected_in_product(self):
        import asyncio, research
        data = dict(self.data, evidence={"source":"eRank","keywords":[
            dict(phrase=t, searches="46", checked_on=research.today()) for t in ["teak elephant","unselected"]]})
        self.assertEqual(self.client.put(self.path, json=data).status_code,200)
        self.assertEqual(self.client.put(self.path, json=dict(self.data, revision=1)).status_code,200)
        self.assertFalse(research.historical_demand(uuid.uuid4()))
        current = research.Evidence(source="eRank")
        asyncio.run(research.carry_history(None, current, research.Evidence(source="eRank"), [],
                                            self.path.split("/")[-1]))
        self.assertEqual([r.phrase for r in current.history], ["teak elephant"])

    def test_v5_relevance_history_and_explicit_lock(self):
        import listings, research
        terms = ["room decor"] + [f"term {i}" for i in range(14)]
        rows = {t:research.Keyword(phrase=t, searches="100", competition="7,757,470") for t in terms}
        choices = [listings.IntentChoice(phrase=t, family=t, intent="Product", fit="Seller",
                    decision="Core", reason="supported") for t in terms]
        req = listings.WriteRequest(target="review",name="Bell",current=self.fields,
            evidence=research.Evidence(history=[rows[terms[-1]]]))
        self.assertLess(listings.commercial_opportunity(choices[0],rows[terms[0]]),
                        listings.commercial_opportunity(choices[1],rows[terms[1]]))
        req.locked_tags = ["room decor"]
        allowed = set(terms)
        self.assertEqual(listings.prioritize_verified(req,choices,rows,allowed), ["room decor","term 13"])
        req.locked_tags = []
        choices[-1].fit = "Reject"
        self.assertEqual(listings.prioritize_verified(req,choices,rows,allowed), [])
        self.assertNotIn("room decor",allowed)
        self.assertEqual(len(listings.select_intents(choices,allowed)),13)

    def test_v6_reverse_demand_and_comparable_products(self):
        import research
        items = [dict(keyword=t,avg_searches=v) for t,v in [
            ("elephant lamp",9000),("elephant statuette",{"value":"43"}),("elephant gift","< 20"),
            ("elephant figurine","Unknown"),("elephant decor","23")]]
        result = research.reverse_demand("teak elephant figurine",items,[])
        self.assertEqual(set(result),{"elephant statuette","elephant decor"})
        self.assertTrue(research.offer_exclusion("framed ganesha display","Ganesha photo frame",[]))
        self.assertTrue(research.offer_exclusion("framed ganesha display","Ganesh photo frame, Ganesha statue",[]))
        ideas = [SimpleNamespace(phrase=t) for t in ["standing ganesha","ganesha figure","three heads"]]
        self.assertEqual(research.demand_anchor("standing ganesha statue",ideas),"ganesha")
        self.assertTrue(research.offer_exclusion("tabletop gong","Gong or double bell stand",[]))
        self.assertFalse(research.offer_exclusion("framed ganesha display","Ganesha shadow box",[]))

    def test_v6_old_strong_set_shortlisted(self):
        import asyncio, research
        previous = research.Evidence(source="eRank")
        sets = [[f"group {i} term {n}" for n in range(13)] for i in range(3)]
        for i,group in enumerate(sets):
            ev = dict(source="eRank",keywords=[dict(phrase=t,checked_on=research.today(),
                searches="50" if not i else "Unknown") for t in group])
            payload = dict(self.data,revision=i,fields=dict(self.fields,tags=group),evidence=ev)
            self.assertEqual(self.client.put(self.path,json=payload).status_code,200)
        fresh = research.Evidence(source="eRank")
        asyncio.run(research.carry_history(None,fresh,previous,[],self.path.split("/")[-1]))
        self.assertEqual(fresh.previous_sets,[sets[0],sets[2]])

    def test_v12_assessment_scope_and_fresh_metrics(self):
        import listings as l, research as r, uuid
        req=l.WriteRequest(name="Bowl",facts="ชาม",current=self.fields,use_photos=True,
                           photo_ids=["a.png"],review_id=uuid.uuid4())
        photos=[{"data":"one"}]
        key=l.fit_context(req,photos)
        c=l.IntentChoice(phrase="bowl gift",intent="Recipient",fit="Use",family="gift",
                         reason="Plausible",decision="Detail",opportunity=50)
        l.save_fit(req.review_id,key,[c])
        cached=l.load_fit(req.review_id,key,{"bowl gift"})["bowl gift"]
        self.assertEqual(cached.fit,"Use")
        self.assertIsNone(cached.decision)
        self.assertIsNone(cached.opportunity)
        self.assertFalse(l.load_fit(uuid.uuid4(),key,{"bowl gift"}))
        self.assertFalse(l.load_fit(req.review_id,key,{"other gift"}))
        self.assertNotEqual(key,l.fit_context(req,[{"data":"two"}]))
        req.locked_tags=["bowl gift"]
        req.evidence.keywords=[r.Keyword(phrase="bowl gift",clicks="900")]
        self.assertEqual(key,l.fit_context(req,photos))
        req.facts="ชามไม้"
        self.assertFalse(l.load_fit(req.review_id,l.fit_context(req,photos),{"bowl gift"}))

    def test_v12_review_reuses_only_matching_product(self):
        import research as r, uuid
        tags=[f"bell {i}" for i in range(13)]
        prior=dict(name="Bell",pipeline="hydrogen",target="review",review_id=str(uuid.uuid4()),
                   current=dict(self.fields,tags=tags),facts="Brass bell",
                   evidence=dict(source="eRank",keywords=[dict(phrase=t,checked_on=r.today()) for t in tags]))
        def output(terms):
            return SimpleNamespace(output_text=json.dumps(dict(title="Bell",description="A bell",questions=[],
                match="no photos",summary="Checked",choices=[dict(phrase=t,intent="Product",
                family=t,fit="Seller",reason="review") for t in terms])))
        with patch.object(self.app,"get_genai_client") as client:
            ai=client.return_value
            ai.interactions.create.side_effect=[output(tags),output([]),output(tags)]
            ai.decisions.create.return_value.answers={f"tag{i}":SimpleNamespace(choice="Core",confidence=.9) for i in range(13)}
            for expected,facts in [(0,"Brass bell"),(13,"Brass bell"),(0,"Bronze bell")]:
                got=self.client.post("/api/listings/generate",json=dict(prior,facts=facts))
                self.assertEqual(got.status_code,200,got.text[:200])
                self.assertEqual(got.json()["portfolio"]["reused_fit"],expected)
                if expected:
                    prompt=ai.interactions.create.call_args.kwargs["input"][-1]["text"]
                    self.assertIn('"allowed_tags": []',prompt)
                    self.assertNotIn(prior["review_id"],prompt)

    def test_v12_review_historical_demand_only(self):
        import listings as l, research as r
        terms=["collector gift","vintage figure","other decor","new gift","figurine","small gift"]
        choices=[l.IntentChoice(phrase=t,intent="Theme",fit="Uncertain",family=t,reason="Missing")
                 for t in terms]
        req=l.WriteRequest(name="Figure",facts="A figurine",current=self.fields,
             evidence=r.Evidence(recovery_tags=[terms[i] for i in [0,1,2,4,5]]))
        rows={t:r.Keyword(phrase=t,clicks="20",checked_on=r.today()) for t in terms}
        rows[terms[2]].clicks="< 20"
        client=Mock()
        client.decisions.create.return_value.answers={f"fit{i}":SimpleNamespace(choice=v,confidence=conf)
            for i,(v,conf) in enumerate([("Commercial",.9),("Commercial",.95),("Direct",.9),("Commercial",.5)])}
        checks=l.recheck_demand(client,req,choices,rows)
        self.assertEqual(len(checks),4)
        self.assertEqual([c.fit for c in choices],["Use","Uncertain","Uncertain","Uncertain","Seller","Uncertain"])
        self.assertEqual(choices[0].intent,"Recipient")
        self.assertNotIn("clicks",str(client.decisions.create.call_args))
        client.decisions.create.return_value.answers={}
        with self.assertRaises(l.HTTPException):l.recheck_demand(client,req,choices,rows)

    def test_v11_orders_consensus_and_fail_closed(self):
        import listings as l, research as r
        req=l.WriteRequest(name="Object",current=self.fields,evidence=r.Evidence(),optimize=True)
        tags=[f"item {i:02}" for i in range(16)]
        choices=[l.IntentChoice(phrase=t,family=t,fit="Seller",intent="Product",reason="Test") for t in tags]
        ai=Mock()
        orders=[]
        def decide(**kw):
            order=[json.loads(v["instructions"].split("Tag: ")[-1]) for v in kw["questions"].values()]
            orders.append(order)
            i=(len(orders)-1)%3
            votes={tags[0]:["Core","Detail","Skip"],tags[1]:["Broad","Core","Core"]}
            return SimpleNamespace(answers={f"tag{n}":SimpleNamespace(choice=votes.get(t,["Detail"]*3)[i],
                                      confidence=.8) for n,t in enumerate(order)})
        ai.decisions.create.side_effect=decide
        labels=l.ordered_decisions(ai,req,[],choices)
        self.assertEqual(len({tuple(o) for o in orders}),3)
        self.assertEqual({c.phrase:c.decision for c in choices if c.phrase in tags[:2]},
                         {tags[0]:"Skip",tags[1]:"Core"})
        self.assertEqual(l.ordered_decisions(ai,req,[],list(reversed(choices))),labels)
        self.assertEqual(orders[:3],orders[3:])
        by={c.phrase:c for c in choices}
        rows={t:r.Keyword(phrase=t,checked_on=r.today()) for t in tags}
        allowed=set(tags[1:])
        sets,bonus=l.order_portfolios(labels,by,allowed,[tags[-1]],{"Product"},rows,{})
        self.assertEqual(len(sets),3)
        self.assertEqual(bonus[tags[-1]],5)
        self.assertTrue(all(tags[0] not in ts and tags[-1] in ts for ts in sets.values()))
        picked,score,_,done=l.optimize_tags(by,rows,allowed,{},sets["Order 1"],[tags[-1]],{"Product"},bonus=bonus)
        self.assertTrue(done)
        self.assertEqual(score,l.portfolio_value(picked,by,rows,{},bonus))
        ai.decisions.create.side_effect=[SimpleNamespace(answers={})]
        with self.assertRaises(l.HTTPException):
            l.ordered_decisions(ai,req,[],choices)

    def test_v10_click_protection_reaches_optimizer(self):
        import listings as l, research as r
        tags=[f"object {i}" for i in range(14)]
        rows={t:r.Keyword(phrase=t,checked_on=r.today(),clicks="40" if i==13 else "Unknown")
              for i,t in enumerate(tags)}
        choices=[l.IntentChoice(phrase=t,family=t,fit="Seller",intent="Product",
                    decision="Core",reason="Match",opportunity=1 if i==13 else 90) for i,t in enumerate(tags)]
        ev=r.Evidence(source="eRank",keywords=list(rows.values()),previous_sets=[tags[1:]])
        req=l.WriteRequest(name="Object",current=self.fields,evidence=ev,optimize=True)
        pins=l.prioritize_verified(req,choices,rows,set(tags))
        self.assertEqual(pins,[tags[-1]])
        proposal=SimpleNamespace(tags=l.select_intents(choices,set(tags),locked=pins),choices=choices)
        ai=Mock()
        def vote(**kw):
            return SimpleNamespace(answers={k:SimpleNamespace(choice=next(iter(q["criteria"])),
                probabilities={x:1/len(q["criteria"]) for x in q["criteria"]}) for k,q in kw["questions"].items()})
        ai.decisions.create.side_effect=vote
        l.review_portfolio(ai,req,[],proposal,rows,set(tags),recovered=pins)
        self.assertIn(tags[-1],proposal.tags)
        choices[0].family=tags[-1]
        rows[tags[0]].clicks="80"
        self.assertEqual(l.prioritize_verified(req,choices,rows,set(tags)),[tags[0]])
        req.locked_tags=[tags[-1]]
        self.assertEqual(l.prioritize_verified(req,choices,rows,set(tags)),[tags[-1]])
        req.locked_tags=[]
        choices[-1].decision="Skip"
        self.assertEqual(l.prioritize_verified(req,choices,rows,set(tags)),[])

    def test_comparison_does_not_substitute_erank(self):
        import asyncio, research as r
        req=r.AdaptiveSearch(tags=[f"tag {i}" for i in range(13)],comparison=True,scrapier=True,
                             evidence=r.Evidence())
        plan=r.AdaptiveResult(seed="bell",measured=13,date=r.today())
        with patch.dict("os.environ",{},clear=True), patch.object(r,"call",new=AsyncMock()) as rpc:
            with self.assertRaises(r.HTTPException):
                asyncio.run(r.reverse_offers(None,req,plan))
            rpc.assert_not_awaited()

    def test_v6_retains_better_history_without_rewriting_model_votes(self):
        import listings, research
        terms = [f"object {n}" for n in range(14)]
        rows = {t:research.Keyword(phrase=t,searches="99" if t==terms[-1] else "Unknown",
                                  checked_on=research.today()) for t in terms}
        choices = [listings.IntentChoice(phrase=t,family=t,fit="Seller",intent="Product",
                        decision="Core",reason="Test") for t in terms]
        ev = research.Evidence(source="eRank",keywords=list(rows.values()),previous_sets=[terms[1:]])
        req = listings.WriteRequest(name="Object",current=self.fields,evidence=ev,optimize=False)
        ai = Mock()
        def choose(**kw):
            answers={}
            for task,q in kw["questions"].items():
                opts=q["criteria"]
                winner=next(k for k,v in opts.items() if set(json.loads(v))==set(terms[:13]))
                answers[task]=SimpleNamespace(choice=winner, probabilities={k:float(k==winner) for k in opts})
            return SimpleNamespace(answers=answers)
        ai.decisions.create.side_effect=choose
        proposal=SimpleNamespace(tags=terms[:13],choices=choices)
        listings.review_portfolio(ai,req,[],proposal,rows,set(terms))
        self.assertEqual(proposal.portfolio.winners["Overall"],"Original")
        self.assertEqual(proposal.portfolio.selected,"Previous")
        self.assertEqual(set(proposal.tags),set(terms[1:]))
        req.locked_tags=[terms[0]]
        proposal=SimpleNamespace(tags=terms[:13],choices=choices,portfolio=None)
        listings.review_portfolio(ai,req,[],proposal,rows,set(terms))
        self.assertIn(terms[0],proposal.tags)
        if proposal.portfolio:
            self.assertFalse(proposal.portfolio.baseline)

    def test_v7_optimizer_matches_exhaustive_and_reports_limit(self):
        from itertools import combinations
        import listings as l, research as r
        terms = ["bell "+str(i) for i in range(14)]+["metal ornament","temple gift"]
        by = {t:l.IntentChoice(phrase=t,family=t,fit="Seller",reason="ok",decision="Core",
                  opportunity=30+i,intent="Recipient" if i==15 else "Product") for i,t in enumerate(terms)}
        by[terms[12]].family=terms[11]
        by[terms[13]].fit="Reject"
        rows={t:r.Keyword(phrase=t,searches="20") for t in terms}
        groups=[g for g in combinations(terms,13) if terms[0] in g and terms[-1] in g
                and terms[13] not in g and len({by[t].family for t in g})==13]
        args=(by,rows,set(terms),{},list(groups[0]),[terms[0]],{"Product","Recipient"})
        tags,value,n,done=l.optimize_tags(*args)
        self.assertTrue(done)
        self.assertEqual(value,max(l.portfolio_value(g,by,rows,{}) for g in groups))
        self.assertIn(set(tags),[set(g) for g in groups])
        tags,_,_,done=l.optimize_tags(*args,limit=1)
        self.assertFalse(done)
        self.assertEqual(tags,list(groups[0]))

    def test_v7_automatic_recovery_once_and_stale_lock_protection(self):
        import research as r
        tags=["bell "+str(n) for n in range(14)]
        evidence=dict(source="eRank",recovery_tags=tags[:13], keywords=[
            dict(phrase=t,checked_on=r.today()) for t in tags])
        req=dict(name="Temple bell",target="review",current=dict(self.fields,tags=tags[:12]+tags[-1:]),
                 evidence=evidence,locked_tags=tags[:1])
        def output(ok):
            return SimpleNamespace(output_text=json.dumps(dict(title="Temple bell",description="A bell",questions=[],
                match="no photos",summary="Checked",choices=[dict(phrase=t,intent="Product",
                family=t,fit="Seller" if ok or i else "Reject",reason="review") for i,t in enumerate(tags[:13])])))
        with patch.object(self.app,"get_genai_client") as client:
            writer=client.return_value.interactions.create
            writer.side_effect=[output(False),output(True)]
            got=self.client.post("/api/listings/generate",json=req)
            self.assertEqual(got.status_code,200,got.text[:250])
            self.assertEqual(set(got.json()["tags"]),set(tags[:13]))
            self.assertIn("Recovered",got.json()["summary"])
            self.assertEqual(writer.call_count,2)
            writer.reset_mock()
            writer.side_effect=[output(False),output(False)]
            self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)
            self.assertEqual(writer.call_count,2)
            writer.reset_mock()
            writer.side_effect=[output(False)]
            evidence["keywords"][12]["checked_on"]="2000-01-01"
            self.assertEqual(self.client.post("/api/listings/generate",json=req).status_code,409)
            self.assertEqual(writer.call_count,1)

    def test_v8_semantic_cost_and_specificity(self):
        import listings as l, research as r
        a,b,c = map(l.semantic_terms,["animal sculpture","animal statue","elephant figurine"])
        self.assertGreater(l.overlap_cost(a,b),l.overlap_cost(a,c))
        hit = r.Keyword(phrase="elephant statue",clicks="38")
        self.assertLess(l.overlap_cost(a,b,hit,hit),l.overlap_cost(a,b))
        choice=l.IntentChoice(phrase="animal sculpture",family="sculpture",fit="Seller",
                              decision="Core",intent="Product",reason="ok")
        self.assertGreater(l.specificity_penalty(choice),
                           l.specificity_penalty(choice.model_copy(update={"phrase":"elephant sculpture"})))
        self.assertTrue(l.WriteRequest(name="Art",current=self.fields).optimize)
        self.assertEqual(l.PortfolioReview(sets={},winners={},scores={},votes=[]).scoring_version,"V7")

    def test_v8_clicks_beat_unengaged_volume(self):
        import listings as l, research as r
        c=l.IntentChoice(phrase="wood elephant",family="elephant",fit="Seller",
                         decision="Core",intent="Product",reason="ok")
        strong=r.Keyword(phrase=c.phrase,searches="49",clicks="40",ctr="82%")
        weak=r.Keyword(phrase=c.phrase,searches="900",clicks="9",ctr="1%")
        self.assertGreater(l.commercial_opportunity(c,strong),l.commercial_opportunity(c,weak))
        self.assertLess(l.commercial_opportunity(c,strong.model_copy(update={"clicks":"1","ctr":"100%"})),
                        l.commercial_opportunity(c,strong))

    def test_generic_cap_and_demand_weight(self):
        import listings as l, research
        generic = ["desk decor", "office gift", "shelf display", "home art"]
        terms = generic + [f"ganesha {i}" for i in range(10)]
        pool = {t:l.IntentChoice(phrase=t, family=t, intent="Product", reason="Test",
                                 fit="Seller", decision="Core") for t in terms}
        rows = {t:research.Keyword(phrase=t, searches="500", clicks="100", ctr="70%") for t in terms}
        for t,c in pool.items():
            c.opportunity = l.commercial_opportunity(c, rows[t])
        self.assertLess(pool[generic[0]].opportunity, pool[terms[-1]].opportunity)
        self.assertFalse(l.select_intents(pool.values(),set(pool),locked=generic))
        greedy = l.select_intents(pool.values(),set(pool))
        best, *_ = l.optimize_tags(pool,rows,set(pool),{},terms[:13],generic[:1],set())
        for result in (greedy,best):
            self.assertEqual(len(result),13)
            self.assertEqual(len(set(generic).intersection(result)),3)
            self.assertIn(generic[0],result)

    def test_commercial_opportunity(self):
        import listings, research
        c = listings.IntentChoice(phrase="wood animal",intent="Product",family="Animal",
                                  reason="Test",fit="Seller",decision="Core")
        row = research.Keyword(phrase=c.phrase, searches="100", clicks="70", ctr="70%", competition="1,000")
        score = listings.commercial_opportunity
        for name, value in [("searches","< 20"), ("clicks","< 20"), ("ctr","< 20%"),
                            ("competition","900,000")]:
            self.assertGreater(score(c,row),score(c,row.model_copy(update={name:value})))
        self.assertGreater(score(c,row),score(c.model_copy(update={"fit":"Use"}),row))
        self.assertIsNone(score(c,research.Keyword(phrase=c.phrase,competition="1")))
        self.assertIsNone(score(c.model_copy(update={"decision":"Skip"}),row))
        self.assertIsNone(score(c.model_copy(update={"fit":"Uncertain"}),row))
        self.assertEqual(score(c,row.model_copy(update={"ctr":"147%"})),
                         score(c,row.model_copy(update={"ctr":"100%"})))
        self.assertLessEqual(score(c,row),100)

    def test_commercial_set_replaces_weak_competitive_tag(self):
        import listings, research
        choices = [listings.IntentChoice(phrase=f"object {i}", intent="Product", family=str(i),
                   reason="Test", fit="Seller", decision="Core") for i in range(14)]
        rows = {c.phrase:research.Keyword(phrase=c.phrase,searches="100",clicks="50",ctr="50%",
                competition="10,000") for c in choices}
        rows["object 12"].competition = "1,000,000"
        for c in choices:
            c.opportunity = listings.commercial_opportunity(c, rows[c.phrase])
        self.assertIn("object 12",listings.select_intents(choices,set(rows)))
        best = listings.select_intents(choices,set(rows),rows,"Commercial")
        self.assertEqual(len(best),13)
        self.assertNotIn("object 12",best)
        self.assertIn("object 13",best)

    def test_portfolio_rotation_and_validation(self):
        import listings, research
        tags = [f"animal {i}" for i in range(16)]
        rows = {t:research.Keyword(phrase=t, source="eRank",
                    searches="53" if i >= 13 else "Unknown") for i,t in enumerate(tags)}
        choices = [listings.IntentChoice(phrase=t, intent="Recipient" if i == 1 else "Product",
                     family=t, reason="Test", fit="Seller", decision="Core") for i,t in enumerate(tags)]
        choices[-1].fit = "Reject"
        allowed = set(tags[:-2]) | {tags[-1]}
        original = listings.select_intents(choices, allowed)
        req = listings.WriteRequest(name="Animal", current=self.fields)
        proposal = SimpleNamespace(choices=choices, tags=original)
        ai = Mock()
        def decide(**kw):
            answers = {}
            for task,question in kw["questions"].items():
                opts = question["criteria"]
                self.assertEqual(len(opts),2)
                for value in opts.values():
                    terms = json.loads(value)
                    self.assertEqual(len(set(terms)),13)
                    self.assertTrue(set(terms) <= set(tags[:14]))
                    self.assertIn(tags[1],terms)
                best = next(k for k,v in opts.items() if tags[13] in json.loads(v))
                answers[task] = SimpleNamespace(choice=best,
                    probabilities={k:.9 if k == best else .1 for k in opts})
            return SimpleNamespace(answers=answers)
        ai.decisions.create.side_effect = decide
        listings.review_portfolio(ai, req, [], proposal, rows, allowed)
        self.assertIn(tags[13], proposal.tags)
        self.assertEqual(proposal.portfolio.sets["Original"], original)
        self.assertAlmostEqual(proposal.portfolio.scores["Overall"]["Balanced"], .9)
        self.assertEqual(proposal.portfolio.votes, ["Balanced"]*2)
        ai.decisions.create.side_effect = None
        ai.decisions.create.return_value.answers = {}
        proposal.tags = original
        with self.assertRaises(listings.HTTPException) as err:
            listings.review_portfolio(ai, req, [], proposal, rows, allowed)
        self.assertEqual(err.exception.status_code,502)
        self.assertEqual(proposal.tags, original)
        ai.reset_mock()
        listings.review_portfolio(ai, req, [], proposal, rows, set(original))
        ai.decisions.create.assert_not_called()

    def test_product_fit_filters_before_selection(self):
        import listings, research
        for intent in ("Theme", "Style", "Occasion"):
            item = listings.IntentChoice(phrase="garden decor", intent=intent, family="Garden",
                                         reason="Possible use", fit="Use")
            listings.check_fit(item, "decor", 3)
            self.assertEqual(item.fit, "Uncertain")
        from PIL import Image
        tags = ["wood elephant","trunk down elephant","carved elephant","elephant art","vintage elephant"]
        choices = [dict(phrase=t,fit=fit,intent="Product",family=t,reason="Check") for t,fit in
                   zip(tags,["Seller","Photo","Photo","Reject","Uncertain"])]
        req = listings.WriteRequest(name="Elephant", facts="wood elephant",target="review",
            current={**self.fields,"tags":tags},evidence={"keywords":[
                {"phrase":t,"checked_on":research.today()} for t in tags]})
        ai = Mock()
        result = dict(title="Wood elephant",description="Wood elephant",summary="Fit",questions=[],
                      choices=choices,match="no photos")
        writer=ai.interactions.create
        writer.return_value.output_text=json.dumps(result)
        self.assertEqual(listings.write_copy(req,ai).tags,tags[:1])
        req.use_photos=True
        req.photo_ids=["original.png"]
        Image.new("RGB",(20,20)).save(self.app.db.OUTPUTS_DIR / "original.png")
        with patch.object(self.app.db,"get_image_record",return_value={"operation":"upload"}) as record:
            result["match"]="consistent"
            writer.return_value.output_text=json.dumps(result)
            answer=listings.write_copy(req,ai)
            self.assertEqual(answer.tags,tags[:2])
            self.assertEqual(answer.photo_count,1)
            self.assertEqual(writer.call_args.kwargs["input"][0]["type"],"image")
            req.facts="carved elephant made of wood"
            self.assertEqual(listings.write_copy(req,ai).tags,tags[:3])
            result["match"]="conflict"
            writer.return_value.output_text=json.dumps(result)
            with self.assertRaises(listings.HTTPException):
                listings.write_copy(req,ai)
            record.return_value={"operation":"generate"}
            with self.assertRaises(listings.HTTPException):
                listings.write_copy(req,ai)
            self.assertEqual(writer.call_count,4)

    def test_intent_selection(self):
        import listings
        def term(phrase, family, intent="Product"):
            return listings.IntentChoice(phrase=phrase, family=family, intent=intent, reason="Fit",fit="Seller")
        terms=[term("wooden figure","Figure"),term("wood figurine","Alternate"),
               term("pottery","Ceramics"),term("collectable item","Collector","Collection"),
               term("item for fans","Collector","Recipient"),term("missing","Other","Style")]
        terms.insert(0,term("wood","Broad","Subject"))
        allowed={t.phrase for t in terms[:-1]}
        self.assertEqual(listings.select_intents(terms,allowed),["wooden figure","collectable item","pottery"])
        pool=[term("item "+str(i),str(i)) for i in range(18)]+[term("gift","Gift","Recipient")]
        picks=listings.select_intents(pool,{t.phrase for t in pool})
        self.assertEqual(len(picks),13)
        self.assertEqual(picks[1],"gift")

    def test_discovery_uses_originals_and_no_prior_copy(self):
        from PIL import Image
        db = self.app.db
        Image.new("RGB",(10,10)).save(db.OUTPUTS_DIR / "discovery.png")
        req = dict(name="Elephant",facts="Teak",target="discovery",seed="elephant",use_photos=True,
                   photo_ids=["discovery.png"],evidence={"warnings":["OLD_COPY"]})
        ai = Mock()
        def idea(t,n=1):
            return dict(phrase=t,photo=n,detail="Seen",basis="Photo" if n else "Seller")
        data=dict(match="consistent",ideas=[idea("Brown elephant"),idea("brown  elephant"),
                  idea("teak elephant",0),idea("carved elephant"),idea("wrong view",3),idea("Elephant")])
        with patch.object(self.app,"get_genai_client",return_value=ai), \
             patch.object(db,"get_image_record",return_value={"operation":"upload"}) as record:
            writer=ai.interactions.create
            writer.return_value.output_text=json.dumps(data)
            def run():
                return self.client.post("/api/listings/generate",json=req)
            self.assertEqual([i["phrase"] for i in run().json()["ideas"]],["brown elephant","teak elephant"])
            self.assertNotIn("OLD_COPY",writer.call_args.kwargs["input"][-1]["text"])
            self.assertEqual(writer.call_args.kwargs["input"][0]["type"],"image")
            data["match"]="conflict"
            writer.return_value.output_text=json.dumps(data)
            self.assertEqual(run().status_code,409)
            record.return_value={"operation":"generate"}
            self.assertEqual(run().status_code,409)
            req["photo_ids"]=[]
            self.assertEqual(run().status_code,409)
            req["use_photos"]=False
            self.assertEqual(run().status_code,422)
            self.assertEqual(writer.call_count,2)

    def test_discovery_terms_take_priority_without_extra_queries(self):
        import asyncio, research
        ideas=[dict(phrase=f"item {n}",basis="Photo",photo=1,detail="Shape") for n in range(8)]
        req=research.Search(seed="item",ideas=ideas)
        related=[dict(keyword=f"item {n}") for n in range(7,19)]
        with patch.object(research,"call",new=AsyncMock(side_effect=[
                {},{"keywords":related},{"listings":[]},{"keywords":{}}])) as tool:
            ev=asyncio.run(research.collect(None,req))
        self.assertEqual(tool.await_count,4)
        self.assertEqual(tool.call_args.kwargs["keywords"],["item"]+[f"item {n}" for n in range(19)])
        self.assertEqual(ev.keywords[1].intent,"Photo 1 · Shape")
        self.assertEqual(ev.ideas,req.ideas)

    def test_reverse_focus(self):
        import asyncio, research
        tags = [f"elephant {i}" for i in range(13)]
        ev = research.Evidence(source="eRank", keywords=[
            research.Keyword(phrase="elephant statue",source="Seller seed"),
            *[research.Keyword(phrase=t, searches="45", checked_on=research.today()) for t in tags]])
        req = research.AdaptiveSearch(tags=tags,evidence=ev,reverse=True,scrapier=True)
        plan = research.adaptive_plan(req)
        self.assertEqual(plan.click_count,0)
        item = dict(title="Elephant Statue", shop_name="Shop", listing_id="12", rating=4.8, review_count=90)
        response = Mock()
        response.json.return_value = {"data":{"listings":[dict(item,listing_id="13",review_count=3),
                item,dict(item,title="Elephant digital statue",shop_name="Bad")]}}
        with patch.dict("os.environ",SCRAPIER_API_KEY="test"), patch.object(research.httpx,"AsyncClient") as client, \
                patch.object(research,"call",new=AsyncMock(return_value={"tags":["elephant decor"]})) as rpc:
            client.return_value.__aenter__.return_value.get=AsyncMock(return_value=response)
            asyncio.run(research.reverse_offers(None,req,plan))
            rpc.assert_awaited_once_with(None,"get_listing_details",listing_id=12)
            ev.adaptive=plan
            self.assertEqual(ev.shop_counts,{"elephant decor":1})
            self.assertIn("Scrapier",plan.note)
            ev.adaptive=None
            ev.keywords[1].clicks=ev.keywords[2].clicks="20"
            self.assertIsNone(research.adaptive_plan(req))

    def test_adaptive_expansion(self):
        import asyncio, research
        tags = [f"elephant {i}" for i in range(13)]
        ev = research.Evidence(source="eRank",keywords=[
            research.Keyword(phrase="teak elephant",source="Seller seed"),
            *[research.Keyword(phrase=t,checked_on=research.today(),
                searches="< 20" if i < 6 else "Unknown") for i,t in enumerate(tags)]],
            alternatives=["elephant 1","elephant gift","gift for collector"])
        req = research.AdaptiveSearch(tags=tags,evidence=ev)
        with patch.object(research,"call",new=AsyncMock(side_effect=[
                {}, {"keywords":[{"keyword":"elephant lamp"},{"keyword":"Elephant Gift"}]},
                {"keywords":{"elephant gift":{"avg_searches":"42"}}}])) as rpc:
            result=asyncio.run(research.collect(None,req))
            self.assertEqual(result.seed,"elephant")
            self.assertEqual(result.measured,6)
            self.assertEqual(rpc.call_count,3)
            self.assertEqual(rpc.call_args_list[1].kwargs["keyword"],"elephant")
            self.assertEqual(result.rows[0].searches,"42")
            self.assertNotIn("elephant lamp",[r.phrase for r in result.rows])
            self.assertEqual(sum(r.phrase=="elephant gift" for r in result.rows),1)
            ev.adaptive=result
            self.assertEqual(asyncio.run(research.collect(None,req)),result)
            self.assertIn("elephant gift",ev.measurements())
            ev.adaptive=None
            ev.keywords[-1].searches="1,234"
            self.assertEqual(research.adaptive_plan(req).demand_count, 1)
            ev.keywords[1].searches="20"
            ev.keywords[2].searches="30"
            self.assertIsNone(asyncio.run(research.collect(None,req)))
            ev.keywords[-1].checked_on=""
            with self.assertRaises(research.HTTPException):
                asyncio.run(research.collect(None,req))
            self.assertEqual(rpc.call_count,3)

    def test_keyword_v2_prioritizes_verified_matches(self):
        import research, asyncio
        tags = ["elephant figurine", "brown figurine"] + [f"elephant {i}" for i in range(11)]
        ev = research.Evidence(source="eRank", keywords=[
            research.Keyword(phrase="wood elephant figurine",source="Seller seed"),
            *[research.Keyword(phrase=t,checked_on=research.today(),searches="< 20") for t in tags]])
        req = research.AdaptiveSearch(tags=tags,evidence=ev)
        with patch.object(research,"call",new=AsyncMock(side_effect=[
                {}, {"keywords":[{"keyword":"elephant gift"},{"keyword":"elephant lamp","avg_searches":9000}]},
                {"keywords":[{"keyword":"brown figurines","avg_searches":{"value":"51"}},
                             {"keyword":"elephant gift"}]},
                {"keywords":{"brown figurines":{"avg_searches":"< 20"}}}])) as rpc:
            result=asyncio.run(research.collect(None,req))
            self.assertEqual((result.seed,result.secondary,result.demand_count),("elephant","figurine",0))
            self.assertEqual(rpc.call_args_list[-1].kwargs["keywords"],["brown figurines","elephant gift"])
            self.assertEqual(result.rows[0].searches,"< 20")
            self.assertFalse(result.rows[1].checked_on)

    def test_demand_preserves_fit_and_families(self):
        import listings, research
        terms = ["generic gift","wood animal","animal statue","metal statue"]
        rows = {t:research.Keyword(phrase=t,searches=v) for t,v in zip(terms,["9000","Unknown","40","100"])}
        choices = [listings.IntentChoice(phrase=t,intent="Product",family="object",reason="test",
                   fit="Reject" if i==3 else "Seller",decision="Broad" if not i else "Core")
                   for i,t in enumerate(terms)]
        self.assertEqual(listings.select_intents(choices,set(terms),rows,"Demand"),["animal statue"])

    def test_matching_shops_and_title_conflicts(self):
        import research
        ideas = [research.SearchIdea(phrase="nine ganesha figures", cluster="Subject",
                    basis="Seller", photo=0, detail="Confirmed display")]
        for seed,title in [("framed ganesha display","Blue Ganesha Canvas on Frame"),
                           ("framed ganesha display","Krishna figurine frame"),
                           ("framed ganesha display","Ganesha photo frame"),
                           ("gong with stand","Steel shooting targets with gong"),
                           ("standing ganesha statue","Standing Ganesha statue STL"),
                           ("temple bell","Temple stand")]:
            self.assertTrue(research.offer_exclusion(seed,title,ideas), title)
        self.assertFalse(research.offer_exclusion("framed ganesha display","Ganesha Shadow Box",ideas))
        self.assertFalse(research.offer_exclusion("temple bell","Chinese temple bells on a stand",[]))
        offers=[research.Offer(listing_id=i, title="bell",shop=name,price="",query="",
                tags=["Temple bell","temple  bell"],exclusion="Different product" if name=="C" else "")
                for i,name in enumerate(["A","a","B","C","Unknown"],1)]
        self.assertEqual(research.Evidence(offers=offers).model_dump()["shop_counts"],{"temple bell":2})

    def test_clusters_share_one_bounded_check(self):
        import research, asyncio
        groups = {"Product":"bell stand","Subject":"elephant bell","Detail":"brown bell"}
        ideas = [research.SearchIdea(phrase=t,cluster=c,basis="Seller",photo=0,detail="Test")
                 for c,t in groups.items()]
        ev = research.Evidence(ideas=ideas, offers=[research.Offer(listing_id=1,title="Digital",
            exclusion="STL",shop="C",tags=["bell gift"],query="",price="")])
        tags=[f"bell {n}" for n in range(13)]
        ev.alternatives=[f"bell {n}" for n in range(13,23)]
        req=research.AdaptiveSearch(tags=tags,evidence=ev)
        plan=research.AdaptiveResult(seed="bell",secondary="temple",measured=0,date=research.today())
        with patch.object(research,"call",new=AsyncMock(side_effect=[
                {"keywords":[{"keyword":f"bell {i}","avg_searches":1000} for i in range(23)]},
                {"keywords":[{"keyword":"brown bell"}]},
                {"keywords":[{"keyword":"bell stand"}]},
                {"keywords":[{"keyword":"elephant bell"}]}, {"keywords":{}}])) as rpc:
            result=asyncio.run(research.expand_keywords(None,req,plan))
            self.assertEqual(rpc.await_count,5)
            self.assertEqual(result.clusters,{"Product":"bell stand","Subject":"elephant bell"})
            self.assertEqual(len(result.rows),20)
            self.assertTrue(set(groups) <= {r.intent for r in result.rows})
            self.assertNotIn("bell gift",rpc.call_args.kwargs["keywords"])

    def test_competitor_screen_precedes_detail_selection(self):
        import research, asyncio
        items=[dict(listing_id=i,rank=i,shop_name=str(i),title="Gong with stand" if i>1 else "Gong target")
               for i in range(1,7)]
        with patch.object(research,"call",new=AsyncMock(side_effect=[
                {},{"keywords":[{"keyword":f"other {i}"} for i in range(12)]},{"listings":items},
                *[{"tags":["Gong decor"]} for i in range(5)],{"keywords":{}}])) as rpc:
            ev=asyncio.run(research.collect(None,research.Search(seed="gong with stand")))
            self.assertEqual([o.listing_id for o in ev.offers],[2,3,4,5,6])
            self.assertEqual(ev.shop_counts["gong decor"],5)
            self.assertEqual(ev.keywords[1].phrase,"gong decor")

    def test_research_route_carries_only_checked_terms_without_extra_live_requests(self):
        import research
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def connector():
            yield None
        tags = [f"figure {n}" for n in range(13)]
        payload = dict(seed="new query", previous_tags=tags, previous=dict(
            source="eRank",keywords=[dict(phrase=t,checked_on=research.today()) for t in tags]))
        with (patch.dict(os.environ, ERANK_VIA_CHATGPT="1"),
              patch.object(research.shutil, "which", return_value="codex"),
              patch.object(research, "chatgpt_session", connector),
              patch.object(research, "call", new=AsyncMock(side_effect=[
                  {}, {}, {"listings":[]}, {"keywords":{}}])) as calls,
              TestClient(self.app.app, base_url="http://127.0.0.1", client=("127.0.0.1",5000)) as local):
            result = local.post("/api/listings/research", json=payload)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()["previous_sets"],[tags])
            self.assertEqual([r["phrase"] for r in result.json()["history"]],tags)
            self.assertEqual(calls.await_count,4)

    def test_cumulative_search_rechecks_stale_rows_and_respects_precedence(self):
        import asyncio, research
        today = research.today()
        tags = [f"item {i}" for i in range(13)]
        earlier = [f"item {i}" for i in range(13,26)]
        previous = research.Evidence(source="eRank",previous_sets=[tags,earlier],keywords=[
            research.Keyword(phrase=f"item {i}", searches="250", checked_on=today if i==1 else "2001-01-01",
                             reason="Old product claim") for i in range(50)])
        current = research.Evidence(source="eRank",keywords=[
            research.Keyword(phrase=tags[0],checked_on=today,searches="27")])
        async def lookup(session, sources):
            return [research.Keyword(phrase=t,checked_on=today if t!=tags[2] else "",searches="55")
                    for t in sources]
        with patch.object(research,"keyword_rows",new=AsyncMock(side_effect=lookup)) as rpc:
            asyncio.run(research.carry_history(None,current,previous,tags))
            self.assertEqual([len(c.args[1]) for c in rpc.await_args_list],[20,18])
            self.assertEqual(current.previous_sets,[tags,earlier])
            self.assertNotIn(tags[2],current.measurements())
            self.assertTrue(current.warnings)
            self.assertEqual(current.measurements()[tags[0]].searches,"27")
            self.assertEqual(current.measurements()[tags[1]].reason,"")
            self.assertNotIn(tags[1],current.measurements(fresh=True))
            current.tag_checks=[research.Keyword(phrase=tags[1],searches="Unknown")]
            self.assertFalse(current.measurements()[tags[1]].checked_on)
            previous.needs_review=True
            blank=research.Evidence()
            asyncio.run(research.carry_history(None,blank,previous,tags))
            self.assertFalse(blank.history or blank.previous_sets)
            self.assertEqual(rpc.await_count,2)

    def test_cumulative_portfolios_revise_ineligible_tags(self):
        import listings, research
        terms=[f"object {i}" for i in range(17)]
        rows=[research.Keyword(phrase=t,searches="50",checked_on=research.today()) for t in terms]
        ev=research.Evidence(source="eRank",keywords=rows[:13],history=rows[13:],
                             previous_sets=[terms[1:14],terms[4:17]])
        choices=[listings.IntentChoice(phrase=t,fit="Seller",decision="Core",intent="Product",
                                      reason="Test",family=t) for t in terms]
        choices[-1].fit="Reject"
        choices[-2].decision="Skip"
        ai=Mock()
        def choose(**kw):
            answers={}
            for task,q in kw["questions"].items():
                options=q["criteria"]
                winner=next(k for k,v in options.items() if set(json.loads(v))==set(terms[1:14]))
                answers[task]=SimpleNamespace(choice=winner,probabilities={k:float(k==winner) for k in options})
            return SimpleNamespace(answers=answers)
        ai.decisions.create.side_effect=choose
        proposal=SimpleNamespace(choices=choices,tags=terms[:13])
        req=listings.WriteRequest(name="Object",current=self.fields,evidence=ev,optimize=False)
        listings.review_portfolio(ai,req,[],proposal,ev.measurements(),set(terms)-{terms[-2]})
        self.assertEqual(proposal.portfolio.winners["Overall"],"Previous")
        self.assertIn("Earlier revised",proposal.portfolio.sets)
        self.assertEqual(set(proposal.tags),set(terms[1:14]))
        for group in proposal.portfolio.sets.values():
            self.assertEqual(len(set(group)),13)
            self.assertFalse(set(group)&set(terms[-2:]))

    def test_research_tools(self):
        import asyncio
        import research
        samples = [
            {}, {"keywords":[{"keyword":"elephant statue"}]},
            {"listings":[dict(listing_id=1, rank=1, shop_name="Shop", title="Elephant", price=12, currency_code="USD")]},
            {"tags":["elephant statue", "teak figure", "cat gift"]},
            {"keywords":{"elephant statue":{"avg_searches":{"value":"53"},"competition":{"value":0}}}},
        ]
        session = AsyncMock()
        session.call_tool.side_effect = [SimpleNamespace(isError=False, structuredContent=x,
            content=[SimpleNamespace(text=json.dumps(x))]) for x in samples]
        result = asyncio.run(research.collect(session, research.Search(seed="Teak elephant")))
        self.assertEqual(result.keywords[0].searches,"Unknown")
        self.assertEqual(result.keywords[1].searches,"53")
        self.assertEqual(result.keywords[1].competition,"0")
        self.assertEqual(result.keywords[2].phrase, "teak figure")
        self.assertEqual(result.keywords[2].source, "Competitor tag")
        self.assertNotIn("cat gift", session.call_tool.call_args.args[1]["keywords"])


if __name__ == "__main__":
    unittest.main()
