# Tax & Payments Implementation — Working Docs

Place this folder at `docs/tax-implementation/` in the `zoiko-billing-platform` repo.

| File | Use it for |
| --- | --- |
| `GAP_MAP.md` | What the specs require vs. what the repo has, with file paths, and the P0/P1/P2 backlog |
| `TAX_ROLES_GUIDE.md` | Super Admin and Organization tax roles, the approval flow, and the Tenant Tax Approver change |
| `specs/01_ZB-TAX-ARCH-001_Engineering_Handoff.md` | Architecture, data model, QA tests ARCH-T01–T20 (cite as `ARCH-Txx`; Doc 03 tests are `D03-Txx`) |
| `specs/02_Tax_Engine_Payment_Integration.md` | API, algorithm, money rules, Stripe, India, FX |
| `specs/03_Certification_Release_Playbook.md` | Register, G1–G8 gates, acceptance matrices (cite as `D03-Txx`) |
| `specs/04_Global_Tax_Closeout.md` | Seller registrations, provider procurement, launch |
| `specs/05_ZB-TAX-CL-001_Engineering_Closeout.md` | Nine decisions, Connect, webhooks, release waves |

## Working rules

1. The specs are the source of truth; `GAP_MAP.md` records the repo state at commit `8f15a36`. Update its status cells as items land.
2. Never fake an Open item (credentials, contracts, registrations, Tax Lead). Build against a sandbox or fake and leave the live switch off.
3. Every change ships with tests; the reviewer must be someone other than the author.
4. Secrets go in the vault, never in this folder, code, chat or CI logs.

## Week 1 order (P0, part 1)

1. Baseline: `pytest backend/tests -k tax` on Postgres; save the report.
2. Fence the open.er-api FX service out of the tax path.
3. Encrypt and mask tax IDs and registration numbers.
4. Fail boot in production without `BILLING_SECRET_KEY`.
5. Secret-scan and remove `ci_log.txt`, `ci_log2.txt`.
6. One-time OAuth state; webhook `livemode` check, wider uniqueness key, missing handlers.
