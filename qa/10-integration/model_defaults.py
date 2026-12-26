"""Check the Studio selector and outgoing model header without credentials or inference."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[2] / "static"
origin = "http://127.0.0.1:8920"
sol = "chatgpt/gpt-6.2-sol"
helium = "google/gemini-helium"
models = {"gpt-6.3-astra":"Astra", "gpt-6.2-sol":"Sol"}
session = {"connected":False, "models":{}}
sent = []


def mock(route):
    url = urlsplit(route.request.url)
    path = url.path
    if url.netloc != "127.0.0.1:8920":
        return route.abort()
    if path == "/" or path.startswith("/static/"):
        return route.fulfill(path=root / ("index.html" if path == "/" else Path(path).name))
    if path == "/api/listings/model-options":
        return route.fulfill(json={"local":True, "provider":"openrouter"})
    if path == "/api/listings/chatgpt/start":
        session.update(connected=True, models=models)
        return route.fulfill(json={"url":origin+"/consent"})
    if path == "/api/listings/chatgpt/disconnect":
        session.update(connected=False, models={})
    if path.startswith("/api/listings/chatgpt/"):
        return route.fulfill(json=session)
    if path == "/api/enhance-prompt":
        sent.append(route.request.headers["x-studio-model"])
        return route.fulfill(json={"enhanced_prompt":"Sample"})
    return route.fulfill(json={})


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    context = browser.new_context()
    context.route("**/*", mock)
    page = context.new_page()
    page.set_default_timeout(7000)
    picker = page.locator("#lsWriter")
    login = page.locator("#planLogin")

    def check(model):
        expect(login).to_be_visible()
        expect(picker).to_have_value(model)
        page.locator("#genPrompt").fill("Bowl")
        with page.expect_request("**/api/enhance-prompt"):
            page.locator("#btnMagicPrompt").click()
        expect(page.locator("#genPrompt")).to_have_value("Sample")
        assert sent[-1] == model

    page.goto(origin)
    check(helium)
    login.click()
    check(sol)
    picker.select_option("minimax/minimax-m4")
    check("minimax/minimax-m4")
    page.reload()
    check(sol)
    login.click()
    check(helium)
    session.update(connected=True, models={"gpt-6.3-astra":"Astra"})
    page.reload()
    check("chatgpt/gpt-6.3-astra")
    print("Verified model headers:", sent, flush=True)
    context.close()
    browser.close()
