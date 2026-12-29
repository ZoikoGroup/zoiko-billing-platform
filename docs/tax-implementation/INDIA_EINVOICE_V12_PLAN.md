# India e-invoice form version 1.2: what changes and the plan

**Status: DRAFT for the Tax Lead, 29 December 2026.** The Tax Lead answered section 5 the same day (DEC-2026-12-29-IN-EINV-V12). Both parts are built: encryption of the stored form in its own PR, then the complete form behind `india_einvoice_inv01_v12`, OFF by default (section 4). Sections 1 to 3 describe what we send while that flag is off. Gap: IN-GAP-09, P0 before live e-invoicing.

## Summary

1. **The legal change is small.** From 1 January 2027 the version becomes 1.2, and the supply type field accepts four new codes. No other field of the form changes.
2. **Zoiko needs only the new version number.** The four new codes cover sales to SEZ units and purchases under reverse charge. Zoiko refuses the first and does not create the second.
3. **The bigger gap is not new.** What we build today is not a complete FORM GST INV-01 in either version. Of the 27 fields a supplier must always fill in, we send 13, send 1 in a different shape, and leave out 13. Changing the version number alone would not make it valid.
4. **The official sources disagree on the version to send.** The notification says 1.2 from 1 January 2027. NIC's page still says 1.1, two days before that date.

Live e-invoicing is off and no connection to the portal exists, so no invoice is affected today.

## 1. Sources

All rows are DRAFT in [SOURCE_REGISTER.md](sources/SOURCE_REGISTER.md).

| Source | What it says | Weight |
|---|---|---|
| IN-28, Notification 05/2026-CT, p.98, para 67 | "in FORM GST INV-01 with effect from 1st day of January, 2027", "Schema (Version 1.2)", and the new supply type codes | Main evidence |
| IN-15, Notification 60/2020-CT | The whole form, version 1.1. Para 67 amends it, so there is no separate full version 1.2 document in the notification | Main evidence |
| IN-39, GSTN advisory, 17 Nov 2026 | The schema change "notified vide Notification No. 05/2026-Central Tax"; reverse-charge reporting starts 1 January 2027 | Guidance |
| IN-40, GSTN advisory, 16 Oct 2026 | Reverse-charge invoices are reported by the recipient | Guidance |
| IN-W04, NIC API page | JSON names, formats and checks; "Presently it should be passed as ‘1.1’" | Support |
| IN-W05, NIC release notes | The SEZ codes; their GSTN advisory is "Awaited" | Support |
| IN-W09, NIC sample files | Samples for the new reverse-charge codes still send "1.1" | Support |

**NOT FOUND IN SOURCES**

- The date from which the portal accepts, or requires, "1.2".
- Whether the version follows the invoice date or the date it is sent.
- A full version 1.2 schema file published by GSTN or NIC.
- The Gazette copy of 05/2026-CT. Ours is marked "TO BE PUBLISHED IN THE GAZETTE OF INDIA" and has no G.S.R. number.

## 2. What version 1.2 changes

| Field | Version 1.1 | Version 1.2 | Effect on Zoiko |
|---|---|---|---|
| Heading | Schema (Version 1.1) | Schema (Version 1.2) | None |
| 1.0 Version | 1.1 | 1.2 | Our constant `SCHEMA_VERSION` is 1.1 |
| 1.2 Supply type | B2B, B2C, SEZWP, SEZWOP, EXPWP, EXPWOP, DEXP | The same, plus SEZWPA, SEZWPNA, RCMDOM, RCMIMP | We don't send this field at all. It must be added, always as B2B |

The new codes:

| Code | Meaning (IN-28 p.98) | Zoiko |
|---|---|---|
| SEZWPA | "To SEZ with Payment for Authorised Operations" | Refused today: SEZ rules are not approved |
| SEZWPNA | "To SEZ with Payment for Non-Authorised Operations" | Refused today: SEZ rules are not approved |
| RCMDOM | "Domestic supply from unregistered person under RCM" | Not created: the recipient reports it (IN-40), and Zoiko issues sales documents |
| RCMIMP | "Import of services" | Not created, for the same reason |

## 3. What we send today against the form

All 158 rows are in [IN28_INV01_V12_COMPARISON.csv](sources/IN28_INV01_V12_COMPARISON.csv). For each one it shows the requirement, whether version 1.2 changes it, what we send with the flag off and on, where the value is stored and what to do.

**Missing, and always mandatory (13):**

| Group | Fields | Do we hold the value? |
|---|---|---|
| Supply | Supply type | Yes: B2B for everything we support |
| Seller | Legal name, address, place, state code, PIN code | Yes, but address, place and PIN code can be empty |
| Buyer | Legal name, address, place, state code | Yes, but address and place can be empty |
| Each line | Service yes/no, item price, gross amount | Yes. The form wants the gross amount "exclusive of taxes" (IN-15 p.13), so prices that include tax need care |

**In a different shape:**

- GST rate: we send CGST, SGST and IGST rates separately. The portal wants one rate, with CGST and SGST added together (IN-W04).
- Date: we send 2026-12-29. The form uses 29/12/2026 (IN-15 p.3).
- Amounts and quantity: we send text. NIC's schema uses numbers.
- Names and grouping: ours are our own, not NIC's JSON names.
- Tax scheme "GST": optional section in the form, but required by NIC's schema.

**Accepted by us, refused by the portal:** an invoice number that starts with 0 (IN-W04).

## 4. Proposed change

Approved by the Tax Lead on 29 December 2026, in two PRs: item 6 first, then items 1 to 5.

1. **Build the complete form in one new function**, separate from the current one, with NIC's JSON names and formats. The version is an input, not a fixed value.
2. **Freeze that complete form** before anything is sent, as today. A gateway can then send exactly what we stored and never has to add missing data.
3. **Refuse with a clear message** when a mandatory value is empty, for example "Add the PIN code of your company in Setup". The message says which field is missing and where to fix it (company or customer). Never fill a gap with a guess.
4. **Supply type is B2B only.** SEZ, export, deemed export, consumer and reverse-charge invoices are never sent under a B2B code.
5. **Take the gross amount and item price from the taxable value plus the discount,** both without tax, so that gross amount less discount always equals the taxable value.
6. **Protect the stored form (first PR).** `payload_json`, `signed_invoice` and `signed_qr` are encrypted at rest with the same model as the GSTIN columns, whether the flag is on or off. Migration `f4c8e2b6a0d3` encrypts existing rows and has a tested downgrade. How long to keep the stored form is not decided.

Not part of this change: exports, SEZ, reverse charge, credit and debit notes, the consumer QR code, e-way bills, and a real portal connection.

### What stays behind a flag

| Switch | Default | Effect |
|---|---|---|
| New flag `india_einvoice_inv01_v12` | **OFF** | OFF: today's payload and its digest stay byte-identical. ON: the complete form is built |
| Setting `INDIA_EINVOICE_SCHEMA_VERSION` | `1.2` | Read only when the flag is ON. `1.1` or `1.2`; any other value refuses the e-invoice. The default follows the notification (IN-28), not NIC's page (IN-W04). Agreed by the Tax Lead; the test portal must accept it before the flag is switched on (`OPERATIONS_RUNBOOK.md`) |
| `IRP_LIVE_ENABLED` | **OFF** | Unchanged. Nothing can reach the portal, and the repository has no live gateway |
| `india_einvoice_exports` | **OFF** | Unchanged. Exports stay refused |

No change to the India rule pack or `retention.json`.

### As built

Code: `backend/app/modules/tax/einvoice_inv01.py`. Tests: `backend/tests/test_tax_india_einvoice_inv01.py`.

- **One message lists every missing or wrong detail**, first the company's, then the customer's. It never quotes a name, an address or a GSTIN.
- **An empty customer PIN code is a recommendation, not a block.** The form (IN-15 p.7, field 5.9) and NIC's schema make it optional. A wrong one blocks. The company's PIN code is always needed.
- **The invoice page shows the same list** while the invoice is a draft, before anything is sent.
- **Limits of NIC's schema** are checked for names, addresses, descriptions and the document number: length, and no `"` or `\`.
- **Also refused:** goods, reverse charge, a currency other than INR, a negative amount, more than 1000 lines, and CGST/SGST or IGST that does not fit the states.
- **A discount on the whole invoice** is shared over the lines, as in the tax quote. It is not sent again in the totals.
- **A document already sent keeps its form.** After a switch of the flag or the version, the tax authority is asked about it first. Only if it says it does not have the document is the stored form sent again, unchanged. After a rejection the next attempt uses the new form.
- **NIC's schema is not in the repository**, because no reuse terms were found. The tests hold our own table of the limits of the fields we send.

Not checked by us, because it needs the portal: whether a GSTIN is active, whether the customer is registered as an SEZ unit (we use the customer record), and whether a PIN code belongs to the state.

### Tests

| Test | Expected |
|---|---|
| Flag off | Payload and digest byte-identical to today |
| Flag on, sale within a state and between states | All 27 fields filled in; one GST rate; totals match the tax quote |
| Against the form | Every always-mandatory field in the comparison file is present; every value is within the limits of NIC's schema |
| Each mandatory value empty | Refused with a message naming the field; nothing stored or sent |
| GSTIN state differs from the address state | Refused |
| Discount, and price including tax | Gross amount less discount equals taxable value |
| Invoice number starting with 0 | Refused |
| SEZ, export, consumer and foreign seller | Never sent as B2B |
| Version switch | The version asked for is the one in the payload and digest |
| Sent before the switch, answer unknown after it | Looked up first; nothing is sent while the answer is unknown; the stored form is never rebuilt |
| Stored form | Encrypted in the database; readable only through the app |
| Another organization | Cannot read or build the form |

## 5. Decisions of the Tax Lead (DRAFT, 29 December 2026)

1. **Version:** a setting. Live e-invoicing stays off until NIC or GSTN confirms in writing which version the portal accepts. Whether the version follows the invoice date or the sending date stays an open question (IN-GAP-09).
2. **Complete form in the same change:** yes. The 13 missing fields and the GST rate in the right shape, behind `india_einvoice_inv01_v12`, OFF by default. With it OFF, today's payload is unchanged.
3. **Incomplete address:** block, only for invoices that need an e-invoice. The message says which field is missing and where to fix it (company or customer).
4. **Encryption:** yes, as its own PR, done first.
5. **SEZ sales:** stay refused until GSTN's SEZ advisory is published.

None of this blocks the India pilot: its pre-checks keep out companies that need e-invoicing.

## 6. Before live e-invoicing is switched on

- [x] The Tax Lead has reviewed the sources and answered section 5 (29 December 2026).
- [ ] An official source confirms the version the portal accepts.
- [ ] The Gazette copy of 05/2026-CT is in the register.
- [x] The complete form is built and tested, with the flag OFF by default.
- [ ] It has been accepted by the official test portal, with sample data only.
