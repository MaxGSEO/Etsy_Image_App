"""Run against the disposable loopback Studio used by qa/10-integration/serve.py."""

import uuid

import httpx
from playwright.sync_api import sync_playwright, expect


url = "http://127.0.0.1:8920"
with httpx.Client(base_url=url, headers={"Origin": url}) as c, sync_playwright() as sw:
    browser = sw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    p = ctx.new_page()
    p.set_default_timeout(12000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))

    def loc(name):
        return p.locator("#ls" + name)

    def show(key):
        p.goto(url + "/#listing/facts/" + key, wait_until="domcontentloaded")
        loc("OpenSheet").click()
        expect(loc("Prompt")).to_be_visible()
        assert not errors, errors

    path = "/api/listings/" + str(uuid.uuid4())
    d = dict(
        name="Elephant",
        fields=dict(title="Elephant", tags=[], description=""),
        seller_prompts=[
            dict(field="Use", english="Where would you display it?"),
            dict(field="Material", english="What kind of wood is it?"),
            dict(field="Visual notes", english="Are the tusks fixed in place?"),
        ],
    )
    d.update(
        name="Guided interview QA",
        sku="QA-GUIDED-" + path[-6:],
        revision=0,
        simulation=True,
        photo_ids=[],
        buyer_photos=[],
        fact_sheet=[dict(field="Material", value="Wood", status="pending")],
    )
    c.put(path, json=d).raise_for_status()

    def draft():
        return c.get(path).raise_for_status().json()

    try:
        show(path.split("/")[-1])
        loc("Examples button").first.click()
        expect(loc("Answer select")).to_have_value("pending")
        loc("Answer textarea").fill("บนชั้นวางของ")
        p.route(
            "**" + path,
            lambda r: r.fulfill(status=500, json={"detail": "Test outage"}),
            times=1,
        )
        loc("ConfirmNext").click()
        expect(loc("AnswerSave")).to_contain_text("Not saved")
        expect(loc("Answer textarea")).to_have_value("บนชั้นวางของ")
        loc("ConfirmNext").click()
        expect(loc("Turn")).to_contain_text("Question 2", timeout=20000)
        expect(loc("Answer textarea")).to_have_value("Wood")
        assert draft()["revision"] == 2
        p.reload()
        loc("OpenSheet").click()
        expect(loc("Turn")).to_contain_text("1 of 3 answers confirmed")
        loc("Skip").click()
        loc("Examples button").first.click()
        loc("ConfirmNext").click()
        expect(loc("Turn")).to_have_text("2 of 3 answers confirmed", timeout=20000)
        loc("CloseSheet").click()
        after = draft()
        assert after["fields"] == d["fields"] and after["revision"] == 3
        assert [(f["value"], f["status"]) for f in after["fact_sheet"]] == [
            ("Wood", "pending"),
            ("บนชั้นวางของ", "confirmed"),
            ("Fixed tusks", "confirmed"),
        ]
        assert not errors, errors
        print("Guided test passed", flush=True)
    finally:
        browser.close()
