# Super Admin tax guide (Zoiko roles)

Dec 4, 2026

For the people at Zoiko who run the tax programme. It covers each role, the screens it sees, MFA, the guards on role changes, the certification flags and the grandfather exceptions. The organization side is in TENANT_TAX_GUIDE.md; the design background is in TAX_ROLES_GUIDE.md and CERT_FLAG_ENFORCEMENT_PLAN.md.

Two principles run through everything:
- No tax role is implied. A `platform_administrator` holds none of the tax-review, publishing, approval or release powers; each must be assigned on purpose. (The administrator does hold the role-assignment, certification-mode and backfill powers described below.)
- Super Admins never see a tenant's customers, invoices, amounts or full tax numbers. The backend enforces this; the menus only hide what a role cannot use.

## Roles, screens and menu visibility

Super Admin menu paths below are under the Super Admin sidebar. The "Tax & Compliance" group is shown only to users holding one of its roles, and each entry only to its own roles.

| Role | What it does | Sidebar entry (path) | Can change things? |
| --- | --- | --- | --- |
| `tax_reviewer` | The maker: enters official rates with their government source, drafts rule packs and market availability, amends and submits for review. | Tax & Compliance > **Tax Control Center** (`/super-admin/tax/inbox`; other sections under `/super-admin/tax/<section>`) | Yes, drafts only; cannot approve or publish. |
| `tax_publisher` (the Tax Lead) | The checker: approves, rejects and publishes what the reviewer prepared, with MFA, never their own work. Also signs grandfather exceptions as the Tax Lead (see below). | **Tax Control Center**; **Compliance Dashboard** (`/super-admin/tax-compliance`); **Certification & Release** (`/super-admin/tax-certification`, read-only except the grandfather signature) | Yes: approve / publish / grandfather signature. |
| `tenant_tax_approver` | Approves or rejects a tenant's governed-tax regime change, activation, legal basis or e-invoice obligation from a redacted view. | **Tenant Approvals** (`/super-admin/tax-approvals`); **Compliance Dashboard** | Yes: decisions, with MFA. |
| `release_signatory` | Registers certification scopes, moves them through the register, signs the gates (G1 to G8) that were assigned to them, switches a scope's flags, requests and signs grandfather exceptions (G8). | **Certification & Release** | Yes, only on the gates assigned to them. |
| `auditor` | Independent read-only view of compliance and certification. | **Compliance Dashboard**; **Certification & Release** (read-only) | No. |
| `reliability_operator` | Operations: reads the webhook inbox counts and metadata (no payload bodies, no tenant data) and replays failed or dead-letter payment events. | Platform > **Webhook Inbox** (`/super-admin/webhook-inbox`); Reporting > **System Health** (`/super-admin/reliability`) | Yes: replay events. |
| `platform_administrator` | Assigns roles, changes certification flag modes, backfills unmatched certification scopes. Holds no tax-review, approval or release power. | Platform > **Platform Roles** (`/super-admin/platform-roles`); Platform > **Certification modes** (`/super-admin/certification-modes`) | Yes: roles, modes, backfill. |

Notes from the code:
- Tax Control Center sections (Overview, Approvals inbox, Source register, Source monitoring, Rates & change review, Market availability, Rule packs, Jurisdictions & rates, Tax codes, Provider operations, Statutory FX policy, Verification services, Source licences, Findings, Shadow compare, Retroactive analyses) are visible to `tax_reviewer` and `tax_publisher` only.
- Certification modes are shown read-only on Certification & Release to `release_signatory`, `tax_publisher` and `auditor`; only the platform administrator changes them.
- Other Super Admin sidebar entries (Command Center, Organizations, Plan Management, Users, Support Access, Financial Operations, Audit & Evidence, Email Delivery) follow the existing platform roles and are not tax roles.
- A Super Admin who also holds `tax_reviewer` or `tax_publisher` cannot approve tenant proposals for a market they authored or published. Nobody approves a proposal they made.

## What the Tenant Tax Approver sees

Only what is needed to decide one proposal: the organization name, the seller entity's legal name and country, the proposed market, tax type, class and start date, the registration's status, dates and verification result (the number is masked), who proposed it and when, and whether the market is published. While a legal basis, activation or e-invoice obligation is pending, a view-only "View evidence" action shows the supporting evidence; every view is audited and nothing is shown after the decision. The approver cannot see invoices, customers, amounts, exemption certificates or payments.

## MFA step-up

Actions that change money-affecting or access-affecting state need a fresh MFA code (or a recovery code) in the same request:
- `tax_publisher`: approving, rejecting and publishing registry changes; the grandfather exception signature.
- `tenant_tax_approver`: every approve or reject.
- `release_signatory`: signing a gate, switching a scope's capability flag, and the G8 signature on a grandfather exception.
- `platform_administrator`: changing a flag's mode; backfilling a scope's seller or registration; assigning or removing `tenant_tax_approver`, `tax_publisher` or `release_signatory`.

MFA must be enrolled before the first step-up, and a newly enrolled factor has a cooling-off period before it counts. Without a code the screen asks for one; the request is refused with nothing changed. MFA in production for the tax registry must stay on. Enrolment is in the app on first use; the local demo seed creates accounts without MFA so you enrol in the app.

## Assigning roles

- Screen: Platform > **Platform Roles** (`/super-admin/platform-roles`), platform administrator only. It lists every platform role and, for `release_signatory`, a checklist of the gates G1 to G8 the person may sign.
- A reason is required and every change is written to the audit log (actor, target, old and new role, reason, step-up).
- You cannot assign `tenant_tax_approver`, `tax_publisher` or `release_signatory` to yourself. Taking someone out of `release_signatory` removes their gate assignments.

### The last-holder rule

The system refuses to remove, deactivate or re-role the last holder while work is waiting on them:
- the last active `tenant_tax_approver`, while any activation, regime change, legal basis or e-invoice obligation is waiting for a decision (refused with `LAST_TENANT_TAX_APPROVER`);
- the last active `release_signatory` for a gate that has a sign-off waiting, including a grandfather exception still missing the G8 signature (refused with `LAST_RELEASE_SIGNATORY`).

The fix is always the same: assign a second active holder first, then change the first. An inactive second holder does not count. Keep at least two holders of each role.

## Certification and release

Screen: **Certification & Release** (`/super-admin/tax-certification`). A scope is one exact combination of seller, jurisdiction, scenario, tax route, FX policy, payment model, document capability and pack version. A new pack version, a different FX policy or another seller is a new scope with its own sign-off.

- States: Inventory, Build ready, Tested, Certified, Pilot live, Live; plus Blocked and Suspended (a held scope is never grandfathered).
- Gates G1 to G8 are signed by the release signatories they were assigned to. A material change reopens the scope: every approval resets and all flags turn off.
- Six capability flags per scope: Payments, Native tax, Provider tax, Tenant-managed tax, E-invoice, Reporting. A flag is effective only for a scope that has a GO decision.

### Flag modes: off, audit, enforce

- **Off**: the check does not run.
- **Audit**: the request is allowed and the system records "would have blocked" in the audit log. This is how you find gaps before blocking anyone.
- **Enforce**: the request is refused with a reason (for example "no scope", "flag off", "gate failing", "approval expired", "scope held", "input missing").
- Starting state: every flag is in audit, except E-invoice, which enforces from the start (nothing uses it live yet).
- Where changed: **Certification modes** (`/super-admin/certification-modes`), platform administrator only, with MFA and a reason; every change is audited. An emergency override set in the environment (named `TAX_CERT_ENFORCE_<FLAG>`) wins over the stored mode and is shown on the screen as an emergency override.
- Moving a flag to enforce is refused while any scope has no seller (see the backfill panel).
- Always allowed whatever the modes: credit notes, debit notes, refunds, cancellations, voids, other lawful corrections, webhooks, lookups and Zoiko's own subscription charging. A provider or e-invoice job in flight when a flag turns off is parked for review with an alert, never dropped, and resumes when the flag allows again.
- Recommended order to enforce: E-invoice (already), Reporting, Provider tax, Native tax, Tenant-managed tax, Payments last. Move one flag at a time; roll back by setting the mode back.

### The backfill panel

Older scopes may lack the seller (and sometimes registration) that matching needs. On the Certification modes screen the panel for unmatched scopes (platform administrator only) lists each such scope with what is missing: counts, masked references and state, no tenant names.

For each scope, type the organization id, the seller legal entity id, the tax registration id where needed, and a reason (at least 10 characters), then confirm with MFA. The system checks that the seller and the registration belong to the organization you named, never overwrites an existing value, applies all changes or none, and writes one audit entry per scope. Unknown or cross-organization ids are refused with nothing changed. This must be finished before any flag leaves audit mode.

### Grandfather exceptions

For tenants that are live today but have no certified scope yet. A grandfather exception lets current behaviour through for named flags on a scope until it expires.

- Requested by a `release_signatory` with a reason; expiry at most 90 days.
- Needs two signatures from two different people: the `tax_publisher` (Tax Lead) and a `release_signatory` holding G8. Both with MFA. It is active only with both signatures and before expiry.
- Shown as GRANDFATHERED, never as CERTIFIED, on Certification & Release with the days left; counted on the Compliance Dashboard.
- A blocked or suspended scope is never grandfathered. When an exception expires, the flag falls back to the normal result (in audit mode that only logs). A renewal is a new exception and needs both signatures again. A release signatory can revoke one.

## Reading the Compliance Dashboard

Screen: Tax & Compliance > **Compliance Dashboard** (`/super-admin/tax-compliance`; `tenant_tax_approver`, `tax_publisher`, `auditor`). It shows counts only, per organization: pending approvals, registrations expiring (within the window shown on the page, 30 days by default) and invoices blocked by tax. Above the table are the totals and the grandfather counts (active, expiring within 30 days, awaiting signature, expired).

How to use it: a rising "pending approvals" count is the approver's queue; "registrations expiring" is a prompt for the organization to renew; "invoices blocked by tax" shows where tenants are stuck (their Exceptions screen holds the detail, which you cannot see). A non-zero "awaiting a signature" or "expiring" grandfather count means a signer has work to do. No identifiers, amounts or tax numbers appear on this page, and none should be requested through it.

## Hash-key rotation job

Rotating `TAX_IDENTIFIER_HASH_KEY` is a DevOps task with a dual-key window and a resumable, idempotent re-hash job (`backend/scripts/rehash_tax_identifiers.py`). Super Admins do not run it. The runbook is in FINAL_REPORT.md, section "R2-7 / R3-10: identifier key rotation". It is audited (one platform audit entry at start, finish and failure, counts only). Never open the window without a backup, and never change the hash key without it.

## Inventory before enforcing

Before any flag leaves audit mode, DevOps runs `backend/scripts/cert_flag_inventory.py` (read-only, SELECT only, needs an explicit `--database-url`) to list, as ids and counts, the sellers, approved governed activations and connected Stripe accounts that the flags will start to cover, plus scopes that cannot match yet. Use it to prepare grandfather exceptions and backfills. See LEGACY_TAX_PHASE_OUT.md for the plan.

## Local demo seed (testing only)

`backend/scripts/seed_local_demo.py` fills a local database so every screen has data. It refuses to run unless the database is a SQLite file or PostgreSQL on localhost, 127.0.0.1 or ::1. It is idempotent. See README.md ("Local demo data") for the command and the accounts.

Accounts (domain `zoikolocal.com`): one for each of `platform_administrator`, `tax_reviewer`, `tax_publisher`, `tenant_tax_approver`, `release_signatory` (all gates G1 to G8 assigned), `auditor` and `reliability_operator`, plus a demo organization's Org Admin, Billing Admin and Finance Approver. All use the documented local-only password in README.md; no MFA is seeded, so enrol in the app before a step-up action. It also seeds pending proposals (activation, regime change, legal basis) for the approver to decide, and the six certification modes (audit, E-invoice enforce). Never run it against a shared or remote database.


## Role alignment report (15 Dec 2026)

**Platform → Role alignment** (platform auditor and the security, reliability and support operators; capability `governance.read`) shows, for the last 7, 30 or 90 days: the mode of every rule (off, audit, enforce), how many requests each rule would have refused or held in `audit` mode, per organization, action and role, and the organizations that have no active Finance Approver (the checker rules do nothing for them). Counts only; no names or documents. The screen does not change a mode: modes are set in the server environment (`ROLE_ALIGNMENT_MODES` per action, `ROLE_ALIGNMENT_MODE` as the default). Roll out one action at a time: audit, read the report, tell the organizations, enforce. The full list of actions and what each changes is in `TAX_ROLES_GUIDE.md`, "Role alignment".

## Quick reference: who can do what

| Action | Role | MFA |
| --- | --- | --- |
| Draft or amend rates, rule packs, market availability | tax_reviewer | no |
| Approve, reject, publish registry changes | tax_publisher (not on own work) | yes |
| Decide a tenant proposal | tenant_tax_approver (not on own proposal) | yes |
| Register a scope, move its state, request a grandfather exception | release_signatory | no |
| Sign an assigned gate, switch a scope's flag, sign the G8 part of an exception | release_signatory | yes |
| Sign a grandfather exception as Tax Lead | tax_publisher | yes |
| Change a flag's mode | platform_administrator | yes, with a reason |
| Backfill unmatched scopes | platform_administrator | yes, with a reason |
| Assign platform roles | platform_administrator | yes for the three tax roles |
| Read compliance counts | tenant_tax_approver, tax_publisher, auditor | no |
| Read certification register | release_signatory, tax_publisher, auditor | no |
| Read and replay the webhook inbox | reliability_operator | no |
| Read the role alignment report | auditor, security_operator, reliability_operator, support_operator | no |

## Owner bootstrap (22 Dec 2026)

A new setting, `PLATFORM_OWNER_EMAIL`, names ONE person (the owner) who can bootstrap the Zoiko staff approvals while they are the only Platform Administrator. It is read from the server environment only, never editable in the UI, and an empty value (the default) turns the feature off. The owner is the active super admin whose email matches it (case-insensitive).

When it applies (all three must hold): the requester is the owner, the owner is an active Platform Administrator, and the owner is the ONLY active Platform Administrator. Then the owner may approve their own Zoiko staff invitation, and may make their own NON-tax platform-role change (Platform Administrator, Security Operator). Each one needs: the confirmation "You are the only Platform Administrator. Approve this yourself?", a written reason, and MFA. The audit log records `OWNER_BOOTSTRAP_SELF_APPROVED` with the reason (in the audit metadata; no new enum, no migration), and the invitations table shows "Owner self-approved (sole admin)".

As soon as a second Platform Administrator is active the normal two-person rule applies again, to the owner too; deactivating that second administrator re-enables the bootstrap, reactivating them disables it again.

Never bypassed, even for the owner: tax roles (tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory) can never be self-granted; the tax_reviewer + tax_publisher conflict; MFA; per-item maker is not checker for tax and certification actions.

Turn it off: empty `PLATFORM_OWNER_EMAIL` and restart. Change the owner: set it to the new person's company email and restart (server environment only). Once a second administrator exists, it is safe to empty it.

## Zoiko staff sign-in and forgot password (22 Dec 2026)

Zoiko staff sign in on the one sign-in form (`/login` or `/super-admin/login`, see "One sign-in form for everyone" below); the server finds the staff account itself.

- If you have a customer account with the same email, it keeps its own password and its own sign-in page; the staff password is separate. Changing one never changes the other.
- Forgot your staff password: use "Forgot password?" on the sign-in form. A link is sent to each account for that email; the staff link resets only the staff account.
- MFA is unchanged: a newly invited staff member still enrols an authenticator before any staff page works.
- Inviting someone who already has a customer account is allowed; inviting an email that already has a staff account shows "This email already belongs to a Zoiko staff account." under the email field.
- Support Operator can no longer be given to yourself (another Platform Administrator assigns it; the owner bootstrap may, see above).

## Owner first-time setup (24 Dec 2026)

Use this once, to get the first two Platform Administrators in place. No secret is involved; emails below are placeholders.

1. **Server administrator:** set `PLATFORM_OWNER_EMAIL` to the owner's Zoiko **staff** email (`<owner staff email>`) in the server environment and restart the backend. (Empty means the owner approval is off.)
2. **Owner:** sign in on the sign-in page (staff password; choose **Continue as Zoiko staff** if asked) (`/login`, or `/super-admin/login`).
3. **Owner:** set up MFA (Security / `Set up MFA`). Approval needs a fresh authenticator code.
4. **Owner:** deactivate the old shared Platform Administrator account (`<old admin email>`), or remove its Platform Administrator role. While another active Platform Administrator exists, the owner approval stays off.
5. **Owner:** open Zoiko staff, invite the next administrator (`<second admin email>`) with the Platform Administrator role, and choose **Approve it myself** (confirmation, a reason and the MFA code).
6. **Second administrator:** accepts the invitation, sets a password and MFA, and now holds Platform Administrator. From this point the owner approval switches itself off.
7. **From then on** the two administrators approve each other's requests (a different person always approves), and a third person (`<third admin email>`) is invited by one and approved by the other.

If "Approve it myself" is missing, open **Zoiko staff** or **Platform roles**: the **Why can't I approve?** panel lists each rule with a tick or cross and the fix in plain words. The same facts are available read-only at `GET /api/super-admin/approvals/readiness` (staff session needed; it never returns the owner email). A refused approval returns one of `OWNER_BOOTSTRAP_NOT_CONFIGURED`, `OWNER_BOOTSTRAP_NOT_OWNER`, `OWNER_BOOTSTRAP_OTHER_ADMIN_ACTIVE`, `OWNER_BOOTSTRAP_TAX_ROLE` or `MFA_NOT_ENROLLED`. A legacy Platform Administrator with no role recorded counts as a Platform Administrator.

## One sign-in form for everyone (23 Dec 2026)

`/login` (and `/super-admin/login`, the same form) has one form: email, password, Remember me, Forgot password. There is no Customer | Zoiko staff switch. The server works out which account the email and password open:

| Situation | What happens |
|---|---|
| Only a Zoiko staff account has this email | Checked against it; staff land in the Super Admin area. |
| Only a customer account has this email | Checked against it; customers land on their dashboard. |
| Both exist, different passwords | The password decides: the one that matches signs in. |
| Both exist and the password matches both | No session yet. The page asks **Continue as Zoiko staff / Continue as Customer** (a single-use choice token, valid 5 minutes). |
| Nothing matches (unknown email, wrong password, locked account) | The same "Invalid email or password." every time. |

A failed attempt counts against every account that exists for the email (5 attempts, 15 minutes, unchanged). A locked account answers exactly like a wrong password. Forgot password is one form: a reset link goes to each account for that email, every link bound to its own account, and the answer is the same whether or not the email exists. `/api/auth/staff/login` and `/api/auth/staff/forgot-password` still work for staff only.

## Create a Super Admin from the server (23 Dec 2026)

For the very first staff account, or to recover one. Production is Linux (systemd service `zoiko-billing-backend`, virtualenv `backend/venv`). Run these in a shell on the server, as the user that owns the app. Placeholders only: never write a real password into a document or a chat. `read -s` keeps the secrets out of the terminal and the shell history; they are passed to the script as inline environment variables for that one command and then unset. The password is never printed or logged; the scripts write an audit event with the email and time only.

**Create** (refuses if a staff account with that email already exists, or the email's domain is not in `PLATFORM_STAFF_EMAIL_DOMAINS`):

```
cd <app folder>/backend
source venv/bin/activate
read -r -p "Owner staff email: " SA_EMAIL
read -r -s -p "Setup key: " SA_SETUP_KEY; echo
read -r -s -p "New password (at least 8 characters): " SA_PASSWORD; echo
SETUP_KEY="$SA_SETUP_KEY" BILLING_SUPER_ADMIN_EMAIL="$SA_EMAIL" BILLING_SUPER_ADMIN_PASSWORD="$SA_PASSWORD" \
  python -m scripts.seed_super_admin
unset SA_EMAIL SA_SETUP_KEY SA_PASSWORD
```

**Reset the password** of an existing staff account (also clears its failed-login counter and lockout):

```
cd <app folder>/backend
source venv/bin/activate
read -r -p "Owner staff email: " SA_EMAIL
read -r -s -p "New password (at least 8 characters): " SA_PASSWORD; echo
BILLING_SUPER_ADMIN_EMAIL="$SA_EMAIL" BILLING_SUPER_ADMIN_PASSWORD="$SA_PASSWORD" \
  python -m scripts.reset_super_admin_password
unset SA_EMAIL SA_PASSWORD
```

The scripts use the same application settings as the service (including `PLATFORM_STAFF_EMAIL_DOMAINS` and the database). If the service gets its settings from a systemd `EnvironmentFile` rather than the app's `.env`, load the same settings into this shell first. The service does not need a restart after either command.

*Local development on Windows only:* use `set SETUP_KEY=...`, `set BILLING_SUPER_ADMIN_EMAIL=...`, `set BILLING_SUPER_ADMIN_PASSWORD=...` and then `python -m scripts.seed_super_admin` (or `scripts.reset_super_admin_password`) against a local throw-away database.

Rules: only the **staff** account (role Super Admin) is looked up, with the email in lower case. A customer account with the same email does not block the create and is never changed. The new account is a Platform Administrator and verified. Audit events: `SUPER_ADMIN_CREATED_BY_SERVER_SCRIPT` and `SUPER_ADMIN_PASSWORD_RESET_BY_SERVER_SCRIPT`. Afterwards the owner signs in with the **Zoiko staff** option and sets up MFA.

## Turning MFA on (23 Dec 2026)

**MFA is OFF by default.** Two server settings in the backend `.env` switch it; both default to `false`. They are server settings only: nobody can change them from the app. A change needs a restart. Nothing is deleted while MFA is off: enrolments and recovery codes stay and work again when it is turned on.

```
TENANT_MFA_ENABLED=true           # set true to turn customer MFA on
SUPER_ADMIN_MFA_REQUIRED=true     # set true to turn Zoiko staff MFA on
```

Apply with `sudo systemctl restart zoiko-billing-backend`. To turn MFA off again, set the lines to `false` (or remove them) and restart. With `true`, everything works as it did before the switches existed.

The notes below describe what each setting does while it is `false` (the default).

**`TENANT_MFA_ENABLED=false`:** the MFA item disappears from Governed tax > Setup; its address shows "MFA is turned off for this platform." with a link back to Tax overview; tenant tax approvals do not ask for a code; MFA enrolment and reset return `MFA_DISABLED`; each skipped step-up is audited as `TENANT_MFA_STEP_UP_SKIPPED_BY_SETTING` (action and actor).

**`SUPER_ADMIN_MFA_REQUIRED=false`:** privileged staff actions skip the authenticator step-up; each skip is audited as `STAFF_MFA_STEP_UP_SKIPPED_BY_SETTING`; the "Set up MFA" prompts are hidden and an invited staff member is not held at MFA set-up; the "Why can't I approve?" panel shows MFA as "Off (server setting)", not as a blocker.

**Banner:** while either setting is false, Super Admins (never customers) see "MFA is turned off on this server. Turn it back on before go-live."

**Never switched off by either setting:** maker is not checker, two-person approval, tax roles are never self-granted, the Tax Reviewer + Tax Publisher conflict, the owner bootstrap rules, login lockout, and the same "Invalid email or password." for unknown and wrong credentials.

**Go-live check:** the launch-readiness item `SEC-MFA-00` fails, the release evidence bundle shows `mfa_switches: FAIL`, and a release gate cannot be passed or marked not applicable while either setting is false. Turn MFA on (both settings `true`) before a governed tax release is signed.
