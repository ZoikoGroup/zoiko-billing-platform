#!/usr/bin/env bash
# Print the HTTP port the deployed backend listens on, for the post-deploy smoke test.
#
# Usage: backend_port.sh [systemd-unit] [env-file]
#
# Resolution order:
#   1. $BACKEND_HEALTH_PORT (GitHub Actions repository variable, passed through env)
#   2. the systemd unit: --port (uvicorn), --bind (gunicorn), Environment=APP_PORT/PORT
#   3. the given env file (backend/.env): APP_PORT/PORT
#   4. the listening socket held by the unit's main process (gunicorn master / uvicorn)
#
# The backend entrypoint binds ${APP_PORT:-8001}, so a healthy service always has a
# discoverable port. Prints nothing and exits 0 when none can be determined; the caller
# decides whether that is fatal.
set -u

unit="${1:-zoiko-billing-backend}"
env_file="${2:-}"

if [ -n "${BACKEND_HEALTH_PORT:-}" ]; then
  printf '%s\n' "$BACKEND_HEALTH_PORT"
  exit 0
fi

unit_cfg="$(systemctl cat "$unit" 2>/dev/null || true)"
env_cfg="$(systemctl show -p Environment --value "$unit" 2>/dev/null || true)"

port=""
# --port 8000 / --port=8000 (uvicorn).
port="$(printf '%s\n' "$unit_cfg" | grep -oE -- '--port[ =][0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
# --bind 0.0.0.0:8000 / --bind=:8000 / --bind "0.0.0.0:8000" (gunicorn).
[ -n "$port" ] || port="$(printf '%s\n' "$unit_cfg" |
  grep -oE -- '--bind[ =]"?[^"[:space:]]+' | head -1 | grep -oE '[0-9]+$' || true)"
# APP_PORT/PORT in Environment= (unit) or EnvironmentFile= (checked below).
[ -n "$port" ] || port="$(printf '%s\n%s\n' "$unit_cfg" "$env_cfg" |
  grep -oE -- '(APP_PORT|PORT)=[0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
if [ -z "$port" ] && [ -n "$env_file" ] && [ -f "$env_file" ]; then
  port="$(grep -oE -- '^(APP_PORT|PORT)=[0-9]+' "$env_file" 2>/dev/null |
    head -1 | grep -oE '[0-9]+' || true)"
fi

if [ -z "$port" ]; then
  pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null || true)"
  if [ -n "$pid" ] && [ "$pid" != "0" ] && command -v ss >/dev/null 2>&1; then
    sockets="$(sudo -n ss -ltnpH 2>/dev/null || ss -ltnpH 2>/dev/null || true)"
    port="$(printf '%s\n' "$sockets" | grep -F "pid=${pid}," | head -1 |
      awk '{print $4}' | sed 's/.*://' || true)"
  fi
fi

printf '%s\n' "$port"
