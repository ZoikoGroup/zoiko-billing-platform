"""ZoikoSuite integration records (Billing side only). Additive tables; nothing here talks to ZoikoSuite.

Part 7: ``zs_effects`` (one row per financial effect, identity = effect_id), ``zs_effect_key_map`` (old export key to
effect_id, so history stays traceable) and ``zs_exceptions`` (conflict quarantine).
"""
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func

from app.database import Base


class ZoikoSuiteEffect(Base):
    __tablename__ = "zs_effects"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    effect_id = Column(String(64), nullable=False)
    effect_kind = Column(String(40), nullable=False)
    source_type = Column(String(30), nullable=False)
    source_id = Column(Integer, nullable=False)
    seller_entity_id = Column(Integer, nullable=True)
    financial_revision = Column(Integer, nullable=False, default=1)
    payload_hash = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "effect_id", name="uq_zs_effect_org_effect"),
                      Index("ix_zs_effect_source", "organization_id", "source_type", "source_id"))


class ZoikoSuiteEffectKeyMap(Base):
    __tablename__ = "zs_effect_key_map"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    legacy_key = Column(String(64), nullable=False)
    effect_id = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "legacy_key", name="uq_zs_keymap_org_key"),)


class ZoikoSuiteException(Base):
    """Exceptions queue. A CONFLICT (same effect, different content) waits here for a person; it is never reposted."""
    __tablename__ = "zs_exceptions"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    effect_id = Column(String(64), nullable=False, index=True)
    kind = Column(String(30), nullable=False)                    # CONFLICT, ...
    status = Column(String(20), nullable=False, default="OPEN")  # OPEN, RESOLVED
    detail = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    resolved_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution_note = Column(Text, nullable=True)


# ── Part 8: outbox, bindings, emergency pause ─────────────────────────────────

DELIVERY_STATES = ("READY", "QUEUED", "SUBMITTED_PENDING", "POSTED", "DUPLICATE_POSTED", "UNKNOWN", "BLOCKED", "REJECTED", "CONFLICT")
SETTLED_STATES = ("POSTED", "DUPLICATE_POSTED")


class ZoikoSuiteOutbox(Base):
    """One row per effect revision to deliver. Written in the same transaction as the document that causes it."""
    __tablename__ = "zs_outbox"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    effect_id = Column(String(64), nullable=False)
    financial_revision = Column(Integer, nullable=False, default=1)
    binding_id = Column(Integer, nullable=True, index=True)
    state = Column(String(24), nullable=False, default="QUEUED", index=True)
    envelope = Column(JSON, nullable=False)
    dependency_effect_ids = Column(JSON, nullable=False, default=list)
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    lease_owner = Column(String(64), nullable=True)
    lease_until = Column(DateTime(timezone=True), nullable=True)
    last_error_code = Column(String(40), nullable=True)
    external_ref = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("organization_id", "effect_id", "financial_revision", name="uq_zs_outbox_effect_rev"),)


class ZoikoSuiteBinding(Base):
    """Which Billing seller maps to which Suite company. DATA ONLY: ACTIVE is refused while the transport refuses."""
    __tablename__ = "zs_bindings"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    seller_entity_id = Column(Integer, nullable=False)
    environment = Column(String(20), nullable=False)
    suite_company_ref = Column(String(120), nullable=True)           # OPEN (register B01-B12): the Suite team supplies it
    status = Column(String(20), nullable=False, default="DRAFT")      # DRAFT, ACTIVE, SUSPENDED
    epoch = Column(Integer, nullable=False, default=1)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "seller_entity_id", "environment", name="uq_zs_binding_scope"),)


class ZoikoSuitePause(Base):
    """Append-only emergency pause log. The latest row per scope wins. scope is GLOBAL or BINDING."""
    __tablename__ = "zs_pauses"

    id = Column(Integer, primary_key=True, index=True)
    scope = Column(String(10), nullable=False)
    binding_id = Column(Integer, nullable=True, index=True)
    organization_id = Column(Integer, nullable=True, index=True)
    paused = Column(Integer, nullable=False)                          # 1 paused, 0 resumed
    reason = Column(Text, nullable=False)
    set_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    mfa_verified = Column(Integer, nullable=False, default=0)
    set_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ── Part 9: reconciliation runs (immutable) ───────────────────────────────────

class ZoikoSuiteReconRun(Base):
    """One finished reconciliation run. Immutable: updates and deletes are refused, a new run is a new row."""
    __tablename__ = "zs_recon_runs"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    layer = Column(Integer, nullable=False, default=1)
    state = Column(String(24), nullable=False)       # NOT_VERIFIED, NOTHING_TO_EXPORT, MATCHED_AS_OF, PARTIAL, MISMATCH
    as_of = Column(DateTime(timezone=True), nullable=False)
    totals = Column(JSON, nullable=False)
    details = Column(JSON, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


from sqlalchemy import event as _event  # noqa: E402


@_event.listens_for(ZoikoSuiteReconRun, "before_update")
def _recon_run_immutable_update(mapper, connection, target):
    raise RuntimeError("a reconciliation run is immutable; start a new run")


@_event.listens_for(ZoikoSuiteReconRun, "before_delete")
def _recon_run_immutable_delete(mapper, connection, target):
    raise RuntimeError("a reconciliation run is immutable and is never deleted")
