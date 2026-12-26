# Etsy Image Studio — Nano Banana 3

Interactive product photography studio powered by Google Gemini **Nano Banana 3** (`gemini-nano-banana-3`) with selectable text and vision models.

## Features

- **Create New (Prompt + Numbered References):** Generate studio and lifestyle product photography using up to 6 numbered reference images (`Image 1`, `Image 2`, ...) with role tags, aspect ratio controls, and 1K / 2K / 4K output sizes.
- **Smart Select & Component Editing:** Automatically detect clickable scene components with glowing hotspots, contour masks, color palettes, and cropped previews:
  - **Smart Context mode (default):** Full-scene-aware edits to rotate, lay flat, move, resize, or repose selected objects naturally relative to the scene.
  - **Strict Mask Lock mode:** Pixel-locked Hard Mask editing (`base_image` + binary PNG `mask`) for exact in-place color or material swaps.
  - **PNG Cutout:** One-click transparent RGBA extraction of any selected component.
- **Manual Brush Mask & Global Edit:** Refine component masks or paint freehand masks directly on the canvas, plus global lighting/upscaling edits.
- **Persistent SQLite Versioning & Team Approval Gallery:** Every upload, generation, and edit is saved in SQLite (`studio.db`) with version lineage (`v1 → v2 → v3`), component-detection caching, team flags (`Flag for Team`), approval toggles (`OK`), 1–3 star ratings, team notes, and a keyboard-driven Lightbox presentation view.

## Text and vision models

Set `OPENROUTER_API_KEY` in the server environment or local ignored `.env` and restart Studio. With a key and no connected ChatGPT plan, **Text & vision** starts on Gemini Helium. The other paid choices are Gemini 4 Neon, Gemini 4 Carbon, MiniMax M4, Claude Sonnet 5.6 and GPT-6.2 Sol. Opening a saved draft keeps the current tab selection. Reloading resets it. Set `LISTING_PROVIDER=google` to keep direct Google as the default, or `openrouter` to require the OpenRouter key. Without a key or explicit provider Studio retains direct Google.

The selection covers listing generation, interviews, discovery, reviews, Magic Prompt, edit prompt refinement and new component analysis. Cached components can be reused. Only send photos and product details you intend to share with the selected provider. OpenRouter uses chat completions with image data URLs and strict JSON schemas for structured tasks. A failed model request stops without switching providers. Image generation, editing, cutouts and Decision 2 still require Google credentials and can incur separate charges. The image cost badge excludes text and vision usage.

### Local ChatGPT plan

Use `run.bat` on Windows or set `STUDIO_LOCAL_CHATGPT=1` and run a single Uvicorn worker bound to `127.0.0.1` with `--no-access-log`. Open Studio at `http://127.0.0.1:8000`. Choose **Continue with ChatGPT**, and approve plan access in the browser. The OpenRouter GPT option always uses paid OpenRouter credits. The plan picker reflects the models returned for your account. Signing in or reloading with an active connection selects GPT-6.2 Sol under **ChatGPT plan**. If Sol is unavailable, Studio selects the first available plan model. Manual selections last until reload or a connection change. Disconnecting restores Gemini Helium on OpenRouter when configured.

This is a single-user local connection. Keep it off public hosts and reverse proxies. The [local OAuth flow](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) uses PKCE, a loopback callback, validated ID tokens and a browser-specific HttpOnly session. Studio keeps access and refresh tokens in memory. Restarting the server requires signing in again. A host identifier, issued client ID and hashed account identifier remain in `.studio-chatgpt.json` under DATA_DIR for reconnecting the same account. Use **Disconnect ChatGPT** before stopping Studio to revoke the session or manage access in ChatGPT settings. Railway is excluded. [OpenAI documents separate requirements for hosted apps](https://developers.openai.com/siwc/token-sharing-open-source).

## Local Quickstart

1. Place your paid-tier Gemini API key in `gemini_token.txt` (ignored by Git) or set `GEMINI_API_KEY`.
2. Run:
   ```bash
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
   ```
   (On Windows, you can also double-click `run.bat`.)
3. Open `http://127.0.0.1:8000`.

## Deploying to Railway

1. Create a new Railway project from this GitHub repository (Railway automatically detects `Dockerfile` and `railway.json`).
2. Add the following **Variables** in Railway:
   - `GEMINI_API_KEY` — your Gemini API key (**required**).
   - `APP_PASSWORD` — team password to protect the studio and your API quota (**strongly recommended**).
   - `DATA_DIR=/data` — recommended when attaching a persistent Volume.
3. *(Optional, for persistent storage across redeploys)* Attach a Railway **Volume** mounted at `/data` and set `DATA_DIR=/data` so `studio.db` and `outputs/` persist permanently. *(Note: On Railway's free trial without a volume, images and DB live on the container filesystem until the next redeploy.)*
4. Generate a public domain in Railway Networking settings and open your live studio URL.

## Listing Assistant

### Smart Confirmation

Open Product details and enter the product name and known facts. Add originals, open Smart Confirmation and choose Analyze photos & ask. Up to five Thai questions appear above the photo observations. They can use measured search clues when research is current. Answer in full phrases, identifying components and units. Leave uncertain fields blank. Only Confirm adds an answer to the seller evidence. Save the draft to retain questions and decisions.

Final editorial review can start directly from confirmed facts when no eRank research is attached. This path generates unmeasured tags. With eRank evidence, accept a current tag review first. Gemini 4 Hydrogen is preselected for new listings. An invalid proposal or a rejected claim triggers one correction and a new check. Provider outages stop the operation. The proposal still needs manual acceptance and saving. A correction can consume an additional writer and Decision 2 call. The local ChatGPT connector is unavailable on Railway.

### Connections

Open Listing → Connections to check the shared eRank allowance and Scrapier balance. Use Connect eRank to authorize the workspace in a new tab, then return and check again. The checks read account metadata only. Use Verify tags only for one fresh exact eRank batch without rewriting the listing or calling Gemini. View research → Current tags shows checked dates and estimates. Save a revision to keep new measurements. The original portfolio and scores reflect the earlier review. Paid autocomplete stays optional. A checked phrase can have unknown demand.

For Railway use a persistent DATA_DIR, APP_PASSWORD, ERANK_CLIENT_ID, ERANK_REDIRECT_URI ending in /api/listings/callback, a stable random ERANK_TOKEN_SECRET and SCRAPIER_API_KEY. Leave ERANK_VIA_CHATGPT and ERANK_ACCESS_TOKEN unset. The dedicated secret encrypts the OAuth flow cookie and token file independently of the Studio login. Keep it stable across deployments. Changing it requires reconnecting. Registration is attempted only without a configured client ID.

### Research workflow

After checking tags and building the modular copy, use **Final editorial review**. The selected writer edits the whole listing against confirmed Thai or English facts. It receives the existing copy as editable text and a restricted list of previously checked tags with their saved metrics. It does not receive the original photos, rejected observations or past photo analysis. No new market research is run. Eligibility, duplicate families, intent coverage and source quotes are checked locally. A separate Gemini Decision 2 batch checks the title, each tag and each section for support. These model checks still need seller review. Decision 2 always uses Google quota. The writer uses the selected provider.

Compare the previous listing, changed tags and section sources before applying the three fields together. Save a revision to retain the earlier text and source links. The portfolio scores refer to the pre-edit selection. If a change to the fact sheet has invalidated the research review, run **Check tags & review** first.

Open **Product Fact Sheet** to review seller details in English or Thai. **Analyze photos** sends up to three original uploads and the current confirmed facts to the selected Gemini writer. Each suggestion starts in Review with its English and Thai wording and reference photo. You can select the Thai wording, type a correction or enter nonvisual facts under Product details. Choose Confirm or Exclude for each row. Editing a value returns it to Review. Reanalysis retains decisions and edited values. Click Done and Save draft to persist the sheet with that revision.

Only confirmed rows are appended to the original facts for writing, photo discovery and tag decisions. The saved facts field stays intact. Rebuild the modular description after confirmation. Current buyer copy is never rewritten just by confirming a fact. The separate photo-enabled writing and research modes may still make their own visual observations. Use Build modular description for confirmed facts only.

Use **Build modular description** below the description for a seller-only draft. Enter confirmed facts in Thai or English, one per line, including the product itself. This action sends only those lines to the writer. It excludes photos, the working name, old copy, tags, research and default contents. Sections follow the order of playbook section 6. The writer omits unsupported sections and keeps questions private.

Compare the wording with the quoted source lines, then select the opening and any additional sections to apply. No section is selected automatically. Source checks detect missing references, unsupported numbers and certain sensitive claims. They cannot establish that a paraphrase or translation is correct. The seller still needs to verify it. Saving a revision keeps the sources alongside the description. Editing the facts or the description clears those links. Older saved drafts remain available.

Use **Suggest changes → Rewrite title and description** to edit the buyer copy together. You can accept either field separately. Enable original photos in Product details to ground the writing in visible details. The editor uses the product name, confirmed facts, contents, current copy and a current seller seed when available. It leaves out competitor text and tag lists. It keeps the existing tags and their research without calling eRank, Scrapier or Decision 2. Review the result before saving a revision.

The writing guidance adapts sections 3, 5 and 6 of the English–Thai Etsy Listing Playbook. Lead with a natural product phrase and use it early in the description. Favor concrete observations and buyer questions over keyword variants or a fixed long template. Only include details that can be supported.

Open **Listing** or go directly to [the local editor](http://127.0.0.1:8000/#listing). Choose **New listing** or select up to 20 reference photos in Gallery & Team and click **Prepare listing**. A photo is optional. Use the working name for Thai text if needed. The SKU is a separate identifier.

1. Open **Product details**, enter the product name, specify what ships and enter confirmed facts in Thai or English. Keep costs and private customer information out of the notes. A photo added here also enters the Studio gallery. Removing a reference leaves its gallery entry intact.
2. Choose **Draft from facts** or **Draft with saved research** to write with Gemini. If connected, **Research and draft** collects current Etsy US evidence first. Supply a short English seed if the product name is Thai or longer than 40 characters. Optionally add up to five Etsy listing URLs or IDs. Live collection consumes provider quota. Extra autocomplete is opt-in. Research runs on demand.
3. Click a tag or **View research** to check placements and sources. Monthly searches marked Unknown are unmeasured. Ranked offers are discovery examples, with asking prices in the returned currency. Check their relevance before using a term.
4. Edit the title, tags and description. Use **Suggest changes** to review one field or both text fields. Each generation sends product facts, current text and the relevant research context to the selected writer. Photos are excluded by default. The photo option includes the first three references. Writing may incur model charges, separate from the existing image cost estimate.
5. Save manually with **Save draft**. Opening an older revision and saving creates a new revision. **Copy all** and **Download text** return plain title, comma-separated tags and description. Use the individual copy buttons for Etsy. Review the warnings, dimensions, contents, sourcing and shipping before publishing manually. Studio does not publish.

### Setup

Use Python 3.11+ and install the updated requirements. The optional project-root `.env` file is ignored by Git and Docker. Production variables override local values. Keep the app on loopback for local use. Set a strong `APP_PASSWORD` before allowing remote access. This is one trusted team workspace with shared drafts and one eRank connection. It has no separate user roles.

| Variable | Use |
|---|---|
| GEMINI_API_KEY | Existing Google credentials or local token file. The photo studio's token file has priority. |
| LISTING_MODEL | Defaults to `gemini-3.8-flash` through Google Interactions, independently of the image model. |
| ERANK_VIA_CHATGPT | Set to `1` for this local PC. Uses the eRank app connected to ChatGPT in Codex. Takes priority over direct OAuth and bearer settings. |
| ERANK_REDIRECT_URI | Exact callback URL at the browser origin, e.g. `http://127.0.0.1:8000/api/listings/callback`. Use HTTPS when hosted. |
| SESSION_SECRET | Long random private value for session signing and eRank token encryption. Keep it stable. Changing it requires reconnecting. |
| ERANK_ACCESS_TOKEN | Optional operator-provided bearer token. Takes precedence over the OAuth connection and requires manual renewal. |
| SCRAPIER_API_KEY | Optional key enabling one paid US autocomplete request per selected run. |

Choose Hybrid under Tag evaluation to add Decision 2 to tag review. During final review, Gemini Decision 2 independently classifies checked phrases using the seller input and the same optional photos through Google's Decisions API. Skip excludes a phrase. Core and Detail precede Broad. Product fit exclusions still apply. An incomplete decision batch stops review. Accepted reviews retain the evaluation pipeline and per-tag decisions.

When multiple distinct 13-tag sets are possible, one additional Decision 2 batch compares the original selection and up to four alternatives. The selector preserves the first representative of each intent and varies the remaining slots using search evidence, word overlap and product relevance. Decision 2 evaluates fit, demand, coverage, commercial opportunity and overall balance separately. Every set appears in each option position. Mean overall preference determines the winner. Open Tag portfolio to see changes and scores.

Commercial opportunity is an evidence heuristic. Seller and photo matches start at 40 points, plausible uses at 30, with a five-point deduction for Broad. Searches and clicks contribute up to 20 and 15 points respectively using log(1+x) scaled to 1,000. CTR contributes up to 10 points capped at 100%. Lower competition contributes up to 15 points on an inverse log scale ending at one million listings, conditional on a positive demand signal. A < 20 or < 20% band earns 10% of the component weight. Missing metrics add no evidence. Without searches or clicks the phrase remains unscored. Excluded phrases cannot enter a set. The Commercial set also penalizes repetition and allows distinctive unmeasured phrases to compete on fit. Scores are not predictions of traffic or sales.

Keyword Research V4 carries checked phrases forward when you run Research and draft again on the same listing. The cumulative setting is on by default. A new draft or a stale product starts fresh. Disable this setting for an independent run. Studio keeps the last two distinct complete checked tag sets and fills a 40-phrase history with earlier sets and alternatives reaching 20 US searches. It rechecks older rows in up to two eRank batches. Current results override history, including unavailable checks. No previous fit labels or product claims are inherited.

Review protects draft tags and both prior sets within the 60-candidate limit. It ranks remaining slots by demand tier, preferring fresh rows on ties. Hydrogen with Decision 2 reassesses eligibility and compares up to five distinct sets in rotated order. Previous and Earlier are exact unless marked revised. Revisions prioritize eligible historical tags while restoring current intent coverage. Original is the fresh-only selection when complete, otherwise the initial selection from the combined pool. No comparison runs for a single unique option. The saved portfolio records the comparison before editorial changes. Check Research history to see exactly which tags came only from earlier research.

Photo discovery groups phrases by product, subject, detail and supported use. For each group the adaptive check compares new phrases with the group vocabulary by token overlap. It reserves one verification per populated group before filling the remaining slots by market and shop evidence. Without photo groups it keeps the seed and draft search. A cluster label is a research hypothesis.

For new searches, Studio screens ranked offer titles against the seed, subject, product type and conflicting formats before choosing shops. Explicit links and lower-ranked mismatches may remain visible with an exclusion reason. Excluded offers stay out of the writer and shop counts. Studio counts each normalized shop once per exact multiword tag up to 20 characters. Up to four recurring seed-related terms can enter the first batch after seller and photo phrases. Title screening can miss ambiguous offers. Shop frequency never confirms seller facts or demand.

The cluster search uses the existing adaptive research setting, enabled by default. With 13 distinct tags checked today, Studio expands when fewer than seven have estimates (including < 20) or fewer than three reach 20 US searches. These are exploration thresholds, not sales forecasts. Studio queries up to two terms from the seed and draft plus up to two distinct photo discovery clusters, then checks up to 20 new phrases in one bulk request. Related estimates prioritize checks only. The Demand portfolio favors directly relevant measured phrases within intent families and Decision 2 still compares complete portfolios. The saved research retains the extra batch separately and reuses it for the same UTC day. A new research run resets it. If expansion fails, Studio shows a warning and continues with existing evidence. The additional phrases still require product fit and intent review.

For local research use **eRank via ChatGPT**. Run Studio on loopback with the signed-in Codex CLI available on PATH and eRank connected in ChatGPT. The app checks CLI availability at startup of the editor and verifies account limits during a search. Each run starts a temporary read-only Codex session and calls five allowlisted eRank operations over stdio. It sends search terms and listing IDs to the connector. No Codex model turn is created. The experimental app-server protocol was tested with CLI 0.177.4. Keep this mode off on hosted or shared servers.

Direct registration returned HTTP 403 in the local test. [eRank's help page](https://help.erank.com/hc/erank-mcp/) describes support for ChatGPT and Claude. The legacy callback and bearer settings are for environments with separately authorized access. The local connector does not need an eRank token in Studio.

A research run checks eRank limits, collects related terms and up to 15 ranked offers for one seed, reads up to five listing details and validates up to 20 candidate phrases in one batch. Optional Scrapier autocomplete uses the same seed unless you enter a shorter phrase in Research settings. Supplied listings take precedence. Remaining slots favor distinct shops. Missing results stay unknown. Review matches manually. Rewriting a saved field does not rerun the search.

### Automatic tag check and final review

**Research and draft** asks Gemini for the first draft and a ranked list of potential substitute tags together. One follow-up eRank batch prioritizes the draft tags missing exact Etsy US results from the current UTC date. Alternatives use the remaining slots up to 20 total. Duplicate phrases and already checked terms are skipped. Matching ignores case and extra spaces. Singular and plural spellings remain distinct. If no relevant candidates remain, the app leaves slots empty.

Alternative slots first go to multi-word tags that share a seed word and appear in at least two distinct named shops. Gemini's suggestions follow in order. Recurrence helps choose what to measure. It does not establish facts about the seller's item or search volume.

Follow-up rows persist in `evidence.tag_checks` separately from the initial search. **Alternatives** in the review dialog and research panel shows measured phrases and which made the tag list. Unavailable alternatives are excluded from the review pool. Missing or restricted draft tags pause review and preserve the editor content. A returned result with unknown volume counts as checked. Reviewing existing copy reuses current results. It only requests an additional batch if a draft tag needs checking.

Gemini receives the draft, product facts and evidence for a second pass. It can retain tags or select eligible alternatives already checked today. The server rejects unchecked suggestions. The dialog compares the first pass with the proposed title, tags and description. Select individual fields or keep the current text. Applying all fields and saving also stores the original text and review summary in the version. **Final review · initial draft** reopens this comparison. Subsequent manual edits clear that review from the working copy. Earlier saved versions stay intact.

**Check tags & review** also works independently on existing copy or after a manual edit. It reuses today's checked rows and skips ranked research and Scrapier. It uses one Gemini call after coverage is complete. Ordinary rewrites and **Draft with saved research** do not trigger new eRank charges. These checks confirm data coverage. They do not validate product claims, eligibility or expected sales.

### Search intent

The same final Gemini call ranks eligible phrases by relevance, assigns a primary shopping intent and groups interchangeable terms by buyer need. Studio takes the first eligible phrase for each intent, then fills remaining slots in relevance order. Each family can contribute once. A second check collapses reordered words and common spelling variants. The cap is 13 and a short list is possible when evidence is sparse. Intent labels are model judgments. eRank supplies the keyword metrics.

Open **Search intent** in the suggestion dialog or in **View research** after accepting all fields to inspect the ranking and overlap. Older saved versions keep their original text.

### Product fit

With original photos enabled, **Research and draft** starts with one additional Gemini call. It inspects up to three uploads and the current product facts, without previous listing text or competitor research. A mismatch, unavailable original or lack of usable visual terms stops discovery before eRank or Scrapier. The primary seed remains the ranking query. Up to eight unique visual and seller phrases receive priority in the first 20-keyword eRank batch. These slots replace lower-priority suggestions. Scrapier still receives only its configured phrase.

Open **View research → Search ideas** to see the source for each phrase. Photo numbers refer to the order during research. Observations are hypotheses, not seller confirmations. Re-run research after changing the references. Without photo opt-in, the existing two-call workflow remains available. Saved copy reviews do not repeat discovery.

Enter positive confirmed facts only. Attach originals of the same item in Gallery, then opt in under **Product details** to send the first three images to Gemini. **Check tags & review** works with seller facts alone when unchecked. Photo review requires uploads in the first positions. Move generated images out of those positions. The app cannot verify the provenance of external uploads.

The final review filters rejected and uncertain terms before intent selection. View **Product fit** and **Search intent** for exclusions and supporting reasons. Photo observations are model judgments. Verify them before publication. A conflict pauses review. A conservative English text check requires explicit wording in the facts for carving, handmade, vintage and solid claims. Include confirmed English terminology alongside Thai notes for those claims. Changing photos or facts clears the working review.

### Dossier replay and checks

**Import dossier** accepts the English Etsy US replay JSON, not Word or PDF. Use `market`, `language`, `date`, `copy` (title, tags array, description) and `evidence` (the dossier's product_facts, keyword_candidates, optional placement_checks, ranked_intent, offers, competitor_tags and tag_rationale tables). Import creates an unsaved draft. Attach a seller photo separately. The importer never treats competitor media as seller assets. The full research dossier remains an external artifact.

Run `python -m unittest -v test_listings` in a fresh Python process. Tests use a temporary database and mocked providers. The local pilot used the external file `Studio product discovery 2026-12-18/Elephant dossier replay.json` from the Etsy project. Private photos, evidence, credentials and the SQLite database are excluded from the application image.

## Studio generation candidate

See [R1 integration, QA and release instructions](qa/r1/RELEASE.md).
