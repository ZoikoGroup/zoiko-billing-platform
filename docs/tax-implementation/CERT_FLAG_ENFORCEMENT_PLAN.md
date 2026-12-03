# Certification flag enforcement: Step A plan (R2-2), awaiting approval

Status: plan APPROVED by the user on 2026-12-03 with the decisions below; step B in progress. Source: read-only inventory of branch tax/p0-gaps (origin/main 463de5f).

## Today
`certification_service.flag_enabled(db, scope_id, flag)` takes a scope ID and nothing outside the certification module calls it. There is no way to go from a request to a scope. The scope key is sha256 of: seller_ref, registration_ref, jurisdiction_code, scenario, tax_route, fx_policy, payment_model, document_capability, pack_version. seller_ref and registration_ref are stored masked (last 4), so they cannot be matched to a seller entity today.

## Decisions (approved by the user, 2026-12-03)
Q1. TENANT_MANAGED covers the governed tenant-configured engine (EngineKind.TENANT_CONFIG) ONLY. Legacy manual tax (LEGACY_MANUAL, the default for existing sellers) is NOT gated by this flag now: log it in audit mode only. Open item for the Tax Lead: "plan to phase legacy manual tax into certified scopes" (Doc 02 says tenant-managed mode needs an approved seller/scenario; this is a later migration, not to be switched on now).
Q2. Accounting export: never filter per record (a partial export makes a tenant's books silently incomplete). Gate the WHOLE run for the export target (ZoikoSuite integration): if REPORTING is not enabled for it the run does not start and says why. Audit mode for now.
Q3. Scope values are closed enums taken from what the code already has: scenario from the transaction classes; tax route from the operating modes / provider routes; FX policy by policy id; payment model from the Stripe direct-charge model; document capability from standard invoice / e-invoice. The full list is written in this file for Tax Lead review; no new legal categories invented. Scopes store seller_entity_id internally; the UI shows only the masked seller reference. Never resolve by masked value.
Q4. Grandfathered scopes: yes, by signed exception. Distinct status GRANDFATHERED, never shown as CERTIFIED. Two signatures from different people: tax_publisher (Tax Lead) and a release_signatory holding G8 (CTO / Release). Expiry at most 90 days; renewal needs both signatures again. Listed on the Certification & Release screen with days left and counted on the Compliance Dashboard. When it expires the flag falls back to the normal gate result (in audit mode that only logs).
Q5. Rollout: every flag starts in audit mode EXCEPT E_INVOICE, which starts in enforce mode (nothing uses it live yet). Zoiko's own subscription charging (commercial module) is excluded. Changing a flag's mode needs a platform administrator with MFA step-up, a reason, and an audit entry; the current mode is shown on the Certification & Release screen. Also deliver a READ-ONLY inventory script (SELECT only, no writes) that DevOps can run later to list tenants with active governed activations and connected Stripe accounts so grandfathered scopes can be prepared. Never run it against a remote database.
Q6. Credit notes, debit notes, refunds, cancellations, voids and other lawful corrections are ALWAYS allowed whatever the flags say. A provider or e-invoice job in flight when a flag goes off is parked for review with an alert, never cancelled or dropped.
Step B tests: each point in audit mode lets the request through and logs it; in enforce mode blocks with a clear reason; mutation check per point; grandfathered scope lets current behaviour through until expiry; corrections and refunds pass with every flag off; parked jobs resume when the flag is restored.

## 1. Enforcement points
| Flag | Where the check goes | Notes |
| --- | --- | --- |
| PAYMENTS | billing/services/stripe_service.py `create_checkout_session` (~255), `create_payment_intent` (~387), next to the existing `_require_payment_attempts_enabled()` kill switch; also `payment_service.record_attempt` (~727) | Public Pay-now path (invoice_service ~1850-1900) maps refusal text to `configured:false`; add the new message there. Do NOT gate refunds or webhooks. Zoiko's own subscription charging is platform sales: excluded. |
| TAX_NATIVE, TAX_PROVIDER | tax/determination_service.py `_determine`, right after the engine is chosen (~395, before `engine.determine()`), by `engine.kind` | Second line at issuance: tax/issuance_gate.py `prepare` (~100); provider: tax/provider_issuance.py `begin` (~401) and `deliver` (~458). In `deliver` a flag turning off must PARK the row for review, never drop it. Corrections (`enqueue_adjust`, `enqueue_cancellation`) stay allowed. |
| TENANT_MANAGED | Meaning (a) `EngineKind.TENANT_CONFIG` inside `_determine`; meaning (b) legacy `LEGACY_MANUAL` branch of `finalize_invoice` (~1040) | Needs your decision (Q1). |
| E_INVOICE | tax/einvoice_service.py `register` (~254) before the record is created; called from `invoice_service._ensure_statutory_registration` (~1066) | Do not gate lookups or cancel of an already registered IRN. Not live today (no gateway registered). |
| REPORTING | billing/services/accounting_export_service.py `run` (~157) via POST /batches | Org/period level, not per scope (Q2). Tenant findings and evidence reports stay ungated. |

## 2. Request to scope
Available today: seller (invoice.seller_entity_id), registration (activation.registration_id, tax paths only), jurisdiction (activation / facts), tax_route (engine.kind), fx_policy (quote.fx_snapshot), pack_version (engine name/version, rule_pack_version_id). Missing: a vocabulary for scenario, tax_route, fx_policy, payment_model, document_capability; a mapping from masked seller_ref to seller_entity_id; a lookup by scope_key.

Proposed new `tax/certification_resolver.py`:
`resolve_scope(db, *, capability, seller_entity_id, jurisdiction_code=None, scenario=None, tax_route=None, fx_policy="none", payment_model=None, document_capability="none", pack_version=None, registration_ref=None) -> ScopeDecision`
`ScopeDecision = {verdict: ALLOWED | BLOCKED | NOT_DETERMINED, reason_code, scope_id, grandfathered, detail}`.
Reason codes: CERT_NO_SCOPE, CERT_FLAG_OFF, CERT_NO_GO (with blocking gates), CERT_HELD, CERT_EXPIRED_APPROVAL, CERT_INPUT_MISSING (NOT_DETERMINED when a key part cannot be derived). Exact scope-key match only: never guess, never wildcard. A new pack version is a new scope key (each publish needs a new GO).

## 3. Production risk
Enforcing with no scopes would break existing behaviour for: PAYMENTS (all tenant card payments incl. public Pay-now links, via Stripe Connect), TAX_NATIVE / TAX_PROVIDER (any tenant with an ACTIVE governed activation; UK/AU can already reach APPROVED), TENANT_MANAGED if it covers legacy manual tax (the default for every existing seller entity: would block ALL existing invoicing). No impact: E_INVOICE (no gateway registered), REPORTING (export is new). Whether live governed activations or Connect accounts exist cannot be read without the database (not found in code).

## 4. Grandfathering plan
- Per-flag mode `off | audit | enforce`, default OFF, stored in platform_settings (keys like `tax_cert_enforce_payments`); env var only as an emergency override. Audit mode logs would-have-blocked and lets the request through.
- A baseline creator (admin action or one-off script, not a migration; migrations only add the setting keys) reads GOVERNED seller entities, approved activations, StripeConnectedAccount rows ACTIVE with charges enabled, and LEGACY_MANUAL sellers, and creates one register scope per distinct combination, state LIVE, marked GRANDFATHERED, with flags only for the capability in use. Gates cannot be forged, so grandfathered scopes need an explicit exception record (new column/table) with an expiry and a G8 sign-off. Idempotent by scope_key uniqueness; insert-only, no data loss.
- Roll-out: all flags in audit, review the would-block log, create scopes for gaps, then enforce one flag at a time: E_INVOICE, REPORTING, TAX_PROVIDER, TAX_NATIVE, TENANT_MANAGED, PAYMENTS last. Rollback = set the mode back (audited); no scope state changes.
- Refusal messages: payments "Online payment is not available for this seller until payment certification is complete." (public Pay-now returns configured:false); tax quote NOT_DETERMINED with the reason code; issuance TaxIssuanceBlocked; e-invoice StatutoryRejected CERT_E_INVOICE_OFF; export 400 "Reporting export is not certified for this scope"; provider outbox parks for review.

## 5. Decisions needed from you
1. TENANT_MANAGED covers: legacy manual tax, TENANT_CONFIG_APPROVED only, or both?
2. Accounting export gating: whole run, per candidate, or filter to certified scopes?
3. Canonical scope vocabulary (values for scenario, tax_route, fx_policy, payment_model, document_capability) and how masked seller_ref maps to seller_entity_id.
4. May grandfathered scopes use a signed exception instead of G1-G8, and who signs?
5. Roll out in audit mode first? Confirm Zoiko's own subscription Stripe charging is excluded.
6. Provider outbox when a flag goes off mid-flight (park for review), and lawful corrections, refunds and cancellations always allowed?

## Test plan (step B)
One test per point (checkout session, payment intent, native quote, provider quote, provider outbox deliver parks, tenant-managed finalize, e-invoice register, accounting export): refused with the reason code, allowed when the scope is GO and the flag on. Audit mode logs and allows. Refunds and corrections not gated. Mutation checks: remove each enforce call and the test fails; pack_version mismatch blocks; expired gate blocks. Grandfather test: baseline creator on a fixture of legacy sellers, a governed UK seller and a connected account creates scopes once, a rerun creates none, enforce mode still allows the existing flow and blocks an uncovered seller.


## Scope vocabulary (for Tax Lead review; implemented in tax/certification_resolver.py)
Closed lists. Every value is taken from what the code already has; nothing here is a new legal category. A request whose part is not in these lists, or cannot be derived, is NOT_DETERMINED (CERT_INPUT_MISSING), never allowed. A scope registered WITH a seller entity (the enforcement kind) accepts only these values; older free-text scopes stay readable but never match a request.

| Scope part | Allowed values | Where the value comes from |
| --- | --- | --- |
| seller | internal seller_entity_id (column on the scope, never shown; the screen shows only the masked seller_ref) | invoice / quote seller_entity_id |
| jurisdiction_code | the registry jurisdiction code of the activation (for example GB, CA-ON); for PAYMENTS and REPORTING the seller entity's country code | EntityTaxActivation.jurisdiction_id, SellerLegalEntity.country_code |
| scenario | b2b_services, b2c_services, b2b_digital, b2c_digital, b2b_goods, b2c_goods (the TransactionClass values); plus two operational values that are not tax categories: payment_collection (PAYMENTS) and accounting_export (REPORTING) | TransactionClass, the capability |
| tax_route | native_rule_pack, provider, tenant_config (the EngineKind values); none for PAYMENTS and REPORTING | the engine chosen for the line |
| fx_policy | none, or policy:<id> (the approved statutory FX policy id used when the document currency differs from the reporting currency; tenant_config never converts) | fx_service.find_policy |
| payment_model | stripe_direct_charge (Stripe Connect direct charge, tenant is merchant of record) for PAYMENTS; none for every other capability | fixed per capability |
| document_capability | standard_invoice, e_invoice; none for REPORTING | standard_invoice for tax and payments; e_invoice for the E_INVOICE check |
| pack_version | name@version of the engine (native pack code@version, provider name@version, tenant-config@1); none for PAYMENTS; export:<target> for REPORTING (for example export:zoikosuite) | engine.name, engine.version |

Matching: exact on seller entity, jurisdiction_code, scenario, tax_route, fx_policy, payment_model, document_capability and pack_version (case-insensitive trim). registration_ref is stored for the register but is NOT part of the request match yet (a request carries the registration only through its activation); if two scopes differ only by registration, the request is allowed when any of them allows it. A new pack version, a different FX policy, or another seller is a new scope with its own GO.

Reporting (accounting export): the run is allowed only if REPORTING is allowed for the scope of EVERY seller legal entity of the organisation (scenario accounting_export, pack_version export:<target>); an organisation with no seller entity cannot be matched (CERT_INPUT_MISSING).

### Reason codes
CERT_NO_SCOPE (no scope for these exact parts), CERT_FLAG_OFF (scope is GO but this flag is off), CERT_NO_GO (a gate fails, is not run, or the state is not CERTIFIED / PILOT_LIVE / LIVE), CERT_EXPIRED_APPROVAL (only expired approvals block), CERT_HELD (BLOCKED or SUSPENDED; never grandfathered), CERT_INPUT_MISSING (a part cannot be derived or is outside the vocabulary), CERT_GRANDFATHERED (allowed under a signed exception), CERT_GRANDFATHER_EXPIRED (recorded in detail when an expired exception falls back to the normal result).

## Step B as built (R2-2)
- Resolver: tax/certification_resolver.py. Enforcement and modes: tax/certification_enforcement.py. Grandfathering and views: tax/certification_service.py. API: tax/certification_router.py (GET/PUT /modes, GET /vocabulary, grandfather endpoints).
- Modes live in platform_settings keys tax_cert_enforce_<flag> (off | audit | enforce), seeded by migration a7c9e1f3b5d8 (E_INVOICE enforce, the rest audit). Emergency override only: environment variable TAX_CERT_ENFORCE_<FLAG> (for example TAX_CERT_ENFORCE_PAYMENTS=off) wins over the stored mode and is shown on the screen as an emergency override.
- Audit mode writes a platform audit entry (entity_type tax_cert_enforcement, kind would_have_blocked) and lets the request through; enforce mode writes kind blocked and refuses.
- Enforcement points: PAYMENTS = StripeService.create_checkout_session, create_payment_intent, PaymentService.record_attempt (public Pay-now maps the refusal to configured:false); TAX_NATIVE / TAX_PROVIDER / TENANT_MANAGED = TaxDeterminationService._determine after the engine is chosen (refusal code = reason code, status UNSUPPORTED), second line in GovernedIssuanceGate.prepare and ProviderIssuanceService.begin; provider deliver parks the row (REVIEW_REQUIRED, review kind CERT_PARKED, Attention alert tax:cert.parked_outbox) and reconciliation resumes it when the flag allows again; E_INVOICE = EInvoiceService.register before any record is created (new: StatutoryRejected CERT_E_INVOICE_OFF; in flight: StatutoryPending CERT_E_INVOICE_PARKED with alert tax:cert.parked_einvoice, record untouched); REPORTING = AccountingExportService.run for the whole run before any batch is created. Legacy manual tax (LEGACY_MANUAL) is audit-logged only at invoice finalize (point invoice.finalize.legacy_manual), never blocked.
- Never gated: refunds, webhooks, Zoiko's own subscription charging, credit notes, debit notes, cancellations, voids, provider ADJUST / VOID corrections, lookups, and cancel of a registered IRN.
- Grandfathering: table tax_certification_grandfathers (scope, flags, reason, expiry at most 90 days, tax publisher signature, release signatory G8 signature, revoke). Active only with both signatures (different people) and before expiry; shown as GRANDFATHERED, never CERTIFIED; listed on Certification & Release with days left; counted on the Compliance Dashboard (counts only). A BLOCKED or SUSPENDED scope is never grandfathered. Renewal is a new exception and needs both signatures again.

## Inventory script for DevOps (read-only)
backend/scripts/cert_flag_inventory.py lists, as ids and counts only (no names, tax IDs, account ids or emails), organisations with seller entities by regime and country, approved governed activations (seller entity id, jurisdiction code, transaction class, mode) and organisations with an ACTIVE Stripe Connect account with charges enabled, so grandfathered scopes can be prepared before a flag leaves audit mode. It issues SELECT statements only (a guard raises on anything else; PostgreSQL sessions open read-only) and refuses to run unless --database-url is given. It is run by DevOps against a database they choose, from a controlled host: `python -m scripts.cert_flag_inventory --database-url <read-only url> [--json]`. It is never run by the development agent against anything remote; it is tested only against a local SQLite fixture.
