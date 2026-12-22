# Post-release test of PR #202 (main 944abdf)

Date: 22 Dec 2026. LOCAL only: a throw-away SQLite database with the synthetic seed, backend on :8011, Vite on :5183. No production,
no secrets, no real email (SMTP is not configured; the local launcher writes each invitation link to a file so the "email" can be opened).
Branch: `tax/p0-gaps` (equal to `origin/main` at the start: 0 ahead, 0 behind). Browser: Chromium via Playwright, one worker.

How to run it again (from the repo root, three terminals; see `frontend/e2e/README.md`):

```
bash frontend/e2e/reset-backend.sh C:/Temp/pr202.sqlite3          # fresh DB + seed + fixtures + backend on :8011
cd frontend && npx vite --config e2e/vite.e2e.config.js           # :5183
cd frontend && npx playwright test -c e2e/playwright.config.js post_release_202
```

Restart the backend before each run of group SI: it enrols Admin B in MFA and creates an invite, which a second run on the same database cannot repeat.

## Seed used

The documented local seed, plus `frontend/e2e/post_release_fixture.py` (synthetic, idempotent, refuses a non-local database):

| Need | Account |
|---|---|
| Platform admins A, B, C | `platform-admin`, `platform-admin-b`, `platform-admin-c` (all Platform Administrator) |
| Existing super admin without MFA | `legacy-admin` (Super Admin, `is_verified` false, no invite row) |
| Sole Org Admin, no Finance Approver | `solo@fb1.example.com` |
| Two Org Admins, no Finance Approver | `admin-a@fb2.example.com`, `admin-b@fb2.example.com` |
| Org with a Finance Approver (and a governed GB entity, two sellers GB + IN) | `org-admin@zoikolocal.com` |
| India org (dd/mm/yyyy), legacy tax regime | `admin@pr202-in.example.com` |
| US org (mm/dd/yyyy), entity named "NA" | `admin@pr202-us.example.com` |

## Results: 29 of 29 e2e checks pass (final clean run)

Screenshots are in `docs/ux/screenshots/release-202/`, one `-1440.png` and one `-390.png` per step. The table names the first screenshot of each check
(the other steps follow the same naming, `<id>-<n>-<name>-1440.png`).

| # | Check | Result | Screenshot | Notes |
|---|---|---|---|---|
| SI1 | A requests an invite (allowed domain); A cannot approve own; B approves with MFA; link created; invitee sets password; held on MFA setup on every super-admin page; enrols MFA; can use Super Admin pages | PASS | `SI1-1-request-form` … `SI1-8-super-admin-page-after-mfa` | Own approval refused (403 "cannot approve your own invitation") and no Approve button for the maker. Three super-admin URLs all redirect to `/auth/mfa-required`; the server also answers 403 to a staff API call until MFA is enrolled. Invitation link recorded by the local launcher. |
| SI2 | Disallowed email domain refused; `tax_reviewer` + `tax_publisher` refused with the plain message | PASS | `SI2-1-domain-refused`, `SI2-2-role-conflict` | Request button disabled for the conflict; API answers 4xx. |
| SI3 | Existing super admin without MFA not blocked; "Set up MFA now" banner; MFA setup opens | PASS | `SI3-1-banner-not-blocked` | `mfa_enrolment_required` is not true for this account. |
| SI4 | Deactivate with a reason; last-holder guard refuses; deactivated user cannot sign in | PASS | `SI4-1-last-holder-refused` | Guard message: "This is the last active tenant tax approver and 3 tenant tax proposal(s) … are waiting for a decision". Deactivated invitee: login refused. |
| AM1 | Sole Org Admin: User Management and Approvals show the same single sole-admin message; one banner on Approvals | PASS | `AM1-1-user-management-sole-admin` | Text compared; exactly one banner and one copy of the message. |
| AM2 | Two Org Admins, no FA: "another Org Admin approves" message; creator cannot approve, the other can | PASS | `AM2-1-user-management-two-admins` | Maker's Approve button disabled and the API answers 403. |
| AM3 | Org with a Finance Approver: no banner | PASS | `AM3-1-user-management-with-fa` | Neither banner is present. |
| TG1 | Header text matches the routing; "NA" entity shows "Details missing" and the "Complete details" link works | PASS | `TG1-1-complete-this-entity` | Link goes to the Legal entities screen. |
| TG2 | Advanced tabs collapsed; provider / governed-only tabs hidden for a legacy org and shown for a governed one | PASS | `TG2-1-legacy-org-tabs` | **Needed a fix: bug 1 below.** |
| TG3 | "Finance Approver queue" route redirects to `/billing/approvals`; all 20 other governance routes load; exactly one sidebar item highlighted on each | PASS | `TG3-1-approvals-redirect` | The app marks the current item with `data-nav-current`; exactly one on every route. See observation 1. |
| AE1 | Seller dropdown defaults to primary; each seller's package holds only its own documents; another org's seller id gives 404 | PASS | `AE1-1-seller-defaults-to-primary` | Manifest-level count of invoices: PRIMARY 2, IN 1, all sellers 3 (2 + 1 = 3). Foreign seller id: 404. |
| AE2 | Environment shows a name; Destination "File download"; CSV+JSON package primary and downloads a ZIP whose manifest hashes match; legacy JSON under "Legacy format" | PASS | `AE2-1-export-details-and-package` | Environment shows "Development". ZIP verified by `frontend/e2e/verify_export_zip.py` (every file hashed against the manifest). **Needed a fix: bug 2 below.** |
| AE3 | Dates as dd/mm/yyyy for an IN org and mm/dd/yyyy for a US org | PASS | `AE3-1-in-org-dates` | The other order is refused with "Use dd/mm/yyyy." / "Use mm/dd/yyyy.". |
| AE4 | Downloads history shows who / when / format / file / seller / period; ZoikoSuite actions disabled with a tooltip | PASS | `AE4-1-downloads-history-and-zoikosuite` | "Downloaded by" shows the person's name. |
| QU1 | Quantity 2.5 accepted; 2.555 refused with a clear message (UI and API 422) | PASS | `QU1-1-2-555-refused` | API: 200 for 2.5, 422 for 2.555. Invoice screen: "Quantity can have at most 2 decimal places". |
| QU2 | Sidebar shows "Per-unit products"; price preview says "Preview only. Nothing is recorded or billed." | PASS | `QU2-1-per-unit-products` | The seed has no per-unit product, so the spec creates one synthetic product ("PR202 Consulting hours") through the API. |
| AX | axe (WCAG 2.0/2.1/2.2 A and AA, real browser, colour contrast measured) on 13 pages: Zoiko staff, MFA setup, User Management (sole admin), Approvals (sole admin, two admins, with FA), Tax governance overview (NA entity, legacy, governed), Accounting export (IN, US, governed org), Per-unit products | PASS | (no screenshot) | No serious or critical violation after bug 3 below. No minor or moderate violation was reported on any of the 13 pages. |

## Backend and frontend test files for these areas (run once)

Backend (SQLite, from `backend/`): `tests/privacy/test_staff_invites.py`, `test_fa_*.py` (assign_role, existing_tenants_unchanged, fallback, inbox, permissions,
rules_matrix, self_approval; includes the approver-status contract), `test_accounting_export_ux.py`, `test_accounting_export_v2.py`, `test_accounting_export_r3.py`,
`tests/privacy/test_accounting_export_api.py`, `test_graduated_decimal_quantity.py`. Result: 344 passed, 1 skipped, 0 failed (3 min).

Frontend (vitest): sidebar guard and route tests (`BillingShell.activeItem`, `sidebar-*`, `BillingShell.paymentsNav`, `ProtectedRoute`, `App.stripeRedirect`),
`MfaRequiredPage`, `PlatformStaffPage`, `modules/organization-admin`, `service/api`, `utils/orgDate`, all of `modules/tax-governance`, `modules/billing/products`.
Result: 263 passed in the first group (28 files), 138 passed in `tax-governance` (10 files), 100 passed in `billing/products` (19 files), 0 failed.

## Bugs found, fixed on `tax/p0-gaps` (each with a test)

| # | Bug | Effect | Fix | Test |
|---|---|---|---|---|
| 1 | The API sends a seller entity's regime as the enum value (`governed`, `legacy_manual`); the Tax governance screens compared it to `GOVERNED` / `LEGACY_MANUAL`. | For a governed org the governed-only tabs (Provider connections, Failed calculations, Provider transactions) never appeared in the sidebar, which defeats the "governed-only tabs shown for a governed org" rule of #202. The same comparison also drove "Propose switch to legacy / governed", the migration panel and two report cards. Unit tests passed because they mocked the upper-case name. | New `regime.js` (`regimeIs`, case-insensitive) used by `TaxGovernancePage`, `EntityScreens`, `MigrationPanel`, `ReportsScreen`. UI only; no tax result changes. | `TaxGovernance.ux.test.jsx` (lower-case value shows the governed tabs); e2e TG2. |
| 2 | "Download CSV + JSON package" failed in a real browser with "Failed to execute 'createObjectURL' on 'URL': Overload resolution failed". | The package (the primary export in #202) could not be downloaded. `service/api.js` ignored `responseType: "blob"` and read the ZIP as text. The earlier unit test mocked a Blob, so it could not see this. | `executeRequest` now honours `responseType: "blob"` and returns `res.blob()`. | `api.test.js` ("responseType blob returns the bytes as a Blob"); e2e AE2 downloads the ZIP and checks every manifest hash. |
| 3 | Per-unit products: the "Billing frequency" label used slate-500 on the page background (contrast 4.4:1, needs 4.5:1). | axe "serious" colour-contrast violation. | `text-slate-600` in `usage-billing.jsx`. The identical class in `pricing-plans.jsx` (same pattern, page not in this test) is left unchanged. | e2e AX Per-unit products. |

Fix commit: the commit that adds this file (`git log -- docs/tax-implementation/POST_RELEASE_202_TEST.md`).

## Observations (not fixed, no decision needed from this test)

1. The sidebar's current item is marked with `data-nav-current` and a highlight, but `aria-current="page"` is set only when the route equals the link target exactly. On the sub-pages of Tax Governance a screen reader is not told which sidebar item is current. A change to the shared sidebar would affect every page, so it is left for a separate decision.
2. The invitation email cannot be sent locally (no SMTP). The check covers the link and token; actual delivery is not verified here.
3. `pricing-plans.jsx` has the same low-contrast "Pricing model" label as bug 3 (not tested, not changed).
4. A Vite dev-server "Failed to fetch dynamically imported module" appeared once right after a source edit during a full run (a hot-reload artefact, not a product fault); the re-run was clean.

## Not covered

Nothing here is verified against production data or a real mail server. The existing production super admins who have no MFA can be listed with `SELECT id, role FROM users WHERE role = 'SUPER_ADMIN' AND is_verified = false` (not run from here).

## Follow-up (22 Dec 2026)

- Observation 1 fixed: the three sidebar link components in `BillingShell.jsx` now set `aria-current="page"` from the same flag as the highlight (`data-nav-current`), so it is on the highlighted item on every route. `BillingShell.activeItem.test.jsx` now asserts, for every route and role it already walks, that the `aria-current` items equal the highlighted ones.
- Observation 3 fixed: `pricing-plans.jsx` label is `text-slate-600`; axe on `/billing/products/pricing-plans` (added to the spec as the 14th page) shows no violation.
