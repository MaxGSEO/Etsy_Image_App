
# Daow Product Manager offline handoff

The Product Manager uses the existing listing UUID and revision store. The catalog shows the saved version, timestamp, offer, ordered buyer-photo cover, selection and approval counts, and the first unresolved action. Products, rehearsals and archived entries have separate counts. The view filters by Thai or English name, SKU and status, with 25 rows per page.

## Integration

Use the session’s owned UI files `static/listing.js` and `static/listing.css`. Apply the patches in order after checking for overlapping changes from the Etsy and shell owners.

| Patch | Files | Contract |
| --- | --- | --- |
| [listing-workflow-api.patch](listing-workflow-api.patch) | `listings.py`, `db.py` | Saves zero quantity locally and blocks rehearsal or private draft creation at zero. Adds three optional fact-sheet entries and `review_reset`. Returns field errors and availability, includes product identity in ZIP names, and updates the fact-sheet source pointer when Gallery renames a file. |
| [listings-projection.patch](listings-projection.patch) | `listings.py` | Adds a summary offer, buyer selection and approval counts, derived statuses, first blocker and configured-shop receipt to `GET /api/listings`. Preserves existing fields and connection flags. |
| [html.patch](html.patch) | `static/index.html` | Adds catalog controls, gallery decision and version comparison dialogs, review feedback, and asset cache keys. |
| [shell-navigation.patch](shell-navigation.patch) | `static/app.js` | Reuses the shell mode switch for dirty-exit confirmation and reads existing listing URLs on hash navigation. |

The Rehearsals view links to saved simulation UUIDs whenever their records exist. The elephant reference follows the existing read-only `TEST-ELEPHANT` rule. The view has no embedded fixture IDs or example import.

If integrating a newer receipt schema, project its stored outcome and revision from the Etsy owner’s store. The baseline patch reads the configured shop’s local `etsy_attempts` row. A verified receipt for the active revision displays as Private draft. An indeterminate attempt or a receipt for another revision requires reconciliation.

To undo the integration, revert the integration commit. For an uncommitted trial, reverse the four patches in reverse application order and revert the owned UI change. The SQLite table structure is unchanged. A prior validator may reject saved zero quantities and the three new fact-sheet fields. Keep those compatibility changes if already-written revisions need to remain editable during rollback.

## Field and invalidation map

| Field | Destination and behavior |
| --- | --- |
| `name`, `sku`, `contents`, `facts`, `fact_sheet` | Product facts. An edit retains the UUID. A new draft starts with contents unconfirmed. |
| Included base, Included striker, Material, Condition, Dimensions, Measurement unit | Smart Confirmation. A suggestion can stay unanswered and an edited answer returns to pending. Only the seller confirms it. |
| `contents` changes | Clear seller review, editorial approval and modular description sources. Confirmed package and component answers return to pending. Copy and free-text evidence remain available for the seller to verify and edit. |
| `photo_ids`, `buyer_photos` | Separate analysis and buyer order. Gallery links analysis references after a product choice. Missing or rejected buyer slots identify their saved position. Alt text, digest and original designation persist on restore when the image is available. |
| `offer.price`, `offer.currency`, `offer.quantity` | Offer. Empty and zero quantities remain distinct. |
| `fields.title`, `fields.tags`, `fields.description` | Listing copy. Invalid fields receive focus on save, including duplicate tags. Saved keyword dates appear separately from current UTC-day coverage. |
| `offer.reviewed`, `review_reset`, receipt | Review. Edits invalidate confirmation and record affected fields. Restored revisions and conflict copies require fresh confirmation. |
| Saved revision and ZIP | A 409 preserves edits for comparison and offers a separate UUID or the current saved version. ZIP filenames include SKU, UUID, classification and revision. |

The changes extend the saved-draft index, Gallery selection and rename, buyer order, Smart Confirmation, offer and review checks, revision picker and package export. Existing file IDs and the revision store link those flows. Browser pagination preserves legacy index callers. Search and save use local reads and writes.


## Reproduce

Use the assigned worktree as the command directory. Preparation applies the four delivery patches to a disposable snapshot, copies the current owned UI, and materializes the fixed baseline for comparison. The fixture process creates a fresh data directory under its snapshot on every start. It listens on loopback port 8911 and rejects provider routes and non-loopback sockets.

~~~powershell
$catalogPython = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
& $catalogPython -B qa/01-catalog/prepare_fixture.py
& $catalogPython -B qa/01-catalog/serve_fixture.py candidate
~~~

In a second terminal in the same worktree, run the browser replay and existing unit suite.

~~~powershell
$catalogPython = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
$env:NODE_PATH = 'C:/Users/LENOVO/.agents/skills/playwright-skill/node_modules'
node qa/01-catalog/catalog-browser.cjs
$env:PYTHONPATH = (Resolve-Path 'qa/01-catalog/_runtime/candidate').Path
& $catalogPython -B -P -m unittest discover -s qa/01-catalog/_runtime/candidate -p test_listings.py
~~~

For the before screenshots, stop the candidate and run `serve_fixture.py before` on the same port. From the second terminal run `node qa/01-catalog/capture-before.cjs`. Use `--source` with the evidence directory if it moves. The default checks the project root and its `RESEARCH` subdirectory.

## Evidence and limits

[Verification results](verification.md) record the outcomes. Historical input digests are in [browser-results.json](browser-results.json). The fixture loader uses photo bytes from the local rehearsal ZIPs. Its mapping between ZIP positions and saved reference IDs exercises ordering and rename behavior. Synthetic receipts and 107 stock rows are local QA inputs.

A timed session with Daow remains an owner-observation task. Record elapsed time, help requests and errors in that session independently of the automated timing.
