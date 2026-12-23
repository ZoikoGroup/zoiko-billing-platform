#!/usr/bin/env bash
# A local PostgreSQL for the *_pg.py tests (T3, 22 Dec 2026). Needs Docker.
#
#   scripts/test_pg.sh up      start the throwaway database (docker-compose.test-db.yml, localhost:55432) and wait for it
#   scripts/test_pg.sh run     apply the migrations, then run the PG-only tests the way CI's backend-checks job does
#   scripts/test_pg.sh down    stop it and delete its data
#
# It never touches backend/.env or your real database: every setting is exported here for this one run, and the keys are
# generated fresh each time (throwaway, protect nothing).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE="docker compose -f $ROOT/docker-compose.test-db.yml"
cmd="${1:-run}"

case "$cmd" in
  up)   $COMPOSE up -d --wait && echo "test database ready on localhost:55432"; exit $?;;
  down) $COMPOSE down -v; exit $?;;
  run)  ;;
  *) echo "usage: $0 up|run|down"; exit 2;;
esac

cd "$ROOT/backend" || exit 2
py=python
for c in .venv/Scripts/python.exe .venv/bin/python; do [ -x "$c" ] && py="$c" && break; done
$COMPOSE up -d --wait || { echo "Docker is not running or the image could not start"; exit 1; }
export ENVIRONMENT=development
export BILLING_DATABASE_URL="postgresql://ci:ci@localhost:55432/ci?sslmode=disable"
export TAX_PG_TEST_URL="$BILLING_DATABASE_URL" TAX_PG_TESTS_REQUIRED=1
export MFA_ENCRYPTION_KEY="$("$py" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
export TAX_IDENTIFIER_ENCRYPTION_KEY="$("$py" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
export TAX_IDENTIFIER_HASH_KEY="$("$py" -c 'import secrets; print(secrets.token_urlsafe(32))')"
export STRIPE_SECRET_KEY="sk_test_local_placeholder" STRIPE_PUBLISHABLE_KEY="pk_test_local_placeholder"
OUT="$ROOT/test-results"; mkdir -p "$OUT"

"$py" -m alembic upgrade head || exit 1
"$py" -m pytest tests/test_tax_phase1_registry_pg.py tests/test_tax_phase2_pg.py tests/test_tax_phase3a_pg.py \
  tests/test_tax_phase3b_pg.py tests/test_tax_phase4a_pg.py tests/test_tax_phase4a2_pg.py tests/test_tax_phase4c_pg.py \
  tests/test_tax_phase8_pg.py tests/test_invoice_revision_triggers_pg.py -q -rs --junitxml="$OUT/pg.xml"
a=$?
# These COMMIT to the throwaway database, so they run last and alone (as in CI).
TAX_PG_RACE_COMMITS=1 "$py" -m pytest tests/test_tax_phase4d0_worker_pg.py tests/test_tax_phase8_race_pg.py \
  tests/test_tax_phase8_retro_race_pg.py tests/test_tax_phase8_source_race_pg.py tests/test_tax_debit_numbering_pg.py \
  tests/test_finalize_race_pg.py tests/test_invoice_writes_race_pg.py tests/test_platform_balances_race_pg.py tests/test_payment_attempts_race_pg.py \
  -q -rs --junitxml="$OUT/pg-race.xml"
b=$?
echo "postgres tests: PG-only exit $a, race tests exit $b (database left running; scripts/test_pg.sh down removes it)"
[ $a -eq 0 ] && [ $b -eq 0 ]
