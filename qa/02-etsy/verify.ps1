param(
    [string]$Python = 'D:/Python/Etsy_image_App/.venv/Scripts/python.exe',
    [switch]$KeepStage
)

$ErrorActionPreference = 'Stop'
$repo = (Get-Location).Path
$qa = Join-Path $repo 'qa/02-etsy'
if (-not (Test-Path -LiteralPath (Join-Path $qa '01-schema.patch'))) {
    throw 'Run this script from the 02 Etsy worktree root.'
}
$stageRelative = 'qa/02-etsy/_verify-' + [Guid]::NewGuid().ToString('N')
$stageFull = [IO.Path]::GetFullPath((Join-Path $repo $stageRelative))
$qaFull = [IO.Path]::GetFullPath($qa)
if (-not $stageFull.StartsWith($qaFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The verification directory is outside the QA directory.'
}
$patches = @(
    'qa/02-etsy/01-schema.patch'
    'qa/02-etsy/02-ui.patch'
    'qa/02-etsy/03-session-shell.patch'
    'qa/02-etsy/04-replace-legacy-etsy-stubs.patch'
)

function RequireSuccess([string] $step) {
    if ($LASTEXITCODE -ne 0) { throw "$step failed with exit code $LASTEXITCODE." }
}

$testEnvironment = @{}
foreach ($key in @('DATA_DIR', 'TMP', 'TEMP', 'ETSY_QA_STAGE', 'ETSY_QA_SUITE')) {
    $testEnvironment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}

try {
    New-Item -ItemType Directory -Path $stageFull | Out-Null
    foreach ($name in @('data', 'temp', 'baseline-data', 'baseline')) {
        New-Item -ItemType Directory -Path (Join-Path $stageFull $name) | Out-Null
    }
    $baseline = Join-Path $stageFull 'baseline'
    $source = @('app.py', 'db.py', 'listings.py', 'research.py', 'test_listings.py', 'etsy_drafts.py')
    Copy-Item -LiteralPath $source -Destination $stageFull
    Copy-Item -LiteralPath 'static' -Destination $stageFull -Recurse
    $archive = Join-Path $stageFull 'baseline.tar'
    git archive --format=tar "--output=$archive" fff05e78d93a2b57acca9838bc043e981880fcba @source static
    RequireSuccess 'Baseline source archive'
    tar -xf $archive -C $baseline
    RequireSuccess 'Baseline source extraction'
    git apply --check @patches
    RequireSuccess 'Integration patch applicability'
    git apply "--directory=$stageRelative" @patches
    RequireSuccess 'Applying integration patches in the disposable copy'
    node --check (Join-Path $stageFull 'static/listing.js')
    RequireSuccess 'Listing UI JavaScript syntax'

    $env:TMP = $env:TEMP = Join-Path $stageFull 'temp'
    $suiteRunner = @'
import os
import sys
import unittest
from unittest.mock import patch
import httpx

sys.path.insert(0, os.environ["ETSY_QA_STAGE"])
suite = os.environ["ETSY_QA_SUITE"]
with (
    patch.object(httpx.HTTPTransport, "handle_request", side_effect=AssertionError("Unexpected outbound HTTP")),
    patch.object(httpx.AsyncHTTPTransport, "handle_async_request", side_effect=AssertionError("Unexpected outbound HTTP")),
):
    if suite == "etsy":
        tests = unittest.defaultTestLoader.discover("tests/etsy")
    else:
        tests = unittest.defaultTestLoader.loadTestsFromName("test_listings")
    result = unittest.TextTestRunner(verbosity=2).run(tests)
sys.exit(not result.wasSuccessful())
'@
    $env:ETSY_QA_STAGE = $baseline
    $env:DATA_DIR = Join-Path $stageFull 'baseline-data'
    $env:ETSY_QA_SUITE = 'listings'
    Write-Output 'Baseline listing tests at fff05e7'
    & $Python -B -c $suiteRunner
    RequireSuccess 'Baseline listing tests'

    $env:ETSY_QA_STAGE = $stageFull
    $env:DATA_DIR = Join-Path $stageFull 'data'
    Write-Output 'Listing regressions with integration patches'
    & $Python -B -c $suiteRunner
    RequireSuccess 'Listing regressions with integration patches'

    $env:ETSY_QA_SUITE = 'etsy'
    Write-Output 'Offline Etsy HTTP contract and recovery tests'
    & $Python -B -c $suiteRunner
    RequireSuccess 'Offline Etsy tests'
} finally {
    foreach ($key in $testEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($key, $testEnvironment[$key], 'Process')
    }
    if ($KeepStage) {
        Write-Output "Disposable copy retained at $stageFull"
    } elseif (Test-Path -LiteralPath $stageFull) {
        Remove-Item -LiteralPath $stageFull -Recurse -Force
    }
}
