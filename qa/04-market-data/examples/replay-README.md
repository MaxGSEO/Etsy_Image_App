# Scrapier offline replay example

`scrapier-replay-input.json` is synthetic input. Only the autocomplete envelope corresponds to a parser already in Studio. The other operation payloads exercise local normalization and storage. `synthetic-five-families.json` is the corresponding MarketSnapshot v1 output.

Use a new isolated directory in the assigned worktree to regenerate the snapshot and journal.

```powershell
$replayDir = Join-Path (Get-Location) "qa/04-market-data/replay-$([guid]::NewGuid().ToString('N'))"
& 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe' -B qa/04-market-data/replay_example.py $replayDir
```

Snapshot output is in `market-snapshots/synthetic-five-families.json` in the replay directory. The offline verification suite compares the JSON values with the frozen output. `source_runs[].origin` identifies each input payload. `cost` records actual offline spend and `replay_cost` records modeled charges and allowance.
