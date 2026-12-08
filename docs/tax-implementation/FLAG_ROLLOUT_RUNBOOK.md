# Certification flag rollout runbook (audit to enforce)

Status: **A procedure, not an approval.** No flag mode was changed by writing this. Every flag is in its default mode today: audit, except E_INVOICE which enforces (nothing uses it live). Nothing here names a person or a date; those are filled in by the people who run a switch.

Source of truth: CERT_FLAG_ENFORCEMENT_PLAN.md (decisions Q1-Q5, enforcement points, reason codes). This file only says how to move one flag at a time.

## Who does what
- **Platform administrator** changes a flag's mode (Certification screen or `PUT /api/v1/super-admin/tax-certification/modes/{flag}`). MFA step-up and a written reason are required; the change is audited. Nobody else can change a mode.
- **Release signatory, Tax Publisher, Auditor** can read: the Would have blocked report (`/super-admin/would-have-blocked`), the Market capabilities screen and the Certification & Release screen.
- **Grandfathered scopes** need a Tax Publisher signature and a release signatory (G8) signature from two different people, at most 90 days (plan Q4).

## The same steps for every flag
1. **Before anything:** run the read-only inventory (`python -m scripts.cert_flag_inventory --database-url <read-only url>`, DevOps, from a controlled host) and run the grandfathering dry-run (`POST .../grandfather-baseline`, platform administrator, creates nothing) to see which live tenants have no scope.
2. **Entry criteria** (all must hold, per flag below). Record the date and the person; do not infer them.
3. **Switch:** platform administrator sets the mode to `enforce` with a reason that names the criteria. The change is refused while any scope has no seller entity (CERT_SCOPES_UNMATCHED); fix those first on the Certification screen.
4. **Watch** for the period below: the Would have blocked report should stay at zero for the flag, the Operations health screen should show no new parked jobs or exceptions, and support should have no "payment/tax unavailable" tickets.
5. **Rollback:** set the flag back to `audit` (same screen, same MFA and reason). Requests stop being refused at once. Parked provider deliveries resume when the flag is restored; nothing is dropped. Emergency only: the environment variable `TAX_CERT_ENFORCE_<FLAG>=off` overrides the stored mode and is visible on the screen as source `env`; remove it afterwards.
6. Lawful corrections (credit notes, debit notes, refunds, cancellations, voids) and webhooks are never gated, in any mode.

## Per flag

### PAYMENTS (online card payment through Stripe Connect)
- Entry: every tenant with an ACTIVE Connect account (charges enabled) is covered by a register scope in PILOT_LIVE or LIVE with this flag on, or by a signed grandfather exception; Would have blocked shows zero for PAYMENTS for the whole watch period; the P13 reconciliation has been run on real test data (open: STRIPE_SANDBOX_EVIDENCE.md).
- Switch: PAYMENTS to enforce.
- Watch: the Would have blocked report per day; payment failure counts; Pay-now pages answering "not configured".
- Rollback: PAYMENTS to audit.

### TAX_NATIVE (native rule packs)
- Entry: every seller with an approved native activation has a scope (CERTIFIED, PILOT_LIVE or LIVE) with this flag on, or a signed exception; zero would-have-blocked for TAX_NATIVE over the watch period; the Tax Lead has signed the pack version in use (a new pack version is a new scope).
- Switch: TAX_NATIVE to enforce.
- Watch: quote failures and the Exceptions queue (reason CERT_*); draft invoices that cannot be finalized.
- Rollback: TAX_NATIVE to audit.

### TAX_PROVIDER (external tax provider)
- Entry: as TAX_NATIVE, for provider-approved activations; plus provider latency and verification-outage metrics on Operations health are inside the thresholds the owners have set (the thresholds are provisional).
- Switch: TAX_PROVIDER to enforce.
- Watch: the outbox (parked rows), provider failure and timeout metrics, the Would have blocked report.
- Rollback: TAX_PROVIDER to audit. A flag turning off parks provider deliveries for review; they are not dropped.

### TENANT_MANAGED (tenant-configured tax and legacy manual tax)
- Entry: the owner decision on whether legacy manual tax is gated (plan Q1) is recorded; every governed tenant-configured activation has a scope or exception; zero would-have-blocked for the period.
- Switch: TENANT_MANAGED to enforce.
- Watch: finalize failures for manual-tax invoices; support tickets.
- Rollback: TENANT_MANAGED to audit.

### E_INVOICE (statutory e-invoice registration)
- Already enforcing by default. Entry for the first real use: a gateway is registered, the market scope is certified for e-invoicing (India, Italy, etc. are NEEDS PEOPLE in the acceptance matrix), and the Tax Lead has signed.
- Watch: registration failures; lookups and cancelling an already registered invoice are never gated.
- Rollback: to audit only if the owner accepts unregistered statutory documents; otherwise leave enforcing and switch the tenant off the feature.

### REPORTING (accounting export)
- Entry: organisation and period level (plan Q2): the export scope is certified for the markets in use; zero would-have-blocked for the period.
- Switch: REPORTING to enforce.
- Watch: export batch failures; the tenant tax reports and evidence reports are not gated and keep working.
- Rollback: REPORTING to audit.

## Open
- OPEN: the length of each watch period and who signs off the end of it are decisions for the owners; none is set here.
- OPEN: grandfathered scopes are created one at a time with two signatures; the dry-run only previews them.
