
# Offline verification

The replay exercised the baseline plus the delivered UI and all four integration patches against a fresh loopback Studio on port 8911. The browser ran at 1440 × 1000 and 390 × 844. The database, receipts, gallery metadata and uploads in the replay were isolated from the team data.

| Verification | Result |
| --- | --- |
| Existing Studio unit suite | 49 passed. |
| Browser replay | 11 scenario groups passed in 24.991 seconds. No JavaScript page errors and no provider requests. The Google Fonts request was blocked. |
| Product Manager | 107 stock fixtures paginated at 25 rows per page. Thai, SKU and status search, configured-shop receipt scope, stock/rehearsal separation, and keyboard focus on the blocker passed. |
| Elephant | The revision 3 reference retained three analysis originals. The cover change changed buyer order only. The separate simulation preserved 13 dated checks and 17 alternatives. The source revision was recovered unchanged on readback. |
| Standing Ganesha | Thai source text and title survived edits and restoration. The fixture retained the three heads, six arms, crown and mouse. Material stayed unanswered. A file rename updated buyer order references, analysis references and the observation source in history while the listing UUID stayed stable. |
| Temple bell | The valid baseline retained no unsupported prayer claim. Base and striker confirmations were separate. Rejected and deleted photos produced actionable buyer slots. |
| Tabletop gong | Unknown contents returned 422 and focused What ships. An explicit simulation correction and review allowed a local rehearsal. The striker stayed unanswered. |
| Framed Ganesha | The assembled revision retained its nine-figure description. The empty-frame edit cleared approval. Rehearsal rejected the resulting unreviewed revision. Edited facts and copy saved separately from the historical version. |
| Gallery continuity | The candidate list showed both products with the matching SKU. Mixed and missing identifiers required a choice. Linking preserved the active draft and buyer order. Creating from an unassigned photo preserved the original product and left the new SKU empty. |
| Resilience | Two tabs triggered a genuine local 409. The editor exposed differences and retained unsaved work. Saving a separate copy and reloading the winner passed. Zero quantity survived save, duplicate tags focused the tag editor, and retry after a lost connection, archive and restore persisted across reloads. |
| ZIP after reload | The browser invoked Download ZIP and supplied a SKU, UUID, simulation and revision filename. The returned ZIP passed CRC checks and contained the offer, copy, manifest and three correctly ordered photos. All three manifest digests matched the exported bytes. |
| Browser download manager | The runner returned `canceled` after the download event in both Chromium and Edge. A direct HTTP attachment and the blob URL gave the same result in the local probe. The ZIP response and the suggested filename were verified. Browser-managed disk delivery is unverified. |
| Daow observation, Railway and owner acceptance | Pending outside the offline replay. |

[Machine-readable timings and fixture source digests](browser-results.json)

## Local screenshots and ZIP

| Width | Baseline | With catalog changes |
| --- | --- | --- |
| 1440 px | [Before](artifacts/before-1440.png) | [After](artifacts/after-1440.png) |
| 390 px | [Before](artifacts/before-390.png) | [After](artifacts/after-390.png) |

[Revision comparison](artifacts/revision-conflict.png) · [Mobile save](artifacts/mobile-save.png) · [Verified offline simulation ZIP response](artifacts/elephant-offline.zip)

Screenshots and the ZIP are local artifacts under `qa/01-catalog/artifacts/`. The replay and capture commands recreate them. Binary media and fixture databases are excluded from Git.
