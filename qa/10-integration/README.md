# Studio integration and release record

Local candidate 2165cfb on studio/10-integration. Integration owner is session 10. The baseline and rollback code target is fff05e7. Main's existing untracked docs/ and design-qa.md were left intact. No push, Railway change, live provider access, remote draft or publication.

| Source | Integrated behavior | Remaining validation |
| --- | --- | --- |
| Catalog edb68a1 | Catalog projection, gallery selection, SKU and stock, conflict resolution, versions and review invalidation | Observe Daow's workflow and downloads on her device |
| Market Data 5ef6761 | Bounded offline replay, immutable snapshot ID on revisions, research media rejection | Live field coverage and Scrapier costs remain unverified |
| POD 6399bb8 | Optional library, ideas, print validation, manual ZIP and simulation handoff | Real template, partner and source coverage |
| Etsy 91088d1 | Mock-only owner flow, typed profiles, preflight and recovery journal | Wait for Daow. No live transport is enabled |

Catalog landed first. Market and POD were integrated while the owner workflow finished. Etsy landed last to reconcile the shared offer, revision, gallery and receipt code. Patches inside the source QA folders describe each branch at its original base. They have already been incorporated. Do not apply them again.

## Integration decisions

- Reused the existing FastAPI routers, health response, SQLite initialization, team session, origin gate, gallery and revision save. No second product store. POD uses its own additive tables for scans, concepts, artwork and handoff records. Market evidence stays outside the draft body.
- Preserved null historical cost in POD. Duplicate handoffs now handle the structured catalog conflict, then check the original simulation, SKU and fields. Seller preflight rejects simulated POD items.
- Preserved catalog review checks and typed Etsy selections. Positive quantity is required for creation. The offline owner planner separately checks the existing binding for zero-stock updates. The integrated seller test now supplies a confirmed synthetic fact. The POD test calls the new seller validation function.
- Deferred focus refresh until Studio initializes. A switch to empty frame resets seller approval. The gong requires an explicit simulation-only contents decision. This clears dependent module sources while retaining copy for review.
- POD_ENABLED=1 mounts POD Lab. Default off. No dependency changes. Etsy requires an injected mock transport even when flags are set. Keep ETSY_DRAFT_WRITES off. The market replay has no automatic paid collection.

## Evidence

99 Python tests passed in separate processes. The original suite had 49 cases. The combined suite retains 46 and replaces three obsolete Etsy stubs with 25 HTTP tests. Other suites comprise 21 market, two snapshot integration and five POD tests. JavaScript syntax checks passed for app, listing and pod.

The upgrade exercise copied a generated baseline SQLite database, initialized the new schema twice, recovered a previous revision and an unknown attempt, tested authentication, origin rejection, simultaneous saves, failed-write rollback, historical snapshot import and foreign keys. No production database was used. Single local startup samples through the health check measured about 1.3 seconds with POD on and off. Empty database size was 139264 bytes on and 94208 bytes off. These are local observations only.

| Historical input | 390 px | 1440 px | Special check |
| --- | --- | --- | --- |
| Teak elephant revision 3 | Pass | Pass | Changed cover and unchanged reference |
| Standing Ganesha V5 B | Pass | Pass | Saved facts and Thai text preserved |
| Temple bell V5 before review | Pass | Pass | Last valid copy and sections |
| Tabletop gong V5 B | Pass | Pass | Unknown contents rejected before simulation correction |
| Framed Ganesha V5 B | Pass | Pass | Empty frame cancels approval after export |

Firefox exercised the integrated application at 127.0.0.1 on port 8920. Each case started from a separate simulation with stored research and copy. It selected and reordered three approved uploads, entered alt text, checked title, description and 13 tags, edited the offer, confirmed review, rehearsed, downloaded to disk, opened the archive and reloaded. All ten ZIPs passed CRC, listing text, CSV, manifest, image order, alt and digest checks. The server recorded zero Etsy operations. The same browser imported two synthetic POD scans through the integrated navigation and confirmed the three-product library after reopening. No uncaught page errors in the final run. Chromium canceled downloads in the local runner. Verify Daow's browser separately.

[Receipts and archive hashes](results.json) identify the run. The local evidence directory is D:/Etsy + Pinterest Project/RESEARCH/Daow Studio Guide/Integrated QA 2165cfb. It contains the ten ZIPs and desktop/mobile captures. Historical eRank checks were replayed, with no fresh keyword measurements, image generation or editorial rerun.

The integrated synthetic owner test passed in Chromium over loopback HTTPS on port 8912. It selected structured profiles, simulated a second-photo rejection, resumed explicitly and verified the same draft ID. The final runner used a private temporary browser directory and closed its context explicitly after earlier teardown timeouts. Windows emitted two connection-reset messages during local TLS testing. All browser assertions passed and the final process exited successfully.

## Reproduce locally

Use a clean integration checkout with dependencies installed, no provider credentials and free loopback ports 8920 and 8912. System Python supplies Playwright and Firefox, while the project environment supplies FastAPI. Set QA_FIREFOX to the installed Playwright Firefox executable if needed. For the optional synthetic owner UI check use OpenSSL, Node and Playwright. Set ETSY_QA_PLAYWRIGHT and ETSY_QA_BROWSER to the local Playwright module and Chromium executable when outside normal resolution.

~~~powershell
$py = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe'
$env:DATA_DIR = Join-Path $env:TEMP ([guid]::NewGuid())
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PYTHONUTF8 = '1'
& $py -B -m unittest -q test_listings
foreach ($suite in 'etsy','market','pod') { & $py -B -m unittest discover -s "tests/$suite" -q }
& $py -B -m unittest discover -s qa/04-market-data -p integration_checks.py -q
& $py -B qa/10-integration/upgrade.py
python qa/10-integration/run.py $py 'D:/Etsy + Pinterest Project/RESEARCH'
& $py -B qa/10-integration/owner.py
~~~

## Release boundary

Local QA covers the four delivered workstreams only. Reports, workbook, niche discovery, preset expansion, operations and full publication remain separate specs. Before a deployment, snapshot and rehearse restoration of the Railway volume. Check legacy shop and remote ID uniqueness before applying the additive index and etsy_operations schema. On rollback disable POD and Etsy writes, restore the prior application version and preserve attempt, operation and POD records. Never replay an unresolved write. Owner acceptance, production migrations and real provider behavior are outstanding.
