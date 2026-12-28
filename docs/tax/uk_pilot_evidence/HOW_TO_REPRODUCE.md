# How to run the evidence again

Only a **local** PostgreSQL. The tests refuse any database that is not on this computer. Never use production settings.

## 1. Database

From `backend/`, with a throwaway PostgreSQL on a free port (55447 here):

```bash
export ENVIRONMENT=development
export STRIPE_SECRET_KEY=sk_test_local_placeholder STRIPE_PUBLISHABLE_KEY=pk_test_local_placeholder
export MFA_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
export BILLING_DATABASE_URL="postgresql://ci:ci@127.0.0.1:55447/ci?sslmode=disable"
python -m alembic upgrade head
```

The database user must be able to create databases: each test works on its own copy, which is deleted afterwards.

## 2. Tests

```bash
python -m pytest tests/privacy/test_uk_pilot_evidence.py -q                       # the new tests, T06 to T28
python -m pytest tests/privacy/test_uk_vat_full_check.py -q                       # the UK full check
python -m pytest tests/test_uk_b5_digital_pack.py -q                              # the "46/46"
python -m pytest tests/test_tax_rule_pack_retention.py tests/test_uk_reg14_buyer_address.py tests/test_uk_vat_documents.py -q
python -m pytest tests/privacy/test_uk_d8_full_journey.py tests/test_golden_signed_fixtures.py -q -rs
```

The first two need PostgreSQL and are **skipped** without it. Look for "skipped" in the last line before you trust a green run.

## 3. Sample documents

```bash
export UK_PILOT_SAMPLES_DIR="$PWD/../docs/tax/uk_pilot_evidence/samples"
export UK_PILOT_BUILD=$(git rev-parse HEAD)
python -m pytest tests/privacy/test_uk_pilot_samples.py -q
```

This writes seven PDFs (git-ignored) and rewrites `SAMPLES.md`. The hashes change each time; the text should not, apart from dates.

## 4. CI

Workflow `.github/workflows/`, on every pull request:

| Job | What it proves here |
|---|---|
| `backend-checks` | One migration head, PostgreSQL trigger and race tests, rule pack retention |
| `backend-gate (1/4)` to `(4/4)` | The whole backend suite on PostgreSQL, including every file above except the samples |
| `backend-tests` | Green only when all four parts are |
| `frontend-tests` | Screens, including the accessibility tests |

`ai-assistant-tests` is for information only and is not part of this evidence.
