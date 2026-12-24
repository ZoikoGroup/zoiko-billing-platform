# A local PostgreSQL for the *_pg.py tests (T3, 22 Dec 2026). Needs Docker Desktop. Same as test_pg.sh.
#   scripts\test_pg.ps1 up | run | down
param([ValidateSet("up", "run", "down")][string]$Cmd = "run")
$Root = Split-Path -Parent $PSScriptRoot
$Compose = @("compose", "-f", (Join-Path $Root "docker-compose.test-db.yml"))
if ($Cmd -eq "up") { docker @Compose up -d --wait; if ($LASTEXITCODE -eq 0) { Write-Host "test database ready on localhost:55432" }; exit $LASTEXITCODE }
if ($Cmd -eq "down") { docker @Compose down -v; exit $LASTEXITCODE }

Set-Location (Join-Path $Root "backend")
$py = "python"
foreach ($c in @(".venv\Scripts\python.exe", ".venv\bin\python")) { if (Test-Path $c) { $py = $c; break } }
docker @Compose up -d --wait
if ($LASTEXITCODE -ne 0) { Write-Host "Docker is not running or the image could not start"; exit 1 }
$env:ENVIRONMENT = "development"
$env:BILLING_DATABASE_URL = "postgresql://ci:ci@localhost:55432/ci?sslmode=disable"
$env:TAX_PG_TEST_URL = $env:BILLING_DATABASE_URL; $env:TAX_PG_TESTS_REQUIRED = "1"
$env:MFA_ENCRYPTION_KEY = (& $py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
$env:TAX_IDENTIFIER_ENCRYPTION_KEY = (& $py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
$env:TAX_IDENTIFIER_HASH_KEY = (& $py -c "import secrets; print(secrets.token_urlsafe(32))")
$env:STRIPE_SECRET_KEY = "sk_test_local_placeholder"; $env:STRIPE_PUBLISHABLE_KEY = "pk_test_local_placeholder"
$Out = Join-Path $Root "test-results"; New-Item -ItemType Directory -Force $Out | Out-Null

& $py -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { exit 1 }
& $py -m pytest tests/test_tax_phase1_registry_pg.py tests/test_tax_phase2_pg.py tests/test_tax_phase3a_pg.py tests/test_tax_phase3b_pg.py tests/test_tax_phase4a_pg.py tests/test_tax_phase4a2_pg.py tests/test_tax_phase4c_pg.py tests/test_tax_phase8_pg.py tests/test_invoice_revision_triggers_pg.py -q -rs "--junitxml=$(Join-Path $Out 'pg.xml')"
$a = $LASTEXITCODE
$env:TAX_PG_RACE_COMMITS = "1"      # these COMMIT to the throwaway database, so they run last and alone (as in CI)
& $py -m pytest tests/test_tax_phase4d0_worker_pg.py tests/test_tax_phase8_race_pg.py tests/test_tax_phase8_retro_race_pg.py tests/test_tax_phase8_source_race_pg.py tests/test_tax_debit_numbering_pg.py tests/test_finalize_race_pg.py tests/test_invoice_writes_race_pg.py tests/test_platform_balances_race_pg.py tests/test_payment_attempts_race_pg.py -q -rs "--junitxml=$(Join-Path $Out 'pg-race.xml')"
$b = $LASTEXITCODE
Write-Host "postgres tests: PG-only exit $a, race tests exit $b (database left running; scripts\test_pg.ps1 down removes it)"
if ($a -ne 0 -or $b -ne 0) { exit 1 }
