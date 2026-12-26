"""Run only against qa/r1/serve.py with Playwright."""

import os, json, zipfile
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from PIL import Image, ImageDraw

url = "http://127.0.0.1:8936"
out = Path(os.environ["STUDIO_TEST_EXPORTS"]).parent
row = json.loads(Path(__file__).with_name("sol_v9_v10.json").read_text("utf8"))[0]
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport=dict(width=1440, height=960))
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda e: print(e.text[:180]) if e.type == "error" else None)
    page.route(
        "**/*",
        lambda r: (
            r.continue_()
            if urlsplit(r.request.url).netloc == "127.0.0.1:8936"
            else r.abort()
        ),
    )
    page.on("dialog", lambda d: d.accept())
    loc = page.locator
    try:
        page.goto(url)
        loc("#modeBtnListing").click()
        loc("#lsSteps [data-step=facts]").click()
        loc("#lsName").fill("Studio replay")
        loc("#lsContents").select_option("item")
        loc("#lsFacts").fill(
            "\n".join(k.split(".")[1] + ": " + v for k, v in row["facts"].items())
        )
        loc("#lsQuickStart").click()
        expect(loc("#lsBrief")).to_be_visible()
        page.screenshot(path=out / "brief.png")
        loc("#lsWriteQuick").click()
        expect(loc("#lsProposal")).to_be_visible()
        page.screenshot(path=out / "proposal.png")
        loc("#lsAccept").click()
        loc("#lsSteps [data-step=copy]").click()
        expect(loc("#lsTitle")).to_have_value(row["raw"]["title"]["value"])
        assert (
            loc("#lsDescription")
            .input_value()
            .startswith(row["raw"]["description"]["value"])
        )
        loc("#lsSteps [data-step=facts]").click()
        sample = Image.new("RGB", (900, 800), "white")
        ImageDraw.Draw(sample).ellipse((180, 140, 720, 660), fill="red")
        sample.save(out / "sample.png")
        loc("#lsPhotoFile").set_input_files(out / "sample.png")
        expect(loc("#lsPictures img").first).to_be_visible()
        loc("#lsTools summary").click()
        loc("#lsLocalVision").click()
        expect(loc("#lsQuickObservations button").first).to_be_visible()
        loc("#lsObserve").click()
        expect(loc("#lsQuickObservations")).to_contain_text("A red circle")
        loc("#lsRender").click()
        expect(loc("#lsRendered button")).to_be_visible()
        loc("#lsRendered button").click()
        expect(loc("#lsSlots")).to_contain_text("1 / 20")
        loc("#lsSave").click()
        expect(loc("#lsStatus")).to_contain_text("Saved")
        loc("#lsSteps [data-step=review]").click()
        with page.expect_download() as download:
            loc("#lsPack").click()
        download.value.save_as(out / "browser-export.zip")
        with zipfile.ZipFile(out / "browser-export.zip") as z:
            assert row["raw"]["title"]["value"] in z.read("listing.txt").decode()
            assert len(json.loads(z.read("manifest.json"))["photos"]) == 1
        page.set_viewport_size({"width": 390, "height": 844})
        loc("#lsSteps [data-step=facts]").click()
        loc("#lsQuickStart").scroll_into_view_if_needed()
        page.screenshot(path=out / "mobile.png")
        assert not errors, errors
        print("PASS quick, sections, local vision, remote mock, detail, save and ZIP")
    except Exception:
        page.screenshot(path=out / "failure.png")
        print(errors, loc("#lsStatus").text_content(), loc("#lsMessage").text_content())
        raise
    finally:
        browser.close()
