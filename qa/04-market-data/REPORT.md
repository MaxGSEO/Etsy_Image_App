# Spec 04 offline delivery

## Artifacts and integration

The two frozen consumer examples are under [examples](examples/README.md), starting at commit `c5606400659bb5174489d157b4670a5c3dff69a4`. Every shared fixture field and value was preserved. The elephant archive SHA-256 matched the shared fixture's recorded digest. Its 13 terms and five offers retain day precision, historical price basis and pending relevance.

The implementation reuses `research.Evidence.measurements`, `phrase_key` and `offer_exclusion` for saved eRank data and title screening. The existing `Search`, `TagCheck`, adaptive and cumulative research, eRank MCP, ranked offers and Connections paths keep their original entry points. They lack per-request provenance, observation-level matches and durable reservation state. The additive `market/` modules produce that evidence from local recordings and save snapshots outside the capped draft body. There is one offline Scrapier runner for all six operations with operation-specific payload checks. The runner accepts recorded response bytes and has no network transport.

- For consumers 05–08, read by snapshot ID with `SnapshotStore(DATA_DIR).load(id)`. Use `(marketplace, remote_id)` as the comparable identity and join source and query IDs within their snapshot. Offer-level scalar fields summarize the first ranked observation when available. Inspect `observations` for other prices, positions, tags and review coverage. Treat only explicitly included rows as reviewed comparables.
- For the coordinator, review [studio-integration.patch](studio-integration.patch) against the integrated listings and Docker files. The patch pins an optional ID in the existing versioned draft body, validates the reference and preserves it when older clients omit the field. An explicit null removes the link from the new revision. There is no listing schema migration. The snapshot body stays in `DATA_DIR/market-snapshots/`. Keep this directory on the same durable volume as the draft database and include it in the same backup and restore procedure.
- The patch makes the existing `buyer_file` path reject `research:` media IDs. Save, rehearsal, export and Etsy upload use that path. Research URLs remain metadata. The replay provides no bytes for the seller gallery, and the existing photo approval requirements continue to apply.
- Set analyst decisions with `decisions` when creating a new snapshot. A decision identifies the listing, analyst, inclusion status and note. Save under a new ID and link to the intended new listing revision. Older snapshots stay readable as long as their files are retained.
- The store publishes complete files using local hard links with exclusive destination creation. Identical saves are idempotent. Different content under the same ID is rejected. The filesystem must support hard links in the same directory. This was exercised on the assigned Windows filesystem. Replay checkpoints use the same primitive so competing workers cannot both claim one checkpoint revision. A crash after reservation holds the allowance and requires reconciliation before any future live implementation retries it.
- To roll back, omit or reverse the integration patch on the coordinator's branch. Reversing the patch requires review if additional changes have landed in the same hunks. Keep existing snapshot and journal files for evidence and for consumers with pinned IDs. There is no migration to reverse.

## Offline coverage

The replay example uses five families with a full-product row and an obvious mismatch for each. It emits ten unique offers from 14 listing observation rows, one unmeasured autocomplete term and two research media references. It retains 11 response pages including an empty shop page, models ten billed upstream pages and 100 credits, and records zero actual credits. The 275 ms value is the sum of the fixture latencies. It is a test input.

| Field | Recorded observations out of 14 | Treatment |
| --- | ---: | --- |
| Listing ID | 14 | Canonical decimal string, raw input retained. Four rows repeat an existing ID. |
| Title, shop, URL | 13, 6, 5 | Preserve per observation and attach reasons to absent or invalid values. |
| Position, paid flag | 11, 10 | Source-specific; absent placement stays unknown. |
| Price, currency | 6, 6 | Decimal strings and explicit currencies. Preserve both ends of the EUR range. |
| Tags, media | 3, 3 | Counts include explicit empty arrays. Unknown stays null and media remains research-only. |
| Review evidence | 2 | One explicit observed count of zero and one excerpt from a synthetic review page. |
| Source origin, fetch time, locale | 14 each | Join to a per-request source run with an input reference and body digest. |
| Relevance | 10 unique offers | Five pending review, five screened out as digital, component, supplies or different package. |
| Searches, clicks, CTR, competition | Autocomplete has no measurements | Preserve saved eRank `Unknown`, less-than values and real numerical zero distinctly. |

### Loss and limits

- The saved eRank adapter exports the effective measurement per phrase under the existing v4 precedence. Full portfolios and prior measurements remain in the saved `Evidence`. A historical ranked offer without any tag detail retains a tag coverage gap because legacy empty lists did not record why no tags were present. Historical price strings without a parsed amount and ISO currency retain the raw text.
- Missing or invalid IDs cannot participate in an Etsy ID join. Their count and source run are recorded as a limitation. Malformed JSON, mismatched detail and review IDs, invalid URLs, invalid price ranges, missing fields, rate limits, stale cache, low balance and cursor mismatches have distinct outcomes. Recordings and attempted response bytes are traceable by source and digest. Rows already retained survive later failures.
- A checkpoint exposes the next request, cursor and remaining allowance. Page and detail caps count dispatched attempts, even for a confirmed zero-credit response. Paid upstream pages and retained response pages are separate. The runner holds a reservation if billing is unknown or the process stops before reconciliation. Known transient failures can resume at the pending cursor within the frozen budget. The elapsed limit accounts for modeled response latency and checks wall time before each acquisition in the current call.
- The archived fixtures and simulated price and review values support consumer QA. They provide no estimate of live recall, credit charges, latency, relevance precision, sales, conversion or revenue. Missing tags, images and reviews remain coverage gaps. Image permission and expiry are unverified. The existing account balance check provides no listing-coverage evidence.

## Provider recommendation by operation

| Operation | Locally known contract | Recommendation for a separately authorized comparison |
| --- | --- | --- |
| eRank bulk keyword statistics | Existing `Keyword` and `Evidence` shapes | Keep eRank as the source of numerical search estimates and preserve its quota status. |
| eRank ranked listings and detail | Existing ranked `Offer` flow | Use existing saved evidence as the baseline. Keep selected ranked offers auditable by query. |
| Scrapier suggestions | Current Studio parser uses `data.suggestions[].query` | Retain for phrase discovery. Compare useful new terms and coverage without assigning volume. |
| Scrapier keyword search | Synthetic `data.listings` projection | First candidate for Etsy ID coverage. Verify exact query, locale, pagination, placement and sponsored flags. |
| Scrapier product details | Synthetic `data.listing` projection | Look up selected IDs only. Verify request URL and returned ID, tags, price basis, currency and image URL fields. |
| Scrapier product reviews | Synthetic listing ID and `data.reviews` projection | Use only if matched-listing reviews add evidence. Verify review scope, pagination and date coverage. |
| Scrapier shop products | Synthetic `data.listings` projection | Defer unless shop-level assortment is needed for a comparison. Test shop identity and duplicate rate. |
| Scrapier similar products | Synthetic `data.listings` projection | Defer until relevant results from keyword search are assessed. Measure incremental unique comparables and mismatches. |

The locally saved spec names six Scrapier operations and records a historical quote of 10 credits per upstream page. Only the suggestions response shape is visible in existing Studio code. The other projections are fixtures written for this delivery. Verify official input and output schemas, pricing, included pagination and billable units before building a connector or requesting a live run.

For a later comparison, use the same Etsy US locale for two queries per family. Preselect one plausible comparable and one obvious mismatch per family from existing evidence. Use a fixed first-page boundary, no automatic expansion and a proposed limit of ten search pages, ten single-item detail lookups and up to five first review pages. Publish the per-operation estimate for approval, reconcile each confirmed charge and stop on uncertain billing. Compare reference-ID recall, unique IDs, title, tags, source image URL availability, price basis, currency, review coverage, duplicate rate, elapsed time and real provider charges. Track assessor disagreements and report missing fields on both sides. Evaluate POD in a separate cohort with its own definition of fit and budget.

## Verification

Run in the assigned worktree using the existing virtual environment in read-only mode.

```powershell
$python = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
& $python -B qa/04-market-data/verify.py
& $python -B qa/04-market-data/verify.py --integration
git apply --check qa/04-market-data/studio-integration.patch
```

The first test suite passed 70 tests across the current Studio routes and market code. The second passed 72 tests with the proposed patch applied to a disposable copy. It also exercised revision pinning for a snapshot above 300,000 characters and a crafted research media ID already marked approved in the gallery registry. Both run under isolated data directories with blocked external socket and subprocess calls. FastAPI's in-process test client requires no listener. Provider outcomes in both suites are recorded, synthetic or mocked. Railway and owner acceptance are pending a separate milestone.
