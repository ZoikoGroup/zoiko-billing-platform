#!/usr/bin/env bash
# Called by .github/workflows/deploy.yml: writes ENABLE_RECURRING_BILLING_SCHEDULER into
# backend/.env so production runs its scheduled background jobs (billing runs, reminders,
# webhook retries, alert upkeep). Without it the VM's .env kept the flag false and every job
# went stale. Several workers are safe: the scheduler takes a Postgres advisory leader lock
# (SCHEDULER_LEADER_LOCK, on by default), so only one process runs the jobs.
#
# Usage: set_scheduler_flag.sh <env-file>
# Value: $ENABLE_RECURRING_BILLING_SCHEDULER (the repository variable), default "true".
set -euo pipefail
ENV_FILE="${1:?usage: set_scheduler_flag.sh <env-file>}"
FLAG="${ENABLE_RECURRING_BILLING_SCHEDULER:-true}"
case "$FLAG" in
  true|false) ;;
  *) echo "::error::ENABLE_RECURRING_BILLING_SCHEDULER must be true or false, got '$FLAG'"; exit 1 ;;
esac
touch "$ENV_FILE"
sed -i "/^ENABLE_RECURRING_BILLING_SCHEDULER=/d" "$ENV_FILE"
printf 'ENABLE_RECURRING_BILLING_SCHEDULER=%s\n' "$FLAG" >> "$ENV_FILE"
echo "Background-job scheduler: $FLAG"
