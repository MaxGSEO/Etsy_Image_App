# POD-2B paired Etsy check and integration notes

## Decision

Keep eRank for discovery and keyword estimates. Use Scrapier for selected listing details. Offer Apify as an optional second observation for shop age, review highlights and delivery ranges. Keep its keyword actor experimental. Five paired records from one keyword cannot establish general reliability.

## Paired live observations on 2026-12-19 UTC

The five US listings came from the earlier Studio eRank search for `gardening shirt`, snapshot `erank-de5efd33c1824c89aba5ade1cc97b7f8`. All five were compared, including the two outside the original selection. The calls were made directly to the providers. The new app was tested locally against their responses. [Paired evidence](evidence/pod2b-comparison.json) contains normalized fields, timestamps and run IDs.

| Etsy listing | Scrapier shop | Current USD | Tags | Matching image URLs | Matching listing reviews | Apify shop age | Apify delivery days |
|---|---|---:|---:|---:|---:|---|---|
| [4563480570](https://www.etsy.com/listing/4563480570) | CoffeeNChaosConcepts | 15.19 | 13 | 14 | 0 | 1 year | 4-13 |
| [4482265356](https://www.etsy.com/listing/4482265356) | LillysstudioVN | 25.59 | 8 | 9 | 0 | 1 year | 7-18 |
| [1632130828](https://www.etsy.com/listing/1632130828) | NecNecGifts | 18.00 | 13 | 7 | 11 | 4 years | 3-12 |
| [1821515508](https://www.etsy.com/listing/1821515508) | Caffeineskull | 16.00 | 13 | 3 | 0 | 2 years | 7-19 |
| [1740863397](https://www.etsy.com/listing/1740863397) | TrendyGiftShopUS | 9.89 | 13 | 10 | 49 | 4 years | 4-9 |

* Both matched the five IDs, shop IDs, listing and shop review counts, US shipping origin and all 43 image URLs by listing. This measures URL equality only. Neither supplied a usable variant matrix or verified sales.
* Scrapier supplied 60 seller tags, favorites and prices on all five, ratings on two and shipping cost plus estimated dates on four. The original eRank result for 4482265356 showed 28.79 VND. Keep the new USD observation separate. Variant, currency and timing differences preclude a direct discount comparison.
* Apify returned empty prices and stars. All five shop names were CSS filenames. Four description arrays contained stylesheet content. Studio filters the suspect names and host styles and retains numeric shop identities. Review highlights were available on two products. These are separate from seller tags. The score keys were misaligned with text and have been omitted.
* Scrapier used 50 credits by observed balance change (800 to 750). One 429 preceded success for 1632130828. No USD conversion was available.
* Apify details failed on bare URLs ([run](https://console.apify.com/actors/runs/NI2byDmpmGAhZV15y), $0.00005). Full URLs from Scrapier succeeded ([run](https://console.apify.com/actors/runs/99gdNbFNQvQ678b0D), $0.00755). Detail cost including failure was $0.00152 per matched listing. This success depended on canonical URLs. The [separate keyword probe](https://console.apify.com/actors/runs/l7RqGdT5RZui4nECe) requested three results, encountered a blocked homepage and returned none ($0.00060). Total reported Apify usage was $0.00820.

## eRank

Studio production reported Pro usage of 200/200. The connected bulk tool returned a top-level usage_limited restriction without keywords. Reset was reported as 2026-12-20T00:00:00-05:00. The prior parser indexed keywords directly and the collector hid that error. The original search did not retain its raw envelope, so its exact cause remains unknown. The fix handles quota, plan restrictions, no estimate, malformed responses and measured zero separately. It keeps valid rows in partial responses, displays CTR and carries reasons into saved results. After reset, repeat the US search and compare the exact seed and observation date with fresh bulk metrics. A live positive estimate remains unverified. Historical snapshots stay immutable.

## Integration and verification

The ImageFlow actor registry, input builders and normalizers were inspected read-only. The Etsy actors are webdatalabs/etsy-scraper-pro and saswave/etsy-product-scraper. Details use the observed directs field in place of legacy direct_urls. Studio reuses research.py, MarketSnapshot v1, SnapshotStore, the POD search and opportunity routes, and the existing shell. Paid requests have a separate confirmation payload because saved searches carry no spend terms. No new database migration is needed.

Configure APIFY_TOKEN and SCRAPIER_API_KEY server-side for their respective controls. No credential was moved into the repository or Railway. In Explore select up to five US results and prepare Scrapier details, then select full-URL results for Apify. Confirm each request separately. Apify submits a $0.02 detail or $0.06 keyword run limit. Scrapier displays an estimate of 10 credits per URL. A running Apify request can be checked with the same form. Identical provider and ID sets reuse the original seed and result within the UTC day. Keyword requests are keyed by phrase. A different set or day can incur fresh usage. Check unresolved starts with the provider. Failed or partial results receive no automatic retry or paid fallback. Each search has its own evidence and selection. Save the original opportunity before switching samples.

Local verification passed 68 listing, 21 market, 25 Etsy and 13 POD tests. Chrome smoke covered disabled provider controls, desktop and mobile example search, selection, reopening, concepts and shell switching. The paired HTTP replay saved and reopened five products and five identified shops for each provider. To replay with the private recordings in qa/07-pod/run/pod2b use the project interpreter with qa/07-pod/compare_live.py and qa/07-pod/replay_pairs.py. The raw recordings are excluded from Git. No new production deployment was performed.

## Future Meta Ads Library

market/ads.py defines an offline AdObservation with source run, query, market, ad and page identities, advertiser, public source link, UTC capture, optional delivery dates, status, creative text and research-only media references. An optional opportunity ID links the observation to a seller decision. A future connector should validate actual responses against this contract, retain dated observations by ad ID and present them alongside the opportunity. Keep ad activity separate from Etsy demand, conversions and production artwork. No Meta access, persistence, UI or collection is enabled.
