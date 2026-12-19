# ImageFlow parity and provider comparison

## Read-only inventory

All 82 paths in the supplied `pod-source-inventory.csv` were present and matched the recorded SHA-256 and tracked status. Four paths were tracked and 78 were untracked. The core backend POD and frontend POD-component directories had no additional files outside that inventory. The inventory was checked against the on-disk files because the Git tree alone would have omitted the untracked flows.

| Existing area | Preserved or adapted behavior |
| --- | --- |
| `scan_service`, `actor_registry`, `input_builders`, `normalizers`, niche-preview test | Etsy keyword and URL-detail inputs modeled as evidence fixtures. Marketplace + string ID identity, a capped scan record and budget/status history. The source normalizer assumes USD when currency is absent and can discard zero reviews through truthiness fallback. POD preserves the snapshot currency and explicit zero without inference. |
| `kw_service`, `text_detector`, `phrase_extractor`, `phrase_library` | Preserved normalized phrase grouping with Unicode normalization, whitespace collapse and case folding. Kept original OCR, correction, titles, tags, text-free observations and inferred themes separate. Original ImageFlow links a phrase and product once. POD keeps each scan occurrence and counts products and shops independently. |
| `embedding_service`, `niche_explorer`, `niche_preview`, `seasonality_service` | Text search, wording groups, theme and product previews, and season filters operate on the saved evidence. No recall comparison justifies vectors. Calendar automation and model-based expansion are deferred. |
| `design_ideator`, concept prompts, v2 router, Explore/Preview/Saved Phrases/Ideate/Saved Concepts | Retained source rationale, art direction, composition, palette, placement, text or text-free design, decisions and a manual downstream handoff. Replaced model generation with local recipes. Replaced the React shell with Studio's static frontend. |
| Workers, social intelligence client and migrations 017–019 | Reviewed queue, webhook/dataset ingestion, async DB, image analysis, pgvector and global admin-library assumptions. POD uses existing Studio SQLite, listing routes and auth. Imports versioned observed data without a provider or worker. |

## Etsy operation matrix

ImageFlow has Etsy actor inputs for `webdatalabs/etsy-scraper-pro` keyword results and `saswave/etsy-product-scraper` detail. The task's local spec 04 records Scrapier discovery for `etsy-search-by-keyword`, `etsy-product-info-by-url` and a separate `etsy-product-reviews` operation. Studio's checked-out Scrapier path is autocomplete. No saved real Scrapier Etsy response was available in the inspected spec and ImageFlow test paths. [provider-samples.json](provider-samples.json) uses synthetic field names and values for Scrapier to exercise missing-field and exhausted-credit cases. It cannot establish field names, support, rate limits, cursor behavior or actual per-result prices.

| Replay operation | Apify-shaped scenario | Scrapier simulated scenario |
| --- | --- | --- |
| Etsy search identity | 4 rows, 3 distinct IDs, 2 usable IDs. Duplicate and excluded download consume rows. | 4 rows, 3 distinct IDs, 3 usable IDs. Shared IDs `100001` and `100002`. Additional synthetic ID `100003`. |
| Etsy search coverage among usable results | Title 2/2, images 1/2, review count 1/2, price 2/2, currency 2/2, variants 0/2, tags 0/2. | Title 3/3, images 2/3, review count 0/3, price 3/3, currency 2/3, variants 0/3, tags 0/3. |
| Etsy detail identity and coverage | Both requested IDs. Title 2/2, images 1/2, review count 1/2, price and currency 2/2, variants and tags 1/2. | Both requested IDs. Title 2/2, images 1/2, review count 1/2, price and currency 2/2, variants 2/2, tags 1/2. |
| Pagination and errors | Search fixture has contiguous page ordinals and one duplicate across pages. Detail is a single batch. Source orchestration uses dataset ingestion. | Search fixture stops after two contiguous retained pages due to modeled credit exhaustion. Detail scenario supplies two upstream page units. Real next-page continuity, empty pages and error envelopes remain unobserved. |
| Modeled spend per usable unique result | Both examples model USD 0.005 per usable result from the historical actor registry rates. These omit other charges. | Search 6.6667 credits, detail 10 credits. Derived from the spec's discovery quote of 10 credits per upstream page. Credit values do not establish USD spend. |

The calculation uses unique relevant IDs after exclusions. Explicit zero counts as field coverage. Missing fields remain missing. See [replay metrics](evidence/provider-metrics.json) and [comparison script](compare_providers.py). No provider spend occurred. Continue using fixture-based POD research until session 04 has matched Etsy captures, verified review and variant semantics, observed page continuity and actual billed cost per usable unique result. No provider replacement recommendation follows from these scenarios. Amazon Merch and eBay are disabled in the POD replay.
