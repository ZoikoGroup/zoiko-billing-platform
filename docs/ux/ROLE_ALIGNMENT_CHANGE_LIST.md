# Role alignment: change list and impact on existing tenants (15 Dec 2026)

DRAFT for your approval. Part 1 is built (behind `ROLE_ALIGNMENT_MODE`, default `off`). Part 2 (C1–C6) is **not built**: this is the list you asked to see before anything is implemented.

## Part 1. Built and pushed (nothing changes until the mode is switched)

| # | Your decision | What was done | Mode needed | Tests |
|---|---|---|---|---|
| P0 | Check whether any delete removes issued invoices or customers with documents | **Found one real gap.** Invoice bulk-delete was already draft-only (now pinned for every issued status). Customer hard-delete and bulk-delete had **no application guard**: on PostgreSQL the RESTRICT foreign key stopped it, on SQLite (dev/tests) a customer with issued invoices was deleted. Both now refuse for any customer with an invoice (any status), quotation, payment, subscription, contract, credit note, debit note or refund, and say to archive instead. **Applies to everyone, no flag**, as its own commit. | none | `test_customer_delete_protects_documents.py` (10) |
| 1 | Stripe connect/sync/disconnect, provider credentials, webhook replay: Org Admin only | 7 Stripe connect routes, webhook replay, provider credentials set and revoke | enforce | `test_role_alignment.py` |
| 2 | Refund push: Billing Admin may request | Untouched; a test pins that it has no gate | n/a | yes |
| 3 | Accounting export, payout reconciliation: Org Admin + Finance Approver | 9 export routes and 3 reconciliation routes. Finance Approver is **refused today** and only gets in under `enforce` | enforce | yes |
| 4 | Registrations and activation proposals: Org Admin only | Registration create and update, activation propose and withdraw | enforce | yes |
| 5 | Customer tax address, tax IDs, exemption certificates, product classification: keep OA + BA | Untouched; pinned by tests | n/a | yes |
| 6 | Hard-delete customers, bulk-delete products and invoices: Org Admin only; Billing Admin archive only | Customer hard/bulk delete, invoice bulk-delete (drafts), product bulk-delete (which is already an archive) are gated. Billing Admin keeps customer archive (`bulk-status`), single product archive and invoice cancel/void | enforce | yes |
| 8 | Auditor keeps read access to customer tax IDs and addresses | Pinned: that read has no role gate | n/a | yes |
| Rollout | `ROLE_ALIGNMENT_MODE = off \| audit \| enforce`, default `off` | `off` = today, records nothing. `audit` = today, plus a per-tenant, per-action, per-role count of what would be refused (new additive table `role_alignment_events`). `enforce` = the aligned rule decides. Super Admin report: `GET /api/super-admin/role-alignment/would-refuse` (capability `governance.read`), counts only, plus the list of tenants with **no active Finance Approver** | | 62 tests |

**Not done yet, by your sequence:** decision 7 (hide Finalize/Cancel/Void and stop the audit-log and e-invoice calls by role) needs the capability list from UX decision 4, so I will build it with that. No Super Admin screen for the report yet (API only).

**Super Admin:** the gated routes keep accepting a Super Admin token exactly as before (most already refuse one because they need an organization). No change there.

## Part 2. C1–C6: what each needs, and what it does to existing tenants

**The rule you set:** a tenant with **no Finance Approver user** keeps today's flow (the Super Admin `tenant_tax_approver` is the checker). A tenant **with** one: the tenant's Finance Approver approves first, then the platform activates. It never approves its own entry. All of C1–C6 would take effect only under `ROLE_ALIGNMENT_MODE=enforce`; under `off` and `audit` nothing changes.

| # | Change | Backend | UI | Guides | Existing-tenant impact |
|---|---|---|---|---|---|
| **C1** Org Admin is the maker for entities, registrations, activations | Entities: already Org Admin only. Registrations and activations: **done in Part 1** (decision 4). Legal bases: still Org Admin **and** Billing Admin; **your call** (see Q1) | Hide "Record registration" and "Propose activation" from Billing Admin | TAX_ROLES and TENANT guides say Billing Admin records registrations and proposes activations: rewrite | Tenants whose Billing Admin does this today lose it under `enforce`; an Org Admin must do it. The audit report counts exactly who and how often |
| **C2** Finance Approver is the tenant checker for registrations and activation requests | **Activations:** add a tenant-checker stage before the platform approval: a new "checked by" pair of columns (additive) on `entity_tax_activations`; the platform's approve action refuses while a stage is required and missing. **Registrations:** today a registration is recorded as ACTIVE immediately, with **no proposal step**. To give it a checker it must become proposed-then-approved. That changes what "recorded" means for new rows (existing rows stay ACTIVE). This is the largest change here | Finance Approver sees a "To check" list; Org Admin sees "Waiting for your finance approver" | New section in both guides | **Tenants with no Finance Approver:** nothing changes, the platform approver stays the only checker. **Tenants with one:** every new registration and activation waits for that user first. Risk: if that user is later deactivated while items wait, the items fall back to the platform approver (rule: no active FA at decision time = today's flow). Existing approved and active rows are never touched |
| **C3** Platform `tenant_tax_approver` activates only after the tenant's Finance Approver has approved | Enforce in the platform approve action: if the tenant has an active Finance Approver, require the tenant-checker stage to be complete | Tenant approvals inbox shows the stage and who checked | Super Admin guide | Same as C2. The platform approver can no longer approve straight away for tenants that have a Finance Approver |
| **C4** Finance Approver approves debit notes and tax adjustments | Debit note create and `invoices/{id}/adjust` currently take effect on creation. With an FA present they would be created as pending and take effect when a different user (Finance Approver) approves; refused for the creator. Voiding a debit note already needs the Finance Approver (keep) | Debit note and adjustment screens: pending state, approve button for Finance Approver | Both guides | **Behaviour change for tenants with an FA:** debit notes stop being instant. Tenants without one: instant, as today. Credit notes already work this way (approve by FA, creator cannot approve) |
| **C5** Finance Approver approves period close | Period close exists **only as a Super Admin capability** per organization (`reconciliation_period.close`). There is no tenant action to put an approval in front of. It needs a new tenant request-and-approve flow (new table) with the Super Admin capability becoming the executor | New tenant screen | New guide section | New feature, not an alignment. No existing tenant is affected until it is used. **Suggest: separate task** |
| **C6** Finance Approver approves accounting export | Export batches and downloads run immediately for Org Admin (and Billing Admin until enforced). Add a request-then-approve step for **batches** (the record that is sent to the accounting system); plain downloads stay immediate for Org Admin and Finance Approver | Export page: "Request export" and an approval list | Both guides | Tenants with an FA: a batch needs a second person. Tenants without: no change. Scheduled or automated exports (if any are in use) would need a decision: they cannot wait for a human |

### Impact on existing production tenants (what you need to look at first)

1. **Which tenants have no Finance Approver.** The Super Admin report already lists them (`tenants_without_finance_approver`). Under your rule those keep today's flow, so C2–C6 do nothing for them. Org Admins can invite a Finance Approver (they can create `finance_approver` users today), which switches the tenant to the two-step flow.
2. **Which Billing Admins do things that Part 1 removes.** Switch to `audit` first; the report counts, per tenant, action and role, what `enforce` would refuse. Do not enforce until the counts are understood or the tenants are told.
3. **Pending items at the moment of switching.** Proposals already waiting for the platform approver are not re-routed (the checker stage applies to items created after the switch).
4. **A tenant whose only Finance Approver is also the person who made the entry.** Not possible for registrations and activations (the maker is an Org Admin; roles are one per user). For C4 and C6 the FA is not the creator.
5. **Migration:** additive columns and tables only (activations checker stage, registration proposal state, pending state for debit notes and adjustments, export batch request, period-close request). Old columns are kept; downgrade drops only what is added.

### Questions I need answered before building Part 2

1. **Legal bases:** keep Org Admin + Billing Admin, or Org Admin only (like registrations)? (Today the Finance Approver does *not* decide them; the platform approver does.)
2. **C2, registrations:** do you accept turning "record a registration" into "propose, then approve" for tenants that have a Finance Approver? If not, registrations stay recorded directly and only activations get the checker.
3. **C4:** do tax adjustments count as "adjustments" in your spec? If yes they follow the debit-note rule.
4. **C5:** treat as a separate task?
5. **C6:** is a second-person approval needed on every batch, or only above a threshold? And are there automated or scheduled exports today that must keep running without a person?
6. **Order:** build C1–C6 as one change behind the same flag, or in separate commits you can enable one at a time (my recommendation: one action name per rule, so each can be audited first)?

**I am stopping here.** After your answers I will build Part 2, then do your UX decisions 1–9 (with decision 7 of the roles list, the invoice page by capability).


## Decisions of 15 Dec 2026 and what was built

1. **Legal bases:** Org Admin only (maker), like registrations, under the flag `legal_basis.propose`.
2. **Registrations (C2):** propose-then-approve for tenants with a Finance Approver (always on since 30 Dec 2026; the `tax_registration.checker` switch was removed). Existing registrations stay effective; the rule applies to new registrations and changes. No Finance Approver: today's flow.
3. **Debit notes and tax adjustments (C3/C4):** need the tenant Finance Approver, not the creator, when the tenant has one (`debit_note.approval`, `tax_adjustment.approval`). Credit-note maker-checker is unchanged. Activations: Finance Approver first, then the platform approver (`tax_activation.checker`).
4. **Period close (C5):** separate task. Register row `ROLE-C5-PERIODCLOSE`; not built.
5. **Export (C6):** no per-batch approval. Approval applies to export setup (binding) and manual correction or redrive (`export_setup.approval`); downloads stay audited; automated exports run without a person once the setup is approved. Export mapping and schedule do not exist as entities yet, so there is nothing to gate for them.
6. **Flags:** one flag per action, `off | audit | enforce`, default off, each with its own would-refuse or would-hold count in the Super Admin report (and a screen: Platform → Role alignment).
7. **Granted now, no flag:** Finance Approver has accounting export and payout reconciliation.
8. **How a held action behaves:** nothing is issued or changed while it waits (no number, no tax effect); the proposer cannot approve; a rejection needs a reason; another tenant's items answer 404. Held debit notes, adjustments and export setup changes live in `finance_approval_requests` (additive migration `b2d4f6a8c0e2`, which also adds the registration and activation check columns).
