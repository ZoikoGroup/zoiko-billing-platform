#!/usr/bin/env bash
# Local helper for e2e/README.md: fresh throw-away SQLite DB + seed + backend on :8011 (run from anywhere).
# Usage: bash frontend/e2e/reset-backend.sh <db-file>      (the file is DELETED and recreated)
set -euo pipefail
DB="${1:?usage: reset-backend.sh <path-to-throwaway-sqlite-file>}"
cd "$(dirname "$0")/../../backend"
PY="${PYTHON:-.venv/Scripts/python.exe}"; [ -x "$PY" ] || PY=".venv/bin/python"
rm -f "$DB"
export BILLING_DATABASE_URL="sqlite:///$DB" PYTHONUTF8=1 ENVIRONMENT=development DEBUG=true
export STRIPE_SECRET_KEY=sk_test_e2e_placeholder STRIPE_PUBLISHABLE_KEY=pk_test_e2e_placeholder
# never send real mail from a local e2e run: a backend/.env may hold SMTP settings, and env vars win over it
export SMTP_HOST="" SMTP_USERNAME="" SMTP_PASSWORD=""
export MFA_ENCRYPTION_KEY="$($PY -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')"
export TAX_IDENTIFIER_ENCRYPTION_KEY="$($PY -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')"
export TAX_IDENTIFIER_HASH_KEY="$($PY -c 'import secrets;print(secrets.token_urlsafe(32))')"
export BILLING_SECRET_KEY="$($PY -c 'import secrets;print(secrets.token_urlsafe(48))')"
# every step-up guard ON (a backend/.env may switch the dev bypass on); 0 = a freshly enrolled factor works at once
export BILLING_CORS_ORIGINS="http://127.0.0.1:${E2E_WEB_PORT:-5183},http://localhost:${E2E_WEB_PORT:-5183}"
# MFA is OFF by default since 23 Dec 2026; the MFA journeys here test the ON mode
export TENANT_MFA_ENABLED=true SUPER_ADMIN_MFA_REQUIRED=true
export MFA_STEP_UP_BYPASS=false TAX_REGISTRY_STEP_UP_REQUIRED=true TAX_TENANT_STEP_UP_REQUIRED=true TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS=0
$PY -m scripts.seed_local_demo | tail -3
$PY -m scripts.seed_entitlement_definitions | tail -1      # the role-change screens read these (security.custom_roles)
$PY ../frontend/e2e/governed_fixture.py            # governed entity + draft invoices for scenarios 3 and 4 (see the file)
$PY ../frontend/e2e/fa_fallback_fixture.py            # no-Finance-Approver organizations for the fallback journeys
$PY ../frontend/e2e/post_release_fixture.py          # platform admins B and C, a legacy Super Admin without MFA, IN and US orgs
export E2E_INVITE_LOG="${E2E_INVITE_LOG:-${DB}.invites.log}"; rm -f "$E2E_INVITE_LOG"   # invitation links, read by post_release_202.spec.js
exec $PY ../frontend/e2e/e2e_server.py
