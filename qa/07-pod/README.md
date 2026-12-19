# POD Lab integration and offline QA

## POD-1 and POD-2 on the integrated Studio baseline

The active Studio shell now includes POD Lab by default. Use the main navigation or `/#pod`. The legacy `/pod-lab` entry opens the same shell. Set `POD_ENABLED=0` and restart to hide the workspace and unmount its API. The historical integration patch below is obsolete.

Explore searches saved market snapshots, current active eRank listing revisions and imported POD research. New US eRank searches use Studio's existing authenticated search and quota handling. They require explicit selection, persist the resulting snapshot and never automatically switch providers. The gardening example runs locally. In a blank workspace without eRank the example is the available starting point. The results are capped at 100 products per search and 30 per selection.

The product grid uses recorded prices and review counts. It displays research-only previews when an eligible Etsy CDN URL exists. OCR uses Windows OCR on Windows or Tesseract in the Linux image. A browser that cannot read the preview can submit a local file. OCR output starts as uncertain. A missing transcript needs human review. The server discards uploaded artwork after reading it and retains its digest to block identical bytes from production. Style, audience and seasonal hints are English vocabulary matches and stored annotations. They do not measure demand or predict sales.

A saved opportunity records the exact selected IDs, source references, buyer group, proposed test, keyword metrics and unique shop count. Reopening the sample uses its stored search. Developing concepts scopes the existing ideation flow to that selection. New additive tables are `pod_searches` and `pod_opportunities`. The simulated production handoff retains its existing restrictions.

Local verification used isolated processes with `PYTHON_DOTENV_DISABLED=1` and disposable data directories. The shell browser smoke test starts from the homepage, selects three products from the gardening example, saves an opportunity, reloads, reopens the sample, creates concepts and switches to Gallery and back. Run it against the loopback server below. Screenshots are `run/evidence/pod-explore.png` and `run/evidence/pod-explore-mobile.png`. Windows OCR read ROOTS AT DAWN from a synthetic local PNG. The eRank adapter was tested with mocked results. Live provider coverage, browser permission to read real CDN previews, the Linux container build and production deployment remain unverified.

```powershell
$podPython = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
$env:PYTHON_DOTENV_DISABLED = '1'
$env:DATA_DIR = Join-Path (Get-Location) ('qa/07-pod/run/check-' + [guid]::NewGuid().ToString('N'))
& $podPython -B -m unittest discover -s tests/pod -v
& $podPython -B -m unittest discover -s tests/market -q
& $podPython -B -m unittest discover -s tests/etsy -q
& $podPython -B -m unittest -q test_listings
node qa/07-pod/browser-smoke.mjs
```

The recorded run passed 9 POD, 21 market, 25 Etsy and 65 listing tests.

## Historical integration at fff05e7

The implementation lives in `pod/`, `static/pod.*` and `tests/pod/`. The coordinator owns the shared files. [studio-integration.patch](studio-integration.patch) contains the proposed app import and initialization, router mount, Docker copy and Studio navigation link. It passes `git apply --check` at the assigned baseline `fff05e78d93a2b57acca9838bc043e981880fcba`. Recheck those four integration points against the merged shell and use the coordinator's migration convention before applying the patch.

- Initialize the additive `pod_*` tables in Studio SQLite after `db.init_db()`. The POD module reuses Studio connections, the team password gate and the listing API origin gate via `/api/listings/pod`. It has the same team-wide scope as existing Studio drafts.
- Import [garden.json](../../tests/pod/fixtures/garden.json) and [overlap.json](../../tests/pod/fixtures/overlap.json) from `/pod-lab`. The library consumes the MarketSnapshot v1 object inside a POD scan envelope. The envelope adds query, collection limits, remaining budget, run state and POD observations. Each observation references a snapshot offer and records the extraction source, observed time, product type, season, language, theme and strength. Use one immutable snapshot ID per recorded scan. Session 04 should collapse same-snapshot duplicate offers and preserve query links before handing off. Historical null capture times remain null.
- Use `source_opportunity` for the optional 06 opportunity ID. POD retains snapshot IDs and evidence positions. The existing listing revision stays within its schema. POD stores the production plan and linkage in `pod_handoffs` and exposes it from the originating concept alongside the Studio draft ID. The plan also travels in the manual ZIP.
- Creation is an explicit handoff action. It uses Studio's existing optimistic revision save with a deterministic handoff ID for retries. The draft has `simulation=true`, pending fact-sheet values, blank maker, blank offer price and no analysis photos. The existing Etsy route rejects the simulation before serialization. A subsequent partner-made publish flow needs its own reviewed contract.
- Only an approved Studio upload with an explicit rights and gallery approval statement is eligible as a mockup. These are byte-pinned independently of the print master. Research references stay in the snapshot. Known research digests are checked again when producing an export or a draft. With a research ID and no digest, external bytes added independently to Studio cannot be recognized by content.
- To roll back the entry point, remove the POD navigation link, module initialization and router mount. Existing POD tables and local Studio simulations can remain for recovery. There is no need for a destructive database rollback.

## Offline verification

Run from `D:/Python/Etsy_image_App-worktrees/07-pod` in PowerShell.

```powershell
$podPython = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:DOTENV_DISABLE = '1'
& $podPython -m unittest discover -s tests/pod -v
& $podPython -m unittest -q test_listings
& $podPython qa/07-pod/compare_providers.py
node --check static/pod.js
git apply --check qa/07-pod/studio-integration.patch
```

The POD suite passed 5 tests. The existing listing suite passed 49. The tests cover scan identity and replay, evidence filtering and OCR correction, exact and near wording flags, version and decision history, template checks, protected media, mockup approval, retry and the blocked Etsy serializer. The POD tests disallow DNS and non-loopback TCP.

Start the fixture server in a separate command session.

```powershell
$env:DATA_DIR = Join-Path (Get-Location) ('qa/07-pod/run/http-' + [guid]::NewGuid().ToString('N'))
$env:APP_PASSWORD = ''
$env:PYTHONDONTWRITEBYTECODE = '1'
& 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe' -m uvicorn offline_app:app --app-dir qa/07-pod --host 127.0.0.1 --port 8917 --no-access-log
```

Then replay the local HTTP flow and browser smoke checks.

```powershell
& 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe' qa/07-pod/rehearse.py
node qa/07-pod/browser-smoke.mjs
```

The HTTP proof saved and reopened an approved text-free concept, downloaded a concept-only ZIP with no template, recorded a failing and passing print master, downloaded the production ZIP and saved a Studio simulation draft with one approved local mockup. The browser proof covered desktop rendering, mobile overflow, actual filter submission and reopening the concept. Recorded requests used only `127.0.0.1:8917`. The local browser profile, ZIPs and screenshots are in the ignored `qa/07-pod/run/` directory. Replay JSON is checked in under [evidence/](evidence/).

## Verification limits

Apify and Scrapier provider responses and the provider template are modeled. An actual provider template and partner review are needed before a print run. The offline validator checks uploaded format, pixel dimensions, orientation, background and safe-area bounds. For an opaque export with a declared flat background, all pixels that differ from that color count as artwork. JPEG artifacts around the safe area can cause a conservative failure. The implementation checks only the entered placement and color list, and it does not test color reproduction, brand rights or blank availability.

The theme and wording groups use normalized text and recorded season annotations. Concept recipes are deterministic and support a custom theme via the general recipes. Wording checks cover the stored research set and need seller review for external rights clearance. PDF or vector provider templates, OCR execution, vector search, automated season feeds, acquisition, fulfillment and Etsy activation are outside this offline implementation. No Railway or owner acceptance was recorded.
