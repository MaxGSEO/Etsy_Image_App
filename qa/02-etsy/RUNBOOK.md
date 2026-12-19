# Etsy private draft rehearsal

Spec 02 delivers an offline owner connection and recovery workflow for one physical SKU per Studio product. The application starts with Etsy access disabled. A test process injects an HTTPX mock transport and uses synthetic identities, listings and consent on the reserved etsy.invalid domain.

## Integration

| Artifact | Change |
| --- | --- |
| etsy_drafts.py | Extends the existing FastAPI seller router and short-lived OAuth session with profile validation, preflight, journaled writes and recovery. |
| 01-schema.patch | Adds an operation table linked to the existing attempt lock and listing revision, a unique shop and remote ID index, and typed Etsy selections within the offer. |
| 02-ui.patch | Adds profile choices and timestamps to Connections and Offer, and preview, receipt inspection and candidate binding to Review & draft. |
| 03-session-shell.patch | Clears the pending consent and both Etsy cookies on Studio logout. Sets no-store and no-referrer response headers, including shared-gate errors. |
| 04-replace-legacy-etsy-stubs.patch | Removes three call-level tests that expected the old ID and label delimiter. The HTTP-level suite replaces their assertions. |
| tests/etsy | Drives real form, JSON and multipart serialization through the mock and preserves its synthetic remote state across requests. |

The existing router, owner cookie, SQLite attempt lock, revision checks, photo approval and digest checks, Gallery, Offer and Connections remain the integration points. One product-to-draft binding can have several approved revisions and one incomplete operation. The operation table preserves that history without changing how Studio saves local revisions. The shared password gates local editing.

Apply the four patches in order alongside the backend and tests. Review current catalog and shell changes where patches overlap. The coordinator owns schema integration, merge and release.

~~~powershell
$patches = @(
  'qa/02-etsy/01-schema.patch'
  'qa/02-etsy/02-ui.patch'
  'qa/02-etsy/03-session-shell.patch'
  'qa/02-etsy/04-replace-legacy-etsy-stubs.patch'
)
git apply --check @patches
git apply @patches
~~~

## Offline verification

Run from the dedicated worktree root. The script applies the integration patches to a disposable copy, validates JavaScript syntax, and runs separate baseline, patched regression and mocked HTTP suites with the real HTTPX transports blocked. Use -KeepStage to retain the disposable source copy for a browser rehearsal.

~~~powershell
.\qa\02-etsy\verify.ps1 -Python D:/Python/Etsy_image_App/.venv/Scripts/python.exe
~~~

For the browser smoke test, set ETSY_QA_STAGE to the directory reported by -KeepStage. Create a separate browser DATA_DIR under that stage. Generate a temporary localhost TLS certificate in the same directory.

~~~powershell
$env:ETSY_QA_STAGE = (Resolve-Path -LiteralPath '<reported staging directory>').Path
$env:DATA_DIR = Join-Path $env:ETSY_QA_STAGE 'browser-data'
New-Item -ItemType Directory -Path $env:DATA_DIR
$key = Join-Path $env:ETSY_QA_STAGE 'localhost.key'
$cert = Join-Path $env:ETSY_QA_STAGE 'localhost.crt'
openssl req -x509 -newkey rsa:2048 -sha256 -days 1 -nodes -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost' -keyout $key -out $cert
& D:/Python/Etsy_image_App/.venv/Scripts/python.exe -B qa/02-etsy/ui_fixture.py
~~~

From a second shell in the worktree, run the browser smoke test. Set ETSY_QA_PLAYWRIGHT to an installed Playwright package directory if it is outside Node's module path. ETSY_QA_BROWSER is optional if Playwright's Chromium is installed. The browser context blocks requests to other origins. Stop the fixture server after the test and discard the stage and its temporary certificate.

~~~powershell
$env:ETSY_QA_PLAYWRIGHT = 'C:/Users/LENOVO/.agents/skills/playwright-skill/node_modules/playwright'
node qa/02-etsy/ui_smoke.cjs
~~~

## Owner connection

In the browser rehearsal, authenticate to Studio, complete simulated consent and open **Connections**. Confirm the shop ID, currency, language and time of the last successful check. **Load Etsy profile choices** reads taxonomy leaves, shipping, processing and return profiles, and lists production partners for manual review. Choose a category to fetch its property values. Choose the current IDs and save the revision. Older offer values still support local rehearsal and manual packaging.

Consent binds a one-time state, callback and S256 verifier to a ten-minute pending cookie. The verified owner ID from getMe and getShop must match the configured owner. The short-lived seller cookie is Secure, HttpOnly and SameSite=Lax. Seller POST requests require the exact origin and the session CSRF token. This token is returned only by the session status endpoint. The Etsy bearer token, API secret and verifier stay on the server. Keep access logging for the callback query disabled at the server and proxy.

Disconnect and Studio logout clear local grants and pending consent while retaining draft bindings and receipts. Confirmed authentication failure invalidates the grant. A restart requires consent again. A read-only grant requires new consent before use with the draft writer.

## Draft workflow and recovery

| Studio action | Behavior |
| --- | --- |
| Preflight | Reads the saved head, shop profile choices and bound draft. Shows the review revision, price, quantity, gallery count and differences. Issues a five-minute approval tied to the specific readback. |
| Create, update or resume | Requires the preflight approval, client UUID, revision, confirmed shop and affirmative private draft intent. The same UUID and body return the recorded operation. Changing the command while reusing the UUID gives 409. |
| Read receipt | Returns the saved attempt and last verified revision and time. It reads the local database. |
| Reconcile | Reads the existing private draft or searches for candidate drafts after an uncertain create. Shows a fresh observation time separately from the saved verification time. |
| Bind reviewed draft | Records the owner's candidate selection after fresh checks of origin shop, owner, private state, creation window, seed fields and empty gallery. The binding writes to SQLite. A later resume requires separate approval. |

The existing one-time lock reserves both product and normalized SKU in each shop. A separate uniqueness constraint reserves the remote ID. An update goes to the bound private draft. The journal commits before writes and records the remote listing ID before further work. For each successful photo upload it stores the ID, intended rank, alt text digest and source file digest. The mutation checks the saved head, approved photos, file digests and shop. The readback compares the single-SKU inventory, exact price and currency, quantity, attributes, gallery order and alt text. Listing serializers omit state.

| Observation | Action |
| --- | --- |
| Create outcome unknown and remote ID absent | Reconcile. Verify the candidate independently in the seller UI before selecting **Bind reviewed draft**. Multiple matching candidates or an empty result require manual judgment. The lock prevents another create. |
| Known ID and partial work | Reconnect if needed, reconcile and explicitly review the resume of the original saved revision. The journal reuses known successful steps and photo IDs. |
| Image upload outcome unknown and ID absent | Inspect the gallery manually. Rank or alt text alone cannot prove an image came from that upload. |
| Listing, inventory or property response lost | Compare readback with the intended state. An exact match can be acknowledged before resuming. An unresolved result needs manual review. |
| Rate limit | Observe the next eligible time on a throttled operation. Reads retry once inside a bounded wait. Ambiguous writes stay in the journal until reconciled. |
| Reviewed copy or photo order changed in Etsy | Inspect the differences and explicitly select the update. A changed readback invalidates the approval. |
| External images, stock drift, unsupported properties or active status | Stop the write and inspect in Etsy. Restore a safely recognized private draft before syncing. External images and active listings remain protected. |
| Photo approval or local head changed during a partial attempt | Inspect the recorded operation. The resume requires the same head, payload and photo approvals. |
| Historical attempt without a journal | Keep the retained binding. The historical row needs manual provenance review. |

For rollback, keep Etsy access off and retain attempts, bindings and operation rows. Revert the UI and backend within the integration branch and retain the additive tables for inspection. Check the draft-write flag if restoring the older backend. Reconcile partial operations before approving another release. Losing the local ledger could lose a duplicate-create lock. Leave remote drafts intact.

## Provider and owner acceptance

Daow must confirm the active shop, owner ID, seller-app registration or approved reuse, shop currency and language, and profile defaults. The exact proposed callback is https://etsyimageapp-production.up.railway.app/api/etsy/callback. The Etsy credential pair must be provisioned separately from eRank and kept server-side.

Decide whether seller access should survive restarts before adding persistent grants. If approved, encrypt grants with a dedicated Etsy secret, rotate refresh tokens atomically with one lock per shop, and design explicit revocation. A delegated editor needs a separately authenticated named identity and membership review. The mock checks Etsy owner identity without a Google OIDC broker.

The public OpenAPI contract lists price, quantity and readiness changes on inventory rather than listing PATCH. The listing response omits production partner IDs, so selected partners require manual completion. Readiness and draft search use the published pagination parameters. Other shop profile reads use the returned collections. Recheck these behaviors during an authorized read-only provider session. [Etsy OpenAPI 3.0.0](https://www.etsy.com/openapi/generated/oas/3.0.0.json), [Listings tutorial](https://developers.etsy.com/documentation/tutorials/listings/), [Authentication](https://developers.etsy.com/documentation/essentials/authentication/).

Railway and real-shop acceptance remain pending. Start with a verified owner and a read-only comparison. A separate authorization is required for one genuine new private draft, field-by-field review, and an identical repeat with zero further writes. Variations, personalization, unsupported or retired options, and activation remain outside the offline write workflow.
