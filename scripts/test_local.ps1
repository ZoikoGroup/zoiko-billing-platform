# Run the test suites on a Windows laptop without running out of memory (T3, 22 Dec 2026). Same as test_local.sh.
#
#   scripts\test_local.ps1 backend [-Shards 4] [-Only K]   backend gate in N shards (default 4, as CI's backend-gate)
#   scripts\test_local.ps1 frontend [-Workers 1] [-VitestArgs name]   vitest with limited workers (default 1, as CI)
#   scripts\test_local.ps1 all
#
# One pytest process per shard, one after another. JUnit XML per shard in test-results\ (git-ignored), one summary line each.
# The backend runs on a throwaway SQLite file, never on backend\.env's database. PostgreSQL tests: scripts\test_pg.ps1.
param(
  [ValidateSet("backend", "frontend", "all")][string]$Mode = "backend",
  [int]$Shards = 4, [int]$Only = 0, [int]$Workers = 1, [string[]]$VitestArgs = @()
)
$Root = Split-Path -Parent $PSScriptRoot
$Out = Join-Path $Root "test-results"
New-Item -ItemType Directory -Force $Out | Out-Null

function Invoke-Backend {
  Set-Location (Join-Path $Root "backend")
  $py = "python"
  foreach ($c in @(".venv\Scripts\python.exe", ".venv\bin\python")) { if (Test-Path $c) { $py = $c; break } }
  $env:ENVIRONMENT = "development"; $env:BILLING_DATABASE_URL = "sqlite:///./test_run.sqlite3"
  $failed = $false
  $range = if ($Only -gt 0) { @($Only) } else { 1..$Shards }
  foreach ($k in $range) {
    $files = @((& $py scripts/ci_shard.py $k $Shards) | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $log = Join-Path $Out "backend-shard-$k-of-$Shards.log"
    $xml = Join-Path $Out "backend-shard-$k-of-$Shards.xml"
    & $py -m pytest -q -p no:cacheprovider "--junitxml=$xml" @files 2>&1 | Out-File -Encoding utf8 $log
    $rc = $LASTEXITCODE
    Write-Host ("backend shard {0}/{1}: {2} files, {3} (exit {4})" -f $k, $Shards, $files.Count, ((Get-Content $log -Tail 1)), $rc)
    if ($rc -ne 0) { $failed = $true }
  }
  git checkout -- evidence/privacy_control_report.json 2>$null    # the privacy tests rewrite this tracked file
  return (-not $failed)
}

function Invoke-Frontend {
  Set-Location (Join-Path $Root "frontend")
  $log = Join-Path $Out "frontend.log"
  npx vitest run --pool=forks "--maxWorkers=$Workers" --reporter=default --reporter=junit "--outputFile.junit=$(Join-Path $Out 'frontend.xml')" @VitestArgs 2>&1 | Out-File -Encoding utf8 $log
  $rc = $LASTEXITCODE
  Write-Host ("frontend (workers={0}): {1} (exit {2})" -f $Workers, ((Select-String -Path $log -Pattern "Tests " -CaseSensitive | Select-Object -Last 1).Line.Trim()), $rc)
  return ($rc -eq 0)
}

$ok = $true
if ($Mode -in "backend", "all") { $ok = (Invoke-Backend) -and $ok }
if ($Mode -in "frontend", "all") { $ok = (Invoke-Frontend) -and $ok }
if (-not $ok) { exit 1 }
