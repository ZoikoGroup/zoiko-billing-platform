"""Request contracts for ZB-TAX-ARCH-001 Phase 2 routes (policy, activation,
classification, buyer evidence). Responses are built by the services' view_*
helpers so enums are always serialized by name."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.modules.tax.enums import (
    AddressConfidence,
    AddressRole,
    EntityTaxRegime,
    RegistrationStatus,
    SupplyCategory,
    TaxOperatingMode,
    TransactionClass,
    VerificationStatus,
)

RatePercent = Annotated[Decimal, Field(max_digits=9, decimal_places=6)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── Platform: market availability and tax codes ─────────────────────────

class GateEvidence(_Strict):
    status: str = Field(..., description="NOT_STARTED, PASSED, FAILED or NOT_APPLICABLE")
    evidence_ref: Optional[str] = Field(None, max_length=1000)
    notes: Optional[str] = None


class AvailabilityDraftRequest(_Strict):
    jurisdiction_id: int
    tax_type_id: int
    transaction_class: TransactionClass
    mode: TaxOperatingMode
    tenant_config_permitted: bool = False
    gates: Optional[Dict[str, GateEvidence]] = None
    notes: Optional[str] = None
    fill_own_number: bool = False            # item 237: gate 07 gets the new market's number, when it was left empty


class AvailabilityAmendRequest(_Strict):
    mode: Optional[TaxOperatingMode] = None
    tenant_config_permitted: Optional[bool] = None
    gates: Optional[Dict[str, GateEvidence]] = None
    notes: Optional[str] = None


class CodeSetDraftRequest(_Strict):
    code: str = Field("ZB-TC", min_length=1, max_length=30)
    notes: Optional[str] = None
    copy_active: bool = True


class TaxCodeUpsertRequest(_Strict):
    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=255)
    supply_category: SupplyCategory
    description: Optional[str] = None
    parent_code: Optional[str] = Field(None, max_length=50)
    registry_product_scope: str = Field("GENERAL", min_length=1, max_length=100)


class PolicyActionRequest(_Strict):
    """Body for validate/submit/approve/reject/publish (and the rollback / activation-cancellation decisions).
    Submit needs a reason; approve, reject and publish of a version need one of at least 10 characters. An emergency
    rollback or activation-cancellation approval stays one click: its reason is optional, at least 10 characters when
    given, and kept on the request and in the audit log. Approve and publish need a fresh MFA factor."""
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)
    # Phase 8 PR 2 (publish only): schedule at jurisdiction-local legal time.
    activate_at_local: Optional[str] = Field(None, max_length=40)
    timezone: Optional[str] = Field(None, max_length=64)
    utc_offset: Optional[str] = Field(None, max_length=6)


# ── Tenant: registrations, legal bases, activations ─────────────────────

class MarketBatchRequest(PolicyActionRequest):
    """Item 223: several markets of one country, one reason and one code."""
    ids: List[int] = Field(..., min_length=1, max_length=20)


class GoldenTestReport(_Strict):
    suite: str = Field(..., min_length=1, max_length=255)
    commit: str = Field(..., min_length=7, max_length=64)
    passed: int = Field(..., ge=0)
    failed: int = Field(..., ge=0)
    ci_run_url: Optional[str] = Field(None, max_length=1000)
    notes: Optional[str] = Field(None, max_length=4000)


class RulePackRegisterRequest(_Strict):
    code: str = Field(..., min_length=1, max_length=60)
    notes: Optional[str] = Field(None, max_length=4000)
    valid_from: Optional[date] = None        # Phase 8 PR 2: local legal start date; None = from the start
    version: Optional[str] = Field(None, max_length=30)   # default: the newest version in code


class RulePackAmendRequest(_Strict):
    golden_test_report: Optional[GoldenTestReport] = None
    notes: Optional[str] = Field(None, max_length=4000)
    valid_from: Optional[date] = None


class ActivationCancelRequest(_Strict):
    reason: str = Field(..., min_length=3, max_length=2000)


class SourceMonitorCreate(_Strict):
    """Phase 8 PR 5. The URL must be https on an allowlisted official host."""
    title: str = Field(..., min_length=3, max_length=300)
    monitoring_url: str = Field(..., min_length=10, max_length=1000)
    risk_tier: Literal["HIGH_VOLATILITY", "NATIONAL_VAT_GST", "RESEARCH_ONLY"]
    handoff_ref: Optional[str] = Field(None, max_length=20)
    jurisdiction_id: Optional[int] = None


class SourceMonitorTier(_Strict):
    risk_tier: Literal["HIGH_VOLATILITY", "NATIONAL_VAT_GST", "RESEARCH_ONLY"]


class SourceMonitorChangeRequest(_Strict):
    action: Literal["DISABLE", "DELETE", "LOWER_TIER", "TO_MANUAL", "CHANGE_URL"]
    reason: str = Field(..., min_length=3, max_length=2000)
    value: Optional[str] = Field(None, max_length=1000)


class SourceReviewClose(_Strict):
    outcome: Literal["EVIDENCE_CAPTURED", "DISMISSED", "CHECKED"]
    reason: Optional[str] = Field(None, max_length=2000)
    source_revision_id: Optional[int] = None


class ReviewDueNote(_Strict):
    note: str = Field(..., min_length=3, max_length=2000)


class RollbackProposeRequest(_Strict):
    """Phase 8 PR 3. restore_to_id None = quarantine only (rule packs whose
    version a later one already follows)."""
    kind: Literal["rule_pack", "market_availability"]
    version_id: int
    restore_to_id: Optional[int] = None
    reason: str = Field(..., min_length=3, max_length=2000)
    severity: Literal["SEV1", "SEV2", "SEV3"]
    cancel_schedule: bool = False
    timezone: Optional[str] = Field(None, max_length=64)


class RegistrationCreate(_Strict):
    seller_entity_id: int
    # Either the jurisdiction, or the country (ISO 3166-1 alpha-2) with the state (ISO 3166-2, e.g. IN-KA) if the
    # country has states in the tax reference data. The jurisdiction is looked up; it is never guessed.
    jurisdiction_id: Optional[int] = None
    country_code: Optional[str] = Field(None, min_length=2, max_length=2)
    subdivision_code: Optional[str] = Field(None, min_length=3, max_length=10)
    tax_type_id: int
    registration_number: str = Field(..., min_length=1, max_length=100)
    valid_from: date
    valid_to: Optional[date] = None
    status: RegistrationStatus = RegistrationStatus.ACTIVE
    evidence_ref: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = None


class RegistrationUpdate(_Strict):
    valid_to: Optional[date] = None
    status: Optional[RegistrationStatus] = None
    verification_status: Optional[VerificationStatus] = None
    verification_method: Optional[str] = Field(None, max_length=100)
    verification_response: Optional[dict] = None
    verified_at: Optional[datetime] = None
    verification_expires_at: Optional[datetime] = None
    evidence_ref: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = None


class LegalBasisCreate(_Strict):
    seller_entity_id: int
    jurisdiction_id: int
    tax_type_id: int
    legal_basis: str = Field(..., min_length=3)
    evidence_ref: str = Field(..., min_length=1, max_length=500)
    valid_from: date
    valid_to: Optional[date] = None
    supersedes_id: Optional[int] = None


class ActivationCreate(_Strict):
    seller_entity_id: int
    jurisdiction_id: int
    tax_type_id: int
    transaction_class: TransactionClass
    mode: TaxOperatingMode
    effective_from: date
    effective_to: Optional[date] = None
    registration_id: Optional[int] = None
    legal_basis_id: Optional[int] = None
    tenant_rate_percent: Optional[RatePercent] = None
    tenant_source_citation: Optional[str] = None
    tenant_source_url: Optional[str] = Field(None, max_length=1000)
    provider_connection_id: Optional[int] = None


class DecisionRequest(_Strict):
    reason: Optional[str] = Field(None, max_length=2000)
    # Phase 5d: approvals that need tenant MFA step-up carry a fresh factor.
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class RegimeChangeRequest(_Strict):
    tax_regime: EntityTaxRegime
    reason: Optional[str] = Field(None, max_length=2000)


# ── Phase 4a-2: provider connections ────────────────────────────────────

class ProviderConnectionCreate(_Strict):
    """No URL field: the endpoint comes from the code-defined allowlist for
    (provider, environment). Any extra field (base_url, endpoint, host...)
    is refused (422)."""
    seller_entity_id: int
    provider_name: str = Field(..., min_length=1, max_length=100)
    environment: Literal["SANDBOX", "PRODUCTION"]
    mode: Literal["ESTIMATE_ONLY", "COMMIT"]


class RemediationBatchRequest(_Strict):
    """Phase 7 PR 4: a capped batch of invoices to remediate."""
    kind: Literal["OVERCOLLECTION_CREDIT", "DUPLICATE_ROWS"]
    invoice_ids: List[int] = Field(..., min_length=1, max_length=500)
    reason: str = Field(..., min_length=1, max_length=2000)


class ShadowEnrolRequest(_Strict):
    """Phase 7: opt an entity in to shadow compare."""
    seller_entity_id: int
    reason: str = Field(..., min_length=1, max_length=2000)


class ShadowSelectionRequest(_Strict):
    """Phase 7: the rule pack shadows use, and the tax lead's exit threshold."""
    rule_pack_version_id: int
    exit_min_invoices: int = Field(50, ge=1, le=100000)
    exit_min_days: int = Field(30, ge=1, le=3650)
    reason: str = Field(..., min_length=1, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class ProviderModeChangeRequest(_Strict):
    """Phase 5c: propose ESTIMATE_ONLY (safe mode) <-> COMMIT on the same connection."""
    mode: Literal["ESTIMATE_ONLY", "COMMIT"]
    reason: str = Field(..., min_length=1, max_length=2000)


class ProviderModeChangeDecision(_Strict):
    """Approve needs a fresh MFA factor; reject needs a reason."""
    reason: Optional[str] = Field(None, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class ProviderCredentialsSet(_Strict):
    secret: str = Field(..., min_length=8, max_length=4096)


class ReasonRequest(_Strict):
    reason: str = Field(..., min_length=1, max_length=2000)


# ── Tenant: product classification ──────────────────────────────────────

class ClassificationCreate(_Strict):
    product_id: int
    tax_code_id: int
    reason: Optional[str] = None
    hsn_sac_code: Optional[str] = Field(None, max_length=8)


class ImpactPreviewRequest(_Strict):
    product_ids: List[int] = Field(..., min_length=1, max_length=500)


# ── Tenant: buyer evidence ───────────────────────────────────────────────

class ManualResolutionCreate(_Strict):
    """Phase 4d: the districts for an address the resolver couldn't place,
    country first (e.g. ["US", "US-CA", "US-CA-LA", "US-CA-LA-D1"])."""
    jurisdiction_codes: list[str] = Field(..., min_length=1, max_length=10)
    reason: str = Field(..., min_length=1, max_length=2000)


class TaxAddressCreate(_Strict):
    role: AddressRole
    country_code: Optional[str] = Field(None, max_length=2)
    subdivision_code: Optional[str] = Field(None, max_length=6)
    postal_code: Optional[str] = Field(None, max_length=20)
    city: Optional[str] = Field(None, max_length=100)
    line1: Optional[str] = Field(None, max_length=255)
    line2: Optional[str] = Field(None, max_length=255)
    confidence: AddressConfidence = AddressConfidence.ENTERED


class TaxIdCreate(_Strict):
    value: str = Field(..., min_length=1, max_length=100)
    id_type: Optional[str] = Field(None, max_length=50)
    country_code: Optional[str] = Field(None, max_length=2)


class TaxIdVerification(_Strict):
    status: VerificationStatus
    method: str = Field(..., min_length=1, max_length=100)
    response: dict
    verified_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class CertificateCreate(_Strict):
    certificate_number: str = Field(..., min_length=1, max_length=100)
    jurisdiction_id: int
    tax_type_id: Optional[int] = None
    scope_description: str = Field(..., min_length=1)
    valid_from: date
    expires_at: Optional[date] = None
    evidence_ref: str = Field(..., min_length=1, max_length=500)
    reason_code: Optional[str] = Field(None, max_length=50)


# ── Phase 3a: governed quotes and credits ───────────────────────────────

class QuoteCreate(_Strict):
    document_type: Literal["invoice", "quote"]
    document_id: int


class GovernedCreditLine(_Strict):
    invoice_item_id: int
    fraction: Annotated[Decimal, Field(gt=0, le=1, max_digits=12, decimal_places=10)] = Decimal("1")


class GovernedDebitLine(_Strict):
    invoice_item_id: int
    net_amount: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class GovernedDebitCreate(_Strict):
    lines: List[GovernedDebitLine] = Field(..., min_length=1, max_length=500)
    reason: str = Field(..., min_length=3, max_length=2000)
    issue_date: Optional[date] = None


class DebitNoteVoid(_Strict):
    reason: str = Field(..., min_length=10, max_length=2000)


class EInvoiceObligationCreate(_Strict):
    seller_entity_id: int
    effective_from: date
    effective_to: Optional[date] = None
    document_types: List[str] = Field(..., min_length=1, max_length=3)
    turnover_evidence_ref: str = Field(..., min_length=1, max_length=500)


class EInvoiceCancel(_Strict):
    reason_code: str = Field(..., min_length=1, max_length=10)
    remarks: str = Field(..., min_length=3, max_length=200)


class GovernedCreditCreate(_Strict):
    lines: List[GovernedCreditLine] = Field(..., min_length=1, max_length=500)
    credit_note_type: str = Field("partial_credit", max_length=30)
    reason: Optional[str] = Field(None, max_length=2000)                 # internal (item 135)
    customer_note: Optional[str] = Field(None, max_length=1000)          # printed for the customer
    issue_date: Optional[date] = None
