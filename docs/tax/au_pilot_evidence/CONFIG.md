# Australian pilot configuration

This page describes what is **in the code**. It is not a picture of production. Production values must be exported from the live
app by Nikhil after the setup; the list is at the end.

## Rule pack

| Item | Value | Where |
|---|---|---|
| Pack | `AU-GST-DOMESTIC-SERVICES` version `3` | `backend/app/modules/tax/rule_packs/au_gst_v3.py` |
| Code hash | `6268210730fa945de22c2f67ab77f5deb49c113ac538f26561bb22d13cecace8` | `backend/app/modules/tax/rule_packs/retention.json` |
| Rounding | Once per document, half up, to the cent (GST Act s 9-90(2)(a)) | the pack |
| Currency | AUD only | the pack |
| Sources | S16, AU-05, AU-06, AU-10 | the pack; `docs/tax-implementation/sources/SOURCE_REGISTER.md` |
| Rate | None in the pack. It comes from the published rate for `AU-GST` / `STANDARD` | the rate registry (data, not code) |
| Rate source | AU-10 (GST Act s 9-70 and s 1-2), with S16 as supporting | Tax Lead decision, 28 Dec 2026 |

This evidence pack changes neither the rule pack nor `retention.json`. `test_tax_rule_pack_retention.py` fails if the hash and the
code differ.

The pack can also work out GST-free and input-taxed **services**, if a rate row for them is published. The pilot must not publish
those rows or codes. That is a setup choice, not something the pack prevents, so check it in the export below.

## Tax codes

Australia adds no codes. `DIG-STD` (digital services) and `SVC-STD` (services) are shared by all countries, and both use the
`GENERAL` → `STANDARD` rate row. They are **data**, published by two people in the app.

## Market availability: four Australian sale types

| Sale type | Mode needed to calculate GST |
|---|---|
| Business, digital (`B2B_DIGITAL`) | `NATIVE_RULEPACK_APPROVED` |
| Consumer, digital (`B2C_DIGITAL`) | `NATIVE_RULEPACK_APPROVED` |
| Business, services (`B2B_SERVICES`) | `NATIVE_RULEPACK_APPROVED` |
| Consumer, services (`B2C_SERVICES`) | `NATIVE_RULEPACK_APPROVED` |

Each has seven gates (`MarketGate` in `backend/app/modules/tax/enums.py`):

| Gate | Can it be "not applicable" for this pack? |
|---|---|
| Legal authority and usage rights | No |
| Source provenance and freshness | No |
| Golden tests signed off | No |
| Resolution and determination tested | Yes |
| Provider contract, SLA, failure and recovery | Yes (no outside provider is used) |
| UI explains states; audit evidence exportable | Yes |
| Availability registry updated and visible | Yes |

No migration or seed opens an Australian sale type.

## What else must be true for one company

1. The company is in Australia, with its legal name, address, state and ABN.
2. Its GST registration (the ABN and a start date) is approved by the tenant's Finance Approver.
3. Each sale type is requested by the tenant, then approved by the Finance Approver, then by Zoiko.
4. Each product has an approved tax code.
5. The move to automatic GST is requested, approved and confirmed by three different people.

## What Nikhil must export from the live app after setup

Follow [AU_PRODUCTION_SETUP.md](../AU_PRODUCTION_SETUP.md) first. Each "Export evidence" button gives a JSON file with its own
SHA-256. Keep the files outside the repository.

| # | Screen | Export or check |
|---|---|---|
| 1 | Super Admin → Tax Control Center → **Rule packs** → AU version 3 | Export evidence. The hash must equal the one above |
| 2 | Tax Control Center → **Tax codes** → the published version | Export evidence. `DIG-STD` and `SVC-STD`; no GST-free or input-taxed code |
| 3 | Tax Control Center → **Market availability** → each of the four Australian sale types | Four exports. Check mode, dates and the evidence behind each gate |
| 4 | Tax Control Center → **Rates & change review** → AU-GST standard rate | Export evidence. 10% from 1 July 2000, two different people |
| 5 | Tax Control Center → **Source register** → S16, AU-05, AU-06, AU-10 | Export evidence for each, plus the signed SHA-256 table of step 1 |
| 6 | Super Admin → **Pilot readiness** → Australia | Screenshot of every precondition |
| 7 | Super Admin → **Release evidence** → the Australian scope | Download the bundle |
| 8 | Super Admin → **Rollout controls** | Screenshot of the tax and billing switches for the pilot tenants |
| 9 | Pilot tenant → Tax governance → **Legal entities** and **Registrations** | Export evidence. Name, address and ABN match the ABN record |
| 10 | Pilot tenant → Tax governance → **Product classification** | Export evidence for every product sold |
| 11 | Pilot tenant → Tax governance → **Activations** and **Regime** | Export evidence |
| 12 | The release itself | The commit now running, and the database migration version |
