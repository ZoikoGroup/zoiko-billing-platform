#!/usr/bin/env bash
# Run the test suites on a laptop without running out of memory (T3, 22 Dec 2026).
#
#   scripts/test_local.sh backend [--shards N] [--only K]   backend gate in N shards (default 4, as CI's backend-gate)
#   scripts/test_local.sh frontend [--workers N] [-- FILTER]   vitest with limited workers (default 1, as CI); FILTER picks files
#   scripts/test_local.sh all                               backend then frontend
#
# One pytest process per shard, run one after another, so memory is released between shards. JUnit XML per shard goes to
# test-results/ (git-ignored) and each shard ends with a one-line summary. Use --shards 8 for smaller chunks on a small
# machine. The backend runs on a throwaway SQLite file, never on backend/.env's database. The *_pg.py tests need
# PostgreSQL: see scripts/test_pg.sh. Known to be skipped locally: tests that need a CI-only key say so when they skip.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/test-results"
mkdir -p "$OUT"
mode="${1:-backend}"; shift || true
shards=4; only=""; workers=1; extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --shards) shards="$2"; shift 2;;
    --only) only="$2"; shift 2;;
    --workers) workers="$2"; shift 2;;
    --) shift; extra=("$@"); break;;
    *) echo "unknown option $1"; exit 2;;
  esac
done

backend() {
  cd "$ROOT/backend" || exit 2
  local py=python
  for c in .venv/Scripts/python.exe .venv/bin/python; do [ -x "$c" ] && py="$c" && break; done
  export ENVIRONMENT=development BILLING_DATABASE_URL="sqlite:///./test_run.sqlite3"
  local failed=0 first=1 last="$shards"
  [ -n "$only" ] && first="$only" && last="$only"
  for k in $(seq "$first" "$last"); do
    files="$("$py" scripts/ci_shard.py "$k" "$shards" | tr -d '\r' | tr '\n' ' ')"
    n=$(echo "$files" | wc -w)
    "$py" -m pytest -q -p no:cacheprovider --junitxml="$OUT/backend-shard-$k-of-$shards.xml" $files \
      > "$OUT/backend-shard-$k-of-$shards.log" 2>&1
    rc=$?
    echo "backend shard $k/$shards: $n files, $(tail -n 1 "$OUT/backend-shard-$k-of-$shards.log") (exit $rc)"
    [ $rc -ne 0 ] && failed=1
  done
  git checkout -- evidence/privacy_control_report.json 2>/dev/null   # the privacy tests rewrite this tracked file
  return $failed
}

frontend() {
  cd "$ROOT/frontend" || exit 2
  npx vitest run --pool=forks --maxWorkers="$workers" --reporter=default --reporter=junit \
    --outputFile.junit="$OUT/frontend.xml" "${extra[@]}" > "$OUT/frontend.log" 2>&1
  rc=$?
  echo "frontend (workers=$workers): $(grep -E 'Tests ' "$OUT/frontend.log" | tail -n 1) (exit $rc)"
  return $rc
}

case "$mode" in
  backend)  backend; exit $?;;
  frontend) frontend; exit $?;;
  all)      backend; b=$?; frontend; f=$?; [ $b -eq 0 ] && [ $f -eq 0 ]; exit $?;;
  *) echo "usage: $0 backend|frontend|all [--shards N] [--only K] [--workers N]"; exit 2;;
esac
