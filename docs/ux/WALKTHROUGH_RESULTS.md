# UX walkthrough results (14 Dec 2026)

Generated from `walkthrough.json` and `forms.json` (written by `frontend/e2e/ux-walkthrough.e2e.js` and `ux-forms.e2e.js`).
Local run only, synthetic organisation "Zoiko Local Demo Ltd" (see `backend/scripts/seed_ux_review.py`). No staging, no production, no real data.

## Coverage

| Visit kind | Records |
|---|---|
| tenant-screen | 192 |
| platform-screen | 86 |
| wrong-side | 44 |

Total 322 visits. Roles: 4 tenant (org-admin, billing, finance, tenant-auditor) and 7 platform (tax-reviewer, tax-publisher, tenant-tax-approver, release-signatory, auditor, reliability-operator, platform-admin).
Widths: desktop 1440 and narrow 390. Screenshots are in `screenshots/<screen>/<role>-<width>.png`; identical pages (same text hash) are stored once per screen and width.
**Scope limits (honest):** platform roles other than tax-reviewer and tax-publisher were sampled on every second platform screen; Tax Control Center sections were walked only as tax-reviewer and tax-publisher; wrong-side URLs were sampled. Journey screens that need data not in the seed (payments, refunds, subscriptions) were not walked.

## Per screen

| Screen | Path | Roles visited | Result | Console/HTTP problems | Axe | Narrow overflow | Screenshot |
|---|---|---|---|---|---|---|---|
| gov-overview | `/billing/tax/governance/overview` | 4 | renders | — | — | — | [view](screenshots/gov-overview/org-admin-1440.png) |
| gov-entities | `/billing/tax/governance/entities` | 4 | renders | — | — | — | [view](screenshots/gov-entities/org-admin-1440.png) |
| gov-registrations | `/billing/tax/governance/registrations` | 4 | renders | — | — | — | [view](screenshots/gov-registrations/org-admin-1440.png) |
| gov-activations | `/billing/tax/governance/activations` | 4 | renders | — | — | — | [view](screenshots/gov-activations/org-admin-1440.png) |
| gov-regime | `/billing/tax/governance/regime` | 4 | renders | — | — | — | [view](screenshots/gov-regime/org-admin-1440.png) |
| gov-classification | `/billing/tax/governance/classification` | 4 | renders | — | — | — | [view](screenshots/gov-classification/org-admin-1440.png) |
| gov-customers | `/billing/tax/governance/customers` | 4 | renders | — | — | — | [view](screenshots/gov-customers/org-admin-1440.png) |
| gov-review | `/billing/tax/governance/review` | 4 | renders | — | — | — | [view](screenshots/gov-review/org-admin-1440.png) |
| gov-providers | `/billing/tax/governance/providers` | 4 | renders | — | — | — | [view](screenshots/gov-providers/org-admin-1440.png) |
| gov-transactions | `/billing/tax/governance/transactions` | 4 | renders | — | — | — | [view](screenshots/gov-transactions/org-admin-1440.png) |
| gov-rates | `/billing/tax/governance/rates` | 4 | renders | — | — | — | [view](screenshots/gov-rates/org-admin-1440.png) |
| gov-reports | `/billing/tax/governance/reports` | 4 | renders | — | — | — | [view](screenshots/gov-reports/org-admin-1440.png) |
| gov-liabilities | `/billing/tax/governance/liabilities` | 4 | redirected (billing) to /billing/tax/governance/overview; redirected (tenant-auditor) to /billing/tax/governance/overview | — | — | — | [view](screenshots/gov-liabilities/org-admin-1440.png) |
| gov-rule-history | `/billing/tax/governance/rule-history` | 4 | redirected (billing) to /billing/tax/governance/overview; redirected (tenant-auditor) to /billing/tax/governance/overview | — | — | — | [view](screenshots/gov-rule-history/org-admin-1440.png) |
| gov-india-evidence | `/billing/tax/governance/india-evidence` | 4 | redirected (billing) to /billing/tax/governance/overview; redirected (tenant-auditor) to /billing/tax/governance/overview | — | — | — | [view](screenshots/gov-india-evidence/org-admin-1440.png) |
| gov-failed-calculations | `/billing/tax/governance/failed-calculations` | 4 | redirected (billing) to /billing/tax/governance/overview; redirected (tenant-auditor) to /billing/tax/governance/overview | — | — | — | [view](screenshots/gov-failed-calculations/org-admin-1440.png) |
| gov-shadow | `/billing/tax/governance/shadow` | 4 | renders | — | — | — | [view](screenshots/gov-shadow/org-admin-1440.png) |
| gov-remediation | `/billing/tax/governance/remediation` | 4 | renders | — | — | — | [view](screenshots/gov-remediation/org-admin-1440.png) |
| gov-retro | `/billing/tax/governance/retro` | 4 | renders | — | — | — | [view](screenshots/gov-retro/org-admin-1440.png) |
| gov-mfa | `/billing/tax/governance/mfa` | 4 | renders | — | — | — | [view](screenshots/gov-mfa/org-admin-1440.png) |
| tax-exceptions | `/billing/tax/exceptions` | 4 | renders | — | — | billing, finance, org-admin, tenant-auditor | [view](screenshots/tax-exceptions/org-admin-1440.png) |
| tax-rates-legacy | `/billing/tax` | 4 | renders | — | — | — | [view](screenshots/tax-rates-legacy/org-admin-1440.png) |
| tax-dashboard | `/billing/tax/dashboard` | 4 | renders | 403 GET /billing/tax-rates/summary; 403 GET /billing/tax-rates/summary/trend (+1 console msgs) | color-contrast | — | [view](screenshots/tax-dashboard/org-admin-1440.png) |
| tax-configuration | `/billing/tax/configuration` | 4 | renders | — | — | — | [view](screenshots/tax-configuration/org-admin-1440.png) |
| tax-reports | `/billing/tax/reports` | 4 | renders | 403 GET /billing/tax-rates/summary (+1 console msgs) | — | — | [view](screenshots/tax-reports/org-admin-1440.png) |
| tax-settings | `/billing/tax/settings` | 4 | renders | — | — | — | [view](screenshots/tax-settings/org-admin-1440.png) |
| customers-list | `/billing/customers` | 4 | renders | 403 GET /billing/customers/template-rows (+1 console msgs) | color-contrast | — | [view](screenshots/customers-list/org-admin-1440.png) |
| customer-profile | `/billing/customers/1` | 4 | renders | — | — | — | [view](screenshots/customer-profile/org-admin-1440.png) |
| products-list | `/billing/products` | 4 | renders | — | color-contrast | — | [view](screenshots/products-list/org-admin-1440.png) |
| quotations-list | `/billing/quotations` | 4 | renders | — | — | — | [view](screenshots/quotations-list/org-admin-1440.png) |
| quotation-create | `/billing/quotations/create` | 4 | renders | — | — | — | [view](screenshots/quotation-create/org-admin-1440.png) |
| invoices-list | `/billing/invoices` | 4 | renders | — | — | — | [view](screenshots/invoices-list/org-admin-1440.png) |
| invoice-create | `/billing/invoices/create` | 4 | renders | — | — | — | [view](screenshots/invoice-create/org-admin-1440.png) |
| invoice-issued | `/billing/invoices/1` | 4 | renders | 403 GET /api/v1/tax/einvoices; 403 GET /billing/audit-logs; 404 GET /api/v1/tax/einvoices; 404 GET /api/v1/tax/operations (+2 console msgs) | color-contrast | — | [view](screenshots/invoice-issued/org-admin-1440.png) |
| invoice-draft-governed | `/billing/invoices/4` | 4 | renders | 403 GET /api/v1/tax/einvoices; 403 GET /billing/audit-logs; 404 GET /api/v1/tax/einvoices; 404 GET /api/v1/tax/operations (+2 console msgs) | color-contrast | — | [view](screenshots/invoice-draft-governed/org-admin-1440.png) |
| invoice-held | `/billing/invoices/5` | 4 | renders | 403 GET /api/v1/tax/einvoices; 403 GET /billing/audit-logs; 404 GET /api/v1/tax/einvoices; 404 GET /api/v1/tax/operations (+2 console msgs) | color-contrast | — | [view](screenshots/invoice-held/org-admin-1440.png) |
| invoice-settings | `/billing/invoices/settings` | 4 | renders | — (+1 console msgs) | — | — | [view](screenshots/invoice-settings/org-admin-1440.png) |
| credit-notes | `/billing/credit-notes` | 4 | renders | — | — | — | [view](screenshots/credit-notes/org-admin-1440.png) |
| credit-note-detail | `/billing/credit-notes/1` | 4 | renders | — | color-contrast | — | [view](screenshots/credit-note-detail/org-admin-1440.png) |
| debit-notes | `/billing/debit-notes` | 4 | renders | 403 GET /api/v1/tax/debit-notes (+1 console msgs) | — | — | [view](screenshots/debit-notes/org-admin-1440.png) |
| payments-list | `/billing/payments` | 4 | renders | — | — | — | [view](screenshots/payments-list/org-admin-1440.png) |
| payments-settings | `/billing/payments/settings` | 4 | renders | — | — | — | [view](screenshots/payments-settings/org-admin-1440.png) |
| org-stripe | `/organization-admin/stripe-onboarding` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | — | — | [view](screenshots/org-stripe/org-admin-1440.png) |
| org-accounting-export | `/organization-admin/accounting-export` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | color-contrast | — | [view](screenshots/org-accounting-export/org-admin-1440.png) |
| org-payout-recon | `/organization-admin/payout-reconciliation` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | — | — | [view](screenshots/org-payout-recon/org-admin-1440.png) |
| org-support-access | `/organization-admin/privileged-access-log` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | color-contrast | — | [view](screenshots/org-support-access/org-admin-1440.png) |
| org-users | `/organization-admin/users` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | color-contrast, select-name | — | [view](screenshots/org-users/org-admin-1440.png) |
| org-dashboard | `/organization-admin/dashboard` | 4 | redirected (billing) to /billing/workspace/dashboard; redirected (finance) to /billing; redirected (tenant-auditor) to /billing | 403 GET /billing/settings/health (+1 console msgs) | color-contrast | — | [view](screenshots/org-dashboard/org-admin-1440.png) |
| tcc-overview | `/super-admin/tax/overview` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-overview/tax-reviewer-1440.png) |
| tcc-inbox | `/super-admin/tax/inbox` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-inbox/tax-reviewer-1440.png) |
| tcc-sources | `/super-admin/tax/sources` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | tax-publisher, tax-reviewer | [view](screenshots/tcc-sources/tax-reviewer-1440.png) |
| tcc-source-monitoring | `/super-admin/tax/source-monitoring` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-source-monitoring/tax-reviewer-1440.png) |
| tcc-rates | `/super-admin/tax/rates` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | tax-publisher, tax-reviewer | [view](screenshots/tcc-rates/tax-reviewer-1440.png) |
| tcc-availability | `/super-admin/tax/availability` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-availability/tax-reviewer-1440.png) |
| tcc-rule-packs | `/super-admin/tax/rule-packs` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-rule-packs/tax-reviewer-1440.png) |
| tcc-explorer | `/super-admin/tax/explorer` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-explorer/tax-reviewer-1440.png) |
| tcc-tax-codes | `/super-admin/tax/tax-codes` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-tax-codes/tax-reviewer-1440.png) |
| tcc-providers | `/super-admin/tax/providers` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-providers/tax-reviewer-1440.png) |
| tcc-fx-policy | `/super-admin/tax/fx-policy` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-fx-policy/tax-reviewer-1440.png) |
| tcc-verification | `/super-admin/tax/verification` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-verification/tax-reviewer-1440.png) |
| tcc-licences | `/super-admin/tax/licences` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-licences/tax-reviewer-1440.png) |
| tcc-findings | `/super-admin/tax/findings` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-findings/tax-reviewer-1440.png) |
| tcc-shadow | `/super-admin/tax/shadow` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-shadow/tax-reviewer-1440.png) |
| tcc-retro | `/super-admin/tax/retro` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/tcc-retro/tax-reviewer-1440.png) |
| sa-tenant-approvals | `/super-admin/tax-approvals` | 7 | no-access page (auditor); no-access page (platform-admin); no-access page (release-signatory); no-access page (reliability-operator); no-access page (tax-publisher); no-access page (tax-reviewer) | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-tenant-approvals/tax-reviewer-1440.png) |
| sa-compliance | `/super-admin/tax-compliance` | 2 | no-access page (tax-reviewer) | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-compliance/tax-reviewer-1440.png) |
| sa-certification | `/super-admin/tax-certification` | 7 | no-access page (platform-admin); no-access page (reliability-operator); no-access page (tax-reviewer); no-access page (tenant-tax-approver) | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-certification/tax-reviewer-1440.png) |
| sa-market-capabilities | `/super-admin/market-capabilities` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | color-contrast | — | [view](screenshots/sa-market-capabilities/tax-reviewer-1440.png) |
| sa-would-have-blocked | `/super-admin/would-have-blocked` | 7 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | color-contrast | — | [view](screenshots/sa-would-have-blocked/tax-reviewer-1440.png) |
| sa-release-evidence | `/super-admin/release-evidence` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-release-evidence/tax-reviewer-1440.png) |
| sa-pilot-readiness | `/super-admin/pilot-readiness` | 7 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | color-contrast | — | [view](screenshots/sa-pilot-readiness/tax-reviewer-1440.png) |
| sa-certification-modes | `/super-admin/certification-modes` | 2 | no-access page (tax-publisher); no-access page (tax-reviewer) | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-certification-modes/tax-reviewer-1440.png) |
| sa-platform-roles | `/super-admin/platform-roles` | 7 | no-access page (auditor); no-access page (release-signatory); no-access page (reliability-operator); no-access page (tax-publisher); no-access page (tax-reviewer); no-access page (tenant-tax-approver) | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-platform-roles/tax-reviewer-1440.png) |
| sa-webhook-inbox | `/super-admin/webhook-inbox` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | color-contrast | tax-publisher, tax-reviewer | [view](screenshots/sa-webhook-inbox/tax-reviewer-1440.png) |
| sa-ops-health | `/super-admin/ops-health` | 7 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | color-contrast | — | [view](screenshots/sa-ops-health/tax-reviewer-1440.png) |
| sa-reliability | `/super-admin/reliability` | 2 | renders | 403 GET /api/super-admin/attention/counts; 403 GET /api/super-admin/configuration; 403 GET /api/super-admin/notifications/unread-count; 403 GET /api/super-admin/privileged-access/active; 403 GET /api/ (+1 console msgs) | — | — | [view](screenshots/sa-reliability/tax-reviewer-1440.png) |

## Wrong-side direct URLs

| Role | Screen | Landed on | Explanation shown |
|---|---|---|---|
| org-admin | tcc-overview | `/organization-admin/dashboard` | none (silent redirect) |
| org-admin | tcc-tax-codes | `/organization-admin/dashboard` | none (silent redirect) |
| org-admin | sa-tenant-approvals | `/organization-admin/dashboard` | none (silent redirect) |
| org-admin | sa-platform-roles | `/organization-admin/dashboard` | none (silent redirect) |
| billing | tcc-overview | `/billing/workspace/dashboard` | none (silent redirect) |
| billing | tcc-tax-codes | `/billing/workspace/dashboard` | none (silent redirect) |
| billing | sa-tenant-approvals | `/billing/workspace/dashboard` | none (silent redirect) |
| billing | sa-platform-roles | `/billing/workspace/dashboard` | none (silent redirect) |
| finance | tcc-overview | `/billing` | none (silent redirect) |
| finance | tcc-tax-codes | `/billing` | none (silent redirect) |
| finance | sa-tenant-approvals | `/billing` | none (silent redirect) |
| finance | sa-platform-roles | `/billing` | none (silent redirect) |
| tenant-auditor | tcc-overview | `/billing` | none (silent redirect) |
| tenant-auditor | tcc-tax-codes | `/billing` | none (silent redirect) |
| tenant-auditor | sa-tenant-approvals | `/billing` | none (silent redirect) |
| tenant-auditor | sa-platform-roles | `/billing` | none (silent redirect) |
| tax-reviewer | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| tax-reviewer | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| tax-reviewer | products-list | `/super-admin/dashboard` | none (silent redirect) |
| tax-reviewer | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| tax-publisher | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| tax-publisher | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| tax-publisher | products-list | `/super-admin/dashboard` | none (silent redirect) |
| tax-publisher | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| tenant-tax-approver | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| tenant-tax-approver | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| tenant-tax-approver | products-list | `/super-admin/dashboard` | none (silent redirect) |
| tenant-tax-approver | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| release-signatory | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| release-signatory | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| release-signatory | products-list | `/super-admin/dashboard` | none (silent redirect) |
| release-signatory | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| auditor | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| auditor | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| auditor | products-list | `/super-admin/dashboard` | none (silent redirect) |
| auditor | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| reliability-operator | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| reliability-operator | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| reliability-operator | products-list | `/super-admin/dashboard` | none (silent redirect) |
| reliability-operator | org-stripe | `/super-admin/dashboard` | none (silent redirect) |
| platform-admin | gov-overview | `/super-admin/dashboard` | none (silent redirect) |
| platform-admin | gov-india-evidence | `/super-admin/dashboard` | none (silent redirect) |
| platform-admin | products-list | `/super-admin/dashboard` | none (silent redirect) |
| platform-admin | org-stripe | `/super-admin/dashboard` | none (silent redirect) |

## Forms

| Screen | Role | Opener | Dialog | Fields | Unlabelled fields | Empty submit | Over-long text | Esc closes |
|---|---|---|---|---|---|---|---|---|
| gov-entities | org-admin | Add entity | Add a seller entity | 9 | 0 | browser validation | Legal name: String should have at most 255 characters, Address line1: String should have a | yes |
| gov-registrations | billing | (no Add/Record/Propose button found) | | | | | | |
| gov-activations | billing | Propose activation | Propose an activation | 8 | 0 | browser validation | — | yes |
| gov-regime | org-admin | Propose switch to governed | none opened | | | | | |
| gov-classification | billing | Propose classification | Propose a product classification | 4 | 0 | browser validation | — | yes |
| gov-india-evidence | billing | (no Add/Record/Propose button found) | | | | | | |
| gov-providers | billing | Propose connection | Propose a provider connection | 4 | 0 | browser validation | — | yes |
| org-accounting-export | org-admin | (no Add/Record/Propose button found) | | | | | | |
| org-stripe | org-admin | (no Add/Record/Propose button found) | | | | | | |
| customers-list | billing | New (30 days)5Sign-ups, last 6 | none opened | | | | | |
| customers-list | billing | New Customer | New Customer | 17 | 1 | no message | Email is required | NO |
| products-list | billing | Add Product | New Product | 12 | 8 | no message | Name: String should have at most 255 characters, Code: String should have at most 50 chara | yes |
| invoice-create | billing | (no Add/Record/Propose button found) | | | | | | |
| quotation-create | billing | (no Add/Record/Propose button found) | | | | | | |
