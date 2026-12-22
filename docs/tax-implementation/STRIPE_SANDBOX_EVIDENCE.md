# Stripe Connect sandbox evidence (human runbook)

Status: **NOT RUN.** Engineering has tested the controls with signed test payloads (backend/tests/test_stripe_controls_p01_p14.py). A person must run the steps below in Stripe **test mode** and fill in the evidence table. Nothing here needs, or may contain, a live key.

Rules for the person running it:
- Test mode only. Never paste a live key (sk_live, whsec from a live destination) anywhere.
- Secrets are set only in the environment of the test deployment. This document lists names only: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` (platform destination), `STRIPE_WEBHOOK_CONNECT_SECRET` (Connect destination), `STRIPE_WEBHOOK_TOLERANCE_SECONDS` (default 300).
- Redact account ids to the last 4 characters and event ids to the first 8 in the table.

## Setup
1. Create or reuse a Stripe test-mode platform account with Connect enabled.
2. Create one test **connected account** (Express or Standard) and link it to a test tenant through the app's Connect onboarding.
3. Create **two event destinations** pointing at `/api/webhooks/stripe` on the test deployment:
   - Platform destination (events on your own account). Its signing secret goes in `STRIPE_WEBHOOK_SECRET`.
   - Connect destination ("events on connected accounts"). Its signing secret goes in `STRIPE_WEBHOOK_CONNECT_SECRET`.
4. For local runs, `stripe listen --forward-to localhost:8000/api/webhooks/stripe --forward-connect-to localhost:8000/api/webhooks/stripe` prints a temporary signing secret; use it only in a local environment.

## Steps and expected result
| # | Step | Expected result | Control |
| --- | --- | --- | --- |
| 1 | `stripe trigger payment_intent.succeeded --stripe-account <connected>` | Event stored once, status processed, tenant resolved from the connected-account map | P10, P01 |
| 2 | Resend the same event from the Stripe dashboard | Second delivery acknowledged, no second payment, no second journal entry | P02 |
| 3 | Trigger the same event but send it to the platform destination only | Rejected (destination mismatch), nothing stored as processed | P03 |
| 4 | Edit the body or send with a wrong or old signature (use the test script or curl with a bad header) | 400, nothing stored | P06 |
| 5 | Trigger an event from a connected account that is not linked to any tenant | Row status quarantined, no tenant, no payment | P10 |
| 6 | Link that account, then replay the quarantined row from Super Admin > Webhook inbox with a current authenticator code | Row processed; the replay is in the audit log | P10 |
| 7 | Trigger a delayed method (`checkout.session.async_payment_failed`) | Payment marked failed, invoice stays outstanding | P09 |
| 8 | Trigger `payment_intent.payment_failed` | Failure recorded, nothing cleared | P08 |
| 9 | Create a partial refund on a test charge | Refund booked once for the partial amount, credit note unaffected | P12 |
| 10 | Open and close a test dispute (`stripe trigger charge.dispute.created`, then close) | Dispute recorded and closed, journal consistent | P12 |
| 11 | Deauthorize the connected account from Stripe | History and credit notes stay readable, new card charges blocked | P05 |
| 12 | With the connected account of tenant A, check tenant B's data in the app | No data from A visible to B | P14 |
| 13 | Complete a test payment, a partial refund and a test dispute on the connected account, wait for a real test payout, then run payout reconciliation (`POST` account-link reconcile with a created_gte range) | The payout matches gross, fee and net; the refund and dispute adjustment match Billing records; no UNSETTLED_PAYMENT after the account's real settlement delay | P13 |

## Automated run (T5, 22 Dec 2026)

`backend/scripts/stripe_sandbox_evidence.py` runs these 13 steps and writes a redacted table to `docs/tax-implementation/evidence/`. It does not replace the person: steps 6 and 13 and parts of 9, 10, 11 and 12 need a dashboard, an authenticator code or a real payout, and the script lists them as MANUAL with the exact step.

- **Local dry run (done, 22 Dec):** `--mode synthetic` signs test events itself against a throwaway local backend and database. Result: `evidence/STRIPE_EVIDENCE_synthetic_2026-12-22.md`, 11 PASS, 2 MANUAL. It is **not Stripe evidence**; it shows the controls and the script work. Seed with `scripts/stripe_evidence_seed_local.py`.
- **Real run on staging (a person):** set `STRIPE_API_KEY` (a TEST key), `STRIPE_WEBHOOK_SECRET` and `STRIPE_WEBHOOK_CONNECT_SECRET` in the shell (never in a file in the repo), install the Stripe CLI, link the test connected account to a staging tenant, then from `backend/`:

```
python scripts/stripe_sandbox_evidence.py --mode stripe-cli --base-url https://<staging-host> --allow-remote \
    --database-url "$STAGING_DATABASE_URL" --linked-account acct_<test connected account> --run-by "<your name>"
```

  Add `--invoice-id`, `--payment-intent-a`, `--charge-a`, `--charge-b` if you have a seeded tenant pair. The script refuses live keys, refuses any non-local URL without `--allow-remote`, and never prints a key. Never pass `--allow-remote` with a production host.
- The Stripe CLI path (`--mode stripe-cli`) has been built and its safety rules tested, but it has **not** been run against Stripe: no CLI or test key was available to engineering.

## Evidence table (to be filled by the person who ran it)
| # | Date (UTC) | Run by | Account (last 4) | Event id (first 8) | Result | Screenshot or log path |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |
| 4 | | | | | | |
| 5 | | | | | | |
| 6 | | | | | | |
| 7 | | | | | | |
| 8 | | | | | | |
| 9 | | | | | | |
| 10 | | | | | | |
| 11 | | | | | | |
| 12 | | | | | | |
| 13 | | | | | | |

## Open items
- OPEN: payment events are trusted on their signature; the app does not re-query Stripe for the PaymentIntent (decision for the owner).
- OPEN: `balance.available` is not handled; P13 settlement timing needs real balance transactions from this run.
- Nothing in this file is an approval. A completed table moves P10 to evidence-collected; approval is a human decision.

## P13: exact evidence needed
The reconciliation logic is built and tested on synthetic fixtures (test_stripe_p13_reconciliation.py). From the run above, record: (1) the real fee Stripe charged on a test charge, to check it against the stored fee; (2) one real refund and one real dispute adjustment balance transaction and that both match; (3) the number of days from charge to payout on this account, to set `STRIPE_SETTLEMENT_GRACE_DAYS` (default 7, provisional) from real timing. Redact ids as above.
