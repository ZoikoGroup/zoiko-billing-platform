# How to run the evidence again

Only a **local** PostgreSQL. The tests refuse any database that is not on this computer. Never use production settings.

## 1. Database

From `backend/`, with a throwaway PostgreSQL on a free port (55447 here):

```bash
export ENVIRONMENT=development SMTP_HOST=127.0.0.1 SMTP_PORT=1
export STRIPE_SECRET_KEY=sk_test_local_placeholder STRIPE_PUBLISHABLE_KEY=pk_test_local_placeholder
export MFA_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
export BILLING_DATABASE_URL="postgresql://ci:ci@127.0.0.1:55447/ci?sslmode=disable"
python -m alembic upgrade head
```

If only psycopg 3 is installed, write `postgresql+psycopg://`. The database user must be able to create databases: each test works
on its own copy, which is deleted afterwards.

## 2. Tests

```bash
python -m pytest tests/privacy/test_au_pilot_evidence.py -q                       # the new tests, about 5 minutes
python -m pytest tests/test_au_b5_digital_pack.py -q                              # the rule pack and its nine draft cases
python -m pytest tests/test_au_tax_invoice.py tests/test_au_adjustment_notes.py tests/test_au_manual_documents.py -q
python -m pytest tests/privacy/test_au_full_journey.py tests/test_au_production_setup.py tests/test_tax_rule_pack_retention.py -q
```

The first needs PostgreSQL and is **skipped** without it. Look for "skipped" in the last line before you trust a green run.
"xfailed" is a known gap: `test_t08_an_abn_that_is_not_the_registered_one_cannot_issue` (GAPS P1-2) and
`test_t20_two_identical_full_credit_requests_at_once_…` (GAPS P0-5). The second depends on timing, so it sometimes says "xpassed".
That does not mean it is fixed.

## 3. Sample documents

```bash
export AU_PILOT_SAMPLES_DIR="$PWD/../docs/tax/au_pilot_evidence/samples"
export AU_PILOT_BUILD=$(git rev-parse HEAD)
python -m pytest tests/privacy/test_au_pilot_samples.py -q
```

This writes eight PDFs (git-ignored) and rewrites `SAMPLES.md`. The hashes change each time; the text should not, apart from dates.

## 4. CI

`.github/workflows/ci.yml` runs on every pull request to `main`. `backend-gate (1/4)` to `(4/4)` run the whole backend suite on
PostgreSQL, including every file above except the samples. `backend-tests` is green only when all four parts are.
