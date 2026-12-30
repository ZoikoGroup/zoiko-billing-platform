# UK pilot release checklist (`rugvedh`, UK Parts A to C)

For the person releasing. Tick each step only after doing it. Every box starts **not done**. This page does not
approve anything: sign-offs are made by the people named, in the app. Longer procedures are linked, not copied.

## 1. Before the pull request

- [ ] Branch `rugvedh` is level with `origin/rugvedh`; `git status` shows only the known untracked source PDFs and
      `docs/tax-implementation/sources/raw/` (never committed).
- [ ] One Alembic head: `alembic heads` prints `c3e9a1b5d7f3` (contract discount). Its downgrade refuses while any
      contract has a discount above 0.
- [ ] Local suites from [LOCAL_TESTING.md](LOCAL_TESTING.md) pass, and the frontend tests pass.
- [ ] PostgreSQL race tests (`scripts/test_pg.sh up | run | down`, Docker needed) pass, including
      `tests/test_payment_attempts_race_pg.py`. They were **not run** on the developer machine (no Docker): CI must show them.
- [ ] CI is green on the pull request. Nobody merges to `main` without the release manager: merging deploys.

## 2. Server settings (names only; values live in the server `.env` or GitHub secrets)

| Setting | What to do |
|---|---|
| `MFA_ENCRYPTION_KEY` | Must be a valid Fernet key. Without it the server refuses to start when `DEBUG` is off. |
| `TENANT_MFA_ENABLED`, `SUPER_ADMIN_MFA_REQUIRED` | Set both to `true` before go-live (the go-live check SEC-MFA-00 fails otherwise). Not set by the deploy workflow: server `.env`. |
| `MFA_STEP_UP_ENABLED` | Leave `false` until the screens in section 6 have been tried with a code. |
| `MFA_STEP_UP_BYPASS` | Must be `false` (refused unless `DEBUG` is on). |
| `STRIPE_WEBHOOK_SECRET`, `STRIPE_WEBHOOK_CONNECT_SECRET` | Both needed. Add the GitHub secret `STRIPE_WEBHOOK_CONNECT_SECRET` (production) and `STAGING_STRIPE_WEBHOOK_CONNECT_SECRET` (staging, test mode): the deploy workflows write it to `.env` when it is set and keep the existing value when it is not (Part D, D7). |
| `STRIPE_CONNECT_CLIENT_ID` | GitHub secret. Without it, tenants cannot connect Stripe and invoices show no Pay button. |
| `TAX_IDENTIFIER_ENCRYPTION_KEY`, `TAX_IDENTIFIER_HASH_KEY` (+ `_PREVIOUS` during a rotation) | Present and unchanged, or old tax numbers cannot be read. |
| `PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL` | Must stay **empty**: old-format invoice links stay closed (Part B, B3). |

## 3. Backup and recovery

- [ ] Fresh database backup taken and its location recorded.
- [ ] A restore was tested on a copy: [RESTORE_DRILL.md](RESTORE_DRILL.md).
- [ ] Data-loss and recovery-time targets agreed. The CTO proposes **15 minutes** of data loss at most and **4 hours** to
      recover. Agreed by: ______

## 4. Staging

- [ ] Deployed to staging and migrated: [STAGING_REHEARSAL.md](STAGING_REHEARSAL.md).
- [ ] [POST_MAINTENANCE_CHECKLIST.md](POST_MAINTENANCE_CHECKLIST.md) passes on staging.

## 5. Stripe sandbox (staging, test keys only)

- [ ] `backend/scripts/stripe_sandbox_evidence.py` run, and results saved as described in [STRIPE_SANDBOX_EVIDENCE.md](STRIPE_SANDBOX_EVIDENCE.md).
- [ ] Wrong currency: invoice stays unpaid, the payment is held and someone is alerted.
- [ ] Changed amount: a new payment attempt is made; the old one cannot be paid.
- [ ] Checkout first, then a PaymentIntent for the same invoice: the Checkout session is expired, only the new one can be paid.
- [ ] PaymentIntent first, then Checkout: the PaymentIntent is cancelled, only the session can be paid.

## 6. Production deployment

- [ ] Go / no-go agreed by the release manager (CTO) and the Tax Lead. Names and time: ______
- [ ] Follow [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md). Watch for the first hour: server errors, Stripe webhook failures
      (webhook inbox), payments held for currency, and the scheduler. See [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md).
- [ ] With `MFA_STEP_UP_ENABLED=true` later: try circuit breakers, break-glass and the generic circuit-breaker approval with a
      code, since only those start asking when it is switched on.

## 7. Customer notice

- [ ] Customers told that invoice links in the old format no longer open, and that they can ask for a new link.

## 8. UK setup, only after the tax adviser signs

Super Admin → **Tax Control Center**:

- [ ] **Source register**: UK-01 (gov.uk/vat-rates, the page that states 20%, 5% and 0%), S11, UK-04 and UK-06 approved (two people).
- [ ] **Rates & change review**: the UK rates approved and published from the sources.
- [ ] **Rule packs**: UK VAT rule version 3 (`UkVatDomesticServicesV3`) reviewed, golden cases signed, published.
- [ ] **Tax codes**: the UK service and digital-service codes created.
- [ ] **Market availability**: UK made available. Fill in gate 07 only after **Save draft**, with the market's own number from the
      panel title; the approver checks that number. A rejected market is final: use **Draft a corrected copy**, which gets a new
      number.

Super Admin → **Rollout controls**, before the company starts: **Moving a company to automatic tax** → **Turn on for…** the pilot
organization only, with a reason. A **different** platform administrator confirms it under **Waiting for a decision** (the same
switch is under **Advanced** → Tax → "Tenant move from legacy to governed tax").

In the organization, **Tax overview → Set up a country → United Kingdom** (`…/billing/tax/governance/country-setup?country=GB`):

- [ ] **Company** (Org Admin): street only in **Street address**; town and postcode in their own fields.
- [ ] **VAT number** (Org Admin); it waits for the **Finance Approver** in Approvals. The organization must have its Finance
      Approver first.
- [ ] **What you sell** (Org Admin): goes straight to **Zoiko's Tenant Tax Approver** (Tenant Approvals), not to the Finance
      Approver. That person must not have drafted, submitted or published a UK market.
- [ ] **Products**: price, currency GBP, tax code and **Sold by** the UK company; the tax code waits for the **Finance Approver**.
- [ ] **Customers**: create the customer first (GBP, **Billed by** the UK company, United Kingdom), then confirm its address.
- [ ] **Review and send** (Org Admin): own invoice series if INV or CN is used by another company, dry run, effective date, then
      **Request the move**. The **Finance Approver** approves it in Approvals, then the **Tenant Tax Approver** decides it in Tenant
      Approvals. The page then says "Automatic VAT is on".

The full table of who does what is in [AU_PRODUCTION_SETUP.md](../tax/AU_PRODUCTION_SETUP.md), step 6a. It is the same for the UK.

Super Admin → **Rollout controls** → **Billing** (per pilot tenant, two people):

- [ ] `billing.discount_before_tax`
- [ ] `billing.contract_subscription_lines`
- [ ] Pilot tenants named and signed: [PILOT_RUNBOOK_UK_AU.md](PILOT_RUNBOOK_UK_AU.md).

## 9. Known limits (not in this release)

Northern Ireland goods, overseas customers and foreign currency are held, never 0%. Not covered: Australia, India,
goods, currency conversion, ZoikoSuite, prompt-payment discounts, VAT on shipping, revoking the Zoiko platform's own
public links. A payment link stays payable after an invoice is cancelled, voided or paid by bank transfer (a late
payment is recorded as unapplied). Subscription invoices of a GOVERNED seller have no tax point until someone enters
one, so they are held. Contracts and invoices can differ by one penny when there is no discount (existing rounding).
