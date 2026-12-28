# UK pilot configuration

This page describes what is **in the code and the database migrations**. It is not a picture of production. Production values
must be exported from the live app by Nikhil; the list is at the end.

## Rule pack

| Item | Value | Where |
|---|---|---|
| Pack | `GB-VAT-DOMESTIC-SERVICES` version `3` | `backend/app/modules/tax/rule_packs/gb_vat_v3.py` |
| Code hash | `26f2276a61553d458fb902ef5647e0ddf4a06098c86bd7fe8ad4a95e3f7c1c9d` | `backend/app/modules/tax/rule_packs/retention.json` |
| Rounding | Each line, half up, to the penny | the pack |
| Currency | GBP only | the pack |
| Sources | S11, UK-04, UK-06 | the pack; `docs/tax-implementation/sources/SOURCE_REGISTER.md` |
| Rate | None in the pack. It comes from the published rate for `GB-VAT` / `STANDARD` | the rate registry (data, not code) |

This branch does not change the pack or `retention.json`. `test_tax_rule_pack_retention.py` fails if the hash and the code differ.

The pack can also work out reduced, zero-rated and exempt **services**, if a rate row for them is published. The pilot must not
publish those rows or codes. That is a setup choice, not something the pack prevents, so check it in the export below.

## Tax codes

The pilot code set is ZB-TC version 3. It is **data**, created and published by two people in the app. No migration or seed
creates it, so its real contents can only be proven by an export. The tests build a set with the same two codes:

| Code | Name | Kind of supply | Rate row used |
|---|---|---|---|
| `DIG-STD` | Digital services, standard rate | Digital | `GENERAL` → `STANDARD` |
| `SVC-STD` | Services, standard rate | Services | `GENERAL` → `STANDARD` |

The test set also holds three codes from older tests (`SVC`, `DIG`, `ZRS`). The live version 3 must not.

## Market availability: four UK sale types

| Sale type | Mode needed to calculate VAT |
|---|---|
| Business, digital (`B2B_DIGITAL`) | `NATIVE_RULEPACK_APPROVED` |
| Consumer, digital (`B2C_DIGITAL`) | `NATIVE_RULEPACK_APPROVED` |
| Business, services (`B2B_SERVICES`) | `NATIVE_RULEPACK_APPROVED` |
| Consumer, services (`B2C_SERVICES`) | `NATIVE_RULEPACK_APPROVED` |

The app treats a UK business as a consumer until its VAT number is verified. The VAT is the same either way.

Each sale type has seven gates (`MarketGate` in `backend/app/modules/tax/enums.py`):

| Gate | Can it be "not applicable" for this pack? |
|---|---|
| Legal authority and usage rights | No |
| Source provenance and freshness | No |
| Golden tests signed off | No |
| Resolution and determination tested | Yes |
| Provider contract, SLA, failure and recovery | Yes (no outside provider is used) |
| UI explains states; audit evidence exportable | Yes |
| Availability registry updated and visible | Yes |

The table is created by migration `c5e2d8a4b7f1_tax_phase2_policy_activation_context.py`. No migration opens a UK sale type.

## What else must be true for one company

1. The company is in the UK and has its legal name, address and VAT number.
2. Its VAT registration is approved by the tenant's Finance Approver.
3. Each sale type is requested by the tenant, then approved by the Finance Approver, then by Zoiko.
4. Each product has an approved tax code.
5. The move to governed VAT is requested, approved and confirmed by three different people.

## What Nikhil must export from the live app

Each "Export evidence" button gives a JSON file with its own SHA-256. Keep the files outside the repository.

| # | Screen | Export or check |
|---|---|---|
| 1 | Super Admin → Tax Control Center → **Rule packs** → UK version 3 | Export evidence. The hash must equal the one above |
| 2 | Tax Control Center → **Tax codes** → version 3 | Export evidence. Exactly `DIG-STD` and `SVC-STD` |
| 3 | Tax Control Center → **Market availability** → each of the four UK sale types | Four exports. Check mode, dates and the evidence behind each gate |
| 4 | Tax Control Center → **Rates & change review** → UK standard rate | Export evidence. 20%, two different people |
| 5 | Tax Control Center → **Source register** → S11, UK-04, UK-06 | Export evidence for each |
| 6 | Super Admin → **Pilot readiness** | Screenshot of every UK precondition |
| 7 | Super Admin → **Release evidence** → the UK scope | Download the bundle |
| 8 | Super Admin → **Rollout controls** | Screenshot of the tax and billing switches for the pilot tenants |
| 9 | Pilot tenant → Tax governance → **Legal entities** and **Registrations** | Export evidence. Name, address and VAT number match the VAT certificate |
| 10 | Pilot tenant → Tax governance → **Product classification** | Export evidence for every product sold. This is the product-to-code list the memo asks for |
| 11 | Pilot tenant → Tax governance → **Activations** and **Regime** | Export evidence |
| 12 | The release itself | The commit now running, and the database migration version |
