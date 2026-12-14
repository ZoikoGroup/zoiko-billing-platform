"""
app/modules/tax/certification_models.py
---------------------------------------
Certification register (P0-10; Doc 03 ZB-TAX-CERT-003 "Activation register" and
"Eight mandatory release gates").

One controlled record per release SCOPE, not one blanket country approval.
Platform data: it carries no tenant tax data (seller and registration are
masked references). Fail closed: a scope is GO only when every one of the eight
gates is PASS or a signed NOT_APPLICABLE and none of the approvals has expired.

State labels (INVENTORY -> BUILD_READY -> TESTED -> CERTIFIED -> PILOT_LIVE ->
LIVE, plus BLOCKED and SUSPENDED) are the register's view of the Document 01
states (OPEN / BLOCKED / IN_PROGRESS / TESTED / APPROVED / LIVE); there is one
transition table in certification_service.py, not a second state machine.
"""
import enum

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base


class ScopeState(str, enum.Enum):
    INVENTORY = "inventory"
    BUILD_READY = "build_ready"
    TESTED = "tested"
    CERTIFIED = "certified"
    PILOT_LIVE = "pilot_live"
    LIVE = "live"
    BLOCKED = "blocked"
    SUSPENDED = "suspended"


class ReleaseGate(str, enum.Enum):
    G1 = "g1"   # Legal
    G2 = "g2"   # Finance
    G3 = "g3"   # Tax Lead
    G4 = "g4"   # Engineering + QA
    G5 = "g5"   # Security
    G6 = "g6"   # Operations
    G7 = "g7"   # Procurement
    G8 = "g8"   # CTO + Release Manager


GATE_NAMES = {
    "G1": "Legal", "G2": "Finance", "G3": "Tax Lead", "G4": "Engineering + QA",
    "G5": "Security", "G6": "Operations", "G7": "Procurement", "G8": "CTO + Release Manager",
}


class GateResult(str, enum.Enum):
    NOT_RUN = "not_run"
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"      # only with a signed rationale


class CapabilityFlag(str, enum.Enum):
    PAYMENTS = "payments"
    TAX_NATIVE = "tax_native"
    TAX_PROVIDER = "tax_provider"
    TENANT_MANAGED = "tenant_managed"
    E_INVOICE = "e_invoice"
    REPORTING = "reporting"


FLAG_COLUMNS = {f.name: f"flag_{f.value}" for f in CapabilityFlag}


class TaxCertificationScope(Base):
    __tablename__ = "tax_certification_scopes"

    id                    = Column(Integer, primary_key=True, index=True)
    # SHA-256 over the normalised scope components; unique.
    scope_key             = Column(String(64), nullable=False)
    title                 = Column(String(200), nullable=False)
    # Scope key components (Doc 03). Seller and registration are MASKED
    # references: the register never holds raw tenant tax identifiers.
    seller_ref            = Column(String(120), nullable=False)
    registration_ref      = Column(String(60), nullable=True)
    # Internal key used by enforcement (R2-2). NEVER shown on the screen (the UI shows only the masked
    # seller_ref) and never resolved from the masked value. Nullable: scopes registered before R2-2 have none
    # and therefore never match a request until one is set.
    seller_entity_id      = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="SET NULL"),
                                   nullable=True, index=True)
    # R2-16: internal id of the EntityTaxRegistration this scope is certified for (never the masked value).
    # NULL = a scope for requests that carry no registration (payment_collection, accounting_export, or a tax
    # request resting on a legal basis). Matching is exact on this column; see certification_resolver.
    registration_entity_id = Column(Integer, ForeignKey("entity_tax_registrations.id", ondelete="SET NULL"),
                                    nullable=True, index=True)
    jurisdiction_code     = Column(String(20), nullable=False, index=True)
    scenario              = Column(String(120), nullable=False)       # supply and buyer scenario
    tax_route             = Column(String(60), nullable=False)        # native | provider | tenant-managed ...
    fx_policy             = Column(String(60), nullable=False, default="none", server_default="none")
    payment_model         = Column(String(60), nullable=False)
    document_capability   = Column(String(60), nullable=False, default="none", server_default="none")
    pack_version          = Column(String(100), nullable=False)       # pack / provider version
    # Register fields.
    owner_user_id         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    rollback_owner        = Column(String(120), nullable=True)
    release_id            = Column(String(100), nullable=True)
    build_sha             = Column(String(64), nullable=True)
    config_hash           = Column(String(64), nullable=True)
    state                 = Column(CaseInsensitiveEnum(ScopeState), nullable=False, index=True,
                                   default=ScopeState.INVENTORY, server_default=ScopeState.INVENTORY.name)
    state_before_hold     = Column(CaseInsensitiveEnum(ScopeState), nullable=True)   # restored on unblock
    # The six capability flags: ALL DEFAULT OFF in a new scope.
    flag_payments         = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    flag_tax_native       = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    flag_tax_provider     = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    flag_tenant_managed   = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    flag_e_invoice        = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    flag_reporting        = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    effective_from        = Column(DateTime(timezone=True), nullable=True)
    review_expires_at     = Column(DateTime(timezone=True), nullable=True)
    created_by            = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at            = Column(DateTime(timezone=True), nullable=False)
    updated_at            = Column(DateTime(timezone=True), nullable=False)

    gates = relationship("TaxCertificationGate", back_populates="scope", cascade="all, delete-orphan",
                         order_by="TaxCertificationGate.gate")

    __table_args__ = (UniqueConstraint("scope_key", name="uq_tax_certification_scope_key"),)


class TaxCertificationGate(Base):
    """One of the eight gate decisions for one scope, with evidence and expiry."""
    __tablename__ = "tax_certification_gates"

    id            = Column(Integer, primary_key=True, index=True)
    scope_id      = Column(Integer, ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"), nullable=False,
                           index=True)
    gate          = Column(CaseInsensitiveEnum(ReleaseGate), nullable=False)
    result        = Column(CaseInsensitiveEnum(GateResult), nullable=False, default=GateResult.NOT_RUN,
                           server_default=GateResult.NOT_RUN.name)
    evidence_ref  = Column(String(500), nullable=True)
    na_rationale  = Column(Text, nullable=True)
    notes         = Column(Text, nullable=True)
    signed_by     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    signed_at     = Column(DateTime(timezone=True), nullable=True)
    expires_at    = Column(DateTime(timezone=True), nullable=True)

    scope = relationship("TaxCertificationScope", back_populates="gates")

    __table_args__ = (UniqueConstraint("scope_id", "gate", name="uq_tax_certification_gate"),)


class TaxReleaseSignatoryGate(Base):
    """Per-user list of the gates a release signatory may sign (explicit)."""
    __tablename__ = "tax_release_signatory_gates"

    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    gate        = Column(CaseInsensitiveEnum(ReleaseGate), nullable=False)
    assigned_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assigned_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "gate", name="uq_tax_release_signatory_gate"),)


class TaxCertificationEvent(Base):
    """Append-only history of register changes (scope, gate decision, flag, state)."""
    __tablename__ = "tax_certification_events"

    id         = Column(Integer, primary_key=True, index=True)
    scope_id   = Column(Integer, ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"), nullable=False,
                        index=True)
    actor_id   = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    kind       = Column(String(30), nullable=False)       # created | gate | flag | state | reopen
    detail     = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_tax_certification_events_scope_time", "scope_id", "created_at"),)


class TaxCertificationGrandfather(Base):
    """A signed exception that lets ONE scope's flags work for a bounded time without G1-G8 (R2-2, Q4).

    Active only when BOTH signatures are present (a tax publisher and a release signatory holding G8, two
    different people) and it has not expired (at most 90 days). Renewal is a new row needing both signatures
    again. The scope is shown as GRANDFATHERED, never CERTIFIED."""
    __tablename__ = "tax_certification_grandfathers"

    id                  = Column(Integer, primary_key=True, index=True)
    scope_id            = Column(Integer, ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"),
                                 nullable=False, index=True)
    flags               = Column(JSON, nullable=False)                  # capability flag names covered
    reason              = Column(Text, nullable=False)
    expires_at          = Column(DateTime(timezone=True), nullable=False)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), nullable=False)
    publisher_signed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    publisher_signed_at = Column(DateTime(timezone=True), nullable=True)
    signatory_signed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    signatory_signed_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at          = Column(DateTime(timezone=True), nullable=True)
    revoked_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoke_reason       = Column(Text, nullable=True)

    scope = relationship("TaxCertificationScope")

    __table_args__ = (Index("ix_tax_cert_grandfathers_scope_expiry", "scope_id", "expires_at"),)


class TaxPilotTenant(Base):
    """Pilot tenant allow-list for one scope (Part C). A scope in PILOT_LIVE with ANY row here is active only for
    tenants that hold an ACTIVE row (two signatures, a tax publisher and a G8 release signatory, different people;
    not revoked). A scope with no rows is unchanged. Platform data: only the tenant's internal id."""
    __tablename__ = "tax_pilot_tenants"

    id                  = Column(Integer, primary_key=True, index=True)
    scope_id            = Column(Integer, ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"),
                                 nullable=False, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    reason              = Column(Text, nullable=False)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), nullable=False)
    publisher_signed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    publisher_signed_at = Column(DateTime(timezone=True), nullable=True)
    signatory_signed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    signatory_signed_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at          = Column(DateTime(timezone=True), nullable=True)
    revoked_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoke_reason       = Column(Text, nullable=True)

    __table_args__ = (Index("ix_tax_pilot_tenants_scope_org", "scope_id", "organization_id"),)


class TaxPilotReconciliation(Base):
    """One daily reconciliation per pilot scope per day (Part C). Counts and differences only; no customer data."""
    __tablename__ = "tax_pilot_reconciliations"

    id         = Column(Integer, primary_key=True, index=True)
    scope_id   = Column(Integer, ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"), nullable=False, index=True)
    day        = Column(Date, nullable=False)
    status     = Column(String(20), nullable=False)          # CLEAN | EXCEPTIONS
    totals     = Column(JSON, nullable=False)
    exceptions = Column(JSON, nullable=False)                # [{code, owner, severity, detail}]
    created_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("scope_id", "day", name="uq_tax_pilot_recon_scope_day"),)
