# WCAG 2.2 AA audit of the tax screens (P2-7)

Status: internal audit, partly automated and partly by reading the code. It is NOT a certification and NOT a
conformance claim. Nothing here replaces testing with real assistive technology or an independent accessibility audit.

## Scope

Screens added or changed by the global tax work:

| Screen | Where | Automated scan |
|---|---|---|
| Tax & Compliance navigation group | `components/BillingShell.jsx` | role visibility tests only (no axe scan of the shell) |
| Tenant Approvals | `tax-control-center/TenantApprovalsScreen.jsx` | yes |
| Compliance Dashboard | `ComplianceDashboardScreen.jsx` | yes |
| Certification & Release (signatory and read-only views) | `CertificationScreen.jsx` | yes (2 views) |
| Webhook Inbox | `super-admin/WebhookInboxPage.jsx` | yes |
| Statutory FX policy | `FxPolicyScreen.jsx` | yes |
| Source licences | `SourceLicencesScreen.jsx` | yes |
| Verification services | `VerificationServicesScreen.jsx` | yes |
| Provider operations (adapters and comparator panel, P2-6) | `ProviderOperationsScreen.jsx` | yes, in the existing `ProviderOperations.test.jsx` axe test |
| Org Admin accounting export | `organization-admin/AccountingExportPage.jsx` | yes |

## Method

1. Existing tooling reused: `jest-axe` and `axe-core` are already devDependencies and `frontend/src/test/a11y.js` is the
   shared helper (see `docs/ACCESSIBILITY_TEST_STRATEGY.md`). No new dependency was added.
2. New test file `frontend/src/modules/tax-control-center/TaxScreens.a11y.test.jsx` renders each screen with canned data
   and runs axe with the tags `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa`. It includes a self-check that the scan
   really reports a missing button name and a missing label, so a silent pass is not mistaken for a clean screen.
3. Manual reading of the screen code and the shared components (`tax-control-center/shared.jsx`,
   `components/billing-ui.jsx`) for what axe cannot see in jsdom.

Limits of the automated scan: jsdom has no layout engine, so axe cannot measure colour contrast (the rule is switched
off in this file to avoid noise, with a comment), target size, reflow, text spacing or focus visibility, and it cannot
judge reading order, meaning of labels or screen-reader output.

## Findings fixed

| # | Screen | Problem | WCAG | Fix |
|---|---|---|---|---|
| 1 | Webhook Inbox | The five status filter buttons showed "selected" only through a border colour; no programmatic state. | 1.4.1 Use of colour, 4.1.2 Name, role, value | `aria-pressed` on each filter, a labelled group, a thicker border plus a focus ring, minimum height 44 px. |
| 2 | Webhook Inbox | The event table had no caption and header cells without `scope`; the last header cell was empty. | 1.3.1 Info and relationships | `<caption>` (screen-reader only), `scope="col"` on every header, "Actions" as hidden text in the last header. |
| 3 | Webhook Inbox | Every Replay button was named just "Replay", so a list of buttons was ambiguous. | 2.4.6 Headings and labels, 2.5.3 Label in name (name still contains the visible word) | `aria-label="Replay event <id>"`. |
| 4 | Accounting export | The history table had no caption and no `scope` on headers. | 1.3.1 | `<caption>` and `scope="col"`. |
| 5 | Accounting export | Starting an export gave no feedback; the list just changed. | 4.1.3 Status messages | A polite `role="status"` line: "Export finished. The history below is up to date." |
| 6 | Accounting export | Error text used red-600 on white (about 4.8:1, passes but close). | 1.4.3 | Changed to red-700 for margin. |

Each fix has a test in `TaxScreens.a11y.test.jsx` (state, caption, named button, status message). The screens listed as
"yes" in the scan table above had no axe violations for the rules jsdom can evaluate.

## Checked by reading the code (no defect found, not a guarantee)

- Status badges show an icon and text, not colour alone (`TaxStatusBadge`; asserted in `ProviderOperations.test.jsx`).
- Disabled actions state the reason as text next to the control (Tenant Approvals "You proposed this change.", role
  reasons in Provider operations), so the reason does not depend on a tooltip or hover.
- Tables in the Tax Control Center use `<caption>` and `scope="col"` (shared `DataTable`, Certification gate table).
- Modals (reason prompt, MFA step-up) use the shared `FormModal`: dialog role, focus moved in, Tab cycles inside, Escape
  closes, focus returns to the opener. The MFA field has `autoComplete="one-time-code"` and does not block paste, which
  is what 3.3.8 Accessible authentication (minimum) needs for a code entered from an authenticator.
- Tab links in the Tax Control Center have `focus-visible` rings and a minimum height of 44 px on small screens and
  about 36 px on large ones (above the 24 px minimum of 2.5.8 Target size).
- Muted text uses slate-500 on white (about 4.8:1) and slate-400 on slate-900 in dark mode (about 7:1), both above 4.5:1.
  This is arithmetic on the token values, not a measurement of the rendered pages.
- No screen needs dragging (2.5.7) and no screen asks the user to re-enter information already given in the same
  process (3.3.7); the export form keeps its values after a run.

## Still open (not done, do not read the above as covering these)

1. Colour contrast measured in a real browser, light and dark mode, including the focus ring and the selected-filter
   border against their backgrounds (1.4.3, 1.4.11). Needs Playwright with axe (`scripts/a11y-audit.mjs` exists but is
   not part of the test suite) against a running app.
2. Keyboard walk-through of each screen in a browser: tab order, no keyboard trap, focus not hidden behind the sticky
   header or the side navigation (2.4.11 Focus not obscured (minimum)), visible focus on every control (2.4.7).
3. Screen reader pass (NVDA/JAWS on Windows, VoiceOver on macOS and iOS) for the dashboards, the certification gate
   table (sign actions per gate) and the live status messages.
4. Reflow at 320 px / 400 % zoom, text spacing and orientation (1.4.10, 1.4.12, 1.3.4), including the wide tables
   (Webhook Inbox scrolls horizontally inside its own container; the scroll region itself is not keyboard-focusable yet,
   which is a likely 2.1.1 finding for a keyboard-only user on a narrow window).
5. Target size measured on rendered controls: the export date inputs, the Source licences links and the small Replay
   buttons were not measured against 24 by 24 CSS pixels (2.5.8).
6. The Tax & Compliance navigation group and the Super Admin shell were checked only for which roles see which entries,
   not scanned for landmark and heading structure with the real shell around them.
7. Reading level and plain-language review of the explanatory text on the tax screens (3.1.5 is AAA, listed only
   because the audience is non-specialist), and error-message wording for the step-up and licence flows.
8. Provider operations adapter panel (P2-6) is covered by the existing axe test only; it has no manual review yet.

No conformance level is claimed for any screen. An accessibility conformance statement, if wanted, must come from an
independent audit after items 1 to 5 are done.

## R2-13: the eight open items, and the Round 2 screens

Still an internal audit, NOT a conformance claim. Tests: `frontend/src/modules/tax-control-center/Round2Screens.a11y.test.jsx`
(axe via the shared helper, plus targeted DOM checks), `frontend/src/components/BillingShell.a11y.test.jsx`, and one added test in
`ProviderOperations.test.jsx`. jsdom cannot measure contrast, target size, reflow or focus visibility, so items 1, 2, 3, 4, 5 and 7
are only PARTLY closed: the automated part is done and named below; the browser, assistive technology or human part stays open.

| Item | Automated check added (test name) | What it fixed | Still open |
|---|---|---|---|
| 1 Contrast | "open item 1 (colour contrast)": token arithmetic for 10 pairs and a source guard against light text tokens | no defect found | measured contrast in a real browser, light and dark, focus ring and selected border (1.4.3, 1.4.11) |
| 2 Keyboard | "open item 2 (keyboard)": Certification Sign by Enter, Escape, focus returns; Platform Roles editor takes focus; radio group | Platform Roles editor did not receive focus when opened (2.4.3) | real browser tab-order walk, focus not obscured by sticky header (2.4.11) |
| 3 Screen reader | "open item 3 (screen reader)": live regions for Platform Roles save, Stripe status, invoice 202 notice, debit preview | Stripe state section now `aria-live=polite`; 202 notice is a polite status, not an alert; debit preview is a status | NVDA/JAWS/VoiceOver pass |
| 4 Reflow | "open item 4 (reflow)": four scrolling tables are focusable named regions | scroll regions of Webhook Inbox, shared TaxTable, Certification gate table, Platform Roles table now `tabindex=0`, `role=region`, labelled (2.1.1) | 320 px / 400 % zoom check in a browser, text spacing |
| 5 Target size | "open item 5 (target size)": class check of Replay buttons, exception sign buttons, radio rows | exception sign buttons were about 20 px tall; Replay now min 24 px | measured rendered sizes (export date inputs, Source licences links) |
| 6 Shell landmarks | `BillingShell.a11y.test.jsx` (axe with the region and landmark rules ON, three platform roles) | both sidebars had no `<nav>`; now `nav` with a label | other shells (non Super Admin pages) not scanned with real data |
| 7 Error messages | "open item 7 (error messages)": MFA prompt, GSTIN input, debit dialog errors tied to fields | step-up code field, GSTIN checksum message and debit dialog errors now `aria-invalid` + `aria-describedby` | plain-language review of wording (human) stays open |
| 8 Provider operations | "names the adapter and anomaly panels as groups..." in `ProviderOperations.test.jsx` | anomaly panel was an unnamed div with `aria-labelledby`; now `role=group` | manual review with assistive technology |

### Round 2 screens scanned (axe, one test each, no axe violations found for the rules jsdom can evaluate)
Platform Roles (list and dialog), Stripe onboarding, Payout reconciliation, Tenant Approvals with a legal basis, Certification & Release
with enforcement and grandfather panels, Compliance Dashboard with grandfathered counts, debit notes list, debit note detail, governed tax
panel (GST split, IRP facts) with the create debit note dialog, GSTIN input (empty, valid, invalid), seller entity picker, invoice detail
with the 202 notice. Defects came from DOM checks, not axe (listed above). Mutation checks done (revert, test fails, restore): TaxTable scroll
region, GSTIN `aria-describedby`, Super Admin `<nav>`, Platform Roles focus, invoice 202 polite status.

## R3-20: real-browser axe scan (closes the browser part of R2-13)

Run: `frontend/e2e/a11y.e2e.js` (README in `frontend/e2e/`), axe-core 4.13 in Chromium, tags wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa,
colour contrast ON (jsdom could not measure it). Screens, each logged in as the role that owns it: Platform Roles, Certification modes with the
Unmatched certification scopes panel, Tenant Approvals (and its MFA step-up prompt), Compliance Dashboard, Certification & Release, Webhook
Inbox, Stripe (merged), Payout Reconciliation, Accounting Export, Tax Governance (overview, legal entities, registrations, activations, regime,
MFA, add-entity dialog), debit notes list and detail, Tax Exceptions. Seeded local data (R3-9), default view of each.

First run: three screens had a serious violation, all `color-contrast` (Webhook Inbox x5, Payout Reconciliation x1, Accounting Export x1):
`text-slate-500` (#62748e) on the page background (#f8f7f4) is 4.44 to 4.48:1, under the 4.5:1 minimum for 12 px text. Fixed: the shared
empty-state message (`billing-shared.jsx` EmptyState and both DataTable empty messages in `billing-ui.jsx`) and the Webhook Inbox status labels
and table header now use `text-slate-600`. Test: `src/components/emptyMessageContrast.test.jsx` (3; mutation: reverting the EmptyState and Webhook
Inbox classes fails 2, restored). Second run: zero violations of any impact (critical, serious, moderate, minor) on all 19 scans.

Still open (not covered by this run): states that need other data (error and loading states, the populated Unmatched scopes form, non-empty Webhook
Inbox detail rows), 320 px / 400 % reflow, dark mode, screen reader behaviour, a keyboard-only walkthrough, text spacing.

No conformance level is claimed.
