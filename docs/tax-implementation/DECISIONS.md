# Decisions (21 December 2026)

Recorded by engineering from the product owner's instruction of 21 December 2026. These are role assignments and policy decisions, not approvals of any release. No person is named beyond what the instruction named; "team member A" and "team member B" stay as written until the product owner gives the names.

## D-2026-12-21-1: who holds the tax platform roles

| Role | Held by | Notes |
| --- | --- | --- |
| `tax_reviewer` (the Tax Lead's maker role) | The product owner (Nikhil), with a review by the team | Drafts and submits tax registry changes and reviews the packs, sources and fixtures. |
| `tax_publisher` | Team member A | Approves and publishes registry changes; signs the publisher side of a grandfather exception. |
| `release_signatory` | Team member B | Signs the release gates assigned by a platform administrator (G1 to G8 per scope). |

What this changes in the register: the rows that waited for "Tax Lead (unassigned)" (DR-02, DR-05, DR-06, DR-08) and the gate-signing row D03-GATES now have a decided owner. They stay BLOCKED: the decision names who, it does not do the work. The Tax Lead's review of UK sources, the UK pack and fixtures, the AU source fetch, and the gate signatures are all still to be done, by those people, in the app.

Setting these roles up (a platform administrator does it on Platform Roles, with MFA, never to themselves) is a production action and is not done by engineering.

## D-2026-12-21-2: the roles above can be held together with other roles, with refused pairs

One Zoiko user may hold several platform roles (see D-2026-12-21-3). The product owner holds `tax_reviewer`; team member A holds `tax_publisher`. Because the two are different people, per-item maker and checker stay different people without any special case.

## D-2026-12-21-3: several platform roles per user, with a conflict matrix enforced by the server

- A user may hold several platform roles. Capabilities add up: any held role that grants a capability is enough.
- Refused pairs (server, error `ROLE_CONFLICT`, 409): **`tax_reviewer` + `tax_publisher`** (one person could propose and publish the same rate).
- A move to enforce (rollout controls) still needs a second, different platform administrator. It is compared by user, so holding more roles never lets one person be both.
- Per-item maker is not the checker stays: nobody approves or publishes their own item, whatever roles they hold.
- Kept as before: no self-assignment of `tenant_tax_approver`, `tax_publisher`, `release_signatory`; a fresh MFA step-up to grant or remove them; the last-holder guard; the G1 to G8 gate list (cleared when the signatory role is removed); one audit entry per change with the old and new role lists.
- Storage: new link table `user_platform_roles` (migration `a9d3f5b7c1e4`, additive, downgrade drops only the table) and a data-only backfill (migration `b4e6a8c0d2f5`, 22 Dec, task T1) that copies each user's single role into the table (`assigned_by` empty marks a backfilled row; its downgrade removes only those). The existing `users.platform_role` column stays untouched as the primary role and as the fallback for reads. What a user holds is the union of both, so no existing user gains or loses anything.
- API: `PUT /api/super-admin/users/{id}/platform-roles` with the complete list; the single-role `PUT .../platform-role` still works and replaces every role with that one. User responses carry `platform_roles` (all) and `platform_role` (primary).

## D-2026-12-21-4: Finance Approver fallback is APPROVED

When a tenant has no Finance Approver: another Org Admin who is not the maker decides money items, held actions and held registrations. A sole Org Admin may approve their own item after an explicit confirmation, and the audit row says `SINGLE_USER_SELF_APPROVED`. Built and tested already (register row ROLE-FA-FALLBACK, `test_fa_fallback.py`); this records the decision as APPROVED by the product owner. The Approvals page shows the matching text for each situation.

# Decisions (22 December 2026)

## D-2026-12-22-1: overage billing is not built; use graduated pricing

Overage billing (usage records, allowances, retainer balances) is a future feature, only on customer demand. Use graduated pricing for "N included, then X per unit": first tier at 0 (or a flat fee), the next tier at the extra rate. The Overage Rate and Included Hours inputs stay removed; nothing was ever stored for them. Delivered with this decision: graduated and volume pricing price decimal quantities exactly (max 4 decimals, 422 beyond), each line total rounded half up to the currency's minor units. Register row APP-OVERAGE-RATE-DROPPED is closed. Evidence: OVERAGE_RATE_TRACE.md, `tests/test_graduated_decimal_quantity.py`.

## D-2026-12-22-2: operations alerts come from a measured baseline, accepted by a person

Source: TEAM_TASKS T4 (product owner instruction). The operations health thresholds were provisional. The recorder (hourly job, behind the Rollout controls flag `ops_baseline.alerts`, OFF by default) stores each scope's worst value per day for 14 days. The Super Admin view proposes `p95 x factor` (default 1.5, allowed 1.1 to 10; at least 7 measured days needed). A proposal is never applied by itself: the platform administrator chooses rows, gives a reason and confirms with MFA; the server recomputes the numbers and writes an audit entry. Accepted thresholds apply only while the flag is on. When a metric starts firing, one email goes to each active reliability operator; it is not repeated while the metric keeps firing, and a new one goes out only after it cleared and fired again. Bell notifications are not used because Zoiko users have no organization. Engineering reaches TESTED only; the numbers become trustworthy after 14 days on a real workload.


## D-2026-12-22-3: quantities have at most 2 decimal places; Usage Billing wording corrected

Product owner decision (22 Dec 2026). A priced quantity has at most 2 decimal places everywhere: the API answers 422 beyond 2 (`/pricing/applicable`, the price-resolve request), the pricing service refuses it, and the invoice wizard uses step 0.01. This matches a stored line (`Numeric(12,2)`), so no migration is needed. Tiered pricing keeps Decimal maths and half-up rounding in the currency's minor units. This replaces the 4-decimal limit of D-2026-12-22-1. The Usage Billing page is relabelled "Per-unit products" (wording only, OVERAGE_RATE_TRACE.md section 10): no behaviour changed; the "Test API Event" simulator became a "Price preview" that shows quantity x unit price and says nothing is recorded or billed.

## D-2026-12-22-4: Zoiko staff are invited with maker-checker, never self-registered

A Platform Administrator requests, a different Platform Administrator approves with MFA, then the account is created and the invite sent. The invitee must enrol MFA on first sign-in before any Super Admin page works; is_verified is set only after that (password set/reset does not verify staff). The domain allow-list is configuration (PLATFORM_STAFF_EMAIL_DOMAINS); exact domain match, no sub-domains. No change to existing staff or tenants.

## D-2026-12-22-5: Owner bootstrap (22 Dec 2026)

A new setting, `PLATFORM_OWNER_EMAIL`, names ONE person (the owner) who can bootstrap the Zoiko staff approvals while they are the only Platform Administrator. It is read from the server environment only, never editable in the UI, and an empty value (the default) turns the feature off. The owner is the active super admin whose email matches it (case-insensitive).

When it applies (all three must hold): the requester is the owner, the owner is an active Platform Administrator, and the owner is the ONLY active Platform Administrator. Then the owner may approve their own Zoiko staff invitation, and may make their own NON-tax platform-role change (Platform Administrator, Security Operator). Each one needs: the confirmation "You are the only Platform Administrator. Approve this yourself?", a written reason, and MFA. The audit log records `OWNER_BOOTSTRAP_SELF_APPROVED` with the reason (in the audit metadata; no new enum, no migration), and the invitations table shows "Owner self-approved (sole admin)".

As soon as a second Platform Administrator is active the normal two-person rule applies again, to the owner too; deactivating that second administrator re-enables the bootstrap, reactivating them disables it again.

Never bypassed, even for the owner: tax roles (tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory) can never be self-granted; the tax_reviewer + tax_publisher conflict; MFA; per-item maker is not checker for tax and certification actions.

Turn it off: empty `PLATFORM_OWNER_EMAIL` and restart. Change the owner: set it to the new person's company email and restart (server environment only). Once a second administrator exists, it is safe to empty it.

## D-2026-12-22-6: support_operator is sensitive; Zoiko staff have a separate identity and sign-in (22 Dec 2026)

**support_operator is a sensitive role for self-assignment.** Nobody can give themselves Support Operator (refused on the server, audited as a refusal). Another Platform Administrator can still assign it. The owner bootstrap (D-2026-12-22-5, sole Platform Administrator) may self-grant it because it is not a tax role. The test that pinned the old behaviour now uses Auditor as the "still allowed" example.

**Separate staff identity.** One email may have ONE customer (tenant) account AND ONE Zoiko staff account (role super_admin), each with its own password, lockout counter, MFA and reset links. Uniqueness is case-insensitive inside each group (migration e7b3d9f1a4c8, additive and reversible: it refuses to upgrade if two accounts of one kind already collide, and refuses to downgrade if an email has both kinds). Stored emails are lower-case.
- `/login` and `/api/auth/login` open customer accounts only. `/super-admin/login` and `/api/auth/staff/login` open staff accounts only (MFA rules as before). Tokens carry `account_type` (staff or tenant); a token on the wrong side is refused. Google sign-in is customer-only. Support-access (JIT) temporary logins are customer accounts and are unchanged.
- Password-reset and invite links name one account id; resetting one never touches the other. Staff forgot-password is `/super-admin/forgot-password`.
- A staff invite is allowed for an email that has a customer account, and refused only if the email already has a staff account (inline message "This email already belongs to a Zoiko staff account.").
- Staff routes that are open to a Super Admin acting across organizations (for example support views) still accept the staff token; only routes that need the signed-in person's own customer organization refuse it.
- The audit rows for staff invitations record `actor_account_type: staff`, and the approval row records whether a customer account shares the email.

## D-2026-12-23-1: India SAC digits by turnover band, export e-invoice detection, 2027 notice: three flags, all default OFF (23 Dec 2026)

Plan and sources: `INDIA_D1_D3_PLAN.md`. Facts only from the originals register on `origin/rugvedh` (IN-05a, IN-05b, IN-05c, IN-11, IN-15, IN-17a).

- `india_sac_digits_by_turnover` (off | audit | enforce, per tenant through Rollout controls). **Default OFF; no environment switch** (the shared role-alignment default can never turn it on). Enforce: a seller entity with band `upto_5cr` may use a 4-digit service SAC (99 plus two digits) and may omit the SAC on a B2C line (78/2020-CT, IN-11 p.1); bands `above_5cr` and `unknown` keep the 6-digit rule. Audit logs what would be accepted and changes nothing. E-invoices always need 6 digits (named refusal `SAC_SIX_DIGITS_REQUIRED_FOR_EINVOICE`, shown once the flag is audit or enforce). The relief is applied outside the India rule pack package so the pack code hash is unchanged.
- `india_einvoice_exports` (off | on). **Default OFF.** On: with an approved e-invoice obligation, an export (no buyer GSTIN, billing and supply addresses known and outside India) needs an IRN (13/2020-CT, 04/2026-CT (ii)). The export payload fields are not in the originals we hold, so building the payload is refused with `EXPORT_FIELD_NEEDS_SOURCE` and the invoice is held. Nothing is guessed.
- `india_2027_einvoice_notice` (off | on). **Default OFF.** Read-only dated notice about 04/2026-CT (iii) reverse-charge purchases from unregistered suppliers and (iv) import of services, from 1 Jan 2027. These are purchase-side documents the platform does not create.
- New column `seller_legal_entities.aggregate_turnover_band` (`upto_5cr | above_5cr | unknown`, default `unknown`), migration `a1c5e7b9d3f2`, reversible.
- With every flag OFF, no result for any tenant changes. No rule pack, registry row or published rate changed; packs stay DRAFT.

## D-2026-12-23-2: MFA can be switched off by two server settings, default on (23 Dec 2026)

`TENANT_MFA_ENABLED` and `SUPER_ADMIN_MFA_REQUIRED` (backend `.env`, restart to apply, never editable in the app), both default `true`. `false` skips that kind of MFA step-up (audited as `TENANT_MFA_STEP_UP_SKIPPED_BY_SETTING` / `STAFF_MFA_STEP_UP_SKIPPED_BY_SETTING`), hides its MFA screens and prompts, and makes tenant enrolment and reset return `MFA_DISABLED`. No MFA code, table, endpoint or test is removed; enrolments are kept. Maker-checker, two-person approval, role rules, owner bootstrap, login lockout and no-enumeration are unchanged. Go-live: the launch-readiness item SEC-MFA-00 and the release evidence bundle fail, and gate sign-off (pass or not applicable) is refused, while either setting is false.

## D-2026-12-23-3: one sign-in form; MFA off by default (23 Dec 2026)

**Sign-in.** The Customer | Zoiko staff switch and the staff-domain hint are gone. `/api/auth/login` finds the staff and the customer account for the email itself: one account matching the password signs in; when the same password opens both it returns no session but a single-use choice token (stored hashed in `login_choice_tokens`, valid 5 minutes) and the page asks which to continue as (`POST /api/auth/login/choose`); no match answers "Invalid email or password." exactly as for an unknown email. A failed attempt counts against every account for that email (5 attempts, 15 minutes, unchanged); a locked account never matches and answers like a wrong password. Forgot password sends a link to each account (each bound to its account id) with the same reply whether or not the email exists. `/api/auth/staff/login` and `/api/auth/staff/forgot-password` are kept (staff only). Accounts, lockout, no-enumeration and token `account_type` stay separate as in PR #203. The public `GET /api/auth/login-options` is no longer used by the page (kept for compatibility).

**MFA.** `TENANT_MFA_ENABLED` and `SUPER_ADMIN_MFA_REQUIRED` now default to `false`; `true` behaves exactly as commit a5b028a1's on mode. The audit rows, the Super Admin banner and the go-live check SEC-MFA-00 (fails while off) are unchanged. The test suite starts each test with both on (conftest), and a test names the off or default mode explicitly.

## DEC-2026-12-29-UK-GOLDEN: the 8 UK golden cases are approved (29 Dec 2026)

**Decided by:** the acting Tax Lead (role: Tax Lead / Tax Reviewer). Recorded by engineering from the instruction of the same day.

**Decision:** the expected results of all 8 draft cases in `backend/tests/fixtures/golden_draft/uk_b5_draft_v3.json` are approved exactly as written, for rule pack `GB-VAT-DOMESTIC-SERVICES` version 3.

| Case | What it is | Approved result |
| --- | --- | --- |
| DRAFT-UKB5-001 | Digital service to a UK consumer | £20.00 VAT at 20% (STANDARD) on £100.00 |
| DRAFT-UKB5-002 | Digital service to a UK VAT-registered business | £20.00 VAT at 20% (STANDARD) on £100.00 |
| DRAFT-UKB5-003 | Reduced-rate digital item | NOT_DETERMINED, held |
| DRAFT-UKB5-004 | Services to a Northern Ireland buyer | £20.00 VAT at 20% (STANDARD) on £100.00 |
| DRAFT-UKB5-005 | Goods to a Northern Ireland buyer | NOT_DETERMINED, held |
| DRAFT-UKB5-006 | Jersey address entered with country GB | NOT_DETERMINED, held |
| DRAFT-UKB5-007 | Digital service to a French consumer | NOT_DETERMINED, held |
| DRAFT-UKB5-008 | UK to UK, priced in EUR | NOT_DETERMINED, held |

**Scope:** the UK domestic pilot only: GBP, standard-rated services and digital services. It covers no other country, version, rate or currency.

**Adviser question on case 001, answered:** for a UK-established seller supplying a UK consumer, the GB billing address is sufficient location evidence for this domestic case.

**Signed fixtures:** `backend/tests/fixtures/golden_signed/GB_UKB5-001.json` to `GB_UKB5-008.json`. This entry is their `signature_ref`. It does not publish a rule pack or pass a market gate: those are still done in the app by two people.

## DEC-2026-12-29-AU-GOLDEN: the 9 Australian golden cases are approved (29 Dec 2026)

**Decided by:** the acting Tax Lead (role: Tax Lead / Tax Reviewer). Recorded by engineering from the instruction of the same day.

**Decision:** the expected results of all 9 draft cases in `backend/tests/fixtures/golden_draft/au_b5_draft_v3.json` are approved exactly as written, for rule pack `AU-GST-DOMESTIC-SERVICES` version 3.

| Case | What it is | Approved result |
| --- | --- | --- |
| DRAFT-AUB5-001 | Service to an Australian consumer | A$10.00 GST at 10% (STANDARD) on A$100.00 |
| DRAFT-AUB5-002 | Service to a GST-registered Australian business | A$100.00 GST at 10% (STANDARD) on A$1,000.00 |
| DRAFT-AUB5-003 | SaaS (digital) to an Australian consumer | A$4.90 GST at 10% (STANDARD) on A$49.00 |
| DRAFT-AUB5-004 | SaaS (digital) to a GST-registered Australian business | A$10.00 GST at 10% (STANDARD) on A$100.00 |
| DRAFT-AUB5-005 | Three lines of A$33.33 | Document A$10.00; each line A$3.33. GST is added before it is rounded (s 9-90) |
| DRAFT-AUB5-006 | Half a cent | A$1.01 GST at 10% (STANDARD) on A$10.05: half a cent rounds up |
| DRAFT-AUB5-007 | Buyer in New Zealand | NOT_DETERMINED, held |
| DRAFT-AUB5-008 | Norfolk Island address (postcode 2899) entered with country AU | NOT_DETERMINED, held |
| DRAFT-AUB5-009 | Australia to Australia, priced in USD | NOT_DETERMINED, held |

**Scope:** the Australian domestic pilot only: AUD, taxable services and digital services, an Australian seller and an Australian buyer. It covers no other country, version, rate or currency.

**Note on case 003, answered:** domestic SaaS is a taxable supply under the general rule (s 9-5), at 10%.

**Note on case 008, answered:** the external territories recognised for the pilot are Norfolk Island, Christmas Island and the Cocos (Keeling) Islands (Tax Lead, 28 Dec 2026; GAPS P1-10 of the Australian evidence pack).

**What this does not change:** it signs the expected results only. Every entry that is DRAFT in the source register stays DRAFT.

**Signed fixtures:** `backend/tests/fixtures/golden_signed/AU_AUB5-001.json` to `AU_AUB5-009.json`. This entry is their `signature_ref`. It does not publish a rule pack or pass a market gate: those are still done in the app by two people.

## DEC-2026-12-29-IN-PARTB: India e-invoice scope and SAC digits (29 Dec 2026)

**Decided by:** the acting Tax Lead (role: Tax Lead / Tax Reviewer). Recorded by engineering from the instruction of the same day. Answers the seven questions in `INDIA_D1_D3_PLAN.md` section 6. Sources stay DRAFT.

| Question | Decision |
| --- | --- |
| 1. What "4 digits" means | The first four digits of the service code, which is the Heading: `99` plus two digits, for example 9983 (IN-04 Explanation (ii)). Accept 4-digit codes only in the form `99dd` |
| 2. Turnover band | Stored per seller entity and entered by the tenant: aggregate turnover in the preceding financial year (IN-11). An unknown band keeps the 6-digit rule |
| 3. E-invoices | Keep 6 digits on every e-invoice. The 4-digit relief is for tax invoices only. The SAC may be left out only on a tax invoice to an unregistered person, by a seller up to Rs 5 crore |
| 4. Export fields | The form's fields are sourced, but exports stay refused (`EXPORT_FIELD_NEEDS_SOURCE`) until the place-of-supply code and the EXPWOP tax-field rules are sourced |
| 5. Export flag | `india_einvoice_exports` stays OFF for every tenant until question 4 is sourced |
| 6. 1 January 2027 | A dated, read-only notice only. The platform issues sales documents and does not create purchase-side self-invoices |
| 7. Export rules | A separate, sourced decision must come before any export support: EXPWP or EXPWOP under LUT, intermediary services, and the 2023 and 2026 IGST amendments. Not in this round |

**What does not change:** all three India flags stay OFF by default. The India rule pack and `retention.json` are not edited. The SAC code change waits for the Tax Lead's review of the sources, this record and the gap list.

**Evidence found after the decision (not part of it):** see "Update" in `sources/IN_OPEN_QUESTIONS_ANSWERS.md`. It affects the reasons given for questions 3 and 4. No decision was changed; the Tax Lead decides whether to revisit them.

**Follow-up decisions of the Tax Lead, same day, after reading that evidence:**

- **Question 3 stays.** E-invoices keep 6 digits as Zoiko's own choice, not as a legal requirement: a seller in the 4-digit band can still have to e-invoice. The refusal message must not say the law requires 6 digits. It will say "Zoiko sends 6-digit SAC codes on e-invoices". This wording ships with the SAC change. The turnover hint on the company screen (29 Dec 2026) says 4 digits are accepted only up to Rs 5 crore "and only when Zoiko has turned this on for your organization".
- **Question 4 stays.** Exports are refused until the rate to send for EXPWOP is sourced.
- **Finance Act 2026 s 157:** recorded as DRAFT, from 30.03.2026. The Act's own commencement clause is the main evidence and CBIC's page is support.
- **The SAC change stays small.** Form version 1.2 (P0 before live e-invoicing) and the rule 46(s) declaration (P1, decision pending) are separate items: IN-GAP-09 and IN-GAP-10 in `GAP_MAP.md`.
- Web pages of the e-invoice system and CBIC are supporting evidence, not notifications.

**Rule 46(s), decided by the Tax Lead (29 Dec 2026):**

- **Reading (DRAFT):** the literal one. The declaration goes on every invoice issued outside rule 48(4) by a registered person above the threshold. A seller above Rs 5 crore that is not exempt from e-invoicing therefore needs it on invoices to unregistered customers too. This corrects an earlier note of the same day that limited it to exempt sellers.
- **Before any Indian company above Rs 5 crore is onboarded,** a tax adviser must confirm this reading.
- **App:** no change. Sellers are not asked about it in the app, and the declaration is not printed.
- **Pilot:** two pre-checks in `docs/tax/IN_PRODUCTION_SETUP.md`. A company stays out if it is exempt from e-invoicing, or if its turnover has been above Rs 5 crore in any financial year since 2017-18. The pilot then has only companies that need neither e-invoicing nor the declaration.
- **Building it** stays P1, for after the pilot. Sources are in the register as DRAFT: IN-GAP-10 in `GAP_MAP.md`.

## DEC-2026-12-29-FA-TAX-TOTALS: a Finance Approver does not see the tax totals (29 Dec 2026)

Open question 1 of PR #242.

- **Decision:** the organization's tax totals stay hidden from a Finance Approver. There is no access change in this round.
- **As built:** the server refuses `/billing/tax-rates/summary` and its trend to this role. The tax pages do not ask for them, and a note says who sees them.
- **Revisit:** after the UK pilot.

## DEC-2026-12-29-AU-ADJUSTMENT-REASON: what an Australian adjustment note prints as the reason (29 Dec 2026)

Open question 2 of PR #242.

- **Decision:** correct as built. AU-19 (F2022L01272) s 4(1)(e) asks for a brief explanation of the reason for the adjustment. The note to the customer is printed if there is one, otherwise the reason.
- **On screen, Australian companies only:** under the reason field, "This will be printed on the adjustment note as the explanation." When a note to the customer is typed, the hint says that the note is printed instead.
- **When:** exactly when the PDF is an adjustment note: an Australian seller with a valid ABN that is registered for GST, and a credit that takes GST back. The server decides this with the PDF's own rule.
- **United Kingdom:** no change. The reason is internal and is not printed; only the note to the customer is.

## DEC-2026-12-29-IN-EINV-V12: India e-invoice form version 1.2 (29 Dec 2026)

**Status: DRAFT.** Decided by the Tax Lead after reading `INDIA_EINVOICE_V12_PLAN.md`.

| Question | Decision |
| --- | --- |
| 1. Version | A setting. Live e-invoicing stays off until NIC or GSTN confirms in writing which version the portal accepts. Invoice date or sending date: open question in IN-GAP-09 |
| 2. Complete FORM GST INV-01 | Yes, in the same change: the 13 missing mandatory fields and the GST rate in the right shape, all behind `india_einvoice_inv01_v12`, OFF by default. With it OFF, today's payload is unchanged |
| 3. Incomplete address | Block, only for invoices that need an e-invoice. The message says which field is missing and where to fix it (company or customer) |
| 4. Encryption of the stored form | Yes, as its own PR, done first. It applies whether the flag is on or off. One Alembic head, existing rows encrypted in the migration, a tested way back, no keys in code, logs or docs |
| 5. SEZ sales | Stay refused until GSTN's SEZ advisory is published |
| 6. Signed QR code cannot be read | The PDF is held with a clear message and logged, and the document is not emailed |
| 7. Preview of a draft waiting for registration | Allowed. Every page says it is a draft and not a tax invoice, with no IRN, no QR code and no placeholder for either. It cannot be emailed, and its file name starts with "draft-" |
| 8. Changing the encryption key | One change only for now, with the previous key kept. The re-encryption job (IN-GAP-12, P1) is planned after the pilot |
| 9. Default version | 1.2: the notification is the legal basis. Before the flag is switched on for anyone, the official test portal must accept a 1.2 form. If it accepts only 1.1, the setting changes, not the code |
| 10. Empty customer PIN code | A recommendation in the same message list, not a block (IN-15 p.7, field 5.9). A wrong one blocks. If the test portal rejects a form without it, it becomes a block. The company's PIN code is always required |

**Order:** the encryption PR, then the version 1.2 change. Neither blocks the India pilot.

## DEC-2026-12-29-IN-B5: India rule pack version 2 (29 Dec 2026)

**Status: DECIDED by the Tax Lead on 30 December 2026, DRAFT.** An Indian chartered accountant must confirm it before any real Indian invoice. Pack: `IN-GST-DOMESTIC-SERVICES` version 2, `rule_packs/in_gst_v2.py`. Page numbers are PDF pages.

| # | Decision | Where it is |
| --- | --- | --- |
| 1 | Place of supply of a buyer with a GSTIN: reading B, the State of the GSTIN, only when that GSTIN is verified. Not verified: held. Supply address in another State: the GSTIN's State is used, with a review flag on the invoice | In the pack. Cases 015, 016, 017. A person records the check of the GSTIN in Customer tax evidence. The flag is on the invoice page in the app, not on the customer's PDF |
| 2 | Rounding stays at 2 decimals per line. s 170 is about amounts payable, not invoice lines | In the pack, as before. Cases 013, 014 |
| 3 | No Indian pilot company yet. Sales within a State stay held until there is one and its State's SGST notification is captured | IN-GAP-13. Case 005 has no expected value |
| 4 | The app's refusal of an unknown permission is not bypassed. Originals stay private; the app stores the citation and hash only. No India rate is staged before a legal check of the permission wording | IN-GAP-17. Replaced in part by decision 9 |
| 5 | India is added to "Set up a country", in a separate pull request | Built, with a number series for each company (IN-GAP-20 closed). India isn't in Pilot readiness until there is an Indian pilot company |
| 6 | The rates start on the date of the newest notification held that confirms the rate, not on 1 July 2017. An earlier tax date is refused | 22 September 2025. Case 018. See the note under question 6 |
| 7 | Separate pull request, merged before any real Indian company: title "Tax Invoice"; the rule 46 and rule 53(1A) items; no issue without the seller's GSTIN | Built, for Indian companies on automatic GST (IN-GAP-19, IN-GAP-21) |

**Follow-up decisions, Tax Lead, 30 December 2026 (DRAFT, an Indian chartered accountant confirms them)**

| # | Decision | Where it is |
| --- | --- | --- |
| 8 | Serial 21(ii) (Heading 9983) from 22 September 2025. Heading 9984 stays held until the current text of all three notifications confirms its rate | Heading 9984 is released since, by decision 15. Engineering applied the same rule to every other heading, and to 998363 (print media advertising, serial 21(i), another rate). Cases 019, 020. What was found: IN-GAP-16 |
| 9 | A private copy of each source in the app's database is accepted: internal evidence, access-controlled, never published, redistributed or put in the repository. Recorded as "Internal evidence copy, not redistributed". Legal confirms the wording before any India rate is approved in production | The choice "Restricted: internal evidence copy, not redistributed" in Capture evidence. This replaces "citation and hash only" in decision 4 |
| 10 | In place of the signature, the invoice and the credit note print "This is a computer-generated document issued electronically" | For Indian companies on automatic GST. The accountant confirms rule 46(q) and whether the waiver covers credit notes, rule 53(1A)(i) |
| 11 | A debit note prints the place of supply. Issue is blocked when the State in the seller's GSTIN isn't the company's own State | For Indian companies on automatic GST |
| 12 | A complete chain of amendments is enough to release Heading 9984. Conditions, for each of CGST, IGST and UTGST: the chain runs from the July 2018 replacement of serial 22 to the newest notification held; every link is captured as a restricted internal copy with its hash; each link names the one before it. The start date is 22 September 2025, as for serial 21(ii). E-books (5%) stay held | Every link of all three chains is held (IN-44, IN-45, IN-46). Released in the pack on 30 December 2026: 9% CGST, 9% UTGST, 18% IGST. Cases 021, 022. What stays held is in decision 15 |
| 13 | A debit note prints the statement of decision 10 too, for the same rule 53(1A) reason | For Indian companies on automatic GST. `test_a_debit_note_prints_the_place_of_supply` |
| 14 | Two amendments of the same day that do not name each other are accepted when they have the same date and the same principal notification, the next amendment names one of the pair as "last amended by", and: "in a same-day pair, at most one touches serial 22, and it is captured." Each pair is noted in MANIFEST_IN.csv. The same rule applies to CGST, IGST and UTGST | All six pairs meet it. July 2018: 13/2018 with 17/2018 (CGST and UTGST) and 14/2018 with 18/2018 (IGST). The first of each replaces serial 22 and is captured (IN-44a, IN-46f, IN-45g); the other changes serial 3 only. December 2018: 27/2018 with 30/2018 (CGST and UTGST) and 28/2018 with 31/2018 (IGST); neither touches serial 22. This wording replaces the first version, "neither touches serial 22" |
| 15 | Heading 9984 is released from 22 September 2025: 9% CGST, 9% UTGST, 18% IGST. E-books stay held. The pack stays unpublished and out of `retention.json` until the accountant confirms, and legal confirms the "internal evidence copy" wording | In the pack: on-line content, news agency, library and archive services (Groups 99843 to 99845, IN-29 p.11). Held as possible e-books: 998431, which names "online books", and the 4-digit code 9984. Case 019. Telecommunication, internet access and broadcasting stay held too (agreed by the Tax Lead on 30 December 2026; the accountant confirms) (Groups 99841, 99842, 99846). Their rate is confirmed, but IGST Act s 12(11) (IN-01g p.11) gives them their own place of supply, which decision 1 does not cover. Case 023 |
| 16 | One SGST rate for all States is enough for services: the Tax Lead's understanding is that the States' rates mirror CGST. The work for after the pilot (portal connection, IN-GAP-12, IN-GAP-18, rule 46(s)) waits for an Indian pilot company | No code change. NOT FOUND IN SOURCES: no State's notification is held, so sales within a State stay held (decision 3). Question 5 for the accountant |

**Questions for the Indian chartered accountant**

1. The decisions 1 to 16 above.
2. Does the statement in decision 10 satisfy rule 46(q) for an electronic invoice?
3. Does that waiver also cover credit notes and debit notes, rule 53(1A)(i)?
4. No current consolidated text of the rate notifications was found. Is a complete chain of amendments, each naming the one before it, enough to establish the current rate (decisions 12 and 14)? Two amendments of the same day do not name each other; is the rule of decision 14 enough for them?
5. The app holds one SGST rate for all States. For services of Headings 9983 and 9984, is every State's SGST rate the same as the CGST rate (decision 16)?

The questions as they were put to the Tax Lead follow, for the record.

**Question 1. Place of supply for a buyer with a GSTIN.** IGST Act s 12(2), IN-01g p.10:

> "The place of supply of services, except the services specified in sub-sections (3) to (14),- (a) made to a registered person shall be the location of such person; (b) made to any person other than a registered person shall be,- (i) the location of the recipient where the address on record exists; and (ii) the location of the supplier of services in other cases."

"Location of the recipient of services" is defined in s 2(14), IN-01g p.4:

> "(a) where a supply is received at a place of business for which the registration has been obtained, the location of such place of business; (b) where a supply is received at a place other than the place of business for which registration has been obtained (a fixed establishment elsewhere), the location of such fixed establishment; (c) where a supply is received at more than one establishment, whether the place of business or fixed establishment, the location of the establishment most directly concerned with the receipt of the supply; and (d) in absence of such places, the location of the usual place of residence of the recipient;"

Later amendments held (IN-01c, IN-01d, IN-01e, IN-01f) change s 12(8) only, not s 12(2).

| | Reading A: supply address (not chosen) | Reading B: registered location (chosen) |
| --- | --- | --- |
| Rule | The service location, else the billing address, for every buyer | A buyer with a GSTIN: the State of the GSTIN. Any other buyer: the supply address |
| Closest text | s 2(14)(b) and (c), when the service is received somewhere else than the registered place | s 12(2)(a) with s 2(14)(a) |
| Case 015: seller and address in Chandigarh, GSTIN in Karnataka | CGST 90.00 + UTGST 90.00 | IGST 180.00 |
| Case 016: seller and GSTIN in Chandigarh, address in Karnataka | IGST 180.00 | CGST 90.00 + UTGST 90.00 |
| All other cases | Same result | Same result |
| Held | Nothing extra | GSTINs in more than one State, or a GSTIN that is not verified |

The total is the same in these examples; which tax is charged is not. Reading A is no longer in the pack.

**Question 2. Rounding.** CGST Act s 170, IN-01a p.119: "The amount of tax, interest, penalty, fine or any other sum payable ... under the provisions of this Act shall be rounded off to the nearest rupee". FORM GST INV-01, IN-15 p.14: "Amount of IGST payable per item (rounded off to 2 decimals)". The pack rounds each tax on each line to 2 decimals, half up, as version 1 does. Does s 170 apply to the invoice, or only to what the seller pays? Cases 013 and 014 show today's rounding.

**Question 3. SGST.** NOT FOUND: no State's SGST rate notification is in the register (IN-12 was never collected). Which State is the pilot company in? One `IN-SGST` rate serves every State in the registry today. If States differ, that has to change first.

**Question 4. Redistribution permission.** NOT FOUND: no copyright terms in the Indian documents. The app refuses a rate whose source is "Unknown" and a rule pack whose source is "Denied", so India can't go live until a permission is decided.

**Question 5. Setup screen.** India is "Not available yet" in "Set up a country" and absent from Pilot readiness. Should it be added before the pilot? The separate tax pages work without it for one Indian company; a second one can't get its own number series there (IN-GAP-20). Engineering recommends adding it.

**Question 6. Rate start date.** The proposal is 1 July 2017 (IN-04, IN-09 and IN-10, p.14). The amendments of 2017 to 2024 are not held, so an unbroken rate since then is not shown.

Note on decision 6: the date used is that of 15/2025, "with effect from the 22nd day of September, 2025" (IN-04-amend-2, IN-09-amend-2 and IN-10-amend-2, p.1). It is the newest amendment held that touches serial 21(ii), but it replaces only the **description** of that item (p.5). It does not print the 9% or 18% again, and it does not touch serial 22 (Heading 9984). The rates themselves are printed only in the 2017 notifications (IN-04, IN-09, IN-10, p.9). 06/2026, from 1 November 2026, touches neither serial.

**Question 7. Invoice and credit note layout.** The rehearsal of 30 December 2026 shows that the Indian PDFs leave out items of rules 46 and 53(1A), and that nothing blocks an invoice without the seller's GSTIN (IN-GAP-19, IN-GAP-21). Engineering recommends a separate pull request for both before any real Indian company, the way Australia got its Tax Invoice. Is "Invoice" an acceptable title, or must it say "Tax Invoice"?
