# MarketSnapshot v1 consumer examples

- `elephant-fixture.json` carries all 13 selected eRank term rows and five saved ranked offers from the shared elephant fixture. All original fields and values are preserved. Newly added links are local provenance metadata. The observation has day precision, cost is unknown, and all five relevance decisions are pending.
- `fixture.json` preserves the shared synthetic empty result and its `Unknown` search estimate. Its zero cost describes the synthetic run. Empty offers are interpreted alongside the partial source status.
- [Synthetic five-family replay](replay-README.md) adds comparable, mismatch, partial field, variant range and research media examples.
- Each file is an immutable example. Join `source_run_id` to `source_runs[].run_id` and `matched_query_ids` to `queries[].query_id`. Both IDs are scoped to their snapshot. Join offers across snapshots on the pair of `marketplace` and string `remote_id`.
- `raw_searches`, `raw_clicks`, `raw_ctr` and `raw_competition` carry the original value when available. Numerical values may be null. `missing_reason` may be a legacy string or an object keyed by field. CTR uses percentage points.
- `price` is a decimal string. Check currency, basis and inclusion before comparing prices. An empty historical `media_ids` list has an explicit coverage gap. Use research media references for evidence views only.

Evidence origin for the elephant example is the archived `revision3.json` recorded in the shared fixture. The files contain no competitor image payloads.
