# Stripe Connect sandbox evidence (human runbook)

Status: **NOT RUN.** Engineering has tested the controls with signed test payloads (backend/tests/test_stripe_controls_p01_p14.py). A person must run the steps below in Stripe **test mode** and fill in the evidence table. Nothing here needs, or may contain, a live key.

Rules for the person running it:
- Test mode only. Never paste a live key (sk_live, whsec from a live destination) anywhere.
- Secrets are set only in the environment of the test deployment. This document lists names only: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` (platform destination), `STRIPE_WEBHOOK_CONNECT_SECRET` (Connect destination), `STRIPE_WEBHOOK_TOLERANCE_SECONDS` (default 300).
- Redact account ids to the last 4 characters and event ids to the first 8 in the table.

## Setup
1. Create or reuse a Stripe test-mode platform account with Connect enabled.
2. Create one test **connected account** (Express or Standard) and link it to a test tenant through the app's Connect onboarding.
3. Create **two event destinations** pointing at `/webhooks/stripe` on the test deployment:
   - Platform destination (events on your own account). Its signing secret goes in `STRIPE_WEBHOOK_SECRET`.
   - Connect destination ("events on connected accounts"). Its signing secret goes in `STRIPE_WEBHOOK_CONNECT_SECRET`.
4. For local runs, `stripe listen --forward-to localhost:8000/webhooks/stripe --forward-connect-to localhost:8000/webhooks/stripe` prints a temporary signing secret; use it only in a local environment.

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

## Open items
- OPEN: payment events are trusted on their signature; the app does not re-query Stripe for the PaymentIntent (decision for the owner).
- OPEN: `balance.available` is not handled; P13 settlement timing needs real balance transactions from this run.
- Nothing in this file is an approval. A completed table moves P10 to evidence-collected; approval is a human decision.
