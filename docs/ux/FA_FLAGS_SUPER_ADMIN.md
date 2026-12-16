# Super Admin: using the Rollout controls screen

Where: **Super Admin > Rollout controls** (`/super-admin/rollout-controls`). Replaces editing environment settings and restarting. Everything is OFF by default; with nothing set, every flag behaves exactly as before (the server environment, then the code default).

## Who can do what
| Role | Sees | Changes |
| --- | --- | --- |
| Platform administrator | Everything | Modes, per tenant or for all; needs a reason, a fresh MFA check, and is audited |
| Release signatory, Auditor | Everything (modes, counts, pending requests) | Nothing |
| Anyone else | Nothing (no access) | Nothing |

## The order that applies
1. The **tenant override** (a mode set for one organization), else
2. the **global mode** set on this screen, else
3. the **server environment** setting, else
4. the **code default** (off).

Changes take effect within about 10 seconds, without a restart.

## Flags on the screen
Role alignment actions; approvals (`tax_registration.checker`, `tax_activation.checker`, `debit_note.approval`, `tax_adjustment.approval`, `export_setup.approval`, `org_users.last_admin_guard`); `tenant_period_close`; `approval_threshold.apply`; `zoikosuite.outbox_recording` (record effects in the outbox; nothing is sent); `tenant_regime_migration` (the legacy-to-governed move, see LEGACY_TAX_PHASE_OUT.md). Certification flags keep their own screen (Certification modes); this screen lists them and links there.

## Moving a flag: off, then audit, then enforce
1. **Audit.** Nothing is blocked. The card shows the would-refuse / would-hold count for the last 7, 30 or 90 days, globally and per tenant. Read it for a full cycle.
2. **Enforce (or On for a switch).** Choose "All tenants" or one tenant, the mode and a reason, then "Ask for a second confirmation". It does not take effect yet: a **different** platform administrator confirms or rejects (a rejection needs a reason). The person who asked cannot confirm; they can withdraw. A request that waits more than 7 days expires. Pinning one tenant to an enforcing mode counts as tightening, so it also needs a second person.
3. **Loosening** (enforce to audit, audit to off, removing a tenant override) takes effect at once with a reason and MFA, no second person.
4. **Emergency: "Back to audit now"** on a card. One person, immediate, with a reason and MFA; switches go to off; it also loosens enforcing tenant overrides when used for all tenants and withdraws pending requests. Use it when something is being held wrongly. Held items stay visible in Approvals; no data is lost.

## What to watch for before enforcing a tenant
Tenants with no active Finance Approver (items would wait; the Org Admin fallback applies where decided), people approving their own requests, and the same record would-refuse repeatedly. Enforce per tenant only after they have a Finance Approver; guard flags first, limits last.

## Audit
Every request, confirmation, rejection, withdrawal, change and emergency rollback is an entry in the Super Admin audit log (entity "rollout_flag") with who, from and to, the tenant and the reason.
