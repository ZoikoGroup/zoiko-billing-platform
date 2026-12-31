#!/usr/bin/env bash
# Deploy smoke test: sign in with an email nobody has and print the HTTP status. The workflow expects a 4xx.
# 503 = every database connection is busy in the burst after the restart: ask again for up to 90 s. Any other answer counts at once.
# Usage: smoke_login.sh http://127.0.0.1:PORT/api/auth/login
set -u
DEADLINE=$((SECONDS + 90))
while :; do
  ASKED=$SECONDS
  CODE="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 20 -X POST "$1" -H 'Content-Type: application/json' \
    -d '{"email":"deploy-smoke@invalid.example","password":"not-a-real-password"}' || true)"
  if [ "$CODE" != "503" ] || [ "$SECONDS" -ge "$DEADLINE" ]; then break; fi
  echo "Smoke: login answered 503 (busy), trying again..." >&2
  sleep 10
done
# The result is on stdout; a slow answer is only pointed out (item 384: it should take less than 10 s).
[ $((SECONDS - ASKED)) -lt 10 ] || echo "::warning::Smoke: the login took $((SECONDS - ASKED)) s (expected under 10 s)." >&2
printf "%s" "$CODE"
