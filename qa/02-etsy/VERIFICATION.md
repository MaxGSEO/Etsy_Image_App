# Spec 02 offline verification

Executed on 19 December 2026 in the dedicated studio/02-etsy worktree. The starting commit was fff05e78d93a2b57acca9838bc043e981880fcba. The schema, listing UI and app shell patches were applied in a disposable QA copy.

| Check | Outcome |
| --- | --- |
| Baseline application regression at fff05e7 | 49 passed |
| Patched application regression | 46 passed. Three legacy Etsy call stubs were superseded by the wire suite. |
| Etsy HTTP serialization and recovery | 25 passed with the full FastAPI app, disposable SQLite, fake Etsy state and outbound HTTPX transports blocked. |
| Integration patch and JavaScript validation | Git apply check passed for all four patches. Node syntax check passed for the patched listing UI and browser smoke script. |
| Browser | Passed on HTTPS loopback port 8912. Selected profile IDs, saved a revision, observed a partial draft after a simulated second-photo rejection, reconciled, explicitly resumed, and checked the same remote draft ID again. |
| Railway and Etsy provider | Pending owner authorization and provider validation. |

The browser artifacts show [shop profile choices](profiles.png) and [the partial receipt ready for a resume review](reconciliation.png). They contain only synthetic shop and product data. The browser ran with external requests blocked. Its TLS certificate was generated for the disposable localhost fixture.

## Executed commands

~~~powershell
.\qa\02-etsy\verify.ps1 -Python D:/Python/Etsy_image_App/.venv/Scripts/python.exe -KeepStage
git apply --check qa/02-etsy/01-schema.patch qa/02-etsy/02-ui.patch qa/02-etsy/03-session-shell.patch qa/02-etsy/04-replace-legacy-etsy-stubs.patch
node --check qa/02-etsy/ui_smoke.cjs
& D:/Python/Etsy_image_App/.venv/Scripts/python.exe -B qa/02-etsy/ui_fixture.py
node qa/02-etsy/ui_smoke.cjs
~~~

The [runbook](RUNBOOK.md) provides staging, TLS and environment setup for reproducing the browser commands. The suite used 49 baseline tests, then 46 retained application tests and 25 dedicated Etsy tests against the staged integration.

## Recovery and safety assertions

- Exact form encoding for private create and update, JSON inventory and multipart gallery upload. Verified price 25.50, quantities including a zero-stock update, an assigned SKU, the selected attribute, cover order and alt text.
- One successful create across concurrent clicks, retried request IDs, concurrent products sharing a normalized SKU, timeout after Etsy acceptance, simulated restart, and explicit binding of a matching candidate. Candidate binding sent only reads to the fake Etsy service.
- Persisted operation and photo IDs after a second-photo rejection, session revocation and an interrupted create with an ID. Stored receipts distinguish the original verification time from newer observations.
- Held uncertain creates and ambiguous images, rate-limited writes, retired IDs, wrong owner, changed local or remote content, protected or active listings, external images, unapproved or changed photos, and sticky simulation records.
- Verified OAuth S256, wrong or expired state, consent denial, replay, wrong shop, language or currency, scope expansion, session expiry, disconnect and shared-gate isolation. Synthetic token, code, verifier and API-key sentinels were absent from receipts, SQLite and captured HTTP logs.

Session grants remain memory-resident pending the owner's persistence decision. The mock verifies the wire contract locally. Private-draft visibility, provider acceptance of optional features and the shop's actual profiles remain owner-gated.
