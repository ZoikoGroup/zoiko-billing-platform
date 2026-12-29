# India e-invoice scope and SAC digits (D1, D2, D3): impact plan

Written 23 Dec 2026, before any code. Branch `tax/p0-gaps`, local commit only (not pushed). Every new behaviour is behind a flag that defaults OFF; with every flag OFF nothing changes for any tenant.

## 0. Where the facts come from

Only `docs/tax-implementation/sources/ORIGINALS_COMPARISON.md` and `SOURCE_REGISTER.csv` on `origin/rugvedh` (commit `20b8bcd`, read with `git show`, **not merged**). Nothing below is from memory.

| Source ID | Document | What we use (quoted from the register) |
|---|---|---|
| IN-05a | 13/2020-CT with 70/2020, p.1 | scope wording until 31 Dec 2026: "in respect of supply of goods or services or both to a registered person **or for exports**" |
| IN-05b | 10/2023-CT, p.1 | threshold "five crore rupees" "with effect from the 1st day of August, 2023" |
| IN-05c | 04/2026-CT, p.1 | scope from 1 Jan 2027: "(i) supply ... to a registered person; or (ii) supply ... for exports; (iii) supply ... received from an unregistered person where the tax is payable on reverse charge basis by the recipient ...; or (iv) import of services". "This notification shall come into force on the first day of January, 2027." |
| IN-11 | 78/2020-CT, p.1 | digits: "1. Up to rupees five crores 4  2. more than rupees five crores 6"; "a registered person having aggregate turnover up to five crores rupees in the previous financial year may not mention the number of digits of HSN Code ... in a tax invoice issued ... to unregistered persons" |
| IN-15 | 60/2020-CT, p.1 | only the heading is quoted: "FORM GST INV - 1 (See Rule 48) Format/Schema for e-Invoice". **The field list is not in the register.** |
| IN-17a | 37/2017-CT, p.1 | LUT: exports "without payment of integrated tax" (concept only) |

## 1. Code paths touched

| Path | Today | D1 | D2 | D3 |
|---|---|---|---|---|
| `india_gst.py` `_SAC_RE` / `check_hsn_sac` | 6 digits starting 99, always | none | none | optional, request-scoped relief (see 3) |
| `einvoice_service.needs_irn` | obligation AND buyer has a GSTIN | export detection (flag) | none | none |
| `einvoice_service.build_payload` | 6-digit SAC via `check_hsn_sac`; buyer GSTIN passed through | export refusal `EXPORT_FIELD_NEEDS_SOURCE` | none | a 4-digit SAC is refused with its own code and a message naming 78/2020-CT |
| `rule_packs/in_gst.py` (India pack) | `check_hsn_sac(entry.hsn_sac, True)`; exports are already refused as `INDIA_EXPORT_RULES_NOT_APPROVED` | **not edited** | none | **not edited** (see below) |
| `classification_service.propose` | SAC syntax check on the product | none | none | 4-digit accepted when the tenant flag is `enforce` |
| `context_builder` facts | seller entity facts hash into the determination fingerprint | none | none | **not changed** (no new facts, so no fingerprint change) |
| `invoice_service._ensure_statutory_registration` | calls `needs_irn` at finalize | none | none | none |
| `engines.RuleEngine.determine` | calls the pack | none | none | wraps the call with a request-scoped SAC policy (outside the pack package) |
| Rollout registry (`core/rollout.py`) | per-tenant flags off/audit/enforce | one switch flag | one switch flag | one three-mode flag |
| Seller entity model, schema, service | no turnover field | none | none | new column `aggregate_turnover_band` |
| Frontend: India entity (Setup), Tax overview, SAC messages | SAC "6 digits" only | none | notice | band field + clearer SAC text |

**Why the India pack file is not edited.** A rule pack's code hash is computed from the source of every module under `app.modules.tax.rule_packs` in the pack's class chain (`rule_pack_integrity.pack_sources`). Editing `in_gst.py` or `domestic.py` would change the hash and put already-recorded pack versions into integrity MISMATCH. The task says no rule pack changes. So the SAC relief lives in `india_gst.py` (outside that package) and is applied through a request-scoped policy set in `engines.py`. With the flag OFF the policy is never set and `check_hsn_sac` behaves exactly as before.

## 2. Who could be affected today

- Only India seller entities (country IN) whose tenant has the flag set. No tenant has any flag set; the code default is OFF and the environment cannot switch these three flags on (the rollout default mapping is overridden to OFF for them, because the shared role-alignment default could otherwise turn a three-mode flag on).
- D3 band column: every existing entity gets `unknown` (today's rule).
- D1: an India entity with an APPROVED e-invoice obligation and the flag ON. Exports are also refused earlier by the India pack (`INDIA_EXPORT_RULES_NOT_APPROVED`), so an export has no governed quote to register today either.

## 3. D3: SAC digits

- Band on `seller_legal_entities.aggregate_turnover_band`: `upto_5cr | above_5cr | unknown`, default `unknown`. One additive reversible migration (needed: no existing field holds turnover).
- Flag `india_sac_digits_by_turnover` (off / audit / enforce, per tenant through the existing rollout controls).
  - `enforce` and band `upto_5cr`: a service SAC of 4 digits (`99` plus two digits) is accepted in the calculation; a missing SAC is accepted when the line's transaction class is B2C (an unregistered buyer).
  - band `above_5cr` or `unknown`: today's rule.
  - `audit`: logs "would now be accepted" and changes nothing.
  - E-invoice: `build_payload` never uses the relief. A 4-digit SAC is refused with `SAC_SIX_DIGITS_REQUIRED_FOR_EINVOICE`. Reason: IN-11 requires 6 digits above ₹5 crore and IN-05b sets the e-invoice threshold at ₹5 crore, so an entity that must e-invoice is above the 4-digit band (see question 3).
- "4 digits" for services is taken as `99` plus two digits (the comparison file's own example is 9983). The register does not define the 4-digit SAC format itself (question 2).

## 4. D1: exports (needs source)

What the IRP payload needs for an export, against the originals:

| Item | In the originals? |
|---|---|
| Scope: exports are e-invoiced | **Yes**: IN-05a p.1, IN-05c p.1 (ii) |
| Buyer GSTIN and buyer state code for a foreign buyer | **No.** IN-15 is quoted only by its heading. **Needs source.** |
| Supply type for exports with and without payment of IGST | **No** (IN-17a mentions "without payment of integrated tax" for LUT only; no schema code). **Needs source.** |
| Port code, shipping bill, shipping details (services need none?) | **No.** **Needs source.** |
| Place of supply field for an export | **No.** **Needs source.** |

Decision: build **only the detection and a refusal**. With the flag ON, an approved obligation and an export (buyer has no GSTIN, billing and service/supply country known and outside India), `needs_irn()` returns True; `build_payload` raises `StatutoryRejected("EXPORT_FIELD_NEEDS_SOURCE")` and never guesses a field. The invoice is then held with that reason; with the flag OFF nothing is held (today's behaviour). That means turning the flag ON is a conscious "block exports until source" choice for the tenant.

## 5. D2: 1 January 2027 items

Items (iii) reverse-charge supplies **received** from an unregistered person and (iv) **import of services** are documents the **recipient** raises about their own purchase (a self-invoice). Our tenants are **sellers**; the platform issues sales invoices, credit and debit notes. These are not documents the platform creates today, so **no calculation or payload change**. Scope: a dated read-only notice only (flag `india_2027_einvoice_notice`), on the India Tax overview and India setup screens, citing 04/2026-CT. Whether to build purchase-side self-invoicing is a product decision (question 6).

## 6. Questions for the Tax Reviewer (Nikhil)

1. D3: "4 digits" for services: confirm it means the first four digits of the SAC, `99` plus two digits (for example 9983). The register quotes the table but not the format.
2. D3: confirm that "aggregate turnover in the preceding financial year" is a stored attribute per **seller entity**, entered by the tenant, and that an unknown band must keep the 6-digit rule.
3. D3: confirm that an entity needing an e-invoice (above ₹5 crore, IN-05b) can never use the 4-digit SAC, so the e-invoice refusal is correct, and that a missing SAC is allowed only on an invoice to an unregistered person.
4. D1: supply the schema (IN-15 full FORM GST INV-01 field list or the IRP schema) for: buyer GSTIN placeholder for a foreign buyer, buyer state code, supply type with and without IGST payment, port code, and what a service export needs. Until then exports stay refused with `EXPORT_FIELD_NEEDS_SOURCE`.
5. D1: is it acceptable that turning the flag ON holds export invoices (instead of issuing them without an IRN) until the schema is approved? Should the flag be allowed ON for a tenant at all before then?
6. D2: confirm the platform does not issue purchase-side self-invoices (reverse charge from unregistered suppliers, import of services) and that a notice is the right scope for 1 Jan 2027.
7. D1/D2: the exports rules in the India pack are not approved (`INDIA_EXPORT_RULES_NOT_APPROVED`). Is a separate export rules decision pending that must come first?

## 7. Answers (29 Dec 2026)

All seven questions are answered in `DECISIONS.md`, `DEC-2026-12-29-IN-PARTB`.

**Correction to section 3.** It says an entity that must e-invoice is always above the 4-digit band. The two turnover tests use different years, so that is not always true:

- E-invoice: turnover in "any preceding financial year from 2017-18 onwards" (IN-05a, 70/2020-CT p.1).
- SAC digits: turnover in "the preceding Financial Year" (IN-11 p.1).

A seller that once passed Rs 5 crore and later fell below it can be in the 4-digit band and still have to e-invoice. The refusal of 4-digit SACs on e-invoices stays, because the decision keeps 6 digits on all of them. The refusal message in `einvoice_service.build_payload` gives the old reason and should be reworded with the SAC change.
