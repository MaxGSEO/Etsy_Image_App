"""Run with system Python and Playwright against the isolated QA server only."""
import csv
import hashlib
import io
import os
import json
import tempfile
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:8920"
OUT = Path(tempfile.mkdtemp(prefix="studio-results-"))
print(OUT, flush=True)


def check(page, number, family, width):
    api = page.request
    old = URL + "/api/listings/" + str(UUID(int=number))
    source = api.get(old).json()
    original = source["buyer_photos"]
    key = str(uuid4())
    path = URL + "/api/listings/" + key
    data = dict(source, revision=0, simulation=True, buyer_photos=[],
                offer=dict(source["offer"], reviewed=False))
    saved = api.put(path, data=data)
    assert saved.ok, saved.text()[:300]
    prefix = f"{family}-{width}"
    page.goto(URL + "/?qa=" + key + "#products/photos/" + key)
    loc = page.locator
    expect(loc("#lsProductTitle")).to_have_text(source["name"])
    stage = lambda name: loc(f'#lsSteps [data-step="{name}"]').click()
    loc("#lsPick").press("Enter")
    loc("#lsFilter").fill("")
    for i in (1, 0, 2):
        loc("#lsChoices button").filter(has_text=original[i]["image_id"]).click()
    loc("#lsDone").click()
    loc('[data-pos="1"] [data-action="cover"]').click()
    for i, photo in enumerate(original):
        loc(f'[data-pos="{i}"] [data-action="select"]').click()
        loc("#lsAlt").fill(photo["alt"])
        loc("#lsOriginal").check()
    stage("copy")
    fields = source["fields"]
    expect(loc("#lsTitle")).to_have_value(fields["title"])
    expect(loc("#lsDescription")).to_have_value(fields["description"])
    assert loc("#lsChips button").all_text_contents() == fields["tags"]
    assert len(fields["tags"]) == 13
    page.screenshot(path=OUT / (prefix + "-copy.png"))
    stage("offer")
    loc('#lsOffer [name=price]').fill("48.00")
    stage("review")
    if family == "gong":
        assert source["contents"] == "unsure"
        with page.expect_response(lambda r: "/rehearse?" in r.url) as blocked:
            loc("#lsRehearse").click()
        assert blocked.value.status == 422 and "contents" in blocked.value.text()
        expect(loc("#lsContents")).to_be_focused()
        loc("#lsContents").select_option("item")
        stage("review")
    loc("#lsReviewed").check()
    with page.expect_response(lambda r: "/rehearse?" in r.url) as result:
        loc("#lsRehearse").click()
    receipt = result.value.json()
    assert receipt["simulation"] and receipt["sent"] is False
    assert receipt["tags"] == 13 and receipt["photos"] == 3
    expect(loc("#lsReceipt")).to_contain_text("Local rehearsal complete")
    loc("#lsReceipt").scroll_into_view_if_needed()
    page.screenshot(path=OUT / (prefix + "-review.png"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    with page.expect_response(lambda r: "/pack?" in r.url) as package, page.expect_download() as download:
        loc("#lsPack").click()
    archive = OUT / (prefix + ".zip")
    assert key in download.value.suggested_filename
    assert package.value.ok
    failure = download.value.failure()
    assert not failure, failure
    download.value.save_as(archive)
    current = api.get(path).json()
    for field in ("fields", "fact_sheet", "photo_ids"):
        assert current[field] == source[field], (prefix, field)
    if family == "gong":
        assert current["contents"] == "item" and not current["description_sections"]
    else:
        assert current["description_sections"] == source["description_sections"]
    assert current["evidence"]["tag_checks"] == source["evidence"]["tag_checks"]
    assert current["simulation"] and current["revision"] == receipt["revision"]
    with ZipFile(archive) as pack:
        assert not pack.testzip() and len(pack.namelist()) == 6
        m = json.loads(pack.read("manifest.json"))
        assert m["status"] == "SIMULATION" and not m["issues"]
        assert m["revision"] == current["revision"] and m["sku"] == source["sku"]
        assert pack.read("listing.txt").decode() == "\n\n".join(
            [fields["title"], ", ".join(fields["tags"]), fields["description"]])
        row = next(csv.DictReader(io.StringIO(pack.read("offer.csv").decode("utf-8-sig"))))
        assert row == {"sku": source["sku"], **{k:str(v) for k,v in current["offer"].items() if k != "etsy"}}
        for photo, ref in zip(m["photos"], original, strict=True):
            raw = pack.read("photos/" + photo["file"])
            assert photo["alt"] == ref["alt"]
            assert hashlib.sha256(raw).hexdigest() == photo["sha256"] == ref["digest"]
    page.reload()
    expect(loc("#lsProductTitle")).to_have_text(source["name"])
    if family == "frame":
        stage("facts")
        if not loc("#lsContents").is_visible():
            loc("#lsIntake summary").first.click()
        loc("#lsContents").select_option("empty")
        stage("review")
        expect(loc("#lsReviewed")).not_to_be_checked()
    assert api.get(old).json() == source
    print(prefix, "OK", flush=True)
    return dict(case=prefix, download_error=failure, receipt=receipt, files=6, sha256=hashlib.sha256(archive.read_bytes()).hexdigest())


with sync_playwright() as pw:
    browser = pw.firefox.launch(executable_path=os.getenv("QA_FIREFOX"))
    results, errors = [], []
    for width in (390, 1440):
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_default_timeout(7000)
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(URL + "/") else r.abort())
        page.on("pageerror", lambda e: errors.append((str(e), e.stack)))
        try:
            for number, family in enumerate(("elephant", "ganesha", "bell", "gong", "frame"), 1):
                results.append(check(page, number, family, width))
                (OUT / "results.json").write_text(json.dumps(results, indent=2))
        except Exception:
            print(page.locator("body").inner_text()[-850:])
            page.screenshot(path=OUT / "error.png")
            raise
        page.goto(URL)
        page.locator("#podLabLink").click()
        page.locator('[data-panel="library"]').click()
        page.locator('#library details').first.locator('summary').click()
        if width == 390:
            for case in ("garden", "overlap"):
                page.locator('#import input').set_input_files(f"tests/pod/fixtures/{case}.json")
                with page.expect_response(lambda r: r.url.endswith("/pod/scans")) as scan:
                    page.locator("#import button").click()
                assert scan.value.ok
        expect(page.locator("#counts")).to_contain_text("3 products")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.screenshot(path=OUT / f"pod-{width}.png")
        page.close()
    browser.close()
    assert not errors, errors
